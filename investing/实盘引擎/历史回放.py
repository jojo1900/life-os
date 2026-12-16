"""历史回放使用独立目录，不进入未来的现场统计。"""

from collections import Counter
from statistics import mean

from 历史建池 import limits, load_day
from 历史采集 import BASE, DAYS, RAW, read, write
from 跟踪统计 import compare, paired
from 选股对照 import aggregate, closing_labels
from 选股建池 import NODES, eligible
from 选股重排 import rank


def hhmm(i):
    minutes = 570 + i if i <= 120 else 780 + i - 120
    return f"{minutes//60:02d}{minutes%60:02d}"


def convert(d, c, stock, mode, raw_root=RAW):
    raw = read(raw_root / d / "通达信" / (c + ".json"))
    bars = read(raw_root / d / "五分" / (c + ".json"))
    if (raw["day"], raw["code"]) != (d, c) or len(raw["tape"]) != 240 or len(bars) != 48:
        raise ValueError(f"日期代码或分钟数不符 {d} {c}")
    if not stock:
        if raw["bid"] or any(float(b[7]) for b in bars) or any(v for _, v in raw["tape"]):
            raise ValueError("无日线但存在成交")
        return None, None
    opening = stock["o"] / 100
    prev = stock["p"] / 100
    end = stock["k"] / 100
    if raw["tape"][-1][0] != end or float(bars[-1][6]) != end or float(bars[0][3]) != opening:
        raise ValueError(f"{d} {c} 开收盘不一致")
    bid = raw["bid"]
    if len(bid) != 1 or bid[0]["time"] != "09:25" or bid[0]["price"] != opening or bid[0]["vol"] <= 0:
        raise ValueError(f"{d} {c} 竞价冲突")
    lots = bid[0]["vol"] * 100
    b = {"昨收": prev, "分钟": [["0925", opening, lots, round(lots * opening, 2)]]}
    ticks = [["0930", opening, 0, 0]]
    volume = amount = 0
    for j, bar in enumerate(bars):
        if bar[0] != d or bar[1][:12] != d.replace("-", "") + hhmm(5 * (j + 1)) or bar[2][3:] != c:
            raise ValueError("五分钟线错位")
        # 各打分节点及前五分钟的累计额和股数直接来自完整五分钟线。
        # 组内一分量仅用于判别有无成交，按通达信手数分摊组内量额，不作为成交依据。
        v, a = map(float, bar[7:9])
        part = raw["tape"][5 * j : 5 * j + 5]
        total = sum(r[1] for r in part)
        if bool(total) != bool(v):
            raise ValueError(f"{d} {c} 成交状态冲突")
        cum = 0
        for offset, (px, lots) in enumerate(part, 1):
            cum += lots
            if offset == 5 and mode == "五分":
                px = float(bar[6])
            frac = cum / total if total else 0
            ticks.append([hhmm(5 * j + offset), px, volume + v * frac, amount + a * frac])
        volume += v
        amount += a
    return b, {"昨收": prev, "分钟": ticks}


def tape(plan, stocks, mode, raw_root=RAW):
    d = plan["交易日"]
    bid = {"交易日": d, "行情": {}, "错误": {}}
    tape = {"交易日": d, "行情": {}, "错误": {}}
    for item in plan["候选"]:
        c = item["代码"]
        b, t = convert(d, c, stocks.get(c), mode, raw_root)
        if b is None:
            tape["错误"][c] = bid["错误"][c] = "全天无成交"
        else:
            bid["行情"][c] = b
            tape["行情"][c] = t
    return bid, tape


def pct(x, y):
    return (x / y - 1) * 100


def next_data(stock, following):
    if not following or not following.get("o") or following["p"] != stock["k"]:
        return {}
    cp = stock["k"]
    return {
        "次开溢价": pct(following["o"], cp),
        "次高溢价": pct(following["h"], cp) if following.get("h") else None,
    }


def scenario(r, q, s, nextrow):
    # 统一流动性测试。仅为固定成本下的观察情景，不是原战法买点或账户许可。
    c = r["代码"]
    up, dn = limits(c, s["p"])
    mark = q["分钟"][16]
    assert mark[0] == "0946"
    px = round(mark[1] * 100)
    if r["池"] == "D" or r["标记"] != "候选":
        return "仅观察", 0
    if r["全程同价"] or px >= up or px <= dn or mark[2] <= q["分钟"][15][2]:
        return "价格或流动性受限", 0
    if not nextrow or not nextrow.get("o") or nextrow["p"] != s["k"]:
        return "次日缺失或除权", None
    if nextrow["o"] <= limits(c, nextrow["p"])[1]:
        return "次日开盘跌停", None
    return "可估算", pct(nextrow["o"], px) - 0.15


def labels_at_close(stocks, plan, original):
    # 日终业绩用当日真实触板及收盘价判定。建池仍保留昨晚各来源的封板/炸板标记。
    sealed = {}
    broken = {}
    for c, s in stocks.items():
        if s["i"] <= 5 or s["st"] or not eligible(c, s["n"]):
            continue
        up, _ = limits(c, s["p"])
        if s["k"] == up:
            sealed[c] = original[0].get(c, {"lbc": plan["昨日连板梯队"].get(c, 0) + 1})
        elif s["h"] == up and s["k"] < up:
            broken[c] = {"c": c}
    return sealed, broken


