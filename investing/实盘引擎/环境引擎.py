"""z00 大局观环境引擎（方式二：基础仓位 × 指数系数）。

纯函数实现，不做任何网络请求，便于测试与切换行情源。
规则来源：`.agents/skills/z00-dajuguan/SKILL.md` 第二节、第三节。
分档与系数均为个人参数（非博主原话），调整时同步修改技能文档。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

# 指数系数 K（个人参数）
INDEX_COEFFICIENT: Dict[str, float] = {"A": 1.5, "B": 1.0, "C": 0.5, "D": 0.0}
POSITION_CEILING_PCT = 80.0
DEFAULT_LIMIT_DOWN_FUSE = 15  # 个人硬熔断参数：非 ST 跌停数 ≥ 15 强制 D / 0% / 当日禁新开
DEFAULT_BAND_GAP_RATIO = 0.25  # 相邻不同关键位间距收窄系数（每侧最多占间距 25%，保留中部 50%）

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
class KeyLineBand:
    """去重并按相邻间距收窄后的单条关键位判定带。"""

    names: List[str]
    level: float
    left_band_pts: float
    right_band_pts: float

    @property
    def label(self) -> str:
        return "/".join(self.names)

    @property
    def low(self) -> float:
        return self.level - self.left_band_pts

    @property
    def high(self) -> float:
        return self.level + self.right_band_pts

    def contains(self, price: float) -> bool:
        if price < self.level:
            return (self.level - price) <= self.left_band_pts + 1e-9
        return (price - self.level) <= self.right_band_pts + 1e-9

    def active_band_pts(self, price: float) -> float:
        return self.left_band_pts if price < self.level else self.right_band_pts


def compute_key_line_bands(
    lines: KeyLines,
    near_pct: float = 0.30,
    band_gap_ratio: float = DEFAULT_BAND_GAP_RATIO,
) -> List[KeyLineBand]:
    """按固定百分比为上界、相邻不同关键位间距收窄判定带，保留区间中部并去重重复值。"""
    if near_pct < 0:
        raise ValueError(f"near_pct 不能为负：{near_pct}")
    if not (0.0 < band_gap_ratio < 0.5):
        raise ValueError(f"band_gap_ratio 应在 (0, 0.5) 之间，收到 {band_gap_ratio}")

    grouped: Dict[float, List[str]] = {}
    for name, val in lines.named().items():
        lvl = round(float(val), 6)
        grouped.setdefault(lvl, []).append(name)

    sorted_levels = sorted(grouped.keys())
    bands: List[KeyLineBand] = []
    for i, lvl in enumerate(sorted_levels):
        max_band = abs(lvl) * (near_pct / 100.0)
        left_band = min(max_band, (lvl - sorted_levels[i - 1]) * band_gap_ratio) if i > 0 else max_band
        right_band = min(max_band, (sorted_levels[i + 1] - lvl) * band_gap_ratio) if i + 1 < len(sorted_levels) else max_band
        bands.append(
            KeyLineBand(
                names=grouped[lvl],
                level=lvl,
                left_band_pts=round(left_band, 4),
                right_band_pts=round(right_band, 4),
            )
        )
    return bands


def find_near_key_line(
    price: float,
    lines: KeyLines,
    near_pct: float = 0.30,
    band_gap_ratio: float = DEFAULT_BAND_GAP_RATIO,
) -> Optional[KeyLineBand]:
    """返回命中的收窄关键位判定带；因相邻带互不重叠，最多命中一条。"""
    for band in compute_key_line_bands(lines, near_pct=near_pct, band_gap_ratio=band_gap_ratio):
        if band.contains(price):
            return band
    return None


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
    near_pct: float = 0.30  # 距关键位最大百分比上界
    band_gap_ratio: float = DEFAULT_BAND_GAP_RATIO  # 相邻关键位收窄系数
    trend_override: Optional[str] = None  # "多头势"/"空头势"，不填则按昨收与平衡线比较


@dataclass
class IndexVerdict:
    category: str
    coefficient: float
    trend: str
    reasons: List[str] = field(default_factory=list)
    hit_line: Optional[str] = None
    hit_level: Optional[float] = None
    hit_band_pts: Optional[float] = None
    basis: str = ""


def _pct(a: float, b: float) -> float:
    return (a / b - 1.0) * 100.0


def judge_trend(inp: IndexInputs) -> str:
    if inp.trend_override in ("多头势", "空头势"):
        return inp.trend_override
    if inp.lines.平衡线 is None:
        return "未知"
    return "多头势" if inp.prev_close >= inp.lines.平衡线 else "空头势"


def classify_index(inp: IndexInputs) -> IndexVerdict:
    """把当日指数本身定性为 A/B/C/D。顺序：硬风险(D) → 关键位待确认(C) → 趋势及共振判定(A/B)。"""
    trend = judge_trend(inp)
    reasons: List[str] = [f"盘势：{trend}"]
    lines = inp.lines
    pct = _pct(inp.price, inp.prev_close)
    heavy_volume = (
        inp.predicted_turnover_yi is not None
        and inp.yesterday_turnover_yi is not None
        and inp.predicted_turnover_yi >= inp.yesterday_turnover_yi
    )

    def verdict(
        cat: str,
        why: str,
        hit_line: Optional[str] = None,
        hit_level: Optional[float] = None,
        hit_band_pts: Optional[float] = None,
    ) -> IndexVerdict:
        reasons.append(why)
        return IndexVerdict(
            category=cat,
            coefficient=INDEX_COEFFICIENT[cat],
            trend=trend,
            reasons=reasons,
            hit_line=hit_line,
            hit_level=hit_level,
            hit_band_pts=hit_band_pts,
            basis=why,
        )

    # 1. 硬风险（指数破位 / 共振双杀）
    if lines.强支撑 is not None and inp.price < lines.强支撑 and heavy_volume:
        return verdict("D", f"放量跌破强支撑 {lines.强支撑:g}（杀盘）", hit_line="强支撑", hit_level=lines.强支撑)
    if trend == "空头势" and lines.下轨 is not None and inp.price < lines.下轨 and inp.emotion_score <= 1:
        return verdict(
            "D",
            f"空头势跌破下轨 {lines.下轨:g} 且情绪 {inp.emotion_score:g} 分（共振双杀）",
            hit_line="下轨",
            hit_level=lines.下轨,
        )

    # 2. 关键位待确认（按相邻关键位收窄后的非重叠判定带）
    hit = find_near_key_line(inp.price, lines, near_pct=inp.near_pct, band_gap_ratio=inp.band_gap_ratio)
    if hit is not None:
        dist_pts = inp.price - hit.level
        dist_pct = _pct(inp.price, hit.level)
        eff_band = hit.active_band_pts(inp.price)
        return verdict(
            "C",
            f"贴近{hit.label} {hit.level:g}（距离 {dist_pts:+.2f} 点 / {dist_pct:+.2f}%，收窄判定带 ±{eff_band:.2f} 点），方向待确认",
            hit_line=hit.label,
            hit_level=hit.level,
            hit_band_pts=eff_band,
        )
    if trend == "空头势" and pct >= 0.5:
        return verdict("C", f"空头势高开/冲高 {pct:+.2f}%，按压力盘预防")

    # 3. 趋势及共振判定
    above_upper = lines.上轨 is not None and inp.price > lines.上轨
    volume_ok = inp.predicted_turnover_yi is not None and inp.predicted_turnover_yi >= inp.attack_turnover_yi

    if trend == "多头势" and above_upper and volume_ok and inp.theme_resonance:
        if inp.weight_propping:
            return verdict("B", "满足共振条件但为权重托盘，A 降为 B", hit_line="上轨", hit_level=lines.上轨)
        return verdict(
            "A",
            f"站上上轨 {lines.上轨:g} + 预测量能 {inp.predicted_turnover_yi:.0f} 亿 + 主流题材共振",
            hit_line="上轨",
            hit_level=lines.上轨,
        )

    if above_upper:
        missing = []
        if trend != "多头势":
            missing.append("空头势最高定 B")
        if not volume_ok:
            missing.append("量能未达攻击盘")
        if not inp.theme_resonance:
            missing.append("未确认题材共振")
        return verdict("B", "站上上轨但" + "、".join(missing) + "，按多方整理", hit_line="上轨", hit_level=lines.上轨)
    if lines.下轨 is not None and inp.price < lines.下轨:
        return verdict("B", f"运行于下轨 {lines.下轨:g} 之下（空方整理），未放量破强支撑", hit_line="下轨", hit_level=lines.下轨)
    if trend == "空头势":
        tag = "指数弱 + 情绪强的结构行情，只做题材短线" if inp.emotion_score >= 2 else "空头势区间震荡，题材短线也需谨慎"
        return verdict("B", tag)
    return verdict("B", "两线之间区间震荡，轻指数")


@dataclass
class RiskDecision:
    """区分「指数本身判定」与「最终风险裁决」的统一输出。"""

    index_category: str
    index_coefficient: float
    final_category: str
    final_coefficient: float
    allow_new_open: bool
    total_cap_pct: float
    single_cap_pct: float
    max_holdings: int
    fuse_triggered_now: bool
    fuse_latched: bool
    fuse_active: bool
    risk_input_valid: bool
    hard_blocks: List[str] = field(default_factory=list)
    reasons: List[str] = field(default_factory=list)


def adjudicate_risk(
    index_verdict: IndexVerdict,
    base_plan: "PositionPlan",
    non_st_limit_down: Optional[int],
    *,
    limit_down_status: str = "ok",
    limit_down_reason: Optional[str] = None,
    limit_down_threshold: int = DEFAULT_LIMIT_DOWN_FUSE,
    fuse_latched: bool = False,
    fuse_latch_reason: Optional[str] = None,
    bans: Optional[List[str]] = None,
) -> RiskDecision:
    """最终风险裁决（取严）：硬熔断/已锁熔断/风控输入异常/个人禁令任一命中即最终 D、上限 0、当日禁新开。"""
    hard_blocks: List[str] = []
    reasons: List[str] = []
    fuse_triggered_now = False
    risk_input_valid = (
        limit_down_status == "ok"
        and non_st_limit_down is not None
        and not isinstance(non_st_limit_down, bool)
        and int(non_st_limit_down) >= 0
    )

    if index_verdict.category == "D":
        hard_blocks.append(f"指数本身定性 D：{index_verdict.basis or '破位双杀'}")
    if fuse_latched:
        hard_blocks.append(fuse_latch_reason or "当日已触发跌停硬熔断锁（盘中回落不自动解除）")
    if not risk_input_valid:
        why = limit_down_reason or f"状态={limit_down_status}，缺少有效非 ST 跌停数（未知不等于零）"
        hard_blocks.append(f"关键风控输入无效：{why}")
    elif int(non_st_limit_down) >= int(limit_down_threshold):
        fuse_triggered_now = True
        hard_blocks.append(f"非 ST 跌停数 {int(non_st_limit_down)} ≥ 硬熔断阈值 {int(limit_down_threshold)}（个人参数）")
    if bans:
        hard_blocks.append("命中个人熔断禁令：" + "、".join(bans))

    fuse_active = fuse_latched or fuse_triggered_now
    if hard_blocks:
        reasons.extend(hard_blocks)
        return RiskDecision(
            index_category=index_verdict.category,
            index_coefficient=index_verdict.coefficient,
            final_category="D",
            final_coefficient=0.0,
            allow_new_open=False,
            total_cap_pct=0.0,
            single_cap_pct=0.0,
            max_holdings=0,
            fuse_triggered_now=fuse_triggered_now,
            fuse_latched=fuse_latched,
            fuse_active=fuse_active,
            risk_input_valid=risk_input_valid,
            hard_blocks=hard_blocks,
            reasons=reasons,
        )

    reasons.append(f"未触发硬熔断（非 ST 跌停数 {int(non_st_limit_down)} < {int(limit_down_threshold)}），沿用指数判定 {index_verdict.category}")
    return RiskDecision(
        index_category=index_verdict.category,
        index_coefficient=index_verdict.coefficient,
        final_category=index_verdict.category,
        final_coefficient=index_verdict.coefficient,
        allow_new_open=base_plan.total_cap_pct > 0,
        total_cap_pct=base_plan.total_cap_pct,
        single_cap_pct=base_plan.single_cap_pct,
        max_holdings=base_plan.max_holdings,
        fuse_triggered_now=False,
        fuse_latched=False,
        fuse_active=False,
        risk_input_valid=True,
        hard_blocks=[],
        reasons=reasons,
    )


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
