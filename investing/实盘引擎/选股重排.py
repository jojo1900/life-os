"""只读取截至节点可见的逐分钟价格、累计股数与累计金额，不写入交易状态。"""

from __future__ import annotations

import datetime as dt
from statistics import mean

from 选股建池 import NODES, number, symbol
from 行情源 import parse_hhmm, snapshot_time_error

WEIGHTS = {
    "题材地位": 20,
    "竞价预期差": 20,
    "开盘承接": 20,
    "板块相对强度": 15,
    "资金持续性": 15,
    "昨日封板": 10,
}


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


def clamp(x):
    return min(100, max(0, x))


def minute_marks(item, record, node, auction_record=None):
    ticks = series(record, node)
    prev = number(record["昨收"])
    if auction_record:
        if abs(number(auction_record["昨收"]) - prev) > 0.001:
            raise ValueError("竞价与分时昨收不符")
        matched = series(auction_record, "0925")["0925"]
    else:
        matched = ticks.get("0925")
    start = matched or ticks.get("0930")
    if not start:
        raise ValueError("缺开盘价")
    if matched and "0930" in ticks and abs(matched[0] - ticks["0930"][0]) > 0.001:
        raise ValueError("竞价与开盘价冲突")
    op = start[0]
    price, volume, amount = ticks[node]
    gap = round(100 * (op / prev - 1), 4)
    pct = round(100 * (price / prev - 1), 4)
    surprise = "盘中新发现"
    exp = None
    if item["预期开幅"] is not None:
        lo, hi = item["预期开幅"]
        surprise = "超预期" if gap > hi else "低于预期" if gap < lo else "符合预期"
        exp = clamp(50 + 10 * (gap - (lo + hi) / 2))
        if matched and item["昨成交亿"] and item["昨成交亿"] > 0:
            exp = 0.8 * exp + 0.2 * clamp(matched[2] / (item["昨成交亿"] * 1e8) * 2000)
    if node != "0925" and price == op and all(t[0] == op for t in ticks.values()):
        flat = True
    else:
        flat = False
    avg = amount / volume
    support = flow = None
    status = "仅竞价"
    if node != "0925":
        back = (dt.datetime.strptime(node, "%H%M") - dt.timedelta(minutes=5)).strftime("%H%M")
        end = [v for t, v in ticks.items() if back < t <= node]
        if len(end) != 5 or back not in ticks or "0930" not in ticks:
            raise ValueError("近五分钟或开盘样本不完整")
        support = clamp(50 + 12 * (pct - gap) + 1500 * (price / avg - 1))
        # 这是成交活跃度和价量持续性的代理，无法推断主动买单。
        prior = ticks[back]
        if amount > prior[2]:
            active = sum(
                (1 if px > p[0] else 0.5 if px == p[0] else 0)
                for p, (px, _, a) in zip([prior] + end, end)
                if a > p[2]
            )
            elapsed = (int(node[:2]) * 60 + int(node[2:])) - 570
            delta = amount - ticks["0930"][2]
            flow = 60 * active / 5 + 40 * min(1, (amount - prior[2]) * elapsed / (5 * delta * 2))
        status = (
            "弱转强"
            if gap < 0 and pct >= 0 and price > avg
            else "冲高回落"
            if price < op and price < avg
            else "站上均价"
            if price > avg
            else "待确认"
        )
    lows = {t: v for t, v in record.get("分钟低", {}).items() if t in ticks}
    observed_min = min(number(lows.get(t, v[0])) for t, v in ticks.items())
    if observed_min <= 0 or any(number(low) > ticks[t][0] for t, low in lows.items()):
        raise ValueError("分钟最低价无效")
    return dict(
        全程同价=flat,
        开幅=gap,
        涨幅=pct,
        价格=price,
        均价=round(avg, 4),
        竞价判断=surprise,
        竞价量额已核=bool(matched),
        表现=status,
        低点口径="分钟低" if lows else "分时价近似",
        距已见低点=round((price / observed_min - 1) * 100, 2),
        原始分={
            "题材地位": item["题材分"],
            "竞价预期差": exp,
            "开盘承接": support,
            "板块相对强度": None,
            "资金持续性": flow,
            "昨日封板": item["封板质量"],
        },
    )


