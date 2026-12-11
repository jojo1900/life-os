#!/usr/bin/env python3
"""
东方财富公开龙虎榜全量拉取与【04·百亿中军爆量】机构/游资席位自动审计脚本。

严格对齐 `z04-baiyi-zhongjun` 战法规格书：
1. 自动批量拉取指定交易日全市场龙虎榜汇总及买卖前五营业部明细（公开免登录数据中心接口）；
2. 正规机构话语权定量筛查：机构净买 >= 1.0亿 且 占比 >= 13%（同时标出 7500万~1亿观察池与 <=5% 弱话语权拦截）；
3. 突发跌停/深跌「5% 举牌条件排除法」自动算账（卖出 > 0 且留存率 >= 85%）；
4. 「六一中路」唯一游资白名单识别（单席位净买 >= 1.0亿高亮）；
5. 常见高频量化席位扎堆预警（防量化一日游次日核按割肉）。

输出落盘：
- investing/复盘/龙虎榜/<YYYY-MM-DD>/龙虎榜原始与审计数据.json
- investing/复盘/龙虎榜/<YYYY-MM-DD>/龙虎榜机构与游资审计.md
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import time
import urllib.parse
import urllib.request
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

# 「六一中路」核心主席位（精确匹配）与常见市场关联席位（需人工核对风格）
LIUYI_PRIMARY_KEYWORDS = [
    "六一中路",
    "天津东丽开发区二纬路",
]
LIUYI_RELATED_KEYWORDS = [
    "招商证券股份有限公司深圳深南东路",
    "中信建投证券股份有限公司福州东街",
    "兴业证券股份有限公司福州湖东路",
    "华泰证券股份有限公司深圳前海",
]

# 高频量化常见席位关键词（用于【04】禁令四辅助排雷，防量化假机构/一日游砸盘）
QUANT_SEAT_KEYWORDS = [
    "中国国际金融股份有限公司上海分公司",
    "瑞银证券有限责任公司上海花园石桥路",
    "摩根大通证券",
    "高盛（中国）证券",
    "华鑫证券有限责任公司上海分公司",
    "开源证券股份有限公司西安西大街",
    "华泰证券股份有限公司总部",
    "国泰君安证券股份有限公司总部",
    "国泰海通证券股份有限公司总部",
    "中信证券股份有限公司上海分公司",
]


def fetch_em_dc(params: Dict[str, Any], timeout: int = 12) -> Dict[str, Any]:
    url = "https://datacenter-web.eastmoney.com/api/data/v1/get?" + urllib.parse.urlencode(params)
    hdrs = {"User-Agent": UA, "Referer": "https://data.eastmoney.com/", "Connection": "close"}
    last_err: Optional[Exception] = None
    for i in range(3):
        try:
            req = urllib.request.Request(url, headers=hdrs)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8", errors="replace"))
        except Exception as e:
            last_err = e
            time.sleep(0.35 * (i + 1))
    raise last_err or RuntimeError(f"Failed fetching {url}")


def fetch_all_pages(report_name: str, filter_str: str, sort_col: str, sort_type: str = "-1", page_size: int = 200) -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    for page in range(1, 20):
        data = fetch_em_dc(
            {
                "reportName": report_name,
                "columns": "ALL",
                "filter": filter_str,
                "pageNumber": page,
                "pageSize": page_size,
                "sortColumns": sort_col,
                "sortTypes": sort_type,
            }
        )
        res = data.get("result") or {}
        batch = res.get("data") or []
        if not batch:
            break
        rows.extend(batch)
        total_pages = int(res.get("pages") or 1)
        if page >= total_pages:
            break
        time.sleep(0.08)
    return rows


def to_float(v: Any) -> float:
    try:
        return float(v) if v is not None else 0.0
    except Exception:
        return 0.0


def is_excluded_stock(code: str, name: str) -> bool:
    u = (name or "").upper()
    if "ST" in u or u.startswith(("N", "C")):
        return True
    if code.startswith(("92", "8", "4")):
        return True
    return False


def analyze_lhb(trade_date: str, summary_rows: List[Dict[str, Any]], buy_rows: List[Dict[str, Any]], sell_rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    # 1. 按 (code, is_3day) 归类汇总信息，优先拆分单日榜与三日榜防重复加总
    # 同一股票若有多条相同性质上榜原因（如涨停+换手率），仅保留一组营业部明细
    by_code_summary: Dict[str, Dict[str, Any]] = {}
    for r in summary_rows:
        code = str(r.get("SECURITY_CODE") or "").zfill(6)
        name = str(r.get("SECURITY_NAME_ABBR") or "").strip()
        if not code or is_excluded_stock(code, name):
            continue
        expl = str(r.get("EXPLANATION") or "")
        is_3d = "连续三个交易日" in expl or "三个交易日" in expl
        entry = by_code_summary.setdefault(
            code,
            {
                "code": code,
                "name": name,
                "close": to_float(r.get("CLOSE_PRICE")),
                "change_pct": to_float(r.get("CHANGE_RATE")),
                "turnover_pct": to_float(r.get("TURNOVERRATE")),
                "float_cap_yi": to_float(r.get("FREE_MARKET_CAP")) / 1e8,
                "amount_1d_yi": 0.0,
                "amount_3d_yi": 0.0,
                "explanations": [],
                "has_1d": False,
                "has_3d": False,
            },
        )
        if expl and expl not in entry["explanations"]:
            entry["explanations"].append(expl)
        amt_yi = to_float(r.get("ACCUM_AMOUNT")) / 1e8
        if is_3d:
            entry["has_3d"] = True
            entry["amount_3d_yi"] = max(entry["amount_3d_yi"], amt_yi)
        else:
            entry["has_1d"] = True
            entry["amount_1d_yi"] = max(entry["amount_1d_yi"], amt_yi)

    # 2. 按 (code, explanation) 收集营业部明细，避免同一股票多原因重复累加同一席位
    # 规则：优先选“单日榜”的第一个 explanation；若只有三日榜则选第一个三日榜，同时保留三日榜供 5% 举牌排除法校验
    seats_by_code_expl: Dict[str, Dict[str, Dict[str, List[Dict[str, Any]]]]] = defaultdict(lambda: defaultdict(lambda: {"buy": [], "sell": []}))
    for side, raw_list in [("buy", buy_rows), ("sell", sell_rows)]:
        for r in raw_list:
            code = str(r.get("SECURITY_CODE") or "").zfill(6)
            if code not in by_code_summary:
                continue
            expl = str(r.get("EXPLANATION") or "DEFAULT")
            seats_by_code_expl[code][expl][side].append(
                {
                    "dept": str(r.get("OPERATEDEPT_NAME") or "").strip(),
                    "buy_yi": to_float(r.get("BUY")) / 1e8,
                    "sell_yi": to_float(r.get("SELL")) / 1e8,
                    "net_yi": to_float(r.get("NET")) / 1e8,
                }
            )

    audited_stocks: List[Dict[str, Any]] = []
    for code, meta in by_code_summary.items():
        expl_map = seats_by_code_expl.get(code) or {}
        if not expl_map:
            continue
        # 选择主审计榜单：优先单日榜，否则三日榜
        one_day_expls = [e for e in expl_map if "三个交易日" not in e]
        three_day_expls = [e for e in expl_map if "三个交易日" in e]
        primary_expl = one_day_expls[0] if one_day_expls else three_day_expls[0]
        is_primary_3d = "三个交易日" in primary_expl
        primary_amt_yi = meta["amount_3d_yi"] if is_primary_3d else (meta["amount_1d_yi"] or meta["amount_3d_yi"])

        # 合并主榜单买五+卖五（对同一营业部同时出现在买五和卖五时按营业部去重，避免重复计算机构买卖！）
        # 注意：多家不同“机构专用”可能同时上榜，不能合并为一条；但同一条机构记录若同时在 buy/sell 列表中且 (buy_yi, sell_yi) 完全一致，需要去重！
        buy_list = expl_map[primary_expl]["buy"]
        sell_list = expl_map[primary_expl]["sell"]
        combined_seats: List[Dict[str, Any]] = []
        seen_seat_keys = set()
        for s in buy_list + sell_list:
            # 机构专用允许多个不同金额行，用 (dept, round(buy,4), round(sell,4)) 去重双向同席位
            k = (s["dept"], round(s["buy_yi"], 4), round(s["sell_yi"], 4))
            if k in seen_seat_keys:
                continue
            seen_seat_keys.add(k)
            combined_seats.append(s)

        inst_seats = [s for s in combined_seats if "机构专用" in s["dept"]]
        inst_buy_yi = sum(s["buy_yi"] for s in inst_seats)
        inst_sell_yi = sum(s["sell_yi"] for s in inst_seats)
        inst_net_yi = inst_buy_yi - inst_sell_yi
        inst_net_ratio_pct = (inst_net_yi / primary_amt_yi * 100.0) if primary_amt_yi > 0 else 0.0
        inst_buy_ratio_pct = (inst_buy_yi / primary_amt_yi * 100.0) if primary_amt_yi > 0 else 0.0
        inst_retention_pct = ((inst_buy_yi - inst_sell_yi) / inst_buy_yi * 100.0) if inst_buy_yi > 0 else 0.0

        # 六一中路识别
        liuyi_hits: List[Dict[str, Any]] = []
        for s in combined_seats:
            if any(kw in s["dept"] for kw in LIUYI_PRIMARY_KEYWORDS):
                liuyi_hits.append({**s, "tier": "主席位(精确)"})
            elif any(kw in s["dept"] for kw in LIUYI_RELATED_KEYWORDS):
                liuyi_hits.append({**s, "tier": "关联席位(需复核)"})

        # 量化席位统计
        quant_seats = [s for s in combined_seats if any(kw in s["dept"] for kw in QUANT_SEAT_KEYWORDS)]
        quant_buy_yi = sum(s["buy_yi"] for s in quant_seats)
        quant_net_yi = sum(s["net_yi"] for s in quant_seats)

        # 三日榜同步核查（用于 5% 举牌排除法：跌停/深跌且有机构 3 日大买+当日微卖）
        placard_5pct_flag = False
        placard_note = ""
        if meta["change_pct"] <= -6.5 and inst_buy_yi >= 1.5 and inst_sell_yi > 0.01 and inst_retention_pct >= 85.0:
            placard_5pct_flag = True
            placard_note = (
                f"深跌({meta['change_pct']:+.1f}%) + 机构买{inst_buy_yi:.2f}亿/卖{inst_sell_yi:.2f}亿(>0反证未触5%举牌) "
                f"+ 留存率{inst_retention_pct:.1f}%(>=85%) -> 疑似机构重仓被埋自救候选!"
            )

        # 按 z04 战法分级打标
        z04_tags: List[str] = []
        if inst_net_yi >= 1.0 and inst_net_ratio_pct >= 13.0:
            z04_tags.append("🟢正规机构强话语权(净买>=1亿&占比>=13%)")
        elif inst_net_yi >= 0.75 and inst_net_ratio_pct >= 8.0:
            z04_tags.append("🟡机构重点关注(净买>=7500万&占比>=8%)")
        elif inst_buy_yi >= 0.5 and inst_net_yi > 0 and (inst_net_yi <= 0.75 or inst_net_ratio_pct <= 5.0):
            z04_tags.append("⚠️机构弱话语权拦截(<=7500万或占比<=5%)")
        elif inst_net_yi <= -1.0:
            z04_tags.append("🔴机构大额砸盘出货")

        for lh in liuyi_hits:
            if lh["tier"].startswith("主席位") and lh["net_yi"] >= 1.0:
                z04_tags.append(f"🏆六一中路白名单主做(净买{lh['net_yi']:.2f}亿)")
            elif lh["tier"].startswith("主席位") and lh["net_yi"] >= 0.3:
                z04_tags.append(f"⭐六一中路现身(净买{lh['net_yi']:.2f}亿)")
            elif lh["net_yi"] >= 0.8:
                z04_tags.append(f"🔍疑似六一关联席位(净买{lh['net_yi']:.2f}亿,需核)")

        if placard_5pct_flag:
            z04_tags.append("🔥5%举牌排除法候选")

        if len(quant_seats) >= 2 and inst_net_yi < 0.5:
            z04_tags.append("⚠️量化席位扎堆(防一日游割肉)")

        audited_stocks.append(
            {
                **meta,
                "primary_board": "3日榜" if is_primary_3d else "单日榜",
                "primary_explanation": primary_expl,
                "primary_amt_yi": round(primary_amt_yi, 2),
                "inst_seat_count": len(inst_seats),
                "inst_buy_yi": round(inst_buy_yi, 3),
                "inst_sell_yi": round(inst_sell_yi, 3),
                "inst_net_yi": round(inst_net_yi, 3),
                "inst_net_ratio_pct": round(inst_net_ratio_pct, 2),
                "inst_buy_ratio_pct": round(inst_buy_ratio_pct, 2),
                "inst_retention_pct": round(inst_retention_pct, 1),
                "liuyi_hits": liuyi_hits,
                "quant_seat_count": len(quant_seats),
                "quant_buy_yi": round(quant_buy_yi, 3),
                "quant_net_yi": round(quant_net_yi, 3),
                "placard_5pct_flag": placard_5pct_flag,
                "placard_note": placard_note,
                "z04_tags": z04_tags,
                "top_buy_seats": buy_list[:5],
                "top_sell_seats": sell_list[:5],
            }
        )

    return {
        "trade_date": trade_date,
        "total_valid_stocks": len(audited_stocks),
        "stocks": audited_stocks,
    }


def render_markdown(audit: Dict[str, Any]) -> str:
    d = audit["trade_date"]
    stocks: List[Dict[str, Any]] = audit["stocks"]
    lines: List[str] = []
    lines.append(f"# {d} 东方财富龙虎榜与【04·百亿中军爆量】机构/游资席位审计")
    lines.append("")
    lines.append(
        f"> **数据源**：东方财富公开数据中心龙虎榜（已剔除 ST / 北交所 / N·C 次新，有效上榜 **{len(stocks)}** 只）｜ "
        f"**规则基准**：[`z04-baiyi-zhongjun`](../../.agents/skills/z04-baiyi-zhongjun/SKILL.md)（机构净买 `≥1亿` 且占比 `≥13%`、`5%` 举牌排除法、六一中路单席位 `≥1亿` 白名单、量化一日游排雷）。仅供复盘与研究，不构成投资建议。"
    )
    lines.append("")

    # 一、六一中路唯一游资白名单
    liuyi_list = [s for s in stocks if s["liuyi_hits"]]
    lines.append(f"## 一、🏆「六一中路」白名单席位扫描（命中 {len(liuyi_list)} 只）")
    lines.append("")
    if liuyi_list:
        lines.append("| 代码 | 名称 | 涨幅 | 成交额 | 榜单 | 命中席位与净买额 | 战法提示 |")
        lines.append("| :---: | :--- | ---: | ---: | :---: | :--- | :--- |")
        for s in sorted(liuyi_list, key=lambda x: -max(h["net_yi"] for h in x["liuyi_hits"])):
            desc = "；".join(f"{h['tier']} `{h['dept'][:16]}` 买{h['buy_yi']:.2f}亿/净{h['net_yi']:+.2f}亿" for h in s["liuyi_hits"])
            tip = "单席位净买>=1亿：次日早盘水下非强平出货看低吸" if any(h["tier"].startswith("主席位") and h["net_yi"] >= 1.0 for h in s["liuyi_hits"]) else "未达1亿或为关联席位，核实F10与盘口后观察"
            lines.append(f"| `{s['code']}` | **{s['name']}** | {s['change_pct']:+.2f}% | {s['primary_amt_yi']:.1f}亿 | {s['primary_board']} | {desc} | {tip} |")
    else:
        lines.append("- *(今日龙虎榜未检索到六一中路主席位或关联席位上榜)*")
    lines.append("")

    # 二、正规机构强话语权 & 关注池
    strong_inst = [s for s in stocks if s["inst_net_yi"] >= 1.0 and s["inst_net_ratio_pct"] >= 13.0]
    watch_inst = [s for s in stocks if s not in strong_inst and s["inst_net_yi"] >= 0.5 and s["inst_net_ratio_pct"] >= 6.0]
    lines.append(f"## 二、🟢 正规机构强话语权主做池（净买 `≥1.0亿` 且占比 `≥13%`：共 {len(strong_inst)} 只）")
    lines.append("")
    if strong_inst:
        lines.append("| 代码 | 名称 | 收盘 | 涨幅 | 成交额 | 流通盘 | 机构买/卖/净买(亿) | 净买占比 | 操作铁律（必核 F10 公募排除假机构！） |")
        lines.append("| :---: | :--- | ---: | ---: | ---: | ---: | :---: | ---: | :--- |")
        for s in sorted(strong_inst, key=lambda x: -x["inst_net_yi"]):
            lines.append(
                f"| `{s['code']}` | **{s['name']}** | {s['close']:.2f} | {s['change_pct']:+.2f}% | {s['primary_amt_yi']:.1f}亿 | {s['float_cap_yi']:.0f}亿 | "
                f"{s['inst_buy_yi']:.2f} / {s['inst_sell_yi']:.2f} / **{s['inst_net_yi']:+.2f}** | **{s['inst_net_ratio_pct']:.1f}%** | "
                f"次日严守机构折中成本线下方低吸，高开高走绝不追高；第三日逢高(+7~+9%)砸盘兑现 |"
            )
    else:
        lines.append("- *(今日暂无同时满足 `净买 ≥ 1.0亿` 且 `占比 ≥ 13%` 的强话语权机构榜)*")
    lines.append("")

    lines.append(f"### 2.1 机构次级观察池（净买 `≥ 0.5亿` 且占比 `≥ 6%`：共 {len(watch_inst)} 只）")
    lines.append("")
    if watch_inst:
        lines.append("| 代码 | 名称 | 涨幅 | 榜单 | 成交额 | 机构买/卖/净买(亿) | 净买占比 | 标签与排雷备注 |")
        lines.append("| :---: | :--- | ---: | :---: | ---: | :---: | ---: | :--- |")
        for s in sorted(watch_inst, key=lambda x: -x["inst_net_yi"])[:15]:
            tags = " / ".join(s["z04_tags"]) if s["z04_tags"] else "常规机构参与"
            lines.append(
                f"| `{s['code']}` | **{s['name']}** | {s['change_pct']:+.2f}% | {s['primary_board']} | {s['primary_amt_yi']:.1f}亿 | "
                f"{s['inst_buy_yi']:.2f} / {s['inst_sell_yi']:.2f} / **{s['inst_net_yi']:+.2f}** | {s['inst_net_ratio_pct']:.1f}% | {tags} |"
            )
    else:
        lines.append("- *(今日无次级机构净买观察标的)*")
    lines.append("")

    # 三、5% 举牌条件排除法
    placard = [s for s in stocks if s["placard_5pct_flag"]]
    lines.append(f"## 三、🔥 突发深跌「5% 举牌条件排除法」自救候选（命中 {len(placard)} 只）")
    lines.append("")
    if placard:
        for s in placard:
            lines.append(f"- **`{s['code']} {s['name']}`**（{s['primary_board']}）：{s['placard_note']} → 核验 F10 十大流通股东确为正规公募后，锁死次日机构成本线下方自救博弈！")
    else:
        lines.append("- *(今日无跌停/深跌且触发机构大额净买 `≥1.5亿` + 留存率 `≥85%` 的举牌排除法标的)*")
    lines.append("")

    # 四、排雷警示：机构大额出货 & 量化扎堆一日游 & 鱼尾弱话语权
    inst_dump = sorted([s for s in stocks if s["inst_net_yi"] <= -0.8], key=lambda x: x["inst_net_yi"])[:10]
    quant_heavy = sorted([s for s in stocks if s["quant_seat_count"] >= 2 and s["inst_net_yi"] < 0.5], key=lambda x: -x["quant_buy_yi"])[:10]
    weak_inst = sorted([s for s in stocks if s["inst_buy_yi"] >= 0.5 and s["inst_net_yi"] > 0 and (s["inst_net_yi"] <= 0.75 or s["inst_net_ratio_pct"] <= 5.0)], key=lambda x: -x["primary_amt_yi"])[:10]

    lines.append("## 四、🔴 龙虎榜排雷预警（机构砸盘 / 量化一日游扎堆 / 鱼尾弱话语权）")
    lines.append("")
    if inst_dump:
        lines.append("### 4.1 机构大额净卖出（净卖 `≥ 0.8亿`，防机构持续压盘）")
        for s in inst_dump:
            lines.append(f"- `{s['code']}` **{s['name']}**（{s['change_pct']:+.2f}%，额 {s['primary_amt_yi']:.1f}亿）：机构买 {s['inst_buy_yi']:.2f}亿 / 卖 **{s['inst_sell_yi']:.2f}亿** / 净额 **{s['inst_net_yi']:+.2f}亿**")
        lines.append("")
    if quant_heavy:
        lines.append("### 4.2 量化席位扎堆（`≥ 2` 家高频量化上榜且无强机构护盘，防次日竞价核按）")
        for s in quant_heavy:
            lines.append(f"- `{s['code']}` **{s['name']}**（{s['change_pct']:+.2f}%，额 {s['primary_amt_yi']:.1f}亿）：命中 {s['quant_seat_count']} 家量化席位（合计买 {s['quant_buy_yi']:.2f}亿 / 净 {s['quant_net_yi']:+.2f}亿），机构净买 {s['inst_net_yi']:+.2f}亿")
        lines.append("")
    if weak_inst:
        lines.append("### 4.3 禁令四·弱话语权机构小榜（净买 `≤7500万` 或占比 `≤5%`，切忌被诱多接盘！）")
        for s in weak_inst:
            lines.append(f"- `{s['code']}` **{s['name']}**（{s['change_pct']:+.2f}%，额 {s['primary_amt_yi']:.1f}亿）：机构净买仅 {s['inst_net_yi']:+.2f}亿（占成交仅 **{s['inst_net_ratio_pct']:.1f}%**）")
        lines.append("")

    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Pull Eastmoney Dragon-Tiger List and run z04 institutional/hot-money audit")
    parser.add_argument("--date", required=True, help="Trading date YYYY-MM-DD, e.g. 2026-12-10")
    parser.add_argument(
        "--repo-root",
        default=str(Path(__file__).resolve().parents[3]),
        help="Repository root containing 复盘/",
    )
    args = parser.parse_args()
    repo_root = Path(args.repo_root).resolve()
    d = args.date

    print(f"[INFO] Fetching Eastmoney LHB for {d} ...")
    summary_rows = fetch_all_pages(
        "RPT_DAILYBILLBOARD_DETAILSNEW",
        f"(TRADE_DATE<='{d}')(TRADE_DATE>='{d}')",
        "SECURITY_CODE,TRADE_DATE",
        "1,-1",
        page_size=200,
    )
    buy_rows = fetch_all_pages(
        "RPT_BILLBOARD_DAILYDETAILSBUY",
        f"(TRADE_DATE='{d}')",
        "BUY",
        "-1",
        page_size=500,
    )
    sell_rows = fetch_all_pages(
        "RPT_BILLBOARD_DAILYDETAILSSELL",
        f"(TRADE_DATE='{d}')",
        "SELL",
        "-1",
        page_size=500,
    )
    print(f"[OK] summary={len(summary_rows)} | buy_seats={len(buy_rows)} | sell_seats={len(sell_rows)}")

    audit = analyze_lhb(d, summary_rows, buy_rows, sell_rows)
    out_dir = repo_root / "复盘" / "龙虎榜" / d
    out_dir.mkdir(parents=True, exist_ok=True)
    json_path = out_dir / "龙虎榜原始与审计数据.json"
    md_path = out_dir / "龙虎榜机构与游资审计.md"
    json_path.write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    md_path.write_text(render_markdown(audit), encoding="utf-8")
    print(f"[DONE] Valid audited stocks={audit['total_valid_stocks']}")
    print(f"[DONE] JSON -> {json_path}")
    print(f"[DONE] MD   -> {md_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
