"""冻结对照口径。只评价选股，观察节点价格不是成交价。"""

from __future__ import annotations
from statistics import mean
from 选股建池 import NODES, read, number
from 选股对照 import evaluate, aggregate
from 选股重排 import series

METHODS = ("旧版", "新版", "同池旧序", "同池新序")


def paired(plan, result, tape, labels):
    d = evaluate(plan, result, tape, labels)
    node = result["节点"]
    seen = {r["代码"]: number(r["价格"]) for r in result["排名"]}
    ranked = list(seen)
    old = plan["旧版"]
    # 已封存节点为唯一排序来源。共同样本同时要求两种方法可见、节点有报价、收盘有价。
    obs = {}
    for code in set(old + ranked):
        if code in d["缺分钟收盘"]:
            continue
        q = tape["行情"][code]
        ticks = series(q, "1500")
        ref = "0930" if node == "0925" else node
        if code not in seen and ref not in ticks:
            continue
        p = seen[code] if code in seen else ticks[ref][0]
        final = ticks["1500"][0]
        low = min([p] + [v[0] for t, v in ticks.items() if t > ref])
        obs[code] = {
            "节点后涨幅": round(100 * (final / p - 1), 5),
            "收涨5%": final >= number(q["昨收"]) * 1.05 - 1e-8,
            "节点后最大下行": round(100 * (low / p - 1), 5),
        }
    common = set(old) & set(ranked) & set(obs)
    groups = [old, ranked, [c for c in old if c in common], [c for c in ranked if c in common]]
    d["名单"] = dict(zip(METHODS, groups))
    d["逐股"] = obs
    d["共同比较数"] = len(common)
    d["缺节点行情"] = result["缺失"]
    d["环境"] = result["环境"]
    d["同池配对"] = {}
    d["全池配对"] = {}
    for size in (1, 3, 5):
        # 两套各自选出的前 K 名必须都有现场节点价和收盘价，缺一只也不按后排递补。
        picks = set(old[:size] + ranked[:size])
        if min(len(old), len(ranked)) >= size and picks <= seen.keys() and picks <= obs.keys():
            d["全池配对"][str(size)] = {
                method: {"节点后涨幅": mean(obs[c]["节点后涨幅"] for c in d["名单"][method][:size])}
                for method in METHODS[:2]
            }
        # 同池不超过 K 只时，两边必选完全相同的标的，不能证明重排有效。
        if len(common) <= size:
            continue
        detail = {}
        for method in METHODS[2:]:
            picks = d["名单"][method][:size]
            detail[method] = {k: mean(obs[c][k] for c in picks) for k in next(iter(obs.values()))}
        d["同池配对"][str(size)] = detail
    return d


def pct(num):
    return "—" if num is None else f"{num:.2f}%"


def ratio_fmt(r):
    return "—" if not r["样本"] else f'{100*r["比例"]:.1f}% ({r["命中"]}/{r["样本"]})'


def compare(samples, k, field="同池配对"):
    before, after = METHODS[2:] if field == "同池配对" else METHODS[:2]
    pairs = [d[field][str(k)] for d in samples if str(k) in d[field]]
    if not pairs:
        return {"有效天数": 0}
    diffs = [p[after]["节点后涨幅"] - p[before]["节点后涨幅"] for p in pairs]
    return {
        "有效天数": len(diffs),
        "新胜": sum(v > 1e-8 for v in diffs),
        "旧胜": sum(v < -1e-8 for v in diffs),
        "平均差百分点": round(mean(diffs), 4),
        **{
            name: {metric: round(mean(p[name][metric] for p in pairs), 5) for metric in pairs[0][name]}
            for name in (before, after)
        },
    }


