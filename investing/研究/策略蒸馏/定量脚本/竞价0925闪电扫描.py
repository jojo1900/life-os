#!/usr/bin/env python3
"""
09:25:05 集合竞价闪电扫描与盘前预案动态校准器（基于新浪实时 L1 五档极速接口）。

功能：
1. 实时读取上证/深成/创业板竞价开盘点位与两市竞价成交额；
2. 批量扫描多空风标池、备选作战池与用户自定义持仓股（--extra sh600xxx,sz000xxx）：
   - 09:25 竞价开盘价、开盘涨幅(%)、竞价成交额(万/亿)；
   - 涨停买一封单金额(亿) / 跌停卖一封单金额(亿) / 五档委买 vs 五档委卖总额；
   - 自动标注：一字焊死保护伞 / +1%~+3%镀金小高开 / +4%~+5% 9431黄金甜点位 / 平低开零溢价逃生警报 / ±2%价格笼子预填单上限价。
"""

import argparse
import datetime as dt
import sys
from pathlib import Path
from typing import Dict, List, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "实盘引擎"))
from 主程序 import default_paths
from 选股行情 import fetch_sina_quotes
from 选股建池 import symbol
from 选股流程 import get_plan, save_rank
from 选股重排 import auction


def _norm_sym(raw_s: str) -> str:
    s = raw_s.strip().lower()
    if s and not s.startswith(("sh", "sz")):
        s = ("sh" if s.startswith("6") else "sz") + s
    return s


