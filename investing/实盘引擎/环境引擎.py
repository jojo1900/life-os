"""z00 大局观环境引擎（方式二：基础仓位 × 指数系数）。

纯函数实现，不做任何网络请求，便于测试与切换行情源。
规则来源：`.agents/skills/z00-dajuguan/SKILL.md` 第二节、第三节。
分档与系数均为个人参数（非博主原话），调整时同步修改技能文档。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

# 指数系数 K（个人参数）
INDEX_COEFFICIENT: Dict[str, float] = {"A": 1.5, "B": 1.0, "C": 0.5, "D": 0.0}
POSITION_CEILING_PCT = 80.0

# 基础分 S → 基础仓位 P0（%），按下限匹配
BASE_POSITION_TABLE = [(5.0, 50.0), (4.0, 30.0), (3.0, 20.0), (2.0, 10.0)]


@dataclass
class KeyLines:
    """盘前在预案里画好的上证关键位（点）。缺省为 None 表示未画。"""

    平衡线: Optional[float] = None
    上轨: Optional[float] = None
    下轨: Optional[float] = None
    强压力: Optional[float] = None
    强支撑: Optional[float] = None

    def named(self) -> Dict[str, float]:
        return {k: v for k, v in self.__dict__.items() if v is not None}


@dataclass
class IndexInputs:
    price: float  # 上证当前点位
    prev_close: float  # 上证昨收
    lines: KeyLines
    predicted_turnover_yi: Optional[float]  # 两市预测全天成交额（亿）
    yesterday_turnover_yi: Optional[float]
    emotion_score: float  # 情绪分 0~3
    theme_resonance: Optional[bool] = None  # 主流题材是否带着指数走（人工判断）
    weight_propping: bool = False  # 是否权重硬托（人工确认或自动提示）
    attack_turnover_yi: float = 12000.0  # A 类所需最低预测量能（个人参数）
    near_pct: float = 0.30  # 距关键位多少 % 以内算“贴近”
    trend_override: Optional[str] = None  # "多头势"/"空头势"，不填则按昨收与平衡线比较


@dataclass
class IndexVerdict:
    category: str
    coefficient: float
    trend: str
    reasons: List[str] = field(default_factory=list)


def _pct(a: float, b: float) -> float:
    return (a / b - 1.0) * 100.0


def judge_trend(inp: IndexInputs) -> str:
    if inp.trend_override in ("多头势", "空头势"):
        return inp.trend_override
    if inp.lines.平衡线 is None:
        return "未知"
    return "多头势" if inp.prev_close >= inp.lines.平衡线 else "空头势"


def classify_index(inp: IndexInputs) -> IndexVerdict:
    """把当日指数定性为 A/B/C/D。顺序：先判破位(D)，再判关键位(C)，再判共振(A)，其余为 B。"""
    trend = judge_trend(inp)
    reasons: List[str] = [f"盘势：{trend}"]
    lines = inp.lines
    pct = _pct(inp.price, inp.prev_close)
    heavy_volume = (
        inp.predicted_turnover_yi is not None
        and inp.yesterday_turnover_yi is not None
        and inp.predicted_turnover_yi >= inp.yesterday_turnover_yi
    )

    def verdict(cat: str, why: str) -> IndexVerdict:
        reasons.append(why)
        return IndexVerdict(cat, INDEX_COEFFICIENT[cat], trend, reasons)

    # D：放量跌破强支撑（杀盘）
    if lines.强支撑 is not None and inp.price < lines.强支撑 and heavy_volume:
        return verdict("D", f"放量跌破强支撑 {lines.强支撑:.0f}（杀盘）")
    # D：空头势下跌段 + 情绪 ≤ 1（共振双杀）
    if trend == "空头势" and lines.下轨 is not None and inp.price < lines.下轨 and inp.emotion_score <= 1:
        return verdict("D", f"空头势跌破下轨 {lines.下轨:.0f} 且情绪 {inp.emotion_score:g} 分（共振双杀）")

    # C：贴近关键位
    for name, level in lines.named().items():
        if abs(_pct(inp.price, level)) <= inp.near_pct:
            return verdict("C", f"贴近{name} {level:.0f}（距离 {_pct(inp.price, level):+.2f}%），方向待确认")
    # C：空头势高开（下行期高开多低走，按压力盘预防）
    if trend == "空头势" and pct >= 0.5:
        return verdict("C", f"空头势高开/冲高 {pct:+.2f}%，按压力盘预防")

    above_upper = lines.上轨 is not None and inp.price > lines.上轨
    volume_ok = inp.predicted_turnover_yi is not None and inp.predicted_turnover_yi >= inp.attack_turnover_yi

    # A：多头势 + 站上上轨 + 量能达标 + 题材共振（且非权重托盘）
    if trend == "多头势" and above_upper and volume_ok and inp.theme_resonance:
        if inp.weight_propping:
            return verdict("B", "满足共振条件但为权重托盘，A 降为 B")
        return verdict("A", f"站上上轨 {lines.上轨:.0f} + 预测量能 {inp.predicted_turnover_yi:.0f} 亿 + 主流题材共振")

    if above_upper:
        missing = []
        if trend != "多头势":
            missing.append("空头势最高定 B")
        if not volume_ok:
            missing.append("量能未达攻击盘")
        if not inp.theme_resonance:
            missing.append("未确认题材共振")
        return verdict("B", "站上上轨但" + "、".join(missing) + "，按多方整理")
    if lines.下轨 is not None and inp.price < lines.下轨:
        return verdict("B", f"运行于下轨 {lines.下轨:.0f} 之下（空方整理），未破强支撑")
    if trend == "空头势":
        tag = "指数弱 + 情绪强的结构行情，只做题材短线" if inp.emotion_score >= 2 else "空头势区间震荡，题材短线也需谨慎"
        return verdict("B", tag)
    return verdict("B", "两线之间区间震荡，轻指数")


def base_position_pct(base_score: float) -> float:
    for threshold, pos in BASE_POSITION_TABLE:
        if base_score >= threshold:
            return pos
    return 0.0


@dataclass
class PositionPlan:
    base_score: float
    base_pct: float
    coefficient: float
    total_cap_pct: float
    single_cap_pct: float
    max_holdings: int


def plan_position(emotion: float, theme: float, stock: float, category: str) -> PositionPlan:
    for name, val, hi in (("情绪", emotion, 3), ("题材", theme, 2), ("个股", stock, 1)):
        if not 0 <= val <= hi:
            raise ValueError(f"{name}分应在 0~{hi} 之间，收到 {val}")
    s = emotion + theme + stock
    p0 = base_position_pct(s)
    k = INDEX_COEFFICIENT[category]
    cap = min(POSITION_CEILING_PCT, p0 * k)
    if cap <= 0:
        single, holdings = 0.0, 0
    elif cap <= 20:
        single, holdings = 10.0, 2
    elif cap <= 50:
        single, holdings = 20.0, 2
    else:
        single, holdings = 40.0, 3
    single = min(single, cap)
    return PositionPlan(s, p0, k, round(cap, 2), single, holdings)


# 盘中累计成交额占全天比例（粗略经验值，仅用于免费数据下估算预测量能）
_CUM_SHARE = [
    ("0930", 0.0),
    ("0945", 0.13),
    ("1000", 0.20),
    ("1030", 0.32),
    ("1130", 0.50),
    ("1330", 0.62),
    ("1400", 0.72),
    ("1430", 0.83),
    ("1500", 1.0),
]


def estimate_full_day_turnover(amount_so_far_yi: float, hhmm: str) -> Optional[float]:
    """按经验分布线性插值估算全天成交额；09:45 前误差很大，返回 None。"""
    if hhmm < "0945":
        return None
    if hhmm >= "1500":
        return amount_so_far_yi
    if "1130" <= hhmm < "1300":
        hhmm = "1130"
    for (t0, s0), (t1, s1) in zip(_CUM_SHARE, _CUM_SHARE[1:]):
        if t0 <= hhmm <= t1:
            m0 = int(t0[:2]) * 60 + int(t0[2:])
            m1 = int(t1[:2]) * 60 + int(t1[2:])
            m = int(hhmm[:2]) * 60 + int(hhmm[2:])
            if t0 == "1130":
                m0 = 13 * 60  # 午休不计
            share = s0 + (s1 - s0) * max(0, m - m0) / max(1, m1 - m0)
            return amount_so_far_yi / share if share > 0 else None
    return None
