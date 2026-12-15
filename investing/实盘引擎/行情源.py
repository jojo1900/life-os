"""行情源抽象与免费实现（东方财富公开接口）。

P0 影子盘阶段使用 `免费行情源`；P1 接入 miniQMT 后新增 `QMT行情源`（实现同一组方法）即可替换，
上层的环境引擎、战法、风控与账本无需改动。
"""

from __future__ import annotations

import datetime as dt
import json
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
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


@dataclass
class LimitDownSnapshot:
    """非 ST 跌停池核验快照。关键风控输入遵循「未知不等于零」。"""

    date: str  # 目标交易日 YYYY-MM-DD
    source: str  # eastmoney:getTopicDTPool / file:... / manual / replay / missing
    status: str  # ok / missing / wrong_date / incomplete / stale / future_data / error
    non_st_count: Optional[int] = None
    raw_total: Optional[int] = None
    st_filtered_count: int = 0
    observed_date: Optional[str] = None
    snapshot_time: Optional[str] = None
    reason: Optional[str] = None
    sample_codes: List[str] = field(default_factory=list)

    @property
    def is_valid(self) -> bool:
        return self.status == "ok" and self.non_st_count is not None and self.non_st_count >= 0

    def to_dict(self) -> dict:
        return {
            "交易日": self.date,
            "来源": self.source,
            "状态": self.status,
            "非ST跌停数": self.non_st_count,
            "原始总数": self.raw_total,
            "剔除ST数": self.st_filtered_count,
            "数据日期": self.observed_date,
            "快照时间": self.snapshot_time,
            "说明": self.reason,
            "样本代码": self.sample_codes,
        }


def _normalize_date_str(val) -> Optional[str]:
    if val is None:
        return None
    s = str(val).strip()
    if len(s) == 8 and s.isdigit():
        return f"{s[:4]}-{s[4:6]}-{s[6:8]}"
    if len(s) == 10 and s[4] == "-" and s[7] == "-":
        return s
    return None


def parse_hhmm(val) -> Optional[str]:
    if val is None:
        return None
    s = str(val).strip().replace(":", "")
    if len(s) == 3 and s.isdigit():
        s = "0" + s
    if len(s) not in (4, 6) or not s.isdigit():
        return None
    if int(s[:2]) >= 24 or int(s[2:4]) >= 60 or (len(s) == 6 and int(s[4:]) >= 60):
        return None
    return s[:4]


# 跌停快照仅供当前节点使用，最多沿用一个五分钟观察窗口。
MAX_SNAPSHOT_AGE_MIN = 5


def snapshot_time_error(snapshot_time, eval_time):
    if eval_time is None:
        return None
    snap, node = parse_hhmm(snapshot_time), parse_hhmm(eval_time)
    if not snap or not node:
        return "incomplete", "缺少有效的快照或评估时间"
    age = (int(node[:2]) - int(snap[:2])) * 60 + int(node[2:]) - int(snap[2:])
    if age < 0:
        return "future_data", f"快照时间 {snap} 晚于评估节点 {node}"
    if age > MAX_SNAPSHOT_AGE_MIN:
        return "stale", f"跌停快照 {snap} 距节点 {node} 已过 {age} 分钟"
    return None


def is_st_name(name: str) -> bool:
    return "ST" in (name or "").upper()