def main() -> int:
    parser = argparse.ArgumentParser(description="09:25 Real-Time Call Auction Scanner for 7-Skill Tactical Update")
    parser.add_argument("--extra", default="", help="Comma-separated extra symbols, e.g. sz300339,sh600410")
    parser.add_argument(
        "--holdings",
        default="",
        help="Optional runtime holdings (not stored in repo), format: code:cost:weight, e.g. 000158:22.36:20%%",
    )
    parser.add_argument("--date", default=dt.date.today().isoformat())
    parser.add_argument("--数据目录")
    parser.add_argument("--预案", type=Path)
    parser.add_argument("--前交易日")
    args = parser.parse_args()
    if args.date != dt.date.today().isoformat():
        parser.error("实时扫描只支持当日，历史回放请用主程序.py 选股 重排 --行情")
    rt = default_paths(args.数据目录)
    try:
        plan = get_plan(rt, args.date, cfg_path=args.预案, prev=args.前交易日)
    except (OSError, ValueError, KeyError) as exc:
        if not (args.extra or args.holdings) or args.预案:
            parser.error(str(exc))
        print(f"无可用当日预案，仅显示自选，不写排名。{exc}")
        plan = {"交易日":args.date,"候选":[]}

    idx_syms = ["sh000001", "sz399001", "sz399006"]
    portfolio_costs: Dict[str, Tuple[float, str]] = {}
    pinned_watch: List[Tuple[str, str]] = []
    if args.holdings:
        for entry in args.holdings.split(","):
            parts = [p.strip() for p in entry.split(":") if p.strip()]
            if len(parts) >= 2:
                sym = _norm_sym(parts[0])
                cost_px = float(parts[1])
                pos_str = parts[2] if len(parts) >= 3 else "持仓"
                portfolio_costs[sym] = (cost_px, pos_str)
                pinned_watch.append((sym, f"★持仓({pos_str}/成本{cost_px:.2f})"))

    watch_map: Dict[str, str] = dict(pinned_watch)
    for item in plan["候选"]:
        watch_map.setdefault(symbol(item["代码"]), f'{item["池"]} {item["题材"]} {item["角色"]}')
    if args.extra:
        for raw_s in args.extra.split(","):
            s = _norm_sym(raw_s)
            if s and s not in watch_map:
                watch_map[s] = "自定义盯盘"

    all_syms = idx_syms + list(watch_map.keys())
    quotes = fetch_sina_quotes(all_syms)

    if plan["候选"]:
        # 个人持仓和 --extra 仅用于屏幕展示，绝不进研究数据。
        tape = auction(plan,quotes)
        if tape["行情"]:
            try:
                save_rank(rt,plan,tape,"0925")
            except (ValueError,OSError) as exc:
                print(f"未新增竞价排名。{exc}")
        else:
            print("缺当日 09:25 竞价快照。仅显示当前行情，不回填竞价排名。")

    # 1. Index & Two-Market Volume
    sh = quotes.get("sh000001")
    sz = quotes.get("sz399001")
    cy = quotes.get("sz399006")
    print("=== 09:25 实时盘口闪电扫描报告 (Sina L1 极速源) ===")
    if sh and sz:
        sh_open, sh_prev, sh_cur = float(sh[1]), float(sh[2]), float(sh[3])
        ref_sh = sh_cur if sh_cur > 0 else sh_open
        sh_pct = (ref_sh / sh_prev - 1.0) * 100.0 if sh_prev > 0 else 0.0
        tot_amt_yi = (float(sh[9]) + float(sz[9])) / 1e8
        cy_pct = 0.0
        if cy and float(cy[2]) > 0:
            ref_cy = float(cy[3]) if float(cy[3]) > 0 else float(cy[1])
            cy_pct = (ref_cy / float(cy[2]) - 1.0) * 100.0
        print(
            f"[大盘快照] 时间: {sh[30]} {sh[31]} | 上证: {ref_sh:.2f} ({sh_pct:+.2f}%) | "
            f"创业板: {cy_pct:+.2f}% | 沪深累计成交额: {tot_amt_yi:.2f} 亿元\n"
        )

    print("| 代码 | 名称 | 预案角色 | 昨收 | 开盘(涨幅) | 现价(涨幅) | 成交额 | 买一封单/五档买 | 卖一压单/五档卖 | 09:25 策略信号与笼子预填价 |")
    print("| :--- | :--- | :--- | ---: | ---: | ---: | ---: | ---: | ---: | :--- |")

    for sym, role in watch_map.items():
        f = quotes.get(sym)
        if not f:
            continue
        name = f[0].replace(" ", "")
        open_px = float(f[1])
        prev_c = float(f[2])
        cur_px = float(f[3]) if float(f[3]) > 0 else open_px
        amt_yi = float(f[9]) / 1e8

        # During 09:15-09:25 before official open_px populates, bid1 (f[6]) holds indicative match price
        eff_open = open_px if open_px > 0 else float(f[6])
        open_pct = (eff_open / prev_c - 1.0) * 100.0 if (prev_c > 0 and eff_open > 0) else 0.0
        cur_pct = (cur_px / prev_c - 1.0) * 100.0 if (prev_c > 0 and cur_px > 0) else open_pct

        bid1_vol, bid1_px = float(f[10]), float(f[11])
        ask1_vol, ask1_px = float(f[20]), float(f[21])
        bid5_yuan = sum(float(f[10 + 2 * i]) * float(f[11 + 2 * i]) for i in range(5)) / 1e8
        ask5_yuan = sum(float(f[20 + 2 * i]) * float(f[21 + 2 * i]) for i in range(5)) / 1e8
        bid1_yi = bid1_vol * bid1_px / 1e8
        ask1_yi = ask1_vol * ask1_px / 1e8

        is_20cm = sym.startswith("sz30") or sym.startswith("sh68")
        limit_up = round(prev_c * (1.20 if is_20cm else 1.10), 2)
        limit_dn = round(prev_c * (0.80 if is_20cm else 0.90), 2)

        sig = []
        if eff_open >= limit_up - 0.01 and bid1_yi >= 1.0 and ask1_yi == 0:
            sig.append(f"🔒一字/涨停封{bid1_yi:.2f}亿")
        elif eff_open <= limit_dn + 0.01 and ask1_yi >= 0.5 and bid1_yi == 0:
            sig.append(f"☢️核跌停压{ask1_yi:.2f}亿")
        elif is_20cm and 3.5 <= open_pct <= 5.5:
            sig.append("🎯9431甜点高开")
        elif (not is_20cm) and 1.0 <= open_pct <= 3.5:
            sig.append("🟢+1%~+3%舒适高开")
        elif open_pct <= 0.0 and ("战法01" in role or "龙" in role):
            sig.append("⚠️平低开0溢价(防不及预期!)")
        elif open_pct >= 7.0 and not is_20cm:
            sig.append("⚠️高开>=7%防透支")

        cage_buy = round((cur_px if cur_px > 0 else eff_open) * 1.02, 2)
        cage_sell = round((cur_px if cur_px > 0 else eff_open) * 0.98, 2)
        if sym in portfolio_costs:
            cost_px, pos_str = portfolio_costs[sym]
            ref_p = cur_px if cur_px > 0 else eff_open
            pnl_pct = (ref_p / cost_px - 1.0) * 100.0 if cost_px > 0 else 0.0
            sig.insert(0, f"💰浮盈{pnl_pct:+.2f}%({pos_str})")
            sig.append(f"卖笼-2%:{cage_sell:.2f}")
        else:
            sig.append(f"买笼+2%:{cage_buy:.2f}")

        print(
            f"| `{sym[2:]}` | {name} | {role} | {prev_c:.2f} | "
            f"{eff_open:.2f}({open_pct:+.2f}%) | {cur_px:.2f}({cur_pct:+.2f}%) | {amt_yi:.2f}亿 | "
            f"{bid1_yi:.2f}亿/{bid5_yuan:.2f}亿 | {ask1_yi:.2f}亿/{ask5_yuan:.2f}亿 | {' '.join(sig)} |"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
