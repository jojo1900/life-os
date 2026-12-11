"""z06 趋势量窒息波段：三日池维护、B3 信号 → 委托单草稿，以及持仓的卖出规则。

规则来源：`.agents/skills/z06-qushi-liangzhixi/SKILL.md`。选股硬过滤与 B3 扫描直接复用
`研究/策略蒸馏/定量脚本/选股器_三日池与量窒息波段.py`，避免两份规则漂移。
"""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

_SCRIPTS = Path(__file__).resolve().parents[1] / "研究" / "策略蒸馏" / "定量脚本"
sys.path.insert(0, str(_SCRIPTS))
from 数据加载器 import load_merged_snapshots  # noqa: E402
from 选股器_三日池与量窒息波段 import evaluate_snapshot_for_three_day_pool, scan_b3_series  # noqa: E402

from 行情源 import Bar  # noqa: E402

POOL_KEEP_DAYS = 10  # 入池后最多观察的交易日数（放量突破后第 2~7 日出量窒息，留余量）


@dataclass
class OrderDraft:
    code: str
    name: str
    side: str  # "买入" / "卖出"
    price: float
    target_pct: float  # 买入：目标占总资产 %；卖出：卖出持仓比例 %
    reason: str
    stop_px: Optional[float] = None
    neckline: Optional[float] = None
    notes: List[str] = field(default_factory=list)


def harvest_pool(day_dir_zt: Path, day_dir_gain: Path, market_turnover_yi: float) -> Dict[str, dict]:
    """盘后从当日涨停/炸板池与涨幅>5% 快照中筛出三日池新成员。"""
    snaps = load_merged_snapshots(
        zt_json=day_dir_zt / "getTopicZTPool.json",
        zb_json=day_dir_zt / "getTopicZBPool.json",
        sina_json=day_dir_gain / "行情原始数据.json",
    )
    picked: Dict[str, dict] = {}
    for s in snaps:
        ok, tag, note = evaluate_snapshot_for_three_day_pool(s, market_turnover_yi=market_turnover_yi)
        if ok:
            picked[s.code] = {"name": s.name, "tag": tag, "note": note, "industry": s.industry}
    return picked


def bars_to_dicts(code: str, name: str, bars: List[Bar]) -> List[dict]:
    return [
        {
            "date": b.date,
            "code": code,
            "name": name,
            "open": b.open,
            "high": b.high,
            "low": b.low,
            "close": b.close,
            "volume": b.volume,
            "amount_yi": b.amount_yi,
        }
        for b in bars
    ]


def first_entry_pct(category: str) -> float:
    """z06 双倍首仓：A 类留底 20% → 首仓 40%；B 类轮动期留底 10% → 首仓 20%；C 待确认减半；D 不开仓。"""
    return {"A": 40.0, "B": 20.0, "C": 10.0, "D": 0.0}.get(category, 0.0)


def signal_to_order(code: str, name: str, bars: List[Bar], category: str) -> Optional[OrderDraft]:
    """对单只股票跑 B3 扫描；触发则生成买入草稿（价格取最新收盘/现价）。"""
    r = scan_b3_series(bars_to_dicts(code, name, bars))
    if not r or r["status"] != "B3触发":
        return None
    t1 = r["t1_bar"]
    pct = first_entry_pct(category)
    if pct <= 0:
        return None
    return OrderDraft(
        code=code,
        name=name,
        side="买入",
        price=round(t1["close"], 2),
        target_pct=pct,
        reason=f"z06 B3：{r['t_bar']['date']} 量窒息 + 今日收红确认（距今低 {r['low_dev_pct']:.2f}%）",
        stop_px=round(r["stop_px"], 2),
        neckline=round(r["neckline"], 2),
        notes=[f"指数定性 {category}，双倍首仓 {pct:.0f}%"],
    )


def manage_position(pos: dict, bar: Bar, ma5: Optional[float]) -> List[OrderDraft]:
    """按日线模拟 z06 卖出规则（影子盘用，偏保守）。pos 为账本中的持仓记录。

    - 任何时候：最低价触及止损价 → 按 min(开盘, 止损) 清仓；
    - 买入次日（未减半）：冲高 ≥ +3% → 按 +3% 卖一半造垫，保本线 = 2×成本 − 卖出价；
      低开且收阴 → 收盘清仓（证伪）；
    - 已减半：跌破保本线清仓；偏离 MA5 ≥ 10% 再减一半；收盘同时跌破颈线与 MA5 清仓。
    """
    out: List[OrderDraft] = []
    cost = pos["avg_cost"]
    stop = pos.get("breakeven") if pos.get("trimmed") else pos.get("stop_px")
    code, name = pos["code"], pos["name"]

    if stop and bar.low <= stop:
        px = min(bar.open, stop)
        out.append(OrderDraft(code, name, "卖出", round(px, 2), 100.0, f"触及{'保本线' if pos.get('trimmed') else '硬止损'} {stop:.2f}，清仓"))
        return out

    if not pos.get("trimmed"):
        trim_px = round(cost * 1.03, 2)
        if bar.high >= trim_px:
            out.append(OrderDraft(code, name, "卖出", trim_px, 50.0, "买入次日冲高 +3%，减半造垫"))
            return out
        if bar.open < cost and bar.close < bar.open:
            out.append(OrderDraft(code, name, "卖出", round(bar.close, 2), 100.0, "买入次日低开收阴，止跌证伪清仓"))
            return out
        return out

    if ma5 and bar.close >= ma5 * 1.10 and not pos.get("second_trim"):
        out.append(OrderDraft(code, name, "卖出", round(bar.close, 2), 50.0, "偏离 5 日线 ≥ 10%，再减一半"))
        return out
    neck = pos.get("neckline")
    if ma5 and neck and bar.close < ma5 and bar.close < neck:
        out.append(OrderDraft(code, name, "卖出", round(bar.close, 2), 100.0, "颈线与 5 日线双破，清仓"))
    return out
