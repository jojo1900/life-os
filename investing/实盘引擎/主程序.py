#!/usr/bin/env python3
"""实盘引擎 P0 影子盘主程序。

每日流程（详见同目录 README.md）：
  08:30  python3 主程序.py 预案                 生成当日预案参数（画线、情绪/题材/个股分需人工填写）
  09:25  python3 主程序.py 定性 --节点 0925      竞价初定指数与最终风险裁决（自动校验东财跌停池，支持手工/回放）
  09:35  python3 主程序.py 定性 --节点 0935      开盘 5 分钟动态情绪与熔断核验
  09:45  python3 主程序.py 定性 --节点 0945      前 15 分钟终评；预测量能按经验分布自动估算
  10:15  python3 主程序.py 定性 --节点 1015      再次核查风险，选股重排独立执行
  盘中    python3 主程序.py 定性                 触关键位或情绪异动重评（跌停熔断一旦触发当日锁定不自动解除）
  14:45  python3 主程序.py 扫描                 扫描前二次核验跌停与熔断锁 → z06 B3 → 风控闸门 → 影子成交
  15:10  python3 主程序.py 收盘                 持仓卖出规则（T+1）、三日池纳新、净值与日报
  离线    python3 主程序.py 题材评分 --输入 <json>  独立六维题材排序与账户分离叠加
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import 选股流程  # noqa: E402
from 战法z06 import POOL_KEEP_DAYS, harvest_pool, manage_position, signal_to_order  # noqa: E402
from 影子账本 import ShadowLedger  # noqa: E402
from 环境引擎 import (  # noqa: E402
    DEFAULT_BAND_GAP_RATIO,
    DEFAULT_LIMIT_DOWN_FUSE,
    INDEX_COEFFICIENT,
    IndexInputs,
    IndexVerdict,
    KeyLines,
    adjudicate_risk,
    classify_index,
    estimate_full_day_turnover,
    plan_position,
)
from 行情源 import (  # noqa: E402
    BANK_BOARD,
    BROKER_BOARD,
    SH_INDEX,
    SZ_COMPOSITE,
    LimitDownSnapshot,
    MarketData,
    load_limit_down_file,
    manual_limit_down_snapshot,
    merge_today_bar,
    parse_eastmoney_dt_pool,
    snapshot_time_error,
    parse_hhmm,
    secid_of,
    免费行情源,
)
from 风控闸门 import AccountView, RiskLimits, check_buy, check_sell  # noqa: E402

INVESTING = HERE.parent
SHADOW_DIR = INVESTING / "复盘" / "影子盘"
PLAN_DIR = SHADOW_DIR / "预案参数"
STATE_DIR = SHADOW_DIR / "状态"
LEDGER_PATH = SHADOW_DIR / "账本.json"

PLAN_TEMPLATE = {
    "说明": "盘前填写；null 表示未填。关键位单位为上证点数，分数按 z00 三维基础分；非ST跌停熔断阈值为个人硬参数。",
    "关键位": {"平衡线": None, "上轨": None, "下轨": None, "强压力": None, "强支撑": None},
    "盘势覆盖": None,
    "情绪分": None,
    "题材分": None,
    "个股分": 1,
    "题材共振": None,
    "权重托盘": False,
    "熔断禁令": [],
    "非ST跌停熔断阈值": DEFAULT_LIMIT_DOWN_FUSE,
    "关键位贴线百分比上界": 0.30,
    "关键位间距收窄系数": DEFAULT_BAND_GAP_RATIO,
    "攻击盘量能阈值_亿": 12000,
    "单日亏损熔断_百分比": 3.0,
}

NODE_DEFAULT_HHMM = {
    "0925": "0925",
    "0935": "0935",
    "0945": "0945",
    "1015": "1015",
}


@dataclass(frozen=True)
class RuntimePaths:
    shadow_dir: Path
    plan_dir: Path
    state_dir: Path
    ledger_path: Path


def default_paths(data_dir: Optional[str] = None) -> RuntimePaths:
    if data_dir:
        base = Path(data_dir).resolve()
        return RuntimePaths(
            shadow_dir=base,
            plan_dir=base / "预案参数",
            state_dir=base / "状态",
            ledger_path=base / "账本.json",
        )
    return RuntimePaths(SHADOW_DIR, PLAN_DIR, STATE_DIR, LEDGER_PATH)


def today_str() -> str:
    return dt.date.today().isoformat()


def _normalize_hhmm(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    value = parse_hhmm(raw)
    if not value:
        raise SystemExit(f"无效的节点时间 {raw}，请使用 HHMM")
    return value


def load_plan(date: str, paths: Optional[RuntimePaths] = None) -> dict:
    rt = paths or default_paths()
    p = rt.plan_dir / f"{date}.json"
    if not p.exists():
        raise SystemExit(f"缺少当日预案参数：{p}\n请先运行：python3 主程序.py 预案 --date {date}")
    plan = json.loads(p.read_text(encoding="utf-8"))
    missing = [k for k in ("情绪分", "题材分") if plan.get(k) is None]
    lines = plan.get("关键位") or {}
    if lines.get("平衡线") is None and not plan.get("盘势覆盖"):
        missing.append("关键位.平衡线 或 盘势覆盖")
    if missing:
        raise SystemExit(f"预案参数未填完：{', '.join(missing)}（文件 {p}）")
    return plan


def load_state(date: str, paths: Optional[RuntimePaths] = None) -> dict:
    rt = paths or default_paths()
    p = rt.state_dir / f"{date}.json"
    if p.exists():
        data = json.loads(p.read_text(encoding="utf-8"))
        data.setdefault("环境", [])
        data.setdefault(
            "熔断锁",
            {
                "已触发": False,
                "交易日": date,
                "触发节点": None,
                "触发时间": None,
                "触发跌停数": None,
                "阈值": None,
                "来源": None,
                "原因": None,
            },
        )
        return data
    return {
        "date": date,
        "环境": [],
        "熔断锁": {
            "已触发": False,
            "交易日": date,
            "触发节点": None,
            "触发时间": None,
            "触发跌停数": None,
            "阈值": None,
            "来源": None,
            "原因": None,
        },
    }


def save_state(date: str, state: dict, paths: Optional[RuntimePaths] = None) -> None:
    rt = paths or default_paths()
    rt.state_dir.mkdir(parents=True, exist_ok=True)
    (rt.state_dir / f"{date}.json").write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def append_report(date: str, text: str, paths: Optional[RuntimePaths] = None) -> Path:
    rt = paths or default_paths()
    p = rt.shadow_dir / f"{date}.md"
    rt.shadow_dir.mkdir(parents=True, exist_ok=True)
    if not p.exists():
        p.write_text(
            f"# 影子盘日志 {date}\n\n> P0 影子盘：只模拟、不下真单。每笔模拟成交请在「人工意见」栏填 同意/拒绝/改小，用于对照系统与人工判断。\n\n",
            encoding="utf-8",
        )
    with p.open("a", encoding="utf-8") as f:
        f.write(text.rstrip() + "\n\n")
    return p


def inspect_intraday_fuse(state: dict, target_date: str, threshold: int) -> Tuple[bool, Optional[str]]:
    """检查当日是否已触发持久跌停熔断锁。仅对同一交易日生效（次日独立），盘中回落不自动解除。"""
    if state.get("date") != target_date:
        return False, None

    lock = state.get("熔断锁") or {}
    if lock.get("已触发") and lock.get("交易日") == target_date:
        reason = lock.get("原因") or (
            f"当日已于 {lock.get('触发节点') or '早先节点'}({lock.get('触发时间') or '--'}) 触发跌停硬熔断"
            f"（非ST跌停 {lock.get('触发跌停数')} ≥ {lock.get('阈值') or threshold}），盘中回落不自动解除"
        )
        return True, reason

    # 兜底扫描当日全部环境记录，防止手动改写或删除熔断锁后绕过
    for rec in state.get("环境") or []:
        rec_date = rec.get("交易日") or state.get("date")
        if rec_date != target_date:
            continue
        if rec.get("熔断触发") or rec.get("熔断已锁"):
            cnt = rec.get("非ST跌停数")
            return True, (
                f"当日 {rec.get('节点', '')}({rec.get('时间', '--')}) 已触发跌停硬熔断"
                f"（非ST跌停 {cnt}），盘中回落不自动解除"
            )
        cnt = rec.get("非ST跌停数")
        dt_status = (rec.get("跌停池校验") or {}).get("状态", "ok")
        if dt_status == "ok" and isinstance(cnt, int) and not isinstance(cnt, bool) and cnt >= threshold:
            return True, (
                f"当日 {rec.get('节点', '')}({rec.get('时间', '--')}) 记录非 ST 跌停数 {cnt} ≥ {threshold}，"
                "已锁定当日硬熔断（盘中回落不自动解除）"
            )
    return False, None


def record_fuse_latch(
    state: dict,
    target_date: str,
    node: str,
    hhmm: str,
    count: int,
    threshold: int,
    source: str,
) -> None:
    """一旦触发即写入当日持久熔断锁，保留首次触发事实不被后续较低数值覆盖。"""
    lock = state.get("熔断锁") or {}
    if lock.get("已触发") and lock.get("交易日") == target_date:
        return
    state["熔断锁"] = {
        "已触发": True,
        "交易日": target_date,
        "触发节点": node,
        "触发时间": hhmm,
        "触发跌停数": count,
        "阈值": threshold,
        "来源": source,
        "原因": f"当日 {node}({hhmm}) 触发跌停硬熔断：非 ST 跌停数 {count} ≥ {threshold}（来源：{source}），盘中回落不自动解除",
    }


def _load_replay_payload(path_str: Optional[str]) -> Optional[dict]:
    if not path_str:
        return None
    p = Path(path_str)
    if not p.exists():
        raise SystemExit(f"回放文件不存在：{p}")
    data = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise SystemExit(f"回放文件格式非法（需为 JSON 对象）：{p}")
    return data


def resolve_limit_down(
    args,
    md: MarketData,
    eval_hhmm: str,
    replay: Optional[dict] = None,
) -> LimitDownSnapshot:
    """统一获取并校验非 ST 跌停数：手工值 > 跌停池文件 > 回放文件 > 行情源东财跌停池。未知不等于零。"""
    date = args.date
    manual_count = getattr(args, "非ST跌停数", None)
    dt_file = getattr(args, "跌停池文件", None)
    dt_source = getattr(args, "跌停数据来源", None)
    dt_date = getattr(args, "跌停数据日期", None)
    dt_snap_time = getattr(args, "跌停快照时间", None)

    if replay is not None:
        replay_date = replay.get("date") or replay.get("交易日")
        replay_time = replay.get("snapshot_time") or replay.get("快照时间") or replay.get("时间") or replay.get("time")
        if not replay_date or str(replay_date) != date:
            return LimitDownSnapshot(date, "replay", "wrong_date", None, reason="回放必须标注匹配的交易日")
        if replay.get("stale") or replay.get("过期"):
            return LimitDownSnapshot(date, "replay", "stale", None, reason="回放已标注过期")
        err = snapshot_time_error(replay_time, eval_hhmm)
        if err:
            return LimitDownSnapshot(date, "replay", err[0], None, reason=err[1])

    if manual_count is not None:
        return manual_limit_down_snapshot(
            count=manual_count,
            expected_date=date,
            observed_date=dt_date or date,
            source=dt_source or "manual",
            snapshot_time=dt_snap_time if dt_snap_time is not None else eval_hhmm,
            eval_time=eval_hhmm,
        )

    if dt_file:
        return load_limit_down_file(Path(dt_file), expected_date=date, eval_time=eval_hhmm, fallback_time=dt_snap_time)

    if replay is not None:
        rep_date = replay.get("date") or replay.get("交易日")
        rep_snap_time = replay_time
        rep_source = str(replay.get("limit_down_source") or replay.get("跌停数据来源") or replay.get("source") or "replay")
        rep_stale = bool(replay.get("stale") or replay.get("过期") or False)
        dt_pool_raw = replay.get("dt_pool") or replay.get("跌停池")
        if isinstance(dt_pool_raw, dict):
            return parse_eastmoney_dt_pool(
                dt_pool_raw,
                expected_date=date,
                source=rep_source,
                snapshot_time=(dt_pool_raw.get("snapshot_time") or dt_pool_raw.get("快照时间")
                               or dt_pool_raw.get("time") or dt_pool_raw.get("时间") or rep_snap_time),
                eval_time=eval_hhmm,
            )
        rep_count = replay.get("non_st_limit_down")
        if rep_count is None:
            rep_count = replay.get("非ST跌停数")
        if rep_count is not None or rep_date is not None or rep_stale:
            return manual_limit_down_snapshot(
                count=rep_count,
                expected_date=date,
                observed_date=str(rep_date) if rep_date is not None else date,
                source=rep_source,
                snapshot_time=rep_snap_time,
                eval_time=eval_hhmm,
                stale=rep_stale,
            )

    fetcher = getattr(md, "limit_down_pool", None)
    if callable(fetcher):
        return fetcher(date, eval_time=eval_hhmm)
    return LimitDownSnapshot(
        date=date,
        source="missing",
        status="missing",
        non_st_count=None,
        reason="当前行情源未提供当日跌停池接口（未知不等于零）",
    )


def _resolve_index_snapshot(
    args,
    md: MarketData,
    plan: dict,
    replay: Optional[dict],
) -> Tuple[float, float, float, Optional[float], bool, List[str], str, Optional[str]]:
    """返回 (sh_price, sh_prev_close, turnover_now, breadth, auto_prop, hints, quote_source, quote_date_error)。"""
    hints: List[str] = []
    auto_prop = False
    quote_date_error: Optional[str] = None

    manual_price = getattr(args, "上证点位", None)
    manual_prev = getattr(args, "上证昨收", None)
    manual_turnover = getattr(args, "当前成交", None)
    manual_breadth = getattr(args, "上涨占比", None)

    if replay is not None:
        rep_date = replay.get("date") or replay.get("交易日")
        if rep_date and str(rep_date) != args.date:
            quote_date_error = f"回放行情日期 {rep_date} 与目标交易日 {args.date} 不一致"
        if manual_price is None:
            manual_price = replay.get("sh_price") if replay.get("sh_price") is not None else replay.get("上证点位")
        if manual_prev is None:
            manual_prev = replay.get("sh_prev_close") if replay.get("sh_prev_close") is not None else replay.get("上证昨收")
        if manual_turnover is None:
            manual_turnover = replay.get("turnover_now_yi") if replay.get("turnover_now_yi") is not None else replay.get("当前成交_亿")
        if manual_breadth is None:
            manual_breadth = replay.get("breadth") if replay.get("breadth") is not None else replay.get("上涨占比")
        if replay.get("weight_propping") or replay.get("权重托盘"):
            auto_prop = True

    if manual_price is not None:
        prev_close = manual_prev
        if prev_close is None:
            prev_close = (plan.get("参考_昨日") or {}).get("上证收盘")
        if prev_close is None:
            raise SystemExit("离线/手工定性缺少上证昨收（请传入 --上证昨收 或在预案 参考_昨日.上证收盘 中填写）")
        turnover_now = float(manual_turnover) if manual_turnover is not None else 0.0
        breadth = float(manual_breadth) if manual_breadth is not None else None
        src = str((replay or {}).get("quote_source") or (replay or {}).get("行情来源") or ("replay" if replay else "manual"))
        return float(manual_price), float(prev_close), turnover_now, breadth, auto_prop, hints, src, quote_date_error

    if replay is not None:
        raise SystemExit("离线回放缺少上证点位，不得回退实时行情")
    if isinstance(md, 免费行情源) and args.date != today_str():
        raise SystemExit("历史定性请提供回放行情或手工上证点位")
    q = md.quotes([SH_INDEX, SZ_COMPOSITE, BANK_BOARD, BROKER_BOARD])
    sh, sz = q.get(SH_INDEX), q.get(SZ_COMPOSITE)
    if not sh or not sz:
        raise SystemExit("未取到上证/深证综指行情")
    turnover_now = sh.amount_yi + sz.amount_yi
    bank, broker = q.get(BANK_BOARD), q.get(BROKER_BOARD)
    ups = (sh.up_count or 0) + (sz.up_count or 0)
    downs = (sh.down_count or 0) + (sz.down_count or 0)
    breadth = ups / (ups + downs) if ups + downs else None
    if sh.pct > 0 and breadth is not None and breadth < 0.5 and any(b and b.pct >= 1.0 for b in (bank, broker)):
        auto_prop = True
        hints.append(
            f"疑似权重托盘：上证 {sh.pct:+.2f}% 但上涨家数占比 {breadth:.0%}，"
            f"银行 {bank.pct if bank else 0:+.2f}% / 证券 {broker.pct if broker else 0:+.2f}%"
        )
    return sh.price, sh.prev_close, turnover_now, breadth, auto_prop, hints, "eastmoney:push2", quote_date_error


def _collect_dynamic_emotion(args, replay: Optional[dict]) -> Tuple[Dict[str, Any], List[str]]:
    """收集盘中动态情绪指标，并显式披露未采集项。"""
    rep = replay or {}

    def pick(arg_name: str, *rep_keys: str):
        val = getattr(args, arg_name, None)
        if val is not None:
            return val
        for k in rep_keys:
            if rep.get(k) is not None:
                return rep.get(k)
        return None

    dyn = {
        "昨涨停溢价_百分比": pick("昨涨停溢价", "昨涨停溢价_百分比", "prev_zt_premium_pct"),
        "昨一字溢价_百分比": pick("昨一字溢价", "昨一字溢价_百分比", "prev_one_word_premium_pct"),
        "高位股反馈": pick("高位股反馈", "高位股反馈", "high_board_feedback"),
        "题材前排容量反馈": pick("题材前排反馈", "题材前排容量反馈", "theme_leader_feedback"),
    }
    uncollected = [k for k, v in dyn.items() if v is None or (isinstance(v, str) and not v.strip())]
    return dyn, uncollected


# ---------------- 子命令 ----------------


def cmd_plan(args, md: MarketData, paths: Optional[RuntimePaths] = None) -> int:
    rt = paths or default_paths(getattr(args, "数据目录", None))
    rt.plan_dir.mkdir(parents=True, exist_ok=True)
    p = rt.plan_dir / f"{args.date}.json"
    if p.exists():
        print(f"已存在：{p}")
        return 0
    plan = json.loads(json.dumps(PLAN_TEMPLATE))
    try:
        sh = [b for b in md.daily_bars(SH_INDEX, 5) if b.date < args.date]
        if sh:
            last = sh[-1]
            hist = ShadowLedger(rt.ledger_path).data.get("两市成交", {})
            plan["参考_昨日"] = {
                "日期": last.date,
                "上证收盘": last.close,
                "两市成交_亿": hist.get(last.date),  # 由「收盘」子命令记录；首日为 null 时请手填
            }
    except RuntimeError as e:
        print(f"[提示] 未能拉取昨日数据：{e}")
    p.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"已生成：{p}\n请填写 关键位 / 情绪分 / 题材分 / 题材共振 后再运行 定性。")
    return 0


def cmd_env(args, md: MarketData, paths: Optional[RuntimePaths] = None) -> int:
    rt = paths or default_paths(getattr(args, "数据目录", None))
    plan = load_plan(args.date, rt)
    replay = _load_replay_payload(getattr(args, "回放文件", None))

    hhmm = (
        _normalize_hhmm(getattr(args, "时间", None))
        or _normalize_hhmm((replay or {}).get("节点时间") or (replay or {}).get("eval_time"))
        or (NODE_DEFAULT_HHMM.get(args.节点) if replay is not None or args.上证点位 is not None else None)
        or dt.datetime.now().strftime("%H%M")
    )

    sh_price, sh_prev_close, turnover_now, breadth, auto_prop, hints, quote_source, quote_date_error = _resolve_index_snapshot(
        args, md, plan, replay
    )
    sh_pct = (sh_price / sh_prev_close - 1.0) * 100.0 if sh_prev_close else 0.0

    pred_arg = getattr(args, "预测量能", None)
    if pred_arg is None and replay is not None:
        pred_arg = replay.get("predicted_turnover_yi") if replay.get("predicted_turnover_yi") is not None else replay.get("预测量能_亿")
    predicted = pred_arg if pred_arg is not None else (estimate_full_day_turnover(turnover_now, hhmm) if turnover_now > 0 else None)
    yesterday = (plan.get("参考_昨日") or {}).get("两市成交_亿")

    dyn_emotion, uncollected = _collect_dynamic_emotion(args, replay)
    eff_emotion = float(
        getattr(args, "动态情绪分", None)
        if getattr(args, "动态情绪分", None) is not None
        else ((replay or {}).get("动态情绪分") if (replay or {}).get("动态情绪分") is not None else plan["情绪分"])
    )
    eff_theme = float(
        getattr(args, "动态题材分", None)
        if getattr(args, "动态题材分", None) is not None
        else ((replay or {}).get("动态题材分") if (replay or {}).get("动态题材分") is not None else plan["题材分"])
    )
    eff_stock = float(
        getattr(args, "动态个股分", None)
        if getattr(args, "动态个股分", None) is not None
        else ((replay or {}).get("动态个股分") if (replay or {}).get("动态个股分") is not None else plan.get("个股分", 1))
    )

    lines = KeyLines(**{k: v for k, v in (plan.get("关键位") or {}).items() if k in KeyLines.__dataclass_fields__})
    weight_prop = bool(plan.get("权重托盘")) or auto_prop or bool(getattr(args, "权重托盘", False))
    inp = IndexInputs(
        price=sh_price,
        prev_close=sh_prev_close,
        lines=lines,
        predicted_turnover_yi=predicted,
        yesterday_turnover_yi=yesterday,
        emotion_score=eff_emotion,
        theme_resonance=plan.get("题材共振"),
        weight_propping=weight_prop,
        attack_turnover_yi=float(plan.get("攻击盘量能阈值_亿", 12000)),
        near_pct=float(plan.get("关键位贴线百分比上界", 0.30)),
        band_gap_ratio=float(plan.get("关键位间距收窄系数", DEFAULT_BAND_GAP_RATIO)),
        trend_override=plan.get("盘势覆盖"),
    )
    v = classify_index(inp)
    pp = plan_position(eff_emotion, eff_theme, eff_stock, v.category)

    # 跌停池核验 + 当日持久熔断锁
    threshold = int(plan.get("非ST跌停熔断阈值", DEFAULT_LIMIT_DOWN_FUSE))
    dt_snap = resolve_limit_down(args, md, eval_hhmm=hhmm, replay=replay)
    if quote_date_error:
        dt_snap = LimitDownSnapshot(
            date=args.date,
            source=dt_snap.source,
            status="wrong_date",
            non_st_count=None,
            observed_date=dt_snap.observed_date,
            snapshot_time=dt_snap.snapshot_time,
            reason=quote_date_error,
        )

    state = load_state(args.date, rt)
    fuse_latched, fuse_latch_reason = inspect_intraday_fuse(state, args.date, threshold)
    bans = list(plan.get("熔断禁令") or [])
    decision = adjudicate_risk(
        index_verdict=v,
        base_plan=pp,
        non_st_limit_down=dt_snap.non_st_count,
        limit_down_status=dt_snap.status,
        limit_down_reason=dt_snap.reason,
        limit_down_threshold=threshold,
        fuse_latched=fuse_latched,
        fuse_latch_reason=fuse_latch_reason,
        bans=bans,
    )
    if decision.fuse_triggered_now and dt_snap.non_st_count is not None:
        record_fuse_latch(state, args.date, args.节点, hhmm, dt_snap.non_st_count, threshold, dt_snap.source)

    if decision.hard_blocks:
        hints.extend(decision.hard_blocks)
    if uncollected:
        hints.append("未采集项（已披露，不视作正常值）：" + "、".join(uncollected))

    # 提醒：目标空仓不等同于已成交清仓
    ledger = ShadowLedger(rt.ledger_path, args.初始资金)
    if not decision.allow_new_open and ledger.positions:
        hints.append(
            f"当前已有持仓 {len(ledger.positions)} 只：目标仓位上限 0% 仅禁止新开，未自动写入卖出成交，既有持仓按可卖/T+1与硬退出规则处理"
        )

    rec = {
        "交易日": args.date,
        "节点": args.节点,
        "时间": hhmm,
        "数据来源": {"行情": quote_source, "跌停池": dt_snap.source},
        "上证": round(sh_price, 2),
        "上证涨跌": round(sh_pct, 2),
        "当前成交_亿": round(turnover_now, 2),
        "预测量能_亿": round(predicted, 0) if predicted else None,
        "上涨占比": round(breadth, 3) if breadth is not None else None,
        "非ST跌停数": dt_snap.non_st_count,
        "非ST跌停熔断阈值": threshold,
        "跌停池校验": dt_snap.to_dict(),
        "动态情绪": {
            **dyn_emotion,
            "情绪分_采用": eff_emotion,
            "题材分_采用": eff_theme,
            "个股分_采用": eff_stock,
        },
        "未采集项": uncollected,
        "指数定性": v.category,
        "指数系数": v.coefficient,
        "命中关键位": v.hit_line,
        "命中点位": v.hit_level,
        "指数理由": v.reasons,
        "最终定性": decision.final_category,
        "最终系数": decision.final_coefficient,
        "允许新开": decision.allow_new_open,
        "熔断触发": decision.fuse_triggered_now,
        "熔断已锁": decision.fuse_active,
        "风控输入有效": decision.risk_input_valid,
        "硬阻断原因": decision.hard_blocks,
        "裁决理由": decision.reasons,
        # 兼容旧字段名：对外仓位一律采用最终风险裁决结果
        "定性": decision.final_category,
        "系数": decision.final_coefficient,
        "理由": v.reasons + decision.reasons,
        "基础分": pp.base_score,
        "基础仓位": pp.base_pct,
        "总仓位上限": decision.total_cap_pct,
        "单票上限": decision.single_cap_pct,
        "持股上限": decision.max_holdings,
        "提示": hints,
    }
    state["date"] = args.date
    state["环境"].append(rec)
    save_state(args.date, state, rt)

    dt_disp = f"{dt_snap.non_st_count} 家" if dt_snap.non_st_count is not None else f"未知（{dt_snap.status}）"
    dyn_parts = [f"{k}={v}" for k, v in dyn_emotion.items() if v is not None and str(v).strip() != ""]
    dyn_line = "，".join(dyn_parts) if dyn_parts else "无人工补充动态项"
    hit_desc = f"（命中 {v.hit_line} {v.hit_level:g}）" if v.hit_line and v.hit_level is not None else ""
    text = (
        f"## {args.节点} 指数定性与风险裁决（{args.date} {hhmm[:2]}:{hhmm[2:]}）\n\n"
        f"- 数据来源：行情 `{quote_source}` ｜ 跌停池 `{dt_snap.source}`（日期 {dt_snap.observed_date or '未知'}，状态 `{dt_snap.status}`）\n"
        f"- 上证 {sh_price:.2f}（{sh_pct:+.2f}%），当前两市成交 {turnover_now:.0f} 亿，预测量能 {rec['预测量能_亿'] or '未知'} 亿，非 ST 跌停 **{dt_disp}**（硬阈值 ≥{threshold}）\n"
        f"- 动态情绪：{dyn_line}（情绪 {eff_emotion:g} / 题材 {eff_theme:g} / 个股 {eff_stock:g}）\n"
        f"- **指数本身判定 {v.category}（系数 {v.coefficient}）**{hit_desc}：{'；'.join(v.reasons)}\n"
        f"- **最终风险裁决 {decision.final_category}（系数 {decision.final_coefficient}，{'允许新开' if decision.allow_new_open else '当日禁止新开'}）**：{'；'.join(decision.reasons)}\n"
        f"- 基础分 {pp.base_score:g} → 基础仓位 {pp.base_pct:g}% × {decision.final_coefficient} = **总仓位上限 {decision.total_cap_pct:g}%**，单票 ≤ {decision.single_cap_pct:g}%，持股 ≤ {decision.max_holdings} 只\n"
        + "".join(f"- ⚠️ {h}\n" for h in hints)
    )
    path = append_report(args.date, text, rt)
    print(text)
    print(f"已写入 {path}")
    return 0


def latest_env(date: str, paths: Optional[RuntimePaths] = None) -> dict:
    state = load_state(date, paths)
    envs = state.get("环境") or []
    if not envs:
        raise SystemExit("今日尚未运行 定性，无法确定仓位上限。请先运行：python3 主程序.py 定性")
    return envs[-1]


def cmd_scan(args, md: MarketData, paths: Optional[RuntimePaths] = None) -> int:
    rt = paths or default_paths(getattr(args, "数据目录", None))
    plan = load_plan(args.date, rt)
    state = load_state(args.date, rt)
    env = latest_env(args.date, rt)
    replay = _load_replay_payload(getattr(args, "回放文件", None))
    hhmm = _normalize_hhmm(getattr(args, "时间", None)) or (
        "1445" if replay is not None else dt.datetime.now().strftime("%H%M")
    )
    if isinstance(md, 免费行情源) and args.date != today_str():
        raise SystemExit("扫描需要同日行情，历史回放请注入对应日期的个股行情与日 K")

    # 扫描前二次核验：状态日期、当日持久熔断锁、实时/回放跌停数、个人禁令
    threshold = int(plan.get("非ST跌停熔断阈值", DEFAULT_LIMIT_DOWN_FUSE))
    state_date_ok = state.get("date") == args.date and (env.get("交易日") in (None, args.date))
    fuse_latched, fuse_latch_reason = inspect_intraday_fuse(state, args.date, threshold)
    dt_snap = resolve_limit_down(args, md, eval_hhmm=hhmm, replay=replay)
    if not state_date_ok:
        dt_snap = LimitDownSnapshot(
            date=args.date,
            source=dt_snap.source,
            status="wrong_date",
            non_st_count=None,
            reason=f"环境状态文件日期 {state.get('date')} / 记录日期 {env.get('交易日')} 与扫描日 {args.date} 不一致，禁止用旧日状态开仓",
        )

    idx_cat = env.get("指数定性") or env.get("定性") or "B"
    idx_verdict = IndexVerdict(
        category=idx_cat,
        coefficient=INDEX_COEFFICIENT.get(idx_cat, 0.0),
        trend="沿用定性记录",
        reasons=list(env.get("指数理由") or env.get("理由") or []),
        basis=(env.get("指数理由") or [""])[-1],
    )
    eff_emotion = float((env.get("动态情绪") or {}).get("情绪分_采用", plan["情绪分"]))
    eff_theme = float((env.get("动态情绪") or {}).get("题材分_采用", plan["题材分"]))
    eff_stock = float((env.get("动态情绪") or {}).get("个股分_采用", plan.get("个股分", 1)))
    base_plan = plan_position(eff_emotion, eff_theme, eff_stock, idx_cat)
    bans = list(plan.get("熔断禁令") or [])
    decision = adjudicate_risk(
        index_verdict=idx_verdict,
        base_plan=base_plan,
        non_st_limit_down=dt_snap.non_st_count,
        limit_down_status=dt_snap.status,
        limit_down_reason=dt_snap.reason,
        limit_down_threshold=threshold,
        fuse_latched=fuse_latched,
        fuse_latch_reason=fuse_latch_reason,
        bans=bans,
    )
    if decision.fuse_triggered_now and dt_snap.non_st_count is not None:
        record_fuse_latch(state, args.date, "扫描前核验", hhmm, dt_snap.non_st_count, threshold, dt_snap.source)
        save_state(args.date, state, rt)

    # 与状态记录取严（防止手工篡改状态或早盘快照放大上限）
    final_cap = min(decision.total_cap_pct, float(env.get("总仓位上限", decision.total_cap_pct)))
    final_single = min(decision.single_cap_pct, float(env.get("单票上限", decision.single_cap_pct)))
    final_max_hold = min(decision.max_holdings, int(env.get("持股上限", decision.max_holdings)))
    if not decision.allow_new_open:
        final_cap, final_single, final_max_hold = 0.0, 0.0, 0

    ledger = ShadowLedger(rt.ledger_path, args.初始资金)
    pool = ledger.data["pool"]
    if not pool:
        print("三日池为空（需先运行 收盘 纳新），本次无信号。")
        return 0
    secids = [secid_of(c) for c in pool]
    quotes = md.quotes(secids)
    prices = {qq.code: qq.price for qq in quotes.values()}
    equity = ledger.equity(prices)
    lim = RiskLimits(
        total_cap_pct=final_cap,
        single_cap_pct=final_single,
        max_holdings=final_max_hold,
        daily_loss_limit_pct=float(plan.get("单日亏损熔断_百分比", 3.0)),
        bans=bans,
        index_category=idx_cat,
        final_category=decision.final_category,
        allow_new_open=decision.allow_new_open,
        non_st_limit_down=dt_snap.non_st_count,
        limit_down_threshold=threshold,
        fuse_latched=fuse_latched,
        fuse_reason=fuse_latch_reason,
        risk_input_valid=decision.risk_input_valid,
        risk_input_reason=dt_snap.reason,
        require_limit_down_check=True,
    )

    rows: List[str] = []
    for code, info in pool.items():
        q = quotes.get(secid_of(code))
        if not q:
            continue
        try:
            bars = md.daily_bars(secid_of(code), 60)
        except RuntimeError as e:
            rows.append(f"| `{code}` | {info['name']} | 取数失败 | {e} | | |")
            continue
        bars = merge_today_bar(bars, q, args.date)
        # 用指数本身定性检测 B3 信号，再交由风控闸门统一拦截并记录拦截原因（确保不成交且可审计误拦截）
        signal_cat = idx_cat if idx_cat != "D" else "D"
        order = signal_to_order(code, info["name"], bars, signal_cat)
        if not order:
            continue
        acct = AccountView(
            equity=equity,
            cash=ledger.cash,
            exposure=ledger.exposure(prices),
            holdings=list(ledger.positions),
            today_pnl=equity - ledger.last_equity(),
        )
        g = check_buy(order, acct, lim, day_low=q.low)
        if g.approved:
            ledger.buy(args.date, code, info["name"], order.price, g.shares, order.reason, order.stop_px, order.neckline)
        rows.append(
            f"| `{code}` | {info['name']} | {'✅ 模拟买入 ' + str(g.shares) + ' 股 @' + format(order.price, '.2f') if g.approved else '❌ 未成交'} "
            f"| {order.reason}；止损 {order.stop_px} | {'；'.join(g.messages)} | 待填 |"
        )
    ledger.save()

    dt_disp = f"{dt_snap.non_st_count} 家" if dt_snap.non_st_count is not None else f"未知（{dt_snap.status}）"
    head = (
        f"## {hhmm[:2]}:{hhmm[2:]} z06 扫描（指数 {idx_cat} / 最终裁决 {decision.final_category}，"
        f"总仓上限 {final_cap:g}%，非ST跌停 {dt_disp}，来源 `{dt_snap.source}`）\n\n"
    )
    notes: List[str] = []
    if decision.hard_blocks:
        notes.append("- 🛑 扫描前风控阻断：" + "；".join(decision.hard_blocks))
    if not decision.allow_new_open and ledger.positions:
        notes.append(f"- ℹ️ 既有持仓 {len(ledger.positions)} 只未自动平仓（目标空仓不写成已成交），按可卖规则与 T+1 处理。")
    note_block = ("\n".join(notes) + "\n\n") if notes else ""

    if rows:
        text = head + note_block + "| 代码 | 名称 | 结果 | 信号与止损 | 风控闸门 | 人工意见 |\n| :--- | :--- | :--- | :--- | :--- | :--- |\n" + "\n".join(rows)
    else:
        text = head + note_block + f"三日池 {len(pool)} 只，无 B3 触发。"
    append_report(args.date, text, rt)
    print(text)
    return 0


def _trading_dates(md: MarketData, n: int = 40) -> List[str]:
    return [b.date for b in md.daily_bars(SH_INDEX, n)]


def cmd_close(args, md: MarketData, paths: Optional[RuntimePaths] = None) -> int:
    rt = paths or default_paths(getattr(args, "数据目录", None))
    ledger = ShadowLedger(rt.ledger_path, args.初始资金)
    lines: List[str] = [f"## 收盘结算 {args.date}\n"]

    # 1) 持仓卖出规则（T+1：只处理今日之前买入的；即便当日触发买入熔断，已有持仓仍按可卖规则处理）
    prices: Dict[str, float] = {}
    for code, pos in list(ledger.positions.items()):
        bars = md.daily_bars(secid_of(code), 30)
        today_bars = [b for b in bars if b.date == args.date]
        if not today_bars:
            lines.append(f"- `{code}` {pos['name']}：未取到今日 K 线（停牌/不可成交，未写入模拟卖出）")
            continue
        bar = today_bars[0]
        prices[code] = bar.close
        if pos["entry_date"] >= args.date:
            continue
        closes = [b.close for b in bars if b.date <= args.date][-5:]
        ma5 = sum(closes) / 5 if len(closes) == 5 else None
        for order in manage_position(pos, bar, ma5):
            g = check_sell(order, pos["shares"], sellable=True)
            if g.approved:
                f = ledger.sell(args.date, code, order.price, g.shares, order.reason)
                lines.append(f"- 模拟卖出 `{code}` {f.name} {f.shares} 股 @{f.price:.2f}：{order.reason}（人工意见：待填）")

    # 2) 三日池纳新与过期（两市成交取收盘后实时报价的全天成交额，并记入账本供次日预案使用）
    zt_dir = INVESTING / "复盘" / "涨停股池" / args.date
    gain_dir = INVESTING / "复盘" / "涨幅筛选" / args.date
    turnover: Optional[float] = None
    if args.date == today_str():
        iq = md.quotes([SH_INDEX, SZ_COMPOSITE])
        if SH_INDEX in iq and SZ_COMPOSITE in iq:
            turnover = round(iq[SH_INDEX].amount_yi + iq[SZ_COMPOSITE].amount_yi, 0)
            ledger.data.setdefault("两市成交", {})[args.date] = turnover
    turnover = turnover or ledger.data.get("两市成交", {}).get(args.date)
    if not (zt_dir / "getTopicZTPool.json").exists():
        lines.append(f"- ⚠️ 缺少 {zt_dir}，请先运行 `研究/策略蒸馏/定量脚本/拉取每日复盘数据.py --date {args.date}`，本次跳过纳新")
    else:
        if turnover is None:
            turnover = 14000.0
            lines.append("- ⚠️ 未取到当日两市成交，按 14000 亿默认值筛选")
        picked = harvest_pool(zt_dir, gain_dir, turnover)
        added = ledger.add_to_pool(args.date, picked)
        removed = ledger.expire_pool(_trading_dates(md), POOL_KEEP_DAYS)
        lines.append(f"- 三日池：两市成交 {turnover:.0f} 亿，新入池 {len(added)} 只，过期移出 {len(removed)} 只，当前 {len(ledger.data['pool'])} 只")
        if added:
            lines.append("  - 新入池：" + "、".join(f"{ledger.data['pool'][c]['name']}({c})" for c in added))

    # 3) 净值
    for code in ledger.positions:
        if code not in prices:
            try:
                q = md.quotes([secid_of(code)]).get(secid_of(code))
                if q:
                    prices[code] = q.price
            except RuntimeError:
                pass
    eq = ledger.mark(args.date, prices)
    init = ledger.data["initial_cash"]
    lines.append(f"- 影子盘净值 {eq:,.2f}（累计 {(eq / init - 1) * 100:+.2f}%），现金 {ledger.cash:,.2f}，持仓 {len(ledger.positions)} 只")
    for c, p in ledger.positions.items():
        lines.append(
            f"  - `{c}` {p['name']} {p['shares']} 股，成本 {p['avg_cost']:.2f}，现价 {p.get('last_price', 0):.2f}，"
            f"{'保本线 ' + str(p['breakeven']) if p['trimmed'] else '止损 ' + str(p['stop_px'])}"
        )
    ledger.save()
    text = "\n".join(lines)
    append_report(args.date, text, rt)
    print(text)
    return 0


def cmd_theme_score(args, _md: MarketData, _paths: Optional[RuntimePaths] = None) -> int:
    from 题材评分 import run_cli_from_args

    return run_cli_from_args(args)


def _add_limit_down_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--非ST跌停数", type=int, help="手工或回放的非 ST 跌停数（优先于自动拉取）")
    parser.add_argument("--跌停池文件", help="本地东财 getTopicDTPool.json 或简化回放 JSON 路径")
    parser.add_argument("--跌停数据来源", help="手工传入非 ST 跌停数时标注的数据来源")
    parser.add_argument("--跌停数据日期", help="手工传入非 ST 跌停数时的数据日期 YYYY-MM-DD（用于日期校验）")
    parser.add_argument("--跌停快照时间", help="跌停数据快照时间 HHMM（严禁晚于评估节点时间）")
    parser.add_argument("--回放文件", help="离线回放快照 JSON 路径（可含指数、跌停池与动态情绪字段）")


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description="实盘引擎 P0 影子盘")
    ap.add_argument("--date", default=today_str(), help="交易日 YYYY-MM-DD，默认今天")
    ap.add_argument("--初始资金", type=float, default=100000.0, help="影子盘初始资金（仅首次创建账本时生效）")
    ap.add_argument("--数据目录", help="可选：覆盖影子盘数据目录（用于离线测试/回放隔离，不影响真实账本）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("预案", help="生成当日预案参数模板")

    p_env = sub.add_parser("定性", help="指数 A/B/C/D 定性、动态情绪核验与最终风险裁决")
    p_env.add_argument("--节点", default="盘中", choices=["0925", "0935", "0945", "1015", "盘中"])
    p_env.add_argument("--预测量能", type=float, help="两市预测全天成交额（亿），不填则按经验分布估算（09:45 前无法估算）")
    p_env.add_argument("--时间", help="HHMM，默认当前时间（用于回放）")
    _add_limit_down_args(p_env)
    p_env.add_argument("--上证点位", type=float, help="离线回放/手工上证指数点位")
    p_env.add_argument("--上证昨收", type=float, help="离线回放/手工上证昨收")
    p_env.add_argument("--当前成交", type=float, help="离线回放/手工当前两市累计成交额（亿）")
    p_env.add_argument("--上涨占比", type=float, help="离线回放/手工上涨家数占比（0~1）")
    p_env.add_argument("--权重托盘", action="store_true", help="手工标注当前存在权重托盘")
    p_env.add_argument("--昨涨停溢价", type=float, help="动态情绪：昨涨停股今日平均溢价（%%）")
    p_env.add_argument("--昨一字溢价", type=float, help="动态情绪：昨一字板今日平均溢价（%%）")
    p_env.add_argument("--高位股反馈", help="动态情绪：高位股反馈简述")
    p_env.add_argument("--题材前排反馈", help="动态情绪：主流题材前排与容量反馈简述")
    p_env.add_argument("--动态情绪分", type=float, help="盘中人工重评的动态情绪分（0~3）")
    p_env.add_argument("--动态题材分", type=float, help="盘中人工重评的动态题材分（0~2）")
    p_env.add_argument("--动态个股分", type=float, help="盘中人工重评的动态个股分（0~1）")

    p_scan = sub.add_parser("扫描", help="二次核验熔断与跌停池 → z06 B3 信号 → 风控闸门 → 影子成交")
    p_scan.add_argument("--时间", help="HHMM，默认当前时间，回放默认 1445")
    _add_limit_down_args(p_scan)

    sub.add_parser("收盘", help="持仓卖出规则、三日池纳新、净值")

    p_theme = sub.add_parser("题材评分", help="独立六维题材排序（不读持仓）与可选账户叠加")
    p_theme.add_argument("--输入", required=True, help="结构化人工输入的题材 JSON 路径")
    p_theme.add_argument("--账户", help="可选：独立账户与持仓 JSON 路径（仅用于排序后叠加，不影响市场排序）")
    p_theme.add_argument("--输出json", help="可选：将结构化结果写入 JSON 文件")
    p_theme.add_argument("--输出md", help="可选：将 Markdown 报告写入文件")
    选股流程.register(sub)
    return ap


def main(argv: Optional[List[str]] = None, md: Optional[MarketData] = None) -> int:
    ap = build_parser()
    args = ap.parse_args(argv)
    market_data = md if md is not None else 免费行情源()
    paths = default_paths(getattr(args, "数据目录", None))
    handlers = {
        "预案": cmd_plan,
        "定性": cmd_env,
        "扫描": cmd_scan,
        "收盘": cmd_close,
        "题材评分": cmd_theme_score,
        "选股": 选股流程.run,
    }
    return handlers[args.cmd](args, market_data, paths)


if __name__ == "__main__":
    raise SystemExit(main())
