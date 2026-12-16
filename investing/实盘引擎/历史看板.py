"""从已核验的节点和逐股结果生成离线对照页，无网络依赖。"""

from html import escape

from 历史采集 import BASE, DAYS, read
from 跟踪统计 import METHODS
from 选股建池 import NODES

STYLE = """
*{box-sizing:border-box}body{margin:0;background:#f4f5f1;color:#152b32;font:15px/1.6 -apple-system,BlinkMacSystemFont,"PingFang SC",sans-serif;font-variant-numeric:tabular-nums}
main{max-width:950px;margin:32px auto;padding:0 20px}small,p,footer{color:#52636b}h1{font-size:clamp(22px,4vw,35px);margin:4px 0}p{margin:6px 0 20px}
nav{display:flex;flex-wrap:wrap;gap:6px;margin-bottom:8px}
input{position:absolute;opacity:0;pointer-events:none}label{display:inline-block;background:white;cursor:pointer;border:1px solid #d8dfdc;padding:6px 16px;border-radius:20px}
section{display:none;background:white;border-radius:16px;border:1px solid #d8dfdc;margin:18px 0;padding:18px 24px}
.head{display:flex;gap:12px;justify-content:space-between;flex-wrap:wrap;margin:10px 0 20px}.head div{min-width:19%}strong{display:block;font-size:24px}
.grid{display:grid;grid-template-columns:16% 13% 13% 1fr 16%;gap:4px;align-items:center;text-align:right}
.grid>:first-child{text-align:left}summary{cursor:pointer;list-style:none;padding:9px 0}summary::-webkit-details-marker{display:none}
details{border-top:1px solid #eef1ef}details:hover{background:#f6f9f8}summary>:first-child:before{content:"＋ ";color:#69817f}details[open] summary>:first-child:before{content:"− "}
.chart{height:16px;background:linear-gradient(to right,transparent 49.6%,#c2cecd 49.6%,#c2cecd 50.4%,transparent 50.4%);position:relative;margin:0 6px}
i{position:absolute;top:2px;height:12px;border-radius:2px}.ahead{color:#006b63}.behind{color:#ab4d16}i.ahead{background:#16877c}i.behind{background:#cf7742}
.slots{display:grid;grid-template-columns:1fr 1fr;gap:20px;background:#f4f7f6;border-radius:10px;padding:12px 18px;margin-bottom:12px}
.stock{display:flex;justify-content:space-between;gap:5px}footer{font-size:13px}
@media(max-width:600px){main{padding:0 9px;margin-top:18px}section{padding:12px}.grid{font-size:12px;grid-template-columns:17% 16% 16% 1fr 16%}.slots{grid-template-columns:1fr}.head div{width:46%}label{padding:5px 10px}.chart{margin:0}strong{font-size:21px}}
"""


def panel(n, kind, stats, rows):
    names = METHODS[:2] if kind == "全池配对" else METHODS[2:]
    info = stats["节点"][n][kind]["3"]
    values = [(k, f'{info[k]["节点后涨幅"]:+.2f}%') for k in names]
    values += [
        ("V2 减旧版（百分点）", f'{info["平均差百分点"]:+.2f}'),
        (
            "V2 胜 / 负 / 平",
            f'{info["新胜"]} / {info["旧胜"]} / {info["有效天数"]-info["新胜"]-info["旧胜"]}',
        ),
    ]
    output = [
        '<div class="head">'
        + "".join(f"<div><small>{label}</small><strong>{v}</strong></div>" for label, v in values)
        + "</div>",
        f'<p>有效 {info["有效天数"]} 天 · 点击日期查看当天入选股及其涨幅。横条左侧为旧版领先，右侧为 V2 领先。</p>',
        '<div class="grid"><small>日期</small><small>旧版</small><small>V2</small><small style="text-align:center">每日差值</small><small>百分点</small></div>',
    ]
    for day, entry, codes in rows:
        pair = entry[kind].get("3")
        delta = "—"
        bar = ""
        colors = ""
        before = after = "—"
        if pair:
            old, new = [pair[k]["节点后涨幅"] for k in names]
            diff = new - old
            before, after, delta = f"{old:+.2f}%", f"{new:+.2f}%", f"{diff:+.2f}"
            colors = "ahead" if diff >= 0 else "behind"
            origin = "left" if diff >= 0 else "right"
            bar = f'<i class="{colors}" style="{origin}:50%;width:{min(abs(diff)*4,50):.2f}%"></i>'
        output.append(
            f'<details><summary class="grid"><span>{day[5:]}</span><span>{before}</span><span>{after}</span><span class="chart">{bar}</span><b class="{colors}">{delta}</b></summary><div class="slots">'
        )
        for k in names:
            output.append("<div><b>" + k + "</b>")
            for code in entry["名单"][k][:3]:
                item = entry["逐股"].get(code)
                change = f'{item["节点后涨幅"]:+.2f}%' if item else "缺报价"
                output.append(
                    f'<div class="stock"><span>{escape(codes[code])} <small>{code}</small></span><span>{change}</span></div>'
                )
            output.append("</div>")
        output.append("</div></details>")
    return "".join(output)


def render():
    stats = read(BASE / "五分汇总.json")
    directory = BASE / "选股研究"
    controls = []
    labels = []
    panels = []
    css = STYLE
    for name, choices in [
        ("time", [(n, n[:2] + ":" + n[2:]) for n in NODES]),
        ("type", [("same", "同池前三"), ("full", "各自前三")]),
    ]:
        labels.append("<nav>")
        for key, text in choices:
            selected = "checked" if key in ("0945", "same") else ""
            controls.append(f'<input type="radio" name="{name}" id="t{key}" {selected}>')
            labels.append(f'<label for="t{key}">{text}</label>')
            css += f"#t{key}:checked~nav label[for=t{key}]{{background:#153740;color:white}}#t{key}:focus-visible~nav label[for=t{key}]{{outline:3px solid #4296dc}}"
        labels.append("</nav>")
    for n in NODES:
        rows = [
            (
                d,
                read(directory / d / (n + "-对照.json")),
                {s["代码"]: s["名称"] for s in read(directory / d / "候选.json")["候选"]},
            )
            for d in DAYS[1:]
        ]
        for k, kind in [("same", "同池配对"), ("full", "全池配对")]:
            css += f"#t{n}:checked~#t{k}:checked~.n{n}{k}{{display:block}}"
            panels.append(f'<section class="n{n}{k}">{panel(n,kind,stats,rows)}</section>')
    page = f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>选股 V2 · 20 个交易日回放</title><style>{css}</style><main>
<small>历史量价回测　/　2026.11.18 — 12.15</small><h1>入选前三后，到收盘还涨了多少？</h1>
<p>先按股票等权，再按交易日等权。节点价格只用于评价排名。切换时间可比较四次排序。</p>
{''.join(controls+labels+panels)}
<footer>同池前三仅在可比股票超过 3 只时计算。各自前三要求双方均有 3 只且报价完整。11 月 20 日和 23 日旧版不足 3 只，保留名单，不计算配对差。图中每侧最多 12.5 个百分点，数值为实际差额。<br>历史题材与盘前人工评分未回填。实际买入可能受涨停和流动性限制。历史样本独立于未来 20 日自动跟踪。</footer></main></html>"""
    (BASE / "逐日对照.html").write_text(page, encoding="utf8")


if __name__ == "__main__":
    render()
