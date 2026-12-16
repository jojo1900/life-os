"""V3：从截至前收盘的连续三个题材快照独立建池。没有个股行情回报输入。"""

from datetime import datetime
from zoneinfo import ZoneInfo
from 题材评分 import DIMENSIONS, rank_market_themes
from 选股建池 import eligible, build

ZONE = ZoneInfo("Asia/Shanghai")


def members_at(snapshot, day):
    if snapshot["日期"] != day or not snapshot["来源"].endswith(day.replace("-", "")):
        raise ValueError(f"题材日期不一致 {day}")
    groups = {}
    for row in snapshot["板块"]:
        codes = {}
        for item in row["标的"]:
            c = item["code"]
            observed = datetime.fromtimestamp(int(item["first_limit_up_time"]), ZONE)
            if str(observed.date()) != day or not "092500" <= observed.strftime("%H%M%S") <= "150000":
                raise ValueError(f"{day} {c} 封板时间不符")
            if c in codes:
                raise ValueError("重复成员")
            codes[c] = item
        if len(codes) != row["limit_up_num"] or row["name"] in groups:
            raise ValueError("题材快照有重复或截断")
        groups[row["name"]] = {"涨幅": float(row["change"]), "成员": codes}
    return groups


def dimension_inputs(name, dates, history, proven, stats, excluded):
    """已用于其他方向的股票不再作为独立证据。未提取可靠的历史催化，留空。"""
    current = history[-1][name]
    change = current["涨幅"]
    past = [set(x.get(name, {}).get("成员", {})) - excluded for x in history[:-1]]
    previous = set.union(*past)
    levels = [int(current["成员"][c]["continue_num"] or 1) for c in proven]
    cap = max(stats[c]["a"] for c in proven) / 1e8
    elastic = sum(c.startswith(("30", "68")) for c in proven)
    n = len(proven)
    items = [
        (50 + 10 * change, f"题材当日涨跌 {change:.4f}%"),
        (
            25 * sum(bool(x) for x in past) + 50 * len(proven & previous) / n,
            f"前两日有独立成员的天数 {sum(bool(x) for x in past)}，重复封板 {len(proven&previous)}/{n}",
        ),
        (100 * cap / 30, f"最大成交额 {cap:.2f} 亿"),
        (
            15 * min(max(levels), 4) + 20 * min(len(set(levels)), 2),
            f"最高 {max(levels)} 板，层级 {len(set(levels))} 个",
        ),
        (8 * min(n, 10) + 10 * min(elastic, 2), f"独立涨停 {n} 只，其中创业板科创板 {elastic} 只"),
    ]
    dims = {
        k: dict(
            分数=min(100, max(0, v)),
            证据=why,
            日期=dates[-1],
            样本=",".join(sorted(proven)),
            缺口="只覆盖历史题材榜",
        )
        for k, (v, why) in zip(DIMENSIONS, items)
    }
    return {"题材": name, "维度": dims, "标的": sorted(proven)}


def choose_themes(dates, snapshots, stats, limit=3):
    if len(dates) != 3 or list(dates) != sorted(set(dates)) or len(snapshots) != 3:
        raise ValueError("需要依序三个交易日")
    history = [members_at(x, d) for x, d in zip(snapshots, dates)]
    seen = set()
    selected = []
    rounds = []
    for _ in range(limit):
        raw = []
        for name, group in history[-1].items():
            proven = {
                c
                for c in group["成员"]
                if c in stats and not stats[c]["st"] and stats[c]["i"] > 5 and eligible(c, stats[c]["n"])
            } - seen
            if len(proven) >= 2:
                raw.append(dimension_inputs(name, dates, history, proven, stats, seen))
        if not raw:
            break
        result = rank_market_themes({"交易日": dates[-1], "题材列表": raw})["有效题材排序"]
        if not result:
            break
        rounds.append([(r["题材"], r["综合分"], r["独立证明标的数"]) for r in result])
        # 先按竞争时的独立数决定同分顺位，再把胜出的所有成员归入该主线。
        own = next(g for g in raw if g["题材"] == result[0]["题材"])
        winner = rank_market_themes({"交易日": dates[-1], "题材列表": [own]})["有效题材排序"][0]
        winner["排名"] = len(selected) + 1
        seen.update(x["code"] for x in winner["标的"])
        selected.append(winner)
    return selected, rounds, history


