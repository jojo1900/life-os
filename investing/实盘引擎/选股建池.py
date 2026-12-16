"""把昨日股池、今日预案和可选题材评分合并为只读的盘前候选快照。"""

from __future__ import annotations

import datetime as dt
import json
import math
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "研究" / "策略蒸馏" / "定量脚本"))
from 数据加载器 import load_merged_snapshots  # noqa: E402
from 选股器_卡位擒龙与创业板9431 import relay_baseline  # noqa: E402

POOLS = dict(A="强者恒强", B="弱转强", C="容量核心", D="超跌修复", E="新题材发现")
ROLES = ("情绪龙头", "容量核心", "换手核心", "弹性标的")
EXPECT = {"A": [1, 4], "B": [-3, 1], "C": [-1, 2], "D": [-5, 0], "E": [-1, 3]}
NODES = {"0925": 10, "0935": 5, "0945": 3, "1015": 3}


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def number(v):
    if isinstance(v, bool) or not math.isfinite(float(v)):
        raise ValueError(f"非法数值 {v}")
    return float(v)


def symbol(code):
    if not re.fullmatch(r"[036][0-9]{5}", code):
        raise ValueError(f"需要沪深六位股票代码 {code}")
    return ("sh" if code[0] == "6" else "sz") + code


def daily_config(rt, day, path=None):
    """按日读取独立选股文件或当日预案参数。绝不猜测自然语言里的标的角色。"""
    default = rt.plan_dir / f"{day}.json"
    plan = read(default) if default.exists() else {}
    side = rt.plan_dir / f"{day}-选股.json"
    if path or side.exists():
        source = Path(path or side)
        if source.suffix == ".md":
            blocks = re.findall(
                r"^```json 选股\s*$(.*?)^```\s*$", source.read_text(encoding="utf8"), re.M | re.S
            )
            if len(blocks) != 1:
                raise ValueError("Markdown 预案需唯一的 json 选股 代码块")
            cfg = json.loads(blocks[0])
        else:
            cfg = read(source)
        if cfg.get("交易日") != day:
            raise ValueError("选股预案交易日不匹配")
    else:
        cfg = dict(plan.get("选股") or {})
        if cfg.get("交易日", day) != day:
            raise ValueError("选股预案交易日不匹配")
    cfg.setdefault("前交易日", (plan.get("参考_昨日") or {}).get("日期"))
    return cfg


def checked_pool(path, day):
    raw = read(path)
    d = raw.get("data") or {}
    rows = d.get("pool")
    if (
        raw.get("rc", 0) != 0
        or str(d.get("qdate")) != day.replace("-", "")
        or not isinstance(rows, list)
        or str(len(rows)) != str(d.get("tc"))
        or len({x["c"] for x in rows}) != len(rows)
    ):
        raise ValueError(f"股池日期、总数或去重校验失败 {path}")
    return rows


def source_data(root, prev):
    folder = root / "涨停股池" / prev
    zt, zb, down = [folder / f"getTopic{x}Pool.json" for x in ("ZT", "ZB", "DT")]
    gain = root / "涨幅筛选" / prev / "行情原始数据.json"
    notes = []
    checked_pool(zt, prev)
    if zb.exists():
        checked_pool(zb, prev)
    else:
        notes.append("未提供炸板池")
    if gain.exists():
        if read(gain).get("date") != prev:
            raise ValueError("涨幅筛选日期不符")
    else:
        notes.append("未提供涨幅筛选")
    rows = load_merged_snapshots(zt, zb, gain)
    if down.exists():
        losers = [(r["c"], r["n"], r["amount"] / 1e8, r.get("hybk")) for r in checked_pool(down, prev)]
    elif (folder / "astra-收盘核验.json").exists():
        audit = read(folder / "astra-收盘核验.json")
        if audit["交易日"] != prev:
            raise ValueError("收盘核验日期不符")
        losers = [(r[0], r[1], r[3], None) for r in audit["跌停"]]
        notes.append("跌停取自收盘核验，旧版对照仍按原始涨停池分类")
    else:
        losers = []
        notes.append("未提供跌停池，D 仅使用预案")
    return rows, losers, notes


def eligible(code, name):
    return (
        bool(re.fullmatch(r"[036][0-9]{5}", code))
        and bool(name.strip())
        and "ST" not in name.upper()
        and not name.startswith(("N", "C", "退"))
    )


def theme_map(report, day):
    if report is None:
        return {}
    market = report.get("market", report)
    if market["交易日"] != day:
        raise ValueError("题材评分交易日不符")
    result = {}
    for group in market["有效题材排序"]:
        for dim in group.get("维度明细", {}).values():
            if dim.get("date") and dt.date.fromisoformat(dim["date"]) > dt.date.fromisoformat(day):
                raise ValueError("题材评分含未来证据")
        for member in group["标的"]:
            if not member.get("counts_as_independent_proof"):
                continue
            code = member["code"]
            if code in result:
                raise ValueError(f"{code} 存在多个主归属")
            result[code] = (group["题材"], group["综合分"], member["role"])
    return result