def replay(d, stocks, following, mode, *, source=BASE, save=True):
    folder = source / "选股研究" / d
    plan = read(folder / "候选.json")
    if plan["交易日"] != d or plan["前交易日"] != DAYS[DAYS.index(d) - 1]:
        raise ValueError("候选错日")
    bid, full = tape(plan, stocks, mode, source / "原始")
    vendor = closing_labels(BASE / "复盘", d)
    labels = labels_at_close(stocks, plan, vendor)
    previous = None
    comparisons = {}
    for n in NODES:
        # 切片后才交给排名程序，收盘价和次日标签只进入评估。
        current = (
            bid
            if n == "0925"
            else {
                **full,
                "行情": {
                    c: {"昨收": q["昨收"], "分钟": [tick for tick in q["分钟"] if tick[0] <= n]}
                    for c, q in full["行情"].items()
                },
            }
        )
        result = rank(plan, current, n, auction_tape=bid if n != "0925" else None, previous=previous)
        previous = result
        cmp = paired(plan, result, full, labels)
        cmp["方式"] = "历史回放"
        cmp["价格口径"] = mode
        if n == "0945":
            # 补充纯旧池重排，区别于按前瞻实验定义、保留全池同伴的同池比较。
            only = {**plan, "候选": [s for s in plan["候选"] if s["代码"] in plan["旧版"]]}
            cmp["仅旧池重排"] = (
                [r["代码"] for r in rank(only, current, n, auction_tape=bid)["排名"]] if only["候选"] else []
            )
            cmp["扩池用旧法"] = plan["扩池用旧法"]
            for r in result["排名"]:
                c = r["代码"]
                s = stocks[c]
                extra = cmp["逐股"][c]
                msg, net = scenario(r, full["行情"][c], s, following.get(c))
                mark = net
                if msg == "次日开盘跌停":
                    mark = pct(following[c]["o"] / 100, full["行情"][c]["分钟"][16][1]) - 0.15
                extra.update(
                    次日开盘估值=mark,
                    供应商封板=c in vendor[0],
                    供应商炸板=c in vendor[1],
                    名称=r["名称"],
                    池=r["池"],
                    节点价=r["价格"],
                    收盘=s["k"] / 100,
                    节点已涨停=round(r["价格"] * 100) == limits(c, s["p"])[0],
                    收盘涨停=c in labels[0],
                    炸板=c in labels[1],
                    一字=s["h"] == s["l"] and c in labels[0],
                    模拟状态=msg,
                    模拟净涨幅=net,
                    **next_data(s, following.get(c)),
                )
        if plan.get("版本"):
            cmp["版本"] = result["版本"] = plan["版本"]
        if save and mode == "五分":
            write(folder / (n + "-排名.json"), result)
            write(folder / (n + "-对照.json"), cmp)
        comparisons[n] = cmp
    return comparisons


def avg_open(slots):
    values = [x["节点后涨幅"] for x in slots if not x["节点已涨停"]]
    return mean(values) if values else None


def details(rows, method):
    slots = [r["逐股"][c] for r in rows for c in r["名单"][method][:3]]

    def avg(key):
        values = [x[key] for x in slots if x.get(key) is not None]
        return dict(样本=len(values), 均值=mean(values) if values else None)

    return {
        "股票数": len(slots),
        "节点已涨停": sum(x["节点已涨停"] for x in slots),
        "节点已板且收板": sum(x["节点已涨停"] and x["收盘涨停"] for x in slots),
        "节点未板且收板": sum(not x["节点已涨停"] and x["收盘涨停"] for x in slots),
        "未板涨幅": avg_open(slots),
        "封板": sum(x["收盘涨停"] for x in slots),
        "炸板": sum(x["炸板"] for x in slots),
        "强势": sum(x["收涨5%"] for x in slots),
        "一字": sum(x["一字"] for x in slots),
        "模拟状态": dict(Counter(x["模拟状态"] for x in slots)),
        **{k: avg(k) for k in ("节点后最大下行", "次开溢价", "次高溢价")},
    }


def summarize(records):
    stats = {
        n: {f: {str(k): compare(recs, k, f) for k in (1, 3, 5)} for f in ("同池配对", "全池配对")}
        for n, recs in records.items()
    }
    main = records["0945"]
    eligible = [r for r in main if "3" in r["全池配对"]]
    methods = ("旧版", "新版")
    sims = []
    marks = []
    for r in eligible:
        values = [[r["逐股"][c]["次日开盘估值"] for c in r["名单"][m][:3]] for m in methods]
        if all(x is not None for group in values for x in group):
            marks.append([r["交易日"], *map(mean, values)])
        nets = [[r["逐股"][c]["模拟净涨幅"] for c in r["名单"][m][:3]] for m in methods]
        if all(x is not None for group in nets for x in group):
            sims.append([r["交易日"], *map(mean, nets)])
    return {
        "节点": stats,
        "汇总": aggregate([v for rows in records.values() for v in rows]),
        "全池前三": {m: details(eligible, m) for m in methods},
        "模拟": sims,
        "估值": marks,
    }


def run():
    stats = {m: {n: [] for n in NODES} for m in ("五分", "分时")}
    last = read(RAW / "次日开盘.json")
    nxt = {
        c: {"o": round(x["开盘"] * 100), "p": round(x["昨收"] * 100)}
        for c, x in last.items()
        if x["日期"] == "2026-12-16"
    }
    stocks = {d: load_day(d) for d in DAYS[1:]}
    for i, d in enumerate(DAYS[1:], 1):
        following = stocks[DAYS[i + 1]] if i < 20 else nxt
        for mode in stats:
            for n, row in replay(d, stocks[d], following, mode).items():
                stats[mode][n].append(row)
    for mode, s in stats.items():
        summary = summarize(s)
        write(BASE / f"{mode}汇总.json", summary)
        print(mode, summary["节点"]["0945"]["同池配对"]["3"], summary["节点"]["0945"]["全池配对"]["3"])
        print(summary["全池前三"])
        print("模拟", len(summary["模拟"]), [mean(col) for col in list(zip(*summary["模拟"]))[1:]])


if __name__ == "__main__":
    run()
