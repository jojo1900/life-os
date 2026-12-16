"""独立重算逐日配对，导出四节点排名及 09:45 对照可审计清单。"""

import csv
from statistics import mean, median

from 历史采集 import BASE, DAYS, read, write
from 跟踪统计 import METHODS
from 选股建池 import NODES


def avg(r, group):
    if len(group) < 3 or any(c not in r["逐股"] for c in group[:3]):
        return None
    return mean(r["逐股"][c]["节点后涨幅"] for c in group[:3])


def fmt(x):
    return "" if x is None else round(x, 5)


def export():
    path = BASE / "选股研究"
    summary = read(BASE / "五分汇总.json")
    details = []
    daily = []
    audit = []
    coverage = []
    for day in DAYS[1:]:
        folder = path / day
        plan = read(folder / "候选.json")
        names = {s["代码"]: s["名称"] for s in plan["候选"]}
        for n in NODES:
            r = read(folder / (n + "-对照.json"))
            report = read(folder / (n + "-排名.json"))
            assert r["方式"] == "历史回放" and report["节点"] == n and report["交易日"] == day
            for record in report["排名"]:
                c = record["代码"]
                obs = r["逐股"][c]
                details.append(
                    [
                        day,
                        n,
                        c,
                        names[c],
                        record["池"],
                        plan["旧版"].index(c) + 1 if c in plan["旧版"] else "",
                        record["排名"],
                        record["强度"],
                        record["有效权重"],
                        record["价格"],
                        obs["节点后涨幅"],
                        obs["节点后最大下行"],
                        obs["收涨5%"],
                        obs.get("节点已涨停", ""),
                        obs.get("收盘涨停", ""),
                        obs.get("炸板", ""),
                        obs.get("次开溢价", ""),
                        obs.get("次高溢价", ""),
                        obs.get("模拟状态", ""),
                    ]
                )
            coverage.append([day, n, len(names), len(report["排名"]), report["缺失"]])
        r = read(folder / "0945-对照.json")
        groups = [r["名单"][k] for k in METHODS] + [r["仅旧池重排"], r["扩池用旧法"]]
        a, d, common, b, pure, c = [avg(r, x) for x in groups]
        same = b - common if b is not None and common is not None and r["共同比较数"] > 3 else None
        full = d - a if d is not None and a is not None else None
        assert (same is not None) == ("3" in r["同池配对"])
        assert (full is not None) == ("3" in r["全池配对"])
        audit.append(
            dict(日期=day, A=a, B=pure, C=c, D=d, 同池差=same, 全池差=full, 旧序一致=groups[0] == groups[5])
        )
        picks = ["、".join(names[x] for x in g[:3]) for g in groups]
        daily.append(
            [
                day,
                len(groups[0]),
                len(groups[1]),
                picks[0],
                fmt(a),
                picks[1],
                fmt(d),
                fmt(full),
                picks[3],
                fmt(b),
                fmt(same),
                picks[4],
                fmt(pure),
                picks[5],
                fmt(c),
            ]
        )
    for key, title, rows in [
        (
            "四节点逐股",
            "交易日 节点 代码 名称 池 旧排名 新排名 强度 有效权重 节点价 节点至收盘% 节点后最大下行% 收涨至少5% 节点已涨停 收盘涨停 炸板 次开溢价% 次高溢价% 模拟状态",
            details,
        ),
        (
            "0945逐日",
            "交易日 旧池数 新有效数 旧前三 旧涨幅% 新前三 新涨幅% 全池差百分点 同池新序前三 同池新序涨幅% 同池差百分点 纯旧池新排序 纯旧池新排序涨幅% 扩池旧规则 扩池旧规则涨幅%",
            daily,
        ),
    ]:
        with (BASE / (key + ".csv")).open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f)
            w.writerow(title.split())
            w.writerows(rows)
    write(BASE / "节点覆盖.json", coverage)
    write(BASE / "独立复核.json", audit)
    for field, key in [("全池配对", "全池差"), ("同池配对", "同池差")]:
        diffs = [x[key] for x in audit if x[key] is not None]
        t = summary["节点"]["0945"][field]["3"]
        assert abs(mean(diffs) - t["平均差百分点"]) < 0.000051
        assert t["有效天数"] == len(diffs)
        print(
            key,
            len(diffs),
            mean(diffs),
            median(diffs),
            "逐次去一天的范围",
            min((sum(diffs) - x) / (len(diffs) - 1) for x in diffs),
            max((sum(diffs) - x) / (len(diffs) - 1) for x in diffs),
        )
    keep = [row for row in audit if row["全池差"] is not None]
    print("A B C D", [mean(row[k] for row in keep) for k in "ABCD"])
    print(
        "旧法一致",
        sum(row["旧序一致"] for row in audit),
        "候选/可评",
        sum(r[2] for r in coverage) // 4,
        sum(r[3] for r in coverage) // 4,
    )
    print("缺口", [r for r in coverage if r[4]])
    print("各节点", [(n, summary["节点"][n]["全池配对"]["3"]) for n in NODES])


if __name__ == "__main__":
    export()
