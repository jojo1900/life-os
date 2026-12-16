"""公开行情适配。分钟格式统一为 HHMM、价格元、累计股数、累计元。"""

from __future__ import annotations

import json
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from typing import Dict, List

from 选股建池 import number, symbol
from 行情源 import parse_hhmm


def fetch_sina_quotes(symbols: List[str]) -> Dict[str, List[str]]:
    url = f"https://hq.sinajs.cn/list={','.join(symbols)}"
    req = urllib.request.Request(url, headers={"Referer": "https://finance.sina.com.cn"})
    with urllib.request.urlopen(req, timeout=6) as resp:
        raw = resp.read().decode("gbk", errors="replace")
    out: Dict[str, List[str]] = {}
    for line in raw.strip().splitlines():
        if '="' not in line:
            continue
        left, right = line.split('="', 1)
        sym = left.split("hq_str_")[-1].strip()
        fields = right.rstrip('";').split(",")
        if len(fields) >= 32:
            out[sym] = fields
    return out


def decode_sina(bars, quote, day):
    if quote[30] != day:
        raise ValueError("新浪昨收与目标交易日不一致")
    today = [b for b in bars if b["day"].startswith(day + " ")]
    if not today or today[0]["day"][11:16] != "09:31":
        raise ValueError("新浪缺少首分钟")
    # 第一根已含集合竞价，只在 09:30 存价格占位，不反推竞价量。
    op = number(quote[1])
    if abs(op - number(today[0]["open"])) > 0.001:
        raise ValueError("新浪开盘价不一致")
    ticks = [["0930", op, 0, 0]]
    lows = {}
    volume = amount = 0
    for row in today:
        stamp = row["day"][11:16].replace(":", "")
        if stamp > quote[31][:5].replace(":", ""):
            break
        volume += number(row["volume"])
        amount += number(row["amount"])
        lows[stamp] = number(row["low"])
        ticks.append([stamp, number(row["close"]), volume, amount])
    return {"昨收": number(quote[2]), "分钟": ticks, "分钟低": lows, "来源": "新浪"}


def query_sina(code, day, quotes):
    sym = symbol(code)
    quote = quotes[sym]
    url = (
        "https://quotes.sina.cn/cn/api/json_v2.php/CN_MarketDataService.getKLineData?symbol="
        + sym
        + "&scale=1&ma=no&datalen=480"
    )
    req = urllib.request.Request(
        url, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://finance.sina.com.cn/"}
    )
    with urllib.request.urlopen(req, timeout=8) as f:
        return decode_sina(json.load(f), quote, day)


def query_tencent(code, day):
    sym = symbol(code)
    url = "https://web.ifzq.gtimg.cn/appstock/app/minute/query?code=" + sym
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=8) as f:
        return decode_minutes(json.load(f), code, day)


def decode_minutes(payload, code, day):
    sym = symbol(code)
    block = payload["data"][sym]
    data = block["data"]
    quote = block["qt"][sym]
    if (
        str(data["date"]) != day.replace("-", "")
        or quote[2] != code
        or not quote[30].startswith(str(data["date"]))
    ):
        raise ValueError("分钟线日期或代码不匹配")
    ticks = []
    for raw in data["data"]:
        tm, price, lots, amount = raw.split()
        # 未完成的分钟不参与计算。
        if tm <= quote[30][8:12]:
            ticks.append([tm, number(price), number(lots) * 100, number(amount)])
    return {"昨收": number(quote[4]), "分钟": ticks, "来源": "腾讯"}


def collect(plan, fetch=None):
    day = plan["交易日"]
    codes = list(dict.fromkeys([s["代码"] for s in plan["候选"]]))
    if fetch is None:
        try:
            quotes = fetch_sina_quotes([symbol(c) for c in codes])
        except OSError:
            quotes = {}

        def fetch(c, date):
            try:
                return query_sina(c, date, quotes)
            except (ValueError, KeyError, IndexError, TypeError, OSError):
                return query_tencent(c, date)

    output = {"交易日": day, "来源": "逐股见来源", "行情": {}, "错误": {}}
    with ThreadPoolExecutor(4) as workers:
        jobs = {c: workers.submit(fetch, c, day) for c in codes}
        for code, job in jobs.items():
            try:
                output["行情"][code] = job.result()
            except (ValueError, KeyError, IndexError, TypeError, OSError) as e:
                output["错误"][code] = str(e)
    if not output["行情"]:
        raise ValueError("全部取数失败 " + str(next(iter(output["错误"].values()))))
    return output


def auction(plan, quotes):
    day = plan["交易日"]
    out = {"交易日": day, "来源": "新浪 09:25 L1", "行情": {}, "错误": {}}
    for item in plan["候选"]:
        code = item["代码"]
        try:
            q = quotes[symbol(code)]
            if q[30] != day or q[31][:5] != "09:25":
                raise ValueError("非当日 09:25 竞价")
            out["行情"][code] = {
                "昨收": number(q[2]),
                "分钟": [["0925", number(q[1]), number(q[8]), number(q[9])]],
            }
        except (ValueError, KeyError, IndexError, TypeError) as e:
            out["错误"][code] = str(e)
    return out


def series(record, node):
    """先截断，再校验。行情源的实时涨幅、当日最高最低等字段不参与回放。"""
    prev = number(record["昨收"])
    ticks = {}
    last = ""
    vol = amt = 0
    for row in record["分钟"]:
        tm = row[0]
        if tm > node:
            continue
        if (
            parse_hhmm(tm) != tm
            or tm <= last
            or not (tm == "0925" or "0930" <= tm <= "1130" or "1300" <= tm <= "1500")
        ):
            raise ValueError("分钟顺序或时间非法")
        price, v, a = map(number, row[1:])
        if min(prev, price) <= 0 or min(v, a) < 0 or (tm != "0930" and min(v, a) == 0) or v < vol or a < amt:
            raise ValueError("价格或累计量额异常")
        ticks[tm] = (price, v, a)
        last, vol, amt = tm, v, a
    if node not in ticks:
        raise ValueError(f"缺 {node} 分钟")
    return ticks


def trim(tape, day, node):
    """保存节点前缀，剔除等待完整分钟时收到的后续报价。"""
    if tape["交易日"] != day:
        raise ValueError("行情日期错误")
    out = {**tape, "节点": node, "行情": {}, "错误": dict(tape["错误"])}
    for code, record in tape["行情"].items():
        try:
            ticks = series(record, node)
        except (ValueError, KeyError, TypeError, IndexError) as exc:
            out["错误"][code] = str(exc)
            continue
        entry = {"昨收": record["昨收"], "分钟": [[t, *values] for t, values in ticks.items()]}
        if "来源" in record:
            entry["来源"] = record["来源"]
        if "分钟低" in record:
            entry["分钟低"] = {t: low for t, low in record["分钟低"].items() if t in ticks}
        out["行情"][code] = entry
    return out