def parse_eastmoney_dt_pool(
    raw: dict,
    expected_date: str,
    source: str = "eastmoney:getTopicDTPool",
    snapshot_time: Optional[str] = None,
    eval_time: Optional[str] = None,
) -> LimitDownSnapshot:
    """解析并严格校验东方财富 getTopicDTPool 返回。日期错误、不完整或未来快照一律标无效（non_st_count=None）。"""
    exp_date = _normalize_date_str(expected_date) or expected_date
    snap_hhmm = parse_hhmm(snapshot_time)

    if not isinstance(raw, dict):
        return LimitDownSnapshot(exp_date, source, "error", None, snapshot_time=snap_hhmm, reason="跌停池数据格式非法")
    rc = raw.get("rc")
    if rc not in (None, 0):
        return LimitDownSnapshot(exp_date, source, "error", None, snapshot_time=snap_hhmm, reason=f"跌停池接口返回异常 rc={rc}")
    data = raw.get("data")
    if not isinstance(data, dict):
        return LimitDownSnapshot(
            exp_date, source, "incomplete", None, snapshot_time=snap_hhmm, reason="跌停池缺少 data 字段，无法校验日期与完整性"
        )
    obs_date = _normalize_date_str(data.get("qdate"))
    if obs_date is None:
        return LimitDownSnapshot(exp_date, source, "incomplete", None, snapshot_time=snap_hhmm, reason="跌停池缺少 qdate 日期")
    if obs_date != exp_date:
        return LimitDownSnapshot(
            exp_date,
            source,
            "wrong_date",
            None,
            observed_date=obs_date,
            snapshot_time=snap_hhmm,
            reason=f"跌停池日期 {obs_date} 与目标交易日 {exp_date} 不一致",
        )
    pool = data.get("pool")
    if not isinstance(pool, list):
        return LimitDownSnapshot(
            exp_date, source, "incomplete", None, observed_date=obs_date, snapshot_time=snap_hhmm, reason="跌停池缺少 pool 列表"
        )
    tc_raw = data.get("tc")
    if tc_raw is None or not str(tc_raw).isdigit():
        return LimitDownSnapshot(exp_date, source, "incomplete", None, observed_date=obs_date,
                                 reason="跌停池总数 tc 缺失或非法，无法核实完整性")
    tc = int(tc_raw)
    if len(pool) != tc:
        return LimitDownSnapshot(exp_date, source, "incomplete", None, raw_total=tc,
                                 observed_date=obs_date, reason=f"跌停池不完整：返回 {len(pool)}/{tc} 条")
    if raw.get("stale") or raw.get("过期"):
        return LimitDownSnapshot(exp_date, source, "stale", None, reason="跌停数据已标记过期")
    timing = snapshot_time_error(snapshot_time, eval_time)
    if timing:
        return LimitDownSnapshot(exp_date, source, timing[0], None, observed_date=obs_date,
                                 snapshot_time=snap_hhmm, reason=timing[1])

    seen_codes = set()
    non_st = 0
    st_cnt = 0
    samples: List[str] = []
    for idx, item in enumerate(pool):
        if not isinstance(item, dict):
            return LimitDownSnapshot(
                exp_date, source, "incomplete", None, observed_date=obs_date, snapshot_time=snap_hhmm, reason=f"跌停池第 {idx} 条记录格式非法"
            )
        code = str(item.get("c") or item.get("code") or "").strip()
        name = str(item.get("n") or item.get("name") or "").strip()
        if not name or not code.isdigit() or len(code) > 6 or code.zfill(6) in seen_codes:
            return LimitDownSnapshot(exp_date, source, "incomplete", None, observed_date=obs_date,
                                     reason=f"跌停池第 {idx} 条缺少名称、代码非法或重复")
        code = code.zfill(6)
        seen_codes.add(code)
        if is_st_name(name):
            st_cnt += 1
        else:
            non_st += 1
            if len(samples) < 10:
                samples.append(f"{code}:{name}" if name else code)

    return LimitDownSnapshot(
        date=exp_date,
        source=source,
        status="ok",
        non_st_count=non_st,
        raw_total=tc,
        st_filtered_count=st_cnt,
        observed_date=obs_date,
        snapshot_time=snap_hhmm,
        reason=None,
        sample_codes=samples,
    )


def manual_limit_down_snapshot(
    count: Optional[int],
    expected_date: str,
    observed_date: Optional[str] = None,
    source: str = "manual",
    snapshot_time: Optional[str] = None,
    eval_time: Optional[str] = None,
    stale: bool = False,
) -> LimitDownSnapshot:
    """构造并校验手工输入或回放的非 ST 跌停快照。"""
    exp_date = _normalize_date_str(expected_date) or expected_date
    obs_date = _normalize_date_str(observed_date) if observed_date is not None else exp_date
    snap_hhmm = parse_hhmm(snapshot_time)

    if stale:
        return LimitDownSnapshot(
            exp_date, source, "stale", None, observed_date=obs_date, snapshot_time=snap_hhmm, reason="跌停数据已过期，禁止用于新开仓"
        )
    if obs_date is None or obs_date != exp_date:
        return LimitDownSnapshot(
            exp_date,
            source,
            "wrong_date",
            None,
            observed_date=obs_date,
            snapshot_time=snap_hhmm,
            reason=f"跌停数据日期 {obs_date} 与目标交易日 {exp_date} 不一致",
        )
    timing = snapshot_time_error(snapshot_time, eval_time)
    if timing:
        return LimitDownSnapshot(exp_date, source, timing[0], None, observed_date=obs_date,
                                 snapshot_time=snap_hhmm, reason=timing[1])
    if count is None:
        return LimitDownSnapshot(
            exp_date, source, "missing", None, observed_date=obs_date, snapshot_time=snap_hhmm, reason="缺少非 ST 跌停数（未知不等于零）"
        )
    if isinstance(count, bool) or not isinstance(count, int) or count < 0:
        return LimitDownSnapshot(
            exp_date, source, "error", None, observed_date=obs_date, snapshot_time=snap_hhmm, reason=f"非 ST 跌停数非法：{count}"
        )
    return LimitDownSnapshot(
        date=exp_date,
        source=source,
        status="ok",
        non_st_count=count,
        raw_total=count,
        observed_date=obs_date,
        snapshot_time=snap_hhmm,
    )


