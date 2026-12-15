"""风控闸门：下单前的最后一道检查。只能拒绝或改小，绝不放大。

P2 接入 miniQMT 后，桥接服务端需用同一套参数再校验一次（双保险）。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional

from 战法z06 import OrderDraft

LOT = 100


@dataclass
class RiskLimits:
    total_cap_pct: float  # z00 当日总仓位上限
    single_cap_pct: float  # z00 单票上限
    max_holdings: int
    daily_loss_limit_pct: float = 3.0  # 当日亏损达到总资产该比例后停止开新仓（个人参数）
    bans: List[str] = field(default_factory=list)  # 命中的全局熔断禁令
    index_category: str = "B"  # 指数本身定性
    final_category: Optional[str] = None  # 最终风险裁决（取严；未传则回退 index_category）
    allow_new_open: bool = True  # 最终风险裁决是否允许开新仓
    non_st_limit_down: Optional[int] = None  # 当日非 ST 跌停数（未知不等于零）
    limit_down_threshold: int = 15  # 个人硬熔断阈值（可配置）
    fuse_latched: bool = False  # 当日是否已触发持久熔断锁（盘中回落不自动解除）
    fuse_reason: Optional[str] = None
    risk_input_valid: bool = True  # 关键风控输入是否有效（日期/完整性/时效）
    risk_input_reason: Optional[str] = None
    require_limit_down_check: bool = False  # 实盘/影子扫描强制开启：缺失跌停数一律禁新开


@dataclass
class AccountView:
    equity: float  # 总资产
    cash: float
    exposure: float  # 持仓市值
    holdings: List[str]  # 持仓代码
    today_pnl: float  # 当日盈亏（含浮动）


@dataclass
class GateResult:
    approved: bool
    order: OrderDraft
    shares: int
    amount: float
    messages: List[str]


def check_buy(order: OrderDraft, acct: AccountView, lim: RiskLimits, day_low: Optional[float] = None) -> GateResult:
    msgs: List[str] = []

    def reject(why: str) -> GateResult:
        msgs.append(f"拒单：{why}")
        return GateResult(False, order, 0, 0.0, msgs)

    if not lim.risk_input_valid:
        return reject(f"关键风控输入无效（{lim.risk_input_reason or '缺失/错日/过期，未知不等于零'}），禁止新开")
    if lim.require_limit_down_check and lim.non_st_limit_down is None:
        return reject("关键风控输入缺失：未核验当日非 ST 跌停数（未知不等于零），禁止新开")
    if lim.fuse_latched:
        return reject(lim.fuse_reason or "当日已触发非 ST 跌停硬熔断锁（盘中回落不自动解除），禁止新开")
    if lim.non_st_limit_down is not None:
        if isinstance(lim.non_st_limit_down, bool) or lim.non_st_limit_down < 0:
            return reject(f"非 ST 跌停数非法：{lim.non_st_limit_down}")
        if lim.non_st_limit_down >= lim.limit_down_threshold:
            return reject(
                f"非 ST 跌停数 {lim.non_st_limit_down} ≥ 硬熔断阈值 {lim.limit_down_threshold}（个人参数），当日禁止新开"
            )

    eff_cat = lim.final_category or lim.index_category
    if lim.index_category == "D" or eff_cat == "D":
        return reject("最终风险裁决/指数定性 D（破位双杀或熔断），停手")
    if not lim.allow_new_open:
        return reject("最终风险裁决禁止开新仓")
    if lim.bans:
        return reject("命中熔断禁令：" + "、".join(lim.bans))
    if acct.equity <= 0:
        return reject("账户总资产为 0")
    if acct.today_pnl <= -acct.equity * lim.daily_loss_limit_pct / 100.0:
        return reject(f"当日亏损已达 {lim.daily_loss_limit_pct:g}% 熔断线")
    if order.code in acct.holdings:
        return reject("已有持仓，z06 禁令七：造垫后不乱加仓")
    if len(acct.holdings) >= lim.max_holdings:
        return reject(f"持股数已达上限 {lim.max_holdings} 只")
    if day_low is not None and order.price > day_low * 1.03:
        return reject(f"买入价 {order.price:.2f} 距今日最低 {day_low:.2f} 超过 3%")
    if order.stop_px is None:
        return reject("未写死硬止损价")

    want_pct = order.target_pct
    allowed_pct = min(want_pct, lim.single_cap_pct, lim.total_cap_pct - acct.exposure / acct.equity * 100.0)
    if allowed_pct < want_pct:
        msgs.append(f"仓位由 {want_pct:.1f}% 改小为 {max(allowed_pct, 0):.1f}%（单票/总仓上限）")
    if allowed_pct <= 0:
        return reject("总仓位上限已用满")
    amount = min(acct.equity * allowed_pct / 100.0, acct.cash)
    shares = int(amount / order.price / LOT) * LOT
    if shares < LOT:
        return reject("可用金额不足 1 手")
    return GateResult(True, order, shares, round(shares * order.price, 2), msgs or ["通过"])


def check_sell(order: OrderDraft, held_shares: int, sellable: bool) -> GateResult:
    """卖出永远允许（风控方向），只校验 T+1 与数量。"""
    if not sellable:
        return GateResult(False, order, 0, 0.0, ["拒单：T+1，当日买入不可卖"])
    if order.target_pct >= 100:
        shares = held_shares
    else:
        shares = int(held_shares * order.target_pct / 100.0 / LOT) * LOT
        if shares < LOT:
            shares = held_shares  # 不足 1 手则全部卖出
    return GateResult(True, order, shares, round(shares * order.price, 2), ["通过"])
