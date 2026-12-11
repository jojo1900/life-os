"""影子盘账本：虚拟资金、持仓、成交与三日池状态，持久化为 JSON。"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional

COMMISSION = 0.00025  # 佣金（双向，最低 5 元）
STAMP_DUTY = 0.0005  # 印花税（卖出）
TRANSFER_FEE = 0.00001  # 过户费（双向）


def fee(amount: float, side: str) -> float:
    f = max(5.0, amount * COMMISSION) + amount * TRANSFER_FEE
    if side == "卖出":
        f += amount * STAMP_DUTY
    return round(f, 2)


@dataclass
class Fill:
    date: str
    code: str
    name: str
    side: str
    price: float
    shares: int
    amount: float
    fee: float
    reason: str


class ShadowLedger:
    def __init__(self, path: Path, initial_cash: float = 100000.0):
        self.path = path
        if path.exists():
            self.data = json.loads(path.read_text(encoding="utf-8"))
        else:
            self.data = {
                "initial_cash": initial_cash,
                "cash": initial_cash,
                "positions": {},
                "fills": [],
                "pool": {},
                "equity_curve": [],
            }

    # ---- 持久化 ----
    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8")

    # ---- 查询 ----
    @property
    def cash(self) -> float:
        return self.data["cash"]

    @property
    def positions(self) -> Dict[str, dict]:
        return self.data["positions"]

    def exposure(self, prices: Optional[Dict[str, float]] = None) -> float:
        prices = prices or {}
        return sum(p["shares"] * prices.get(c, p.get("last_price", p["avg_cost"])) for c, p in self.positions.items())

    def equity(self, prices: Optional[Dict[str, float]] = None) -> float:
        return self.cash + self.exposure(prices)

    def last_equity(self) -> float:
        curve = self.data["equity_curve"]
        return curve[-1]["equity"] if curve else self.data["initial_cash"]

    # ---- 成交 ----
    def buy(self, date: str, code: str, name: str, price: float, shares: int, reason: str, stop_px: float, neckline: Optional[float]) -> Fill:
        amount = round(price * shares, 2)
        f = fee(amount, "买入")
        if amount + f > self.cash:
            raise ValueError("影子盘现金不足")
        self.data["cash"] = round(self.cash - amount - f, 2)
        self.positions[code] = {
            "code": code,
            "name": name,
            "shares": shares,
            "avg_cost": round((amount + f) / shares, 4),
            "entry_date": date,
            "stop_px": stop_px,
            "neckline": neckline,
            "trimmed": False,
            "second_trim": False,
            "breakeven": None,
            "last_price": price,
        }
        return self._record(Fill(date, code, name, "买入", price, shares, amount, f, reason))

    def sell(self, date: str, code: str, price: float, shares: int, reason: str) -> Fill:
        pos = self.positions[code]
        shares = min(shares, pos["shares"])
        amount = round(price * shares, 2)
        f = fee(amount, "卖出")
        self.data["cash"] = round(self.cash + amount - f, 2)
        pos["shares"] -= shares
        if pos["shares"] <= 0:
            del self.positions[code]
        else:
            if not pos["trimmed"]:
                pos["trimmed"] = True
                pos["breakeven"] = round(2 * pos["avg_cost"] - price, 2)
            else:
                pos["second_trim"] = True
        return self._record(Fill(date, code, pos["name"], "卖出", price, shares, amount, f, reason))

    def _record(self, fill: Fill) -> Fill:
        self.data["fills"].append(fill.__dict__)
        return fill

    def mark(self, date: str, prices: Dict[str, float]) -> float:
        for c, p in self.positions.items():
            if c in prices:
                p["last_price"] = prices[c]
        eq = round(self.equity(), 2)
        curve: List[dict] = [x for x in self.data["equity_curve"] if x["date"] != date]
        curve.append({"date": date, "equity": eq, "cash": self.cash})
        self.data["equity_curve"] = curve
        return eq

    # ---- 三日池 ----
    def add_to_pool(self, date: str, picked: Dict[str, dict]) -> List[str]:
        added = []
        for code, info in picked.items():
            if code not in self.data["pool"]:
                self.data["pool"][code] = {**info, "added_date": date}
                added.append(code)
        return added

    def expire_pool(self, trading_dates: List[str], keep_days: int) -> List[str]:
        """入池超过 keep_days 个交易日的移出。trading_dates 为升序交易日列表（含今日）。"""
        removed = []
        for code, info in list(self.data["pool"].items()):
            later = [d for d in trading_dates if d > info["added_date"]]
            if len(later) >= keep_days:
                del self.data["pool"][code]
                removed.append(code)
        return removed