def load_limit_down_file(path: Path, expected_date: str, eval_time: Optional[str] = None, *, fallback_time: Optional[str] = None) -> LimitDownSnapshot:
    """从本地 JSON 加载跌停快照：同时兼容东财 getTopicDTPool 原文件与简化回放 JSON。"""
    source = f"file:{path.name}"
    if not path.exists():
        return LimitDownSnapshot(expected_date, source, "missing", None, reason=f"跌停池文件不存在：{path}")
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        return LimitDownSnapshot(expected_date, source, "error", None, reason=f"跌停池文件解析失败：{e}")
    if not isinstance(raw, dict):
        return LimitDownSnapshot(expected_date, source, "error", None, reason="跌停池 JSON 根节点必须是对象")

    # 1) 东财标准结构
    if "data" in raw:
        snap_t = raw.get("snapshot_time") or raw.get("快照时间") or raw.get("time") or raw.get("时间") or fallback_time
        return parse_eastmoney_dt_pool(raw, expected_date, source=source, snapshot_time=snap_t, eval_time=eval_time)

    # 2) 简化手工/回放结构
    obs_date = raw.get("date") or raw.get("交易日") or raw.get("observed_date")
    snap_t = raw.get("snapshot_time") or raw.get("快照时间") or raw.get("time") or raw.get("时间") or fallback_time
    src = str(raw.get("source") or raw.get("数据来源") or source)
    stale = bool(raw.get("stale") or raw.get("过期") or False)
    count = raw.get("non_st_limit_down")
    if count is None:
        count = raw.get("非ST跌停数")
    if obs_date is None:
        return LimitDownSnapshot(expected_date, src, "incomplete", None, snapshot_time=parse_hhmm(snap_t), reason="回放跌停文件缺少日期字段")
    return manual_limit_down_snapshot(
        count=count,
        expected_date=expected_date,
        observed_date=str(obs_date),
        source=src,
        snapshot_time=snap_t,
        eval_time=eval_time,
        stale=stale,
    )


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

    def limit_down_pool(self, date: str, eval_time: Optional[str] = None) -> LimitDownSnapshot:
        """拉取东财当日跌停池（getTopicDTPool）并校验日期与完整性。失败返回 status=missing（未知不等于零）。"""
        now = dt.datetime.now()
        if now.date().isoformat() != date:
            return LimitDownSnapshot(date, "eastmoney:getTopicDTPool", "wrong_date", None,
                                     reason="实时跌停池仅用于当日，历史节点请提供带时间的回放文件")
        qdate = date.replace("-", "")
        page_size = 300
        merged_pool: List[dict] = []
        first_raw: Optional[dict] = None
        try:
            for page_idx in range(5):
                params = urllib.parse.urlencode(
                    {
                        "ut": "7eea3edcaed734bea9cbfc24409ed989",
                        "dpt": "wz.ztzt",
                        "Pageindex": page_idx,
                        "pagesize": page_size,
                        "sort": "fund:desc",
                        "date": qdate,
                    }
                )
                raw = self._get(f"https://push2ex.eastmoney.com/getTopicDTPool?{params}")
                if first_raw is None:
                    first_raw = raw
                data = raw.get("data") if isinstance(raw, dict) else None
                if not isinstance(data, dict):
                    break
                batch = data.get("pool")
                if not isinstance(batch, list):
                    raise ValueError("跌停池缺少 pool 列表")
                if (raw.get("rc") not in (None, 0) or _normalize_date_str(data.get("qdate")) != date
                        or data.get("tc") is None or data["tc"] != first_raw["data"]["tc"]):
                    return LimitDownSnapshot(date, "eastmoney:getTopicDTPool", "incomplete", None,
                                             reason="分页数据的日期或总数不一致，需重新采集")
                merged_pool.extend(batch)
                tc = data.get("tc")
                if len(merged_pool) >= int(tc) or not batch:
                    break
        except (RuntimeError, TypeError, ValueError) as e:
            return LimitDownSnapshot(
                date=date,
                source="eastmoney:getTopicDTPool",
                status="missing",
                non_st_count=None,
                reason=str(e),
            )
        if isinstance(first_raw, dict) and isinstance(first_raw.get("data"), dict):
            combined = dict(first_raw)
            combined["data"] = dict(first_raw["data"], pool=merged_pool)
        else:
            combined = first_raw or {}
        return parse_eastmoney_dt_pool(
            combined,
            expected_date=date,
            source="eastmoney:getTopicDTPool",
            snapshot_time=now.strftime("%H%M"),
            eval_time=eval_time,
        )


def merge_today_bar(bars: List[Bar], q: Quote, today: str) -> List[Bar]:
    """用实时报价补齐/覆盖今日 K 线（盘中扫描时日线接口可能还没有今日数据）。

    成交量按 成交额/现价 估算（单位：手），盘中为部分成交量，偏小。
    """
    est_volume = q.amount_yi * 1e8 / q.price / 100.0 if q.price > 0 else 0.0
    today_bar = Bar(today, q.open, q.price, q.high, q.low, est_volume, q.amount_yi)
    if bars and bars[-1].date == today:
        return bars[:-1] + [today_bar]
    return bars + [today_bar]
