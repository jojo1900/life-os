#!/usr/bin/env python3
"""
本地复盘多源行情数据标准化加载器（兼容东方财富 getTopicZTPool / getTopicZBPool 与新浪 getHQNodeData 快照）。

自动处理跨源单位与类型差异：
- 东方财富 ZTPool/ZBPool: p / ztp 单位为「厘（1/1000元）」，amount/ltsz/tshare/fund 单位为「元」，fbt/lbt 为 5~6 位整数 HHMMSS
- 新浪行情原始数据: trade/open/high/low/settlement 为字符串「元」，mktcap/nmc 单位为「万元」，amount 单位为「元」
"""

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional


@dataclass
class NormalizedStockSnapshot:
    code: str
    symbol: str
    name: str
    industry: str
    pool_type: str  # "ZT" (涨停封死) | "ZB" (炸板未封) | "GAIN5" (涨幅>5%未触板)
    close: float
    prev_close: Optional[float]
    open_px: Optional[float]
    high_px: Optional[float]
    low_px: Optional[float]
    zt_px: Optional[float]
    change_pct: float
    amplitude_pct: Optional[float]
    amount_yi: float
    float_cap_yi: float
    total_cap_yi: float
    turnover_pct: float
    lbc: int  # 连板数 (ZTPool)
    zbc: int  # 炸板次数
    first_seal_hhmmss: Optional[str]
    last_seal_hhmmss: Optional[str]
    seal_fund_yi: float
    zt_days: int
    zt_count: int
    ambiguous_seal_flag: bool = False

    @property
    def open_pct(self) -> Optional[float]:
        if self.open_px is not None and self.prev_close and self.prev_close > 0:
            return (self.open_px / self.prev_close - 1.0) * 100.0
        return None

    @property
    def low_pct(self) -> Optional[float]:
        if self.low_px is not None and self.prev_close and self.prev_close > 0:
            return (self.low_px / self.prev_close - 1.0) * 100.0
        return None

    @property
    def board_from_low_pct(self) -> Optional[float]:
        """涨停价（或最高价）相对当日最低点的偏离度（按昨收归一化，校验三一 <=3% 红线）。"""
        ref_top = self.zt_px or self.high_px or self.close
        if ref_top is not None and self.low_px is not None and self.prev_close and self.prev_close > 0:
            return (ref_top - self.low_px) / self.prev_close * 100.0
        return None

    @property
    def upper_shadow_pct(self) -> Optional[float]:
        if self.high_px is not None and self.open_px is not None and self.prev_close and self.prev_close > 0:
            body_top = max(self.open_px, self.close)
            return max(0.0, (self.high_px - body_top) / self.prev_close * 100.0)
        return None

    @property
    def is_bj(self) -> bool:
        return self.code.startswith(("92", "8", "4")) or self.symbol.startswith("bj")

    @property
    def is_star(self) -> bool:
        return self.code.startswith("688")

    @property
    def is_gem(self) -> bool:
        return self.code.startswith(("300", "301"))

    @property
    def is_st_or_new(self) -> bool:
        upper = self.name.upper()
        return "ST" in upper or self.name.startswith(("N", "C"))


def _clean_name(raw: str) -> str:
    return re.sub(r"\s+", "", raw or "")


def _fmt_hhmmss(val: Optional[int]) -> Optional[str]:
    if val is None:
        return None
    return f"{int(val):06d}"


