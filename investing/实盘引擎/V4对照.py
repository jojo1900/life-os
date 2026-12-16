"""四版统一回放，区分排名、量价确认、下一分钟参考成交与次开估值。"""

import csv
from statistics import mean, median
from 历史采集 import BASE, DAYS, read, write
from 历史建池 import load_day, limits
from 历史回放 import replay, scenario, tape, pct
from 选股建池 import NODES
from V3对照 import next_quotes
from V4历史数据 import V3, V4
from V4选股 import confirm

VERSIONS = ("V1", "V2", "V3", "V4")
ROOTS = (BASE, BASE, V3, V4)


def following_open():
    nxt = next_quotes()
    for c, q in read(V4 / "原始" / "次日开盘.json").items():
        item = {"o": round(q["开盘"] * 100), "p": round(q["昨收"] * 100)}
        if q["日期"] != "2026-12-16" or nxt.get(c, item) != item:
            raise ValueError("次开冲突")
        nxt[c] = item
    return nxt


def prepare(day, stocks, following, mode):
    plans = {}
    quotes = {}
    rankings = {}
    for root in (BASE, V3, V4):
        folder = root / "选股研究" / day
        plan = read(folder / "候选.json")
        plans[root] = {x["代码"]: x for x in plan["候选"]}
        _, full = tape(plan, stocks, mode, root / "原始")
        quotes[root] = full["行情"]
        if root == V4:
            if full["错误"]:
                raise ValueError("V4需明确核对缺价，不能补位")
            continue
        rows = replay(day, stocks, following, mode, source=root, save=False)
        for n, obs in rows.items():
            if mode == "五分":
                archive = read(folder / (n + "-对照.json"))
                if any(archive[k] != obs[k] for k in ("名单", "逐股")):
                    raise ValueError("原回测漂移 " + day + n)
        rankings[root] = rows
    return plans, quotes, rankings, read(V4 / "选股研究" / day / "候选.json")


def mark(item, q, stock, nxt):
    prefix = q["分钟"][:16]
    signal = confirm(q["昨收"], prefix)
    flat = len({tick[1] for tick in prefix}) == 1
    r = {"代码": item["代码"], "池": item.get("池", "A"), "标记": item.get("标记", "候选"), "全程同价": flat}
    status, net = scenario(r, q, stock, nxt)
    entry = q["分钟"][16][1]
    value = net if status != "次日开盘跌停" else pct(nxt["o"] / 100, entry) - 0.15
    return dict(
        信号=signal,
        状态=status,
        参考价=entry,
        次开=nxt.get("o", 0) / 100 if nxt else None,
        估值=value,
        模拟=net,
        可估值=status in ("次日开盘跌停", "可估算"),
    )


def daily(d, stocks, following, mode):
    plans, quotes, rankings, plan = prepare(d, stocks, following, mode)
    day = dict(交易日=d, 题材=plan["题材"], 目标板数=plan["目标板数"], 节点={})
    for n, idx in zip(("0925", "0935", "0945", "1015"), (0, 5, 15, 45)):
        groups = {}
        for v, root in zip(VERSIONS, ROOTS):
            codes = (
                list(plans[root]) if v == "V4" else rankings[root][n]["名单"]["旧版" if v == "V1" else "新版"]
            )
            slots = []
            for c in codes[:5]:
                item = plans[root][c]
                q = quotes[root][c]
                stock = stocks[c]
                price = q["分钟"][idx][1]
                ceiling = limits(c, stock["p"])[0]
                x = dict(
                    代码=c,
                    名称=item["名称"],
                    题材=item["题材"],
                    节点价=price,
                    收盘=stock["k"] / 100,
                    涨幅=round(pct(stock["k"] / 100, price), 5),
                    已板=round(price * 100) == ceiling,
                    收板=stock["k"] == ceiling,
                )
                if n == "0945" and len(slots) < 3:
                    x.update(mark(item, q, stock, following.get(c)))
                if v != "V4":
                    prior = rankings[root][n]["逐股"][c]
                    if x["涨幅"] != prior["节点后涨幅"] or (
                        "估值" in x and (x["估值"], x["状态"]) != (prior["次日开盘估值"], prior["模拟状态"])
                    ):
                        raise ValueError("重复计算与原版冲突 " + d + n + c)
                slots.append(x)
            groups[v] = slots
        day["节点"][n] = groups
    return day


def value(group, k=3, field="涨幅", gate=False):
    # 名次不足的席位留现金。真实缺失的退出价不计为 0。
    values = [0 if gate and not x["信号"]["确认"] else x[field] for x in group[:k]]
    return None if None in values else sum(values) / k