def rollup(root, elapsed):
    records = {n: [] for n in NODES}
    gaps = {}
    for day in elapsed:
        folder = root / "选股研究" / day
        missing = []
        for n in NODES:
            path = folder / f"{n}-对照.json"
            if not path.exists():
                missing.append(n)
                continue
            rec = read(path)
            if rec["交易日"] != day or rec["节点"] != n:
                raise ValueError(f"对照日期或节点不符 {path}")
            if rec["方式"] != "现场":
                missing.append(n + "回补")
                continue
            records[n].append(rec)
            if rec["缺节点行情"] or rec["缺分钟收盘"]:
                missing.append(n + "部分缺股")
        if missing:
            gaps[day] = missing
    stats = aggregate([r for group in records.values() for r in group])
    lines = [
        "# 新旧选股方法跟踪",
        "",
        f"已到收盘的计划交易日 {len(elapsed)}/20，四个节点及个股数据齐全 {len(elapsed)-len(gaps)} 天。",
        "",
        "## 同一批股票换顺序后，表现有何变化？",
        "",
        "主指标为 09:45 同池前 3 名从该节点到收盘的平均涨幅差。正值代表新版领先。每天等权，其他节点与前 1、前 5 名用于交叉核对。",
        "起点采用现场封存价，09:25 采用竞价开盘价。最深下行取各股节点后最低分钟收盘价相对节点价的跌幅，再等权平均。只衡量排名，不假设排队成交，也不计作账户收益。",
        "",
        "|节点|前几名|有效日|旧序平均|新序平均|差值（百分点）|新胜 / 旧胜 / 平|旧序最深下行均值|新序最深下行均值|",
        "|---|---:|---:|---:|---:|---:|---|---:|---:|",
    ]
    paired_stats = {}
    for n, group in records.items():
        paired_stats[n] = {}
        for k in (1, 3, 5):
            r = compare(group, k)
            paired_stats[n][str(k)] = r
            size = r["有效天数"]
            if not size:
                lines.append(f"|{n}|{k}|0|—|—|—|—|—|—|")
                continue
            a, b = r["同池旧序"], r["同池新序"]
            lines.append(
                f'|{n}|{k}|{size}|{pct(a["节点后涨幅"])}|{pct(b["节点后涨幅"])}|{r["平均差百分点"]:+.3f}|'
                f'{r["新胜"]} / {r["旧胜"]} / {size-r["新胜"]-r["旧胜"]}|{pct(a["节点后最大下行"])}|{pct(b["节点后最大下行"])}|'
            )
    lines += [
        "",
        "共同可比较股票不超过 K 只时，前 K 名没有选股差异，该日不计入对应比较。缺失与事后回补不冒充现场信号。",
        "",
        "## 扩充候选范围后的结果",
        "",
        "两套方法各取原名单前 3 名，全部具有现场报价及收盘价才计入，不递补。",
        "",
        "|节点|有效日|旧版平均|新版平均|差值（百分点）|新胜 / 旧胜 / 平|",
        "|---|---:|---:|---:|---:|---|",
    ]
    full = {}
    for n, group in records.items():
        full[n] = {str(k): compare(group, k, "全池配对") for k in (1, 3, 5)}
        r = full[n]["3"]
        size = r["有效天数"]
        if not size:
            lines.append(f"|{n}|0|—|—|—|—|")
            continue
        lines.append(
            f'|{n}|{size}|{pct(r["旧版"]["节点后涨幅"])}|{pct(r["新版"]["节点后涨幅"])}|'
            f'{r["平均差百分点"]:+.3f}|{r["新胜"]} / {r["旧胜"]} / {size-r["新胜"]-r["旧胜"]}|'
        )
    lines += [
        "",
        "下表按个股合并分母。旧版为原梯队脚本的至多六只候选，新版为五池全体。强势指收盘较昨收上涨至少 5%。炸板率仅在前五中触板的个股里计算。",
        "",
        "|节点|现场日|方法|前 3 强势率|前 5 强势率|前 5 炸板率|晋级覆盖|弱转强识别|",
        "|---|---:|---|---|---|---|---|---|",
    ]
    for n, report in stats.items():
        nums = report["统计"]
        for key in METHODS[:2]:
            values = [
                ratio_fmt(nums[key + "·" + m])
                for m in ("Top3强势率", "Top5强势率", "前五炸板率", "晋级覆盖率")
            ]
            values.append(ratio_fmt(nums["全池·弱转强识别率"]) if key == "新版" else "—")
            lines.append(f'|{n}|{report["交易日数"]}|{key}|' + "|".join(values) + "|")
    lines += ["", "## 数据缺口", ""] + (
        [f'- {d}　{", ".join(nodes)}' for d, nodes in gaps.items()] or ["无已知节点缺口。"]
    )
    lines += [
        "",
        "各日的行情、排名、环境和对照明细分别保存在选股研究目录。未接入真实账户，不推断 T+1 成交或交易成本。",
    ]
    return dict(交易日=elapsed, 缺口=gaps, 同池配对=paired_stats, 全池配对=full, 统计=stats), "\n".join(
        lines
    ) + "\n"