def load_merged_snapshots(
    zt_json: Optional[Path] = None,
    zb_json: Optional[Path] = None,
    sina_json: Optional[Path] = None,
) -> List[NormalizedStockSnapshot]:
    by_code: Dict[str, NormalizedStockSnapshot] = {}

    # 1. Load Eastmoney ZTPool
    if zt_json and zt_json.exists():
        raw = json.loads(zt_json.read_text(encoding="utf-8"))
        for item in raw.get("data", {}).get("pool", []) or []:
            code = str(item["c"]).zfill(6)
            m = int(item.get("m", 0))
            prefix = "bj" if code.startswith(("92", "8", "4")) else ("sh" if m == 1 else "sz")
            zttj = item.get("zttj") or {}
            close_yuan = float(item["p"]) / 1000.0
            by_code[code] = NormalizedStockSnapshot(
                code=code,
                symbol=f"{prefix}{code}",
                name=_clean_name(item.get("n", "")),
                industry=item.get("hybk", "") or "",
                pool_type="ZT",
                close=close_yuan,
                prev_close=None,
                open_px=None,
                high_px=close_yuan,
                low_px=None,
                zt_px=close_yuan,
                change_pct=float(item.get("zdp", 0.0)),
                amplitude_pct=None,
                amount_yi=float(item.get("amount", 0.0)) / 1e8,
                float_cap_yi=float(item.get("ltsz", 0.0)) / 1e8,
                total_cap_yi=float(item.get("tshare", 0.0)) / 1e8,
                turnover_pct=float(item.get("hs", 0.0)),
                lbc=int(item.get("lbc", 1)),
                zbc=int(item.get("zbc", 0)),
                first_seal_hhmmss=_fmt_hhmmss(item.get("fbt")),
                last_seal_hhmmss=_fmt_hhmmss(item.get("lbt")),
                seal_fund_yi=float(item.get("fund", 0.0)) / 1e8,
                zt_days=int(zttj.get("days", 0)),
                zt_count=int(zttj.get("ct", 0)),
            )

    # 2. Load Eastmoney ZBPool
    if zb_json and zb_json.exists():
        raw = json.loads(zb_json.read_text(encoding="utf-8"))
        for item in raw.get("data", {}).get("pool", []) or []:
            code = str(item["c"]).zfill(6)
            m = int(item.get("m", 0))
            prefix = "bj" if code.startswith(("92", "8", "4")) else ("sh" if m == 1 else "sz")
            zttj = item.get("zttj") or {}
            close_yuan = float(item["p"]) / 1000.0
            zt_yuan = float(item["ztp"]) / 1000.0 if "ztp" in item else None
            ambiguous = bool(zt_yuan is not None and abs(close_yuan - zt_yuan) < 1e-6)
            by_code[code] = NormalizedStockSnapshot(
                code=code,
                symbol=f"{prefix}{code}",
                name=_clean_name(item.get("n", "")),
                industry=item.get("hybk", "") or "",
                pool_type="ZB",
                close=close_yuan,
                prev_close=None,
                open_px=None,
                high_px=zt_yuan,
                low_px=None,
                zt_px=zt_yuan,
                change_pct=float(item.get("zdp", 0.0)),
                amplitude_pct=float(item["zf"]) if "zf" in item else None,
                amount_yi=float(item.get("amount", 0.0)) / 1e8,
                float_cap_yi=float(item.get("ltsz", 0.0)) / 1e8,
                total_cap_yi=float(item.get("tshare", 0.0)) / 1e8,
                turnover_pct=float(item.get("hs", 0.0)),
                lbc=0,
                zbc=int(item.get("zbc", 1)),
                first_seal_hhmmss=_fmt_hhmmss(item.get("fbt")),
                last_seal_hhmmss=None,
                seal_fund_yi=0.0,
                zt_days=int(zttj.get("days", 0)),
                zt_count=int(zttj.get("ct", 0)),
                ambiguous_seal_flag=ambiguous,
            )

    # 3. Enrich / Merge with Sina >5% snapshot (adds open/high/low/prev_close!)
    if sina_json and sina_json.exists():
        raw = json.loads(sina_json.read_text(encoding="utf-8"))
        all_rows = list(raw.get("rows", []) or []) + list(raw.get("excluded_other_markets", []) or [])
        for row in all_rows:
            code = str(row["code"]).zfill(6)
            close_px = float(row["trade"])
            prev_px = float(row["settlement"])
            open_px = float(row["open"])
            high_px = float(row["high"])
            low_px = float(row["low"])
            amp = ((high_px - low_px) / prev_px * 100.0) if prev_px > 0 else None

            if code in by_code:
                snap = by_code[code]
                snap.prev_close = prev_px
                snap.open_px = open_px
                snap.high_px = high_px
                snap.low_px = low_px
                if snap.amplitude_pct is None:
                    snap.amplitude_pct = amp
                # Preserve N/C IPO prefix if present in Sina name
                sina_name = _clean_name(row.get("name", ""))
                if sina_name.startswith(("N", "C")) and not snap.name.startswith(("N", "C")):
                    snap.name = sina_name
            else:
                by_code[code] = NormalizedStockSnapshot(
                    code=code,
                    symbol=str(row.get("symbol", code)),
                    name=_clean_name(row.get("name", "")),
                    industry="",
                    pool_type="GAIN5",
                    close=close_px,
                    prev_close=prev_px,
                    open_px=open_px,
                    high_px=high_px,
                    low_px=low_px,
                    zt_px=None,
                    change_pct=float(row.get("changepercent", 0.0)),
                    amplitude_pct=amp,
                    amount_yi=float(row.get("amount", 0.0)) / 1e8,
                    float_cap_yi=float(row.get("nmc", 0.0)) / 1e4,
                    total_cap_yi=float(row.get("mktcap", 0.0)) / 1e4,
                    turnover_pct=float(row.get("turnoverratio", 0.0)),
                    lbc=0,
                    zbc=0,
                    first_seal_hhmmss=None,
                    last_seal_hhmmss=None,
                    seal_fund_yi=0.0,
                    zt_days=0,
                    zt_count=0,
                )

    return list(by_code.values())