def names_in_theme(theme, history, stocks, used):
    name = theme["题材"]
    group = history[-1][name]["成员"]
    leaders = {x["code"] for x in theme["标的"]}
    # 回流成员限较早两日上榜、最新题材榜未收录、前收上涨且有成交规模的同伴。
    previous = set().union(*(x.get(name, {}).get("成员", {}) for x in history[:-1]))
    today = set().union(*(set(s["成员"]) for s in history[-1].values()))
    peers = {
        c
        for c in previous - today - used
        if c in stocks
        and eligible(c, stocks[c]["n"])
        and stocks[c]["i"] > 5
        and not stocks[c]["st"]
        and stocks[c]["k"] > stocks[c]["p"]
        and stocks[c]["a"] >= 1e8
    }
    available = (leaders | peers) - used

    def height(c):
        return int(group[c]["continue_num"] or 1) if c in leaders else 0

    def amount(c):
        return stocks[c]["a"]

    def active(c):
        return stocks[c]["h"] > stocks[c]["l"]

    def first(c):
        return int(group[c]["first_limit_up_time"]) if c in leaders else 10**12

    roles = [
        ("情绪龙头", lambda c: c in leaders, lambda c: (-height(c), first(c), -amount(c))),
        ("容量核心", lambda c: True, lambda c: (-amount(c),)),
        ("换手核心", active, lambda c: (-height(c), -amount(c))),
        ("弹性标的", lambda c: c.startswith(("30", "68")), lambda c: (-amount(c),)),
        ("换手核心", active, lambda c: (c not in peers, -amount(c))),
    ]
    out = []
    for role, predicate, order in roles:
        pool = [c for c in available if predicate(c)]
        if not pool:
            continue
        c = min(pool, key=lambda code: (order(code), code))
        available.remove(c)
        item = stocks[c]
        out.append(
            {
                "代码": c,
                "题材": name,
                "角色": role,
                "题材分": theme["综合分"],
                "来源": "当日涨停" if c in leaders else "近两日同题材回流",
                "成交额": item["a"],
            }
        )
    return out


def prepare(day, dates, snapshots, stocks, root, universe):
    if dates[-1] >= day:
        raise ValueError("题材必须早于交易日")
    winners, rounds, history = choose_themes(dates, snapshots, stocks)
    requested = []
    used = set()
    for t in winners:
        for item in names_in_theme(t, history, stocks, used):
            c = item["代码"]
            s = universe.get(c)
            if item["角色"] == "容量核心":
                bucket = "C"
            elif s and (
                s.pool_type == "ZB" or (s.pool_type == "ZT" and (s.zbc >= 2 or s.seal_fund_yi < 0.4))
            ):
                bucket = "B"
            elif c.startswith(("30", "68")) or item["来源"] != "当日涨停":
                bucket = "E"
            else:
                bucket = "A"
            item.update(
                名称=s.name if s else stocks[c]["n"], 池=bucket, 依据=item["来源"] + " · " + item["角色"]
            )
            requested.append(item)
            used.add(c)
    # 只复用 V2 的开幅预期和封板质量计算。禁止将 V1 名单或 V2 自动补位带入 V3。
    if requested:
        cfg = {"交易日": day, "前交易日": dates[-1], "候选": requested}
        seeded = build(day, cfg, root)
        items = [s for s in seeded["候选"] if s["代码"] in used]
        for item in items:
            item["昨成交亿"] = (
                stocks[item["代码"]]["a"] / 1e8 if item["昨成交亿"] is None else item["昨成交亿"]
            )
        if [s["代码"] for s in items] != [s["代码"] for s in requested]:
            raise ValueError("名单混入池外标的")
    else:
        items = []
    return dict(
        交易日=day,
        前交易日=dates[-1],
        证据日期=dates,
        题材=winners,
        每轮评分=rounds,
        候选=items,
        版本="V3",
        旧版=[],
        扩池用旧法=[],
        昨日连板梯队={s.code: s.lbc for s in universe.values() if s.pool_type == "ZT"},
    )
