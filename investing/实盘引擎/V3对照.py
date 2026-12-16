"""固定三版各自的完整排序，按交易日配对，绝不改写原回测或未来跟踪目录。"""

import csv
from statistics import mean, median
from 历史建池 import load_day
from 历史回放 import replay, details
from 历史采集 import BASE, DAYS, read, write
from 选股建池 import NODES
from V3历史数据 import V3

VERSIONS = ("V1", "V2", "V3")
METHODS = ("旧版", "新版", "新版")
SIZES = (1, 3, 5)
RET = "节点后涨幅"


def row_values(pair, k, key=RET):
    base, theme = pair
    picks = []
    for row, method in zip((base, base, theme), METHODS):
        codes = row["名单"][method][:k]
        if len(set(codes)) != k or not set(codes) <= set(row["名单"]["新版"]):
            return None
        values = [row["逐股"].get(c, {}).get(key) for c in codes]
        if None in values:
            return None
        picks.append(mean(values))
    return picks


def comparison(rows):
    if not rows:
        return {"天数": 0}
    cols = list(zip(*rows))
    result = dict(
        天数=len(rows),
        均值=dict(zip(VERSIONS, map(mean, cols))),
        正收益日=dict(zip(VERSIONS, [sum(x > 0 for x in col) for col in cols])),
    )
    for index in (0, 1):
        diffs = [round(x[2] - x[index], 10) for x in rows]
        leave = [(sum(diffs) - d) / (len(diffs) - 1) for d in diffs] if len(diffs) > 1 else []
        result["V3减" + VERSIONS[index]] = dict(
            均差=mean(diffs),
            中位差=median(diffs),
            胜=sum(d > 0 for d in diffs),
            负=sum(d < 0 for d in diffs),
            平=diffs.count(0),
            删一天范围=[min(leave), max(leave)] if leave else [],
        )
    return result


def summarize(records):
    stats = {}
    for n, pairs in records.items():
        stats[n] = {str(k): comparison([v for pair in pairs if (v := row_values(pair, k))]) for k in SIZES}
    main = [p for p in records["0945"] if row_values(p, 3)]
    extra = {}
    for key in ("模拟净涨幅", "次日开盘估值"):
        matched = [(a["交易日"], v) for a, b in main if (v := row_values((a, b), 3, key))]
        extra[key] = {**comparison([v for d, v in matched]), "逐日": dict(matched)}
    old, new = zip(*main)
    return dict(
        节点=stats,
        前三明细={v: details(group, m) for v, group, m in zip(VERSIONS, (old, old, new), METHODS)},
        **extra,
    )


def next_quotes():
    merged = {}
    for root in (BASE, V3):
        data = read(root / "原始" / "次日开盘.json")
        for c, x in data.items():
            row = {"o": round(x["开盘"] * 100), "p": round(x["昨收"] * 100)}
            if x["日期"] != "2026-12-16" or merged.get(c, row) != row:
                raise ValueError("次开数据冲突 " + c)
            merged[c] = row
    return merged


def daily(day, old, new, plan):
    result = dict(交易日=day, 题材=[[s["题材"], s["综合分"]] for s in plan["题材"]], 节点={})
    info = {s["代码"]: s for s in plan["候选"]}
    for n in NODES:
        rows = [old[n], old[n], new[n]]
        names = [old["0945"]["逐股"]] * 2 + [new["0945"]["逐股"]]

        def pick(i, c):
            obs = rows[i]["逐股"].get(c, {})
            s = info[c] if i == 2 else {}
            return [c, names[i].get(c, {}).get("名称", c), obs.get(RET), s.get("题材", ""), s.get("角色", "")]

        groups = [[pick(i, c) for c in row["名单"][m][:5]] for i, (row, m) in enumerate(zip(rows, METHODS))]
        result["节点"][n] = dict(名单=groups, 表现={str(k): row_values((old[n], new[n]), k) for k in SIZES})
    return result


def export(days):
    write(V3 / "逐日.json", days)
    with (V3 / "逐日对照.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(
            ["交易日", "时刻", "前K", "题材及分数", "三版可比"]
            + [v + "至收盘涨幅(%)" for v in VERSIONS]
            + [v + "名单及涨幅(%)" for v in VERSIONS]
        )
        for day in days:
            themes = " / ".join(f"{name} {score}" for name, score in day["题材"])
            for n, entry in day["节点"].items():
                for k in SIZES:
                    r = entry["表现"][str(k)]
                    labels = [
                        " / ".join(
                            f"{c} {name} {x} {theme} {role}".strip() for c, name, x, theme, role in group[:k]
                        )
                        for group in entry["名单"]
                    ]
                    w.writerow(
                        [
                            day["交易日"],
                            n[:2] + ":" + n[2:],
                            k,
                            themes,
                            "是" if r else "否",
                            *(r or [""] * 3),
                            *labels,
                        ]
                    )


def run():
    stocks = {d: load_day(d) for d in DAYS[1:]}
    last = next_quotes()
    allstats = {}
    days = []
    for mode in ("五分", "分时"):
        records = {n: [] for n in NODES}
        for i, d in enumerate(DAYS[1:], 1):
            following = stocks[DAYS[i + 1]] if i + 1 < len(DAYS) else last
            old = replay(d, stocks[d], following, mode, save=False)
            new = replay(d, stocks[d], following, mode, source=V3)
            for n in NODES:
                if mode == "五分":
                    baseline = read(BASE / "选股研究" / d / (n + "-对照.json"))
                    if any(baseline[k] != old[n][k] for k in ("名单", "逐股")):
                        raise ValueError("基准漂移 " + d + n)
                records[n].append((old[n], new[n]))
            if mode == "五分":
                days.append(daily(d, old, new, read(V3 / "选股研究" / d / "候选.json")))
        allstats[mode] = summarize(records)
        print(mode, allstats[mode]["节点"]["0945"]["3"])
    export(days)
    write(V3 / "三版汇总.json", allstats)


if __name__ == "__main__":
    run()