def stats(rows):
    if not rows:
        return {"天数": 0}
    columns = {v: [r[v] for r in rows.values()] for v in VERSIONS}
    res = dict(
        天数=len(rows),
        均值={v: mean(col) for v, col in columns.items()},
        上涨天数={v: sum(x > 0 for x in col) for v, col in columns.items()},
        逐日=rows,
    )
    for v in VERSIONS[:3]:
        diffs = [round(a - b, 9) for a, b in zip(columns["V4"], columns[v])]
        leave = [(sum(diffs) - x) / (len(diffs) - 1) for x in diffs] if len(diffs) > 1 else []
        res["对" + v] = dict(
            均差=mean(diffs),
            中位差=median(diffs),
            胜=sum(x > 0 for x in diffs),
            平=diffs.count(0),
            负=sum(x < 0 for x in diffs),
            删一天范围=[min(leave), max(leave)] if leave else [],
        )
    return res


def compare(days, n="0945", k=3, field="涨幅", gate="无", complete=False):
    rows = {}
    for day in days:
        groups = day["节点"][n]
        if complete and min(map(len, groups.values())) < k:
            continue
        row = {v: value(groups[v], k, field, gate in ("全部", v)) for v in VERSIONS}
        if None not in row.values():
            rows[day["交易日"]] = row
    return stats(rows)


def activity(days, v, gate):
    samples = [
        (d["交易日"], x) for d in days for x in d["节点"]["0945"][v][:3] if not gate or x["信号"]["确认"]
    ]
    priced = [(d, x) for d, x in samples if x["可估值"]]
    values = [x["估值"] for d, x in priced]
    return dict(
        入选数=len(samples),
        可估数=len(priced),
        可估天数=len({d for d, x in priced}),
        次开跌停=sum(x["状态"] == "次日开盘跌停" for d, x in priced),
        次开缺失或除权=sum(x["状态"] == "次日缺失或除权" for d, x in samples),
        盈利数=sum(y > 0 for y in values),
        单次均值=mean(values) if values else None,
        单次中位数=median(values) if values else None,
        固定席位均值=mean(
            r for day in days if (r := value(day["节点"]["0945"][v], 3, "估值", gate)) is not None
        ),
    )


def summary(days):
    results = {
        name: {n: {str(k): compare(days, n, k, complete=full) for k in (1, 3, 5)} for n in NODES}
        for name, full in [("固定席位", False), ("足额", True)]
    }
    for field in ["估值", "模拟"]:
        for gate in ["无", "V4", "全部"]:
            results[field + gate] = compare(days, field=field, gate=gate)
    matched = set(results["估值无"]["逐日"]) & set(results["估值V4"]["逐日"])
    results["同日拆分"] = {
        gate: stats({d: row for d, row in results["估值" + gate]["逐日"].items() if d in matched})
        for gate in ("无", "V4", "全部")
    }
    results["参与度"] = {
        v: {"原始": activity(days, v, False), "确认": activity(days, v, True)} for v in VERSIONS
    }
    return results


def export(days):
    write(V4 / "逐日.json", days)
    with (V4 / "四版逐股.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(
            [
                "交易日",
                "节点",
                "版本",
                "顺位",
                "代码",
                "名称",
                "题材",
                "节点价",
                "收盘",
                "后续涨幅%",
                "节点已板",
                "收板",
                "独立量价确认",
                "未通过原因",
                "09:46参考价",
                "未加确认的流动性情景",
                "次开",
                "未加确认估值%",
                "各版原规则估值%（仅V4加确认）",
            ]
        )
        for day in days:
            for n, groups in day["节点"].items():
                for v, slots in groups.items():
                    for i, x in enumerate(slots, 1):
                        signal = x.get("信号", {})
                        w.writerow(
                            [
                                day["交易日"],
                                n[:2] + ":" + n[2:],
                                v,
                                i,
                                *[
                                    x[k]
                                    for k in (
                                        "代码",
                                        "名称",
                                        "题材",
                                        "节点价",
                                        "收盘",
                                        "涨幅",
                                        "已板",
                                        "收板",
                                    )
                                ],
                                signal.get("确认"),
                                "、".join(signal.get("未通过", [])),
                                x.get("参考价"),
                                x.get("状态"),
                                x.get("次开"),
                                x.get("估值"),
                                0 if v == "V4" and signal.get("确认") is False else x.get("估值"),
                            ]
                        )


def main():
    daily_prices = {d: load_day(d) for d in DAYS[1:]}
    nxt = following_open()
    report = {}
    for mode in ("五分", "分时"):
        days = [
            daily(d, daily_prices[d], daily_prices[DAYS[i + 1]] if i + 1 < len(DAYS) else nxt, mode)
            for i, d in enumerate(DAYS[1:], 1)
        ]
        report[mode] = summary(days)
        if mode == "五分":
            export(days)
        print(mode, report[mode]["固定席位"]["0945"]["3"]["均值"], report[mode]["估值V4"]["均值"])
    write(V4 / "四版汇总.json", report)


if __name__ == "__main__":
    main()