def risk_label(state, day, node):
    if not state or state.get("date") != day:
        return "待核"
    lock = state.get("熔断锁") or {}
    if lock.get("已触发") and lock.get("交易日") == day and (lock.get("触发时间") or "9999") <= node:
        return "禁止新增"
    recs = [r for r in state.get("环境", []) if r.get("交易日") == day and "0000" < r.get("时间", "") <= node]
    if any(
        r.get("熔断已锁")
        or r.get("熔断触发")
        or (isinstance(r.get("非ST跌停数"), int) and r["非ST跌停数"] >= r.get("非ST跌停熔断阈值", 15))
        for r in recs
    ):
        return "禁止新增"
    if not recs:
        return "待核"
    last = sorted(recs, key=lambda r: r["时间"])[-1]
    if last.get("允许新开") is False or last.get("最终定性") == "D":
        return "禁止新增"
    stamp = (last.get("跌停池校验") or {}).get("快照时间")
    if (
        last.get("允许新开") is True
        and last.get("风控输入有效")
        and last.get("总仓位上限", 0) > 0
        and not snapshot_time_error(stamp, node)
        and not snapshot_time_error(last["时间"], node)
    ):
        return "环境未拦截，仍须原战法及账户审核"
    return "待核"


def rank(plan, tape, node, *, state=None, auction_tape=None, previous=None):
    day = plan["交易日"]
    if node not in NODES or tape["交易日"] != day or (auction_tape and auction_tape["交易日"] != day):
        raise ValueError("重排节点或行情日期不符")
    if previous and (previous["交易日"] != day or previous["节点"] >= node):
        raise ValueError("只能比较本交易日更早的节点")
    marks = {}
    gaps = {}
    for s in plan["候选"]:
        c = s["代码"]
        try:
            row = minute_marks(s, tape["行情"][c], node, (auction_tape or {}).get("行情", {}).get(c))
            marks[c] = {**s, **row}
        except (ValueError, KeyError, IndexError, TypeError, ZeroDivisionError) as exc:
            gaps[c] = tape.get("错误", {}).get(c) or str(exc)
    if not marks:
        raise ValueError(f"{node} 没有有效样本 {gaps}")
    old = {s["代码"]: s["排名"] for s in (previous or {}).get("排名", [])}
    risk = risk_label(state, day, node)
    for c, r in marks.items():
        peers = [x["涨幅"] for x in marks.values() if x["题材"] == r["题材"] and x["代码"] != c]
        raw = r["原始分"]
        if peers and r["题材"] != "待归属":
            # 同组一只大跌会拉低均值，用百分位区分仍在领涨和仅跑赢均值。
            raw["板块相对强度"] = 100 * mean(
                1 if r["涨幅"] > p else 0.5 if r["涨幅"] == p else 0 for p in peers
            )
        points = {
            k: round(number(v) * WEIGHTS[k] / 100, 3) if v is not None else None for k, v in raw.items()
        }
        coverage = sum(WEIGHTS[k] for k, v in points.items() if v is not None)
        r.update(
            贡献=points,
            有效权重=coverage,
            强度=round(sum(v or 0 for v in points.values()) * 100 / coverage, 2),
            买点="同价无成交确认" if r["全程同价"] else "待原战法确认",
            交易许可="仅观察" if r["池"] == "D" or r["标记"] != "候选" or r["全程同价"] else risk,
        )
    ordered = sorted(marks.values(), key=lambda r: (-r["强度"], -r["有效权重"], r["代码"]))
    sectors = {}
    for pos, r in enumerate(ordered, 1):
        c = r["代码"]
        r.update(排名=pos, 名次提升=old[c] - pos if c in old else None)
        if r["题材"] == "待归属":
            continue
        sector = sectors.setdefault(r["题材"], {"顺位": [], "角色": {}})
        sector["顺位"].append(c)
        sector["角色"].setdefault(r["角色"], c)
    for key, s in sectors.items():
        prior = (previous or {}).get("板块", {}).get(key, {})
        s["均幅"] = round(mean(marks[c]["涨幅"] for c in s["顺位"]), 2)
        s["角色变化"] = {
            role: [prior["角色"][role], code]
            for role, code in s["角色"].items()
            if role in prior.get("角色", {}) and prior["角色"][role] != code
        }
        s["上次首位"] = (prior.get("顺位") or [None])[0]
    return dict(
        交易日=day,
        节点=node,
        上次节点=(previous or {}).get("节点"),
        环境=risk,
        排名=ordered,
        聚焦=[s["代码"] for s in ordered[: NODES[node]]],
        板块=sectors,
        缺失=gaps,
    )
