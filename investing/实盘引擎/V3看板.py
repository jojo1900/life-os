"""生成可在本地直接打开的静态三版对照页，无网络依赖。"""

from html import escape
from V3对照 import V3, VERSIONS, NODES, SIZES, read

CSS = """
*{box-sizing:border-box}body{margin:0 auto;padding:36px 4vw;max-width:1100px;background:#f5f4ef;color:#162f35;font:15px/1.6 system-ui,sans-serif}
h1{margin:.3em 0;line-height:1.2;font-size:clamp(25px,4vw,38px)}p,small{color:#59686d}
header{border-top:4px solid #15393d;padding-top:18px}header b{letter-spacing:2px;font-size:13px;color:#14665d}
nav{display:flex;flex-wrap:wrap;gap:10px 25px;margin:20px 0}label{display:inline-block;padding:7px 11px;border:1px solid #c3cfca;background:white;cursor:pointer}
label:first-child{border-radius:7px 0 0 7px}label:last-child{border-radius:0 7px 7px 0}
input{position:absolute;opacity:0}section{display:none}
.grid,summary,.slots{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:12px}
.grid div{background:#fff;padding:16px;border-radius:9px}.grid div:last-child{box-shadow:inset 0 0 0 2px #147166}
strong{font-size:clamp(19px,3vw,31px);display:block;font-variant-numeric:tabular-nums}
.up{color:#b13d28}.down{color:#08715b}.head{background:#e2ebe6;padding:12px;margin:15px 0;border-radius:7px}
details{background:white;margin:6px 0;border-radius:7px}
summary{list-style:none;cursor:pointer;padding:13px;grid-template-columns:1fr repeat(3,1fr);font-variant-numeric:tabular-nums}
summary::-webkit-details-marker{display:none}summary b:before{content:'＋ ';color:#12645c}details[open] summary b:before{content:'－ '}
summary span{text-align:right}details p{margin:0 13px;padding:10px 0;border-top:1px solid #ddd}
.slots{padding:0 13px 15px}.slots div{display:flex;flex-direction:column;gap:6px}.slots span{border-top:1px dashed #ddd;padding:6px 0}.slots em{float:right;font-style:normal}
@media(max-width:620px){body{font-size:13px;padding:20px 3vw}.grid{gap:5px}.grid div{padding:9px}.slots{grid-template-columns:1fr}summary{padding:12px 7px;gap:4px}label{padding:7px 10px}.grid small{display:block}.grid b{font-size:12px}}
"""


def pct(x):
    if x is None:
        return "—"
    cls = "up" if x > 0 else "down" if x < 0 else ""
    return f'<em class="{cls}">{x:+.2f}%</em>'


def detail(day, n, k):
    row = day["节点"][n]
    values = row["表现"][str(k)]
    summary = (
        "<b>" + day["交易日"][5:] + "</b>" + "".join(f"<span>{pct(x)}</span>" for x in (values or [None] * 3))
    )
    themes = "　·　".join(f"{escape(t)} {s:.2f}" for t, s in day["题材"])
    if not values:
        themes += "　｜ 名单不足或缺价，三版均不计入"
    body = ""
    for version, group in zip(VERSIONS, row["名单"]):
        body += "<div><b>" + version + "</b>"
        for c, name, x, t, role in group[:k]:
            body += f"<span>{pct(x)}{escape(name)} <small>{escape(c)}</small>"
            if t:
                body += "<br><small>" + escape(t + " · " + role) + "</small>"
            body += "</span>"
        body += "</div>"
    return f'<details><summary>{summary}</summary><p>前收盘题材　{themes}</p><div class="slots">{body}</div></details>'


def render():
    days = read(V3 / "逐日.json")
    stats = read(V3 / "三版汇总.json")["五分"]["节点"]
    inputs = nav = sections = rules = ""
    for key, options, selected in [
        ("n", {n: n[:2] + ":" + n[2:] for n in NODES}, "0945"),
        ("k", {k: f"前 {k} 名" for k in SIZES}, 3),
    ]:
        nav += "<div>"
        for value, title in options.items():
            ident = f"{key}{value}"
            inputs += f'<input type="radio" name="{key}" id="{ident}" {"checked" if selected==value else ""}>'
            nav += f'<label for="{ident}">{title}</label>'
            rules += f"#{ident}:checked~nav [for={ident}]" + "{background:#15393d;color:white}"
            rules += f"#{ident}:focus-visible~nav [for={ident}]" + "{outline:3px solid #df8834}"
        nav += "</div>"
    for n in NODES:
        for k in SIZES:
            row = stats[n][str(k)]
            ident = f"s{n}_{k}"
            rules += f"#n{n}:checked~#k{k}:checked~#{ident}" + "{display:block}"
            tabs = ""
            for v, title in zip(VERSIONS, ["连板梯队", "五池重排", "题材优先"]):
                tabs += f'<div><b>{v} {title}</b><strong>{pct(row["均值"][v])}</strong><small>上涨 {row["正收益日"][v]} / {row["天数"]} 天</small></div>'
            summary = []
            for v in VERSIONS[:2]:
                diff = row["V3减" + v]
                summary.append(
                    f'相对 {v} {diff["均差"]:+.2f} 个百分点，{diff["胜"]} 胜 {diff["负"]} 负 {diff["平"]} 平'
                )
            listing = "".join(detail(d, n, k) for d in reversed(days))
            sections += f'<section id="{ident}"><div class="grid">{tabs}</div><div class="head"><b>V3</b>　{"　｜　".join(summary)}</div><small>日期展开看入选股　·　从左到右依次为 V1、V2、V3</small>{listing}</section>'
    doc = f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>选股三版对照 | Astra</title><style>{CSS}{rules}em{{font-style:normal}}</style>
<header><b>ASTRA　/　历史回放　·　2026.11.18 — 12.15</b><h1>先选题材，能改善排名吗？</h1>
<p>比较各版独立选出的前 K 名，从节点价到收盘的等权平均涨跌幅。包含当时已封板的股票，不能视为可成交收益。三版有一版不足 K 只或缺价，当日显示 —。</p></header>
{inputs}<nav>{nav}</nav>{sections}<p>只使用前一交易日及更早的题材榜。节点行情按时间截断。题材分缺历史催化项，最高 90 分。历史样本用于方案设计，尚待独立检验。</p></html>"""
    (V3 / "三版对照.html").write_text(doc, encoding="utf8")


if __name__ == "__main__":
    render()
