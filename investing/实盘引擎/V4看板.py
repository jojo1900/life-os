"""纯静态四版对照页。展开某日查看确认依据、流动性和逐股估值。"""

from html import escape
from V3看板 import CSS, pct
from V4对照 import V4, read, VERSIONS

STYLES = """
.grid,.slots{grid-template-columns:repeat(4,minmax(0,1fr))}
summary{grid-template-columns:1fr repeat(4,1fr)}
.grid em,summary em{font-style:normal}
nav{gap:8px}label{border-radius:7px}label:first-child,label:last-child{border-radius:7px}
.slots small{display:block;overflow-wrap:anywhere}h2{font-size:18px;margin:24px 0 8px}
.head{line-height:1.9}details b{white-space:nowrap}
@media(max-width:650px){.grid{grid-template-columns:repeat(2,1fr)}.slots{grid-template-columns:1fr}
summary{gap:1px;font-size:12px;padding:10px 4px}.grid small{display:block}nav{gap:5px}label{font-size:12px}}
"""
MODES = [
    ("估值V4", "各版原规则", "0945", 3, "原三版沿用流动性约束，V4 另需买点确认。次开跌停只按开盘价估值。"),
    ("估值无", "均不加确认", "0945", 3, "剥离 V4 的买点确认，比较四份候选名单。"),
    ("估值全部", "四版都确认", "0945", 3, "四份名单都加同一个买点条件。保留原版的仅观察限制。"),
    ("固定席位", "09:25", "0925", 3, "开盘到收盘，含已封板股。"),
    ("固定席位", "09:35", "0935", 3, "节点至收盘，含已封板股。"),
    ("固定席位", "09:45", "0945", 3, "节点至收盘，含已封板股。"),
    ("固定席位", "10:15", "1015", 3, "节点至收盘，含已封板股。"),
    ("足额", "09:45 足额日", "0945", 3, "只比较四版都选足三只的日期。"),
    ("固定席位", "09:45 第一", "0945", 1, "第一名从节点至收盘。"),
    ("固定席位", "09:45 前五", "0945", 5, "前五名从节点至收盘。"),
]


def slot(x, mode, v):
    desc = escape(x["题材"])
    move = x["涨幅"]
    if mode.startswith("估值"):
        gate = mode == "估值全部" or (mode == "估值V4" and v == "V4")
        rejected = gate and not x["信号"]["确认"]
        move = 0 if rejected else x["估值"]
        if rejected:
            desc += " · 留现金<br>" + escape("、".join(x["信号"]["未通过"]))
        elif x["可估值"]:
            desc += (" · 已确认" if gate else "") + f'<br>{x["参考价"]:.2f} → {x["次开"]:.2f}'
            if x["状态"] == "次日开盘跌停":
                desc += " · 跌停估值"
        else:
            desc += " · " + escape(x["状态"])
    elif x["已板"]:
        desc += " · 节点已涨停"
    return f'<span>{pct(move)}{escape(x["名称"])}<small>{x["代码"]}　{desc}</small></span>'


def detail(day, row, mode, n, k):
    d = day["交易日"]
    values = row["逐日"].get(d, {})
    line = "<b>" + d[5:] + "</b>" + "".join(f"<span>{pct(values.get(v))}</span>" for v in VERSIONS)
    info = " · ".join(escape(t) for t in day["题材"]) + f'　｜　目标 {day["目标板数"]} 板'
    if not values:
        info += "　｜　未计入配对"
    groups = ""
    for v, items in day["节点"][n].items():
        cells = "".join(slot(x, mode, v) for x in items[:k])
        if len(items) < k:
            cells += f"<small>缺 {k-len(items)} 席</small>"
        groups += f"<div><b>{v}</b>{cells}</div>"
    return f'<details><summary>{line}</summary><p>{info}</p><div class="slots">{groups}</div></details>'


def render():
    days = read(V4 / "逐日.json")
    stats = read(V4 / "四版汇总.json")["五分"]
    inputs = rules = content = ""
    nav = "<h2>隔夜估值 · 09:45 前三</h2><nav>"
    for i, (mode, title, n, k, note) in enumerate(MODES):
        overnight = mode.startswith("估值")
        row = stats[mode] if overnight else stats[mode][n][str(k)]
        if i == 3:
            nav += "</nav><h2>排名表现 · 节点至收盘</h2><nav>"
        inputs += f'<input type="radio" name="mode" id="m{i}" {"checked" if not i else ""}>'
        nav += f'<label for="m{i}">{title}</label>'
        rules += f"#m{i}:checked~nav [for=m{i}]" + "{background:#15393d;color:white}"
        rules += f"#m{i}:focus-visible~nav [for=m{i}]" + "{outline:3px solid #df8834}"
        rules += f"#m{i}:checked~#s{i}" + "{display:block}"
        cards = ""
        for v, label in zip(VERSIONS, ["连板梯队", "五池重排", "题材优先", "题材＋梯队"]):
            cards += f'<div><b>{v} {label}</b><strong>{pct(row["均值"][v])}</strong><small>上涨 {row["上涨天数"][v]} / {row["天数"]} 天</small></div>'
        hint = "09:46 至次开，扣 0.15%。" if overnight else ""
        heading = f'<p>{hint}{note}</p><div class="grid">{cards}</div>'
        changes = "　·　".join(f'相对 {v} {row["对"+v]["均差"]:+.2f}' for v in VERSIONS[:3])
        rows = "".join(detail(d, row, mode, n, k) for d in reversed(days))
        content += f'<section id="s{i}">{heading}<div class="head">V4 均值差（百分点）　{changes}</div><small>展开日期查个股　·　各列从左到右为 V1、V2、V3、V4</small>{rows}</section>'
    html = f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Astra | 选股四版对照</title><style>{CSS}{STYLES}{rules}</style>
<header><b>ASTRA　/　2026.11.18 — 12.15</b><h1>题材、核心股与买点确认</h1>
<p>20 个交易日，默认前三等权。空缺或未通过的席位留现金。横线表示当天未能配对。下列按钮每次选择一种比较方式。</p></header>
{inputs}{nav}</nav>{content}
<p>确认条件为站上开盘价和均价，近五分钟有成交且上涨，较昨收涨幅低于 8%。只作历史研究，未模拟实际排队或成交。</p></html>"""
    (V4 / "四版对照.html").write_text(html, encoding="utf8")


if __name__ == "__main__":
    render()
