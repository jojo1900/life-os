"""按日、按节点评估已封存的排序。收盘标签和事后成交仅在本模块内可见。"""

from __future__ import annotations

import datetime as dt
from collections import defaultdict
from statistics import mean

from 选股建池 import checked_pool, number
from 选股重排 import series


def closing_labels(folder, day):
    base = folder / "涨停股池" / day
    return [{r["c"]: r for r in checked_pool(base / f"getTopic{k}Pool.json", day)} for k in ("ZT", "ZB")]


def ratio(n, d):
    return {"命中": n, "样本": d, "比例": round(n / d, 4) if d else None}


def evaluate(plan, result, tape, labels, signals=None):
    """旧版只做梯队，故额外给出同一梯队内 V2 的重排比较。"""
    day, node = plan["交易日"], result["节点"]
    if result["交易日"] != day or tape["交易日"] != day:
        raise ValueError("对照日期不符")
    up, broken = labels
    if up.keys() & broken.keys():
        raise ValueError("封板与炸板池存在冲突")
    ladder = plan["昨日连板梯队"]
    promoted = {c for c, r in up.items() if c in ladder and r["lbc"] > ladder[c]}
    rows = {s["代码"]: s for s in result["排名"]}
    reference = {s["代码"] for s in plan["候选"]}
    old = plan["旧版"]
    # 收盘收益用于衡量选股标签，不能当作入场后的回报。
    close = {}
    for c in reference.union(old):
        raw = tape["行情"].get(c)
        if not raw:
            continue
        try:
            p = series(raw, "1500")["1500"][0]
            close[c] = round((p / number(raw["昨收"]) - 1) * 100, 4)
        except (KeyError, TypeError, IndexError, ValueError):
            continue

    if not close:
        raise ValueError("无有效收盘样本，不能计算日终表现")

    def measure(codes):
        out = {}
        for size in [3, 5]:
            selected = codes[:size]
            known = [c for c in selected if c in close]
            out[f"Top{size}强势率"] = ratio(sum(close[c] >= 5 for c in known), len(known))
            out[f"Top{size}缺收盘"] = [c for c in selected if c not in close]
        leaders = set(codes[:5])
        out["前五炸板率"] = ratio(len(leaders & broken.keys()), len(leaders & (up.keys() | broken.keys())))
        out["晋级覆盖率"] = ratio(len(set(codes) & promoted), len(promoted))
        return out

    common = [c for c in old if c in rows]
    metrics = {
        "旧版": measure(old),
        "新版": measure(list(rows)),
        "同池旧序": measure(common),
        "同池新序": measure([c for c in rows if c in old]),
    }
    recover = {c for c in rows if c in close and rows[c]["开幅"] < 0 and close[c] >= 5}
    strong = {c for c, r in rows.items() if r["表现"] == "弱转强" and c in close}
    summary = {
        "交易日": day,
        "节点": node,
        "对比": metrics,
        "晋级样本": sorted(promoted),
        "观察池晋级覆盖率": ratio(len(reference & promoted), len(promoted)),
        "弱转强识别率": ratio(len(strong & recover), len(recover)),
        "弱转强命中率": ratio(len(strong & recover), len(strong)),
        "买点复核": [],
        "缺分钟收盘": sorted(reference.union(old) - close.keys()),
    }
    if signals is None:
        return summary
    if signals["交易日"] != day or signals["节点"] != node:
        raise ValueError("买点复核日期或节点不符")
    seen = set()
    for signal in signals["信号"]:
        c = signal["代码"]
        if c in seen or c not in rows or not signal.get("战法") or not signal.get("依据"):
            raise ValueError("买点须来自当时排名，注明战法和依据且每股仅一次")
        seen.add(c)
        scope = rows[c]["交易许可"]
        rec = dict(
            代码=c,
            战法=signal["战法"],
            依据=signal["依据"],
            交易许可=scope,
            被拦截=scope == "禁止新增" or result["环境"] == "禁止新增",
            最大上行=None,
            最大不利变动=None,
            最大回撤=None,
            T1净收益=None,
        )
        summary["买点复核"].append(rec)
        if c not in close:
            continue
        ticks = series(tape["行情"][c], "1500")
        reference_time = "0930" if node == "0925" and "0925" not in ticks else node
        if reference_time not in ticks or ticks[reference_time][0] != rows[c]["价格"]:
            raise ValueError("信号基准价与分钟数据不一致")
        px = ticks[reference_time][0]
        path = [p for t, (p, _, _) in ticks.items() if t >= node]
        peak = px
        dd = 0
        for p in path:
            peak = max(p, peak)
            dd = min(dd, p / peak - 1)
        rec.update(
            最大上行=round((max(path) / px - 1) * 100, 3),
            最大不利变动=round((min(path) / px - 1) * 100, 3),
            最大回撤=round(dd * 100, 3),
        )
        fill = signal.get("模拟成交")
        if not fill:
            continue
        if (
            not scope.startswith("环境未拦截")
            or not fill.get("可成交依据")
            or fill.get("原闸门通过") is not True
            or not node < fill["入场时间"] <= "1500"
            or fill["入场时间"] not in ticks
            or fill["退出日期"] != signals.get("次交易日")
            or dt.date.fromisoformat(fill["退出日期"]) <= dt.date.fromisoformat(day)
        ):
            raise ValueError("需信号之后可成交、原闸门通过且次交易日退出，观察或拦截样本不能计收益")
        buy, sell, cost = map(number, (fill["入场价"], fill["退出价"], fill["双边总成本bp"]))
        if min(buy, sell) <= 0 or cost < 0:
            raise ValueError("模拟成交价或费率无效")
        rec["T1净收益"] = round((sell / buy - 1) * 100 - cost / 100, 3)
    return summary


def aggregate(days):
    """每个节点单列，按样本分母加权，不将同日多个节点算成多个交易日。"""
    by_node = defaultdict(list)
    seen = set()
    for d in days:
        key = (d["交易日"], d["节点"])
        if key in seen:
            raise ValueError("同日同节点的对照重复")
        seen.add(key)
        by_node[key[1]].append(d)
    out = {}
    for n, group in by_node.items():
        counts = defaultdict(lambda: [0, 0])
        signals = []
        for day in group:
            signals.extend(day["买点复核"])
            for method, stats in {**day["对比"], "全池": day}.items():
                for key, r in stats.items():
                    if isinstance(r, dict) and "样本" in r:
                        total = counts[method + "·" + key]
                        total[0] += r["命中"]
                        total[1] += r["样本"]
        stats = {k: ratio(*v) for k, v in counts.items()}
        for key in ("最大上行", "最大不利变动", "最大回撤", "T1净收益", "被拦截后最大上行"):
            values = [
                r["最大上行"] if key == "被拦截后最大上行" else r[key]
                for r in signals
                if (key != "被拦截后最大上行" or r["被拦截"])
            ]
            values = [v for v in values if v is not None]
            stats[key] = {"样本": len(values), "均值%": round(mean(values), 3) if values else None}
        out[n] = {"交易日数": len(group), "不足20日": len(group) < 20, "统计": stats}
    return out