def build(day, cfg, root, report=None):
    prev = cfg.get("前交易日")
    if cfg.get("交易日", day) != day:
        raise ValueError("建池日期不一致")
    if not prev or dt.date.fromisoformat(prev) >= dt.date.fromisoformat(day):
        raise ValueError("请提供早于交易日的前交易日，不能猜测节假日")
    rows, losers, notes = source_data(root, prev)
    themes = theme_map(report, day)
    base = relay_baseline(rows)[-1][:6]
    by_code = {s.code: s for s in rows if eligible(s.code, s.name)}
    down = {c: (n, v, sector) for c, n, v, sector in losers if eligible(c, n)}
    zt = [s for s in by_code.values() if s.pool_type == "ZT"]
    other = [s for s in by_code.values() if s.pool_type != "ZT"]
    pools = {
        "A": sorted((s for s in zt if s.zbc <= 1), key=lambda s: (-s.lbc, s.zbc, -s.seal_fund_yi)),
        "B": sorted(
            (
                s
                for s in rows
                if s.code in by_code
                and (s.pool_type == "ZB" or (s.pool_type == "ZT" and (s.zbc >= 2 or s.seal_fund_yi < 0.4)))
            ),
            key=lambda s: (-s.lbc, -s.zt_count, -s.amount_yi),
        ),
        "C": sorted(by_code.values(), key=lambda s: -s.amount_yi),
        "E": sorted((s for s in other if s.pool_type == "GAIN5"), key=lambda s: -s.change_pct),
    }
    seeds = {k: [s.code for s in v] for k, v in pools.items()}
    seeds["D"] = sorted(down, key=lambda c: -down[c][1])
    selected = {}
    counts = dict.fromkeys(POOLS, 0)

    def add(code, pool, item):
        if code in selected or pool not in POOLS:
            raise ValueError(f"重复代码或未知候选池 {code} {pool}")
        s = by_code.get(code)
        n, amt, industry = down.get(code, ("", None, None))
        name = s.name if s else n or item.get("名称", "")
        if not eligible(code, name):
            raise ValueError(f"不合规或无名称的预案标的 {code}")
        if item.get("名称") and name != item["名称"]:
            raise ValueError(f"代码与名称不匹配 {code} {name}")
        t, score, kind = themes.get(code, (None, None, None))
        if t and item.get("题材", t) != t:
            raise ValueError(f"{code} 与题材评分主归属不一致")
        sector = t or item.get("题材") or (s.industry if s else industry) or "待归属"
        role = item.get("角色") or (
            "容量核心"
            if pool == "C"
            else "弹性标的"
            if code.startswith(("30", "68"))
            else "换手核心"
            if pool == "B"
            else "情绪龙头"
        )
        if role not in ROLES:
            raise ValueError(f"未知角色 {role}")
        if item.get("标记", "候选") not in ("候选", "风标", "仅观察"):
            raise ValueError(f"{code} 未知标记")
        low, high = map(number, item.get("预期开幅", EXPECT[pool]))
        if not -100 < low < high <= 100:
            raise ValueError(f"{code} 预期开幅区间非法")
        score = item.get("题材分", score)
        if score is not None and not 0 <= number(score) <= 100:
            raise ValueError("题材分须为 0 到 100")
        quality = None
        if s and s.pool_type == "ZT" and s.amount_yi > 0:
            # 同一单位下的封单/成交比，避免简单偏向流通盘大的股票。
            quality = round(
                40 / (1 + s.zbc)
                + 40 * min(1, s.seal_fund_yi / s.amount_yi * 10)
                + (20 if (s.first_seal_hhmmss or "999999") <= "100000" else 0),
                2,
            )
        elif s and s.pool_type == "ZB":
            quality = 0
        selected[code] = dict(
            代码=code,
            名称=name,
            池=pool,
            题材=sector,
            角色=role,
            预期开幅=[low, high],
            题材分=score,
            封板质量=quality,
            竞价情景={
                "低于预期": f"低于 {low:g}% 时降级观察",
                "符合预期": f"{low:g}% 至 {high:g}% 核对承接",
                "超预期": f"高于 {high:g}% 时检查是否透支，不能据此追高",
            },
            昨成交亿=s.amount_yi if s else amt,
            昨连板=s.lbc if s else 0,
            标记=item.get("标记") or ("风标" if kind == "风标" else "候选"),
            依据=item.get("依据") or ("涨幅异动，催化待核" if pool == "E" else POOLS[pool]),
            盘前指定=bool(item),
        )
        counts[pool] += 1

    for item in cfg.get("候选", []):
        add(item["代码"], item["池"], item)
    if len(selected) > 30:
        raise ValueError("盘前指定超过 30 只，请精简")
    # 先保留旧版名单，弱封板优先进入 B。每个代码只有一个主池。
    for s in base:
        if s.code not in selected and len(selected) < 30:
            add(s.code, "B" if s.code in seeds["B"] else "A", {})
    # 已评分题材中可核实的成员优先，避免在大成交额过滤时漏掉前排。
    for k in seeds:
        seeds[k].sort(key=lambda c: c not in themes)
    for k in "DBACE":
        for code in seeds[k]:
            if counts[k] >= 5 or len(selected) >= 30:
                break
            if code not in selected:
                add(code, k, {})
    if not selected:
        raise ValueError("候选为空")
    for k in POOLS:
        if counts[k] < 3:
            notes.append(f"{k} 池仅 {counts[k]} 只，不补虚构数据")
    if not themes:
        notes.append("未接题材评分，未指定题材时用东财行业代理，缺项待核")
    return dict(
        交易日=day,
        前交易日=prev,
        候选=list(selected.values()),
        各池数量=counts,
        旧版=[s.code for s in base],
        昨日连板梯队={s.code: s.lbc for s in zt},
        说明=notes,
    )
