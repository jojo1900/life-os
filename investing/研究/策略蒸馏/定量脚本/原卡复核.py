"""只读复核两份人工预案。盘前仅用前日数据，显式指定次日文件才追加开盘区间核验。"""
import argparse
from datetime import date
import json
import math
from pathlib import Path

from 数据加载器 import load_merged_snapshots
from 选股器_三日池与量窒息波段 import evaluate_snapshot_for_three_day_pool
from 选股器_卡位擒龙与创业板9431 import relay_baseline

ROOT = Path(__file__).resolve().parents[3] / "复盘"


def read(path):
    return json.loads(path.read_text(encoding="utf8"))


def pool_codes(path, day):
    raw = read(path)
    data = raw["data"]
    codes = {x["c"] for x in data["pool"]}
    if (raw.get("rc", 0) or str(data["qdate"]) != day.replace("-", "")
            or len(codes) != len(data["pool"]) or len(codes) != int(data["tc"])):
        raise ValueError(f"日期、状态、数量或重复代码异常 {path}")
    return codes


def quotes(path, day):
    raw = read(path)
    rows = {x["code"]: x for x in raw["rows"]}
    if raw["date"] != day or not rows or len(rows) != len(raw["rows"]):
        raise ValueError(f"日期、空表或重复代码异常 {path}")
    return rows


def check_open(card, row, close):
    if len(card) == 1:
        return "无区间"
    _, lo, hi = card
    if not 0 < lo <= hi:
        raise ValueError("开盘区间错误")
    if not row or not close:
        return "待核"
    op = float(row.get("open") or 0)
    if not math.isfinite(op) or op <= 0 or not math.isclose(
            float(row.get("settlement") or 0), close, abs_tol=0.001):
        return "待核"
    return f"{op:.2f} " + ("区间内" if lo <= op <= hi else "区间外")


def report(plan, root=ROOT, opening=None):
    day, target = plan["快照日"], plan["预案日"]
    amount = plan["成交亿"]
    if date.fromisoformat(day) >= date.fromisoformat(target) or not 0 < amount < math.inf:
        raise ValueError("快照必须早于预案，成交额必须为正")
    folder = root / "涨停股池" / day
    zt, zb = (folder / f"getTopic{k}Pool.json" for k in ("ZT", "ZB"))
    sina = root / "涨幅筛选" / day / "行情原始数据.json"
    sealed, broken = pool_codes(zt, day), pool_codes(zb, day)
    if sealed & broken:
        raise ValueError("涨停与炸板池重叠")
    rows = quotes(sina, day)
    early = sum((x.get("ticktime") or "") < "15:00:00" for x in rows.values())
    snaps = load_merged_snapshots(zt, zb, sina)
    lookup = {s.code: s for s in snaps}
    _, _, height, _, tier, ladder = relay_baseline(load_merged_snapshots(zt))
    trend = [s for s in snaps if evaluate_snapshot_for_three_day_pool(s, amount)[0]]
    trend.sort(key=lambda s: (abs(s.amount_yi - 28) if amount < 15000 else -s.amount_yi, -s.change_pct))
    groups = plan["分组"]
    codes = [c for group in groups.values() for c in group]
    if len(set(codes)) != len(codes) or any(set(cards) - set(codes) for cards in plan["原卡"].values()):
        raise ValueError("分组重复计票或遗漏原卡")
    lines = [f"## {day} → {target} 原卡复核",
             f"原池 {len(sealed)} 涨停、{len(broken)} 炸板，合并 {len(snaps)} 条。"
             f"新浪沪深 {early}/{len(rows)} 条早于 15:00 或缺时间。",
             f"折算高度 {height}，{tier} 板梯队前六（可不足）：" + "、".join(s.name for s in ladder[:6]),
             "三日池单日纳新：" + "、".join(s.name for s in trend)]
    path = folder / "astra-收盘核验.json"
    verified = {}
    if path.exists():
        data = read(path)
        if data["交易日"] != day:
            raise ValueError("复取日期错误")
        for label in ("涨停", "炸板"):
            for code, name, price, _, _, fund, _ in data[label]:
                if code in verified:
                    raise ValueError("复取代码重复")
                verified[code] = (label, price, fund)
        for code in sorted(sealed | broken | set(verified)):
            before = "涨停" if code in sealed else "炸板" if code in broken else "缺"
            after, _, fund = verified.get(code, ("缺", None, None))
            if before != after:
                lines.append(f"{code} 分类差异 {before} → {after}")
            elif before == "涨停":
                old = lookup[code].seal_fund_yi
                for level in (0.4, 1):
                    if (old >= level) != (fund >= level):
                        lines.append(f"{lookup[code].name} 跨 {level} 亿线 {old:.4f} → {fund:.4f}")
    else:
        lines.append("无独立收盘核验，复取列待核。")
    lines.append("分组和角色来自人工录入。原池字段保留原值，复取列单列。破折号表示未标注或无数据。")
    header = "| 组 | 股票 | 原池/板数 | 首封 | 开板 | 成交亿 | 原封亿 | 复取池/封亿 | Gemini | Astra |"
    table = [header, "|" + "---|" * 10]
    for group, members in groups.items():
        for code in members:
            s = lookup.get(code)
            label, _, fund = verified.get(code, ("—", None, None))
            fields = [group, f"{code} {s.name if s else '待核'}"]
            if s:
                fields += [f"{s.pool_type}/{s.lbc}", s.first_seal_hhmmss or "—",
                           str(s.zbc), f"{s.amount_yi:.2f}", f"{s.seal_fund_yi:.4f}" if s.pool_type == "ZT" else "—"]
            else:
                fields += ["待核"] * 5
            fields.append(label if fund is None else f"{label}/{fund:.4f}")
            for version in ("Gemini", "Astra"):
                fields.append(plan["原卡"][version].get(code, ["—"])[0])
            table.append("| " + " | ".join(fields) + " |")
    lines.append("\n".join(table))
    # 只在预先指定的突破方向内比较，防止把风标或趋势股补成突破卡。
    lines.append("### 分歧复核（仅原定突破与延后确认主卡）")
    def evidence(c):
        s = lookup.get(c)
        if not s or s.pool_type != "ZT" or not s.first_seal_hhmmss:
            return "原池证据不足"
        if c not in verified or verified[c][0] != "涨停":
            return "缺复取或换池"
        return "两池均封"

    def primary(version):
        return {c for c, card in plan["原卡"][version].items()
                if card[0] in ("突破", "延后确认")}

    gemini, astra = primary("Gemini"), primary("Astra")
    for group, members in groups.items():
        g, a = gemini.intersection(members), astra.intersection(members)
        if not (g or a):
            continue
        status = "两版同选" if g == a else "同组分歧" if g and a else "单版提名"
        reasons = [f"{c} {evidence(c)}" for c in members if c in g or c in a]
        lines.append(f"{group} · {status} · " + "，".join(reasons))
    if opening:
        next_rows = quotes(opening, target)
        lines.append("### 事后仅核开盘区间，不推断触发或成交")
        for version, cards in plan["原卡"].items():
            for code, card in cards.items():
                if len(card) == 1:
                    continue
                close = lookup[code].close if code in lookup else None
                lines.append(f"{version} {code} {card[0]} {card[1]}–{card[2]} "
                             + check_open(card, next_rows.get(code), close))
    return "\n\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("--次日行情", type=Path)
    args = parser.parse_args()
    print(report(read(args.plan), opening=args.次日行情))
