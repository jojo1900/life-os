"""行情源抽象与免费实现（东方财富公开接口）。

P0 影子盘阶段使用 `免费行情源`；P1 接入 miniQMT 后新增 `QMT行情源`（实现同一组方法）即可替换，
上层的环境引擎、战法、风控与账本无需改动。
"""

from __future__ import annotations

import json
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Dict, List, Optional, Protocol

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Referer": "https://quote.eastmoney.com/",
}

SH_INDEX = "1.000001"  # 上证指数
SZ_COMPOSITE = "0.399106"  # 深证综指（全部深市成交）
BANK_BOARD = "90.BK0475"  # 银行板块
BROKER_BOARD = "90.BK0473"  # 证券板块


@dataclass
class Quote:
    code: str
    name: str
    price: float
    prev_close: float
    open: float
    high: float
    low: float
    pct: float
    amount_yi: float
    up_count: Optional[int] = None
    down_count: Optional[int] = None


@dataclass
class Bar:
    date: str
    open: float
    close: float
    high: float
    low: float
    volume: float
    amount_yi: float


class MarketData(Protocol):
    def quotes(self, secids: List[str]) -> Dict[str, Quote]: ...

    def daily_bars(self, secid: str, limit: int = 120) -> List[Bar]: ...


def secid_of(code: str) -> str:
    """6 位股票代码 → 东财 secid。"""
    code = code.strip()
    if "." in code:
        return code
    return ("1." if code.startswith(("6", "9")) else "0.") + code


def _f(v) -> Optional[float]:
    try:
        if v in (None, "-", ""):
            return None
        return float(v)
    except (TypeError, ValueError):
        return None


class 免费行情源:
    """实时报价走东方财富 push2，日 K 线走腾讯。秒级延迟、无 L2，仅供影子盘与盘后复盘。"""

    def __init__(self, timeout: int = 10, retries: int = 2):
        self.timeout = timeout
        self.retries = retries

    def _get(self, url: str) -> dict:
        last: Optional[Exception] = None
        for i in range(self.retries + 1):
            try:
                req = urllib.request.Request(url, headers=HEADERS)
                with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                    return json.loads(resp.read().decode("utf-8", errors="replace"))
            except Exception as e:  # noqa: BLE001 - 网络异常统一重试
                last = e
                time.sleep(0.6 * (i + 1))
        raise RuntimeError(f"行情请求失败：{url} -> {last}")

    def quotes(self, secids: List[str]) -> Dict[str, Quote]:
        out: Dict[str, Quote] = {}
        for i in range(0, len(secids), 80):
            batch = secids[i : i + 80]
            params = urllib.parse.urlencode(
                {
                    "fltt": 2,
                    "invt": 2,
                    "secids": ",".join(batch),
                    "fields": "f2,f3,f6,f12,f13,f14,f15,f16,f17,f18,f104,f105",
                }
            )
            data = self._get(f"https://push2.eastmoney.com/api/qt/ulist.np/get?{params}")
            for row in ((data.get("data") or {}).get("diff") or []):
                price = _f(row.get("f2"))
                prev = _f(row.get("f18"))
                if price is None or prev is None:
                    continue  # 停牌或无数据
                secid = f"{row.get('f13')}.{row.get('f12')}"
                out[secid] = Quote(
                    code=str(row.get("f12")),
                    name=str(row.get("f14")),
                    price=price,
                    prev_close=prev,
                    open=_f(row.get("f17")) or price,
                    high=_f(row.get("f15")) or price,
                    low=_f(row.get("f16")) or price,
                    pct=_f(row.get("f3")) or 0.0,
                    amount_yi=(_f(row.get("f6")) or 0.0) / 1e8,
                    up_count=int(row["f104"]) if _f(row.get("f104")) is not None else None,
                    down_count=int(row["f105"]) if _f(row.get("f105")) is not None else None,
                )
        return out

    def daily_bars(self, secid: str, limit: int = 120) -> List[Bar]:
        """日 K 线走腾讯接口（东财 push2his 对脚本请求会直接断开）。

        腾讯日线不含成交额：个股按 成交量(手)×100×收盘价 估算；指数成交额无法估算，置 0。
        """
        market, code = secid.split(".", 1)
        sym = ("sh" if market == "1" else "sz") + code
        is_index = sym in ("sh000001", "sz399106", "sz399001", "sz399006", "sh000688")
        data = self._get(f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={sym},day,,,{limit},{'' if is_index else 'qfq'}")
        node = (data.get("data") or {}).get(sym) or {}
        rows = node.get("qfqday") or node.get("day") or []
        bars: List[Bar] = []
        for row in rows:
            d, o, c, h, low, v = row[:6]
            close = float(c)
            amount_yi = 0.0 if is_index else float(v) * 100 * close / 1e8
            bars.append(Bar(d, float(o), close, float(h), float(low), float(v), amount_yi))
        return bars


def merge_today_bar(bars: List[Bar], q: Quote, today: str) -> List[Bar]:
    """用实时报价补齐/覆盖今日 K 线（盘中扫描时日线接口可能还没有今日数据）。

    成交量按 成交额/现价 估算（单位：手），盘中为部分成交量，偏小。
    """
    est_volume = q.amount_yi * 1e8 / q.price / 100.0 if q.price > 0 else 0.0
    today_bar = Bar(today, q.open, q.price, q.high, q.low, est_volume, q.amount_yi)
    if bars and bars[-1].date == today:
        return bars[:-1] + [today_bar]
    return bars + [today_bar]
