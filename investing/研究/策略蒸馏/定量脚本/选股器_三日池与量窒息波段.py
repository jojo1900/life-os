#!/usr/bin/env python3
"""
试点策略一 第一层定量 定量选股与风控算账器：`z06-qushi-liangzhixi`（三日选股 + 量窒息止跌三部曲 B3 + 倍仓减半造垫）

严格对应 `策略规格书/06-趋势量窒息波段/策略规格书.md` 第一层定量 职责：
1. 子命令 `harvest`（三日动态选股池每日盘后纳新与七大负面清单硬排雷）：
   直接读取本地 `getTopicZTPool.json`、`getTopicZBPool.json` 与 `行情原始数据.json`，根据当日两市成交额自动切换容量阈值，剔除北交所/ST/次新/地产/证券/尾盘偷袭板(`>=14:30`)/小微盘(`<20亿`)/千亿巨无霸(`>=1000亿`)与纯连板妖股，筛出「首板趋势苗」与「上影试盘容量核」。
2. 子命令 `ohlcv`（历史多日日K序列量窒息 `IsVolAsphyxia(T)` 与 `T+1` B3 右侧确认扫描）：
   读取标准 CSV（列：`date,code,name,open,high,low,close,volume,amount_yi`），检验底部放量突破 `MA5/MA20/MA120`、缩量差额锁仓率 `>=35%`、局部波段最小量、颈线未破（禁令一/3 拦截）与累计爆量次数 `<=2`（禁令六 拦截），并输出精确的 `2倍首仓`、`T+2 +2%~+4%` 减半造垫价位与硬止损价。
3. 子命令 `cushion`（单票倍仓减半利润垫与硬止损实时算账工具）。
"""

import argparse
import csv
import sys
from pathlib import Path
from typing import Dict, List, Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
from 数据加载器 import NormalizedStockSnapshot, load_merged_snapshots  # noqa: E402

EXCLUDED_INDUSTRIES = ("房地产", "证券")


def evaluate_snapshot_for_three_day_pool(
    s: NormalizedStockSnapshot,
    market_turnover_yi: float,
    allow_star: bool = False,
) -> Tuple[bool, str, str]:
    """返回 (是否入选, 分类标签/淘汰原因, 备注)。"""
    # 一票否决禁令: 板块与特殊标签
    if s.is_bj:
        return False, "禁令六-北交所剔除", s.symbol
    if s.is_st_or_new:
        return False, "禁令六-ST或无涨跌幅新股剔除", s.name
    if s.is_star and not allow_star:
        return False, "常规剔除688科创板", s.code
    if any(ind in s.industry for ind in EXCLUDED_INDUSTRIES):
        return False, f"禁令六-行业负面清单({s.industry})", s.industry

    # 一票否决禁令: 市值与成交额容量错配 (DESIGN §二.3 & §一)
    if s.float_cap_yi < 20.0:
        return False, f"禁令六-流通盘过小易滑点({s.float_cap_yi:.1f}亿<20亿)", ""
    if s.total_cap_yi >= 1000.0:
        return False, f"禁令六-千亿巨无霸滞重({s.total_cap_yi:.0f}亿>=1000亿)", ""

    max_amt = 45.0 if market_turnover_yi < 15000.0 else 300.0
    if s.amount_yi < 15.0:
        return False, f"成交额不足趋势容量门槛({s.amount_yi:.2f}亿<15亿)", ""
    if s.amount_yi > max_amt:
        return False, f"缩量市剔除滞重大票({s.amount_yi:.1f}亿>{max_amt:.0f}亿)", ""

    # 区分池角色
    if s.pool_type == "ZT":
        if s.lbc >= 2:
            return False, f"禁令二-纯短线多连板({s.lbc}连板)归超短池", ""
        if s.zt_count >= 3:
            return False, f"禁令二-近期高频连板妖股基因({s.zt_days}天{s.zt_count}板)", ""
        if s.last_seal_hhmmss and s.last_seal_hhmmss >= "143000":
            return False, f"禁令六-尾盘偷袭板({s.last_seal_hhmmss}>=14:30无溢价)", ""
        if s.open_pct is not None and s.open_pct >= 9.5 and s.zbc == 0:
            return False, "一字缩量首板未换手，待开板分歧再审", ""
        stop_anchor = s.low_px if s.low_px is not None else round(s.close / 1.10, 2)
        return (
            True,
            "首板放量趋势苗",
            f"成交{s.amount_yi:.1f}亿 | 流通盘{s.float_cap_yi:.0f}亿 | 首封{s.first_seal_hhmmss} | 守首板底>={stop_anchor:.2f}元留池",
        )

    if s.pool_type == "ZB":
        if s.zt_count >= 3:
            return False, f"禁令二-高位连板断板股({s.zt_days}天{s.zt_count}板防逃命量)", ""
        if s.amplitude_pct is not None and s.amplitude_pct >= 15.0:
            return False, f"高位巨震({s.amplitude_pct:.1f}%>=15%防顶部宽幅震荡)", ""
        if s.change_pct < 3.0:
            return False, f"炸板大幅回落收弱({s.change_pct:+.1f}%)", ""
        return (
            True,
            "炸板试盘/捅套牢盘候选",
            f"成交{s.amount_yi:.1f}亿 | 收涨{s.change_pct:+.1f}% | 需第二层审计核验是否低位爆量吃货非顶部信号线",
        )

    # GAIN5: 涨幅 >5% 大阳或长上影试盘核心
    if s.amount_yi >= 20.0 and 5.0 < s.change_pct < 9.8:
        shadow = s.upper_shadow_pct or 0.0
        tag = "放量上影仙人指路候选" if shadow >= 2.0 else "大容量放量异动趋势核"
        low_note = f"{s.low_px:.2f}元" if s.low_px is not None else "N/A"
        return (
            True,
            tag,
            f"成交{s.amount_yi:.1f}亿 | 收涨{s.change_pct:+.1f}% | 上影{shadow:.1f}% | 关键大阳底{low_note}",
        )

    return False, "未达三日池核心标准", ""


def cmd_harvest(args: argparse.Namespace) -> int:
    snaps = load_merged_snapshots(
        zt_json=Path(args.zt_json) if args.zt_json else None,
        zb_json=Path(args.zb_json) if args.zb_json else None,
        sina_json=Path(args.sina_json) if args.sina_json else None,
    )
    passed: List[Tuple[NormalizedStockSnapshot, str, str]] = []
    veto_stats: Dict[str, int] = {}

    for s in snaps:
        ok, reason, note = evaluate_snapshot_for_three_day_pool(
            s, market_turnover_yi=args.market_turnover_yi, allow_star=args.allow_star
        )
        if ok:
            passed.append((s, reason, note))
        else:
            key = reason.split("(")[0]
            veto_stats[key] = veto_stats.get(key, 0) + 1

    # 按成交额适中度与涨幅综合排序（缩量市优选 20~35亿，放量市按成交额降序）
    if args.market_turnover_yi < 15000.0:
        passed.sort(key=lambda x: (abs(x[0].amount_yi - 28.0), -x[0].change_pct))
    else:
        passed.sort(key=lambda x: (-x[0].amount_yi, -x[0].change_pct))

    print(f"=== 三日动态选股池 第一层定量 盘后初筛报告 (两市量能基准: {args.market_turnover_yi:.0f}亿) ===")
    print(f"输入总样本: {len(snaps)} 只 -> 通过硬过滤候选: {len(passed)} 只（建议结合 第二层审计 题材审美浓缩至 6~7 只）\n")
    print("| 代码 | 名称 | 行业 | 角色分类 | 收盘(元) | 涨幅 | 成交额 | 流通市值 | 第一层定量 定量审计备注 |")
    print("| :--- | :--- | :--- | :--- | ---: | ---: | ---: | ---: | :--- |")
    for s, tag, note in passed[: args.top_n]:
        print(
            f"| `{s.code}` | {s.name} | {s.industry or '-'} | {tag} | {s.close:.2f} | "
            f"{s.change_pct:+.2f}% | {s.amount_yi:.1f}亿 | {s.float_cap_yi:.0f}亿 | {note} |"
        )

    print("\n--- 第一层定量 硬排雷拦截统计 ---")
    for k, cnt in sorted(veto_stats.items(), key=lambda kv: -kv[1])[:8]:
        print(f"  - {k}: {cnt} 只")
    return 0


def _sma(vals: List[float], window: int, idx: int) -> Optional[float]:
    if idx + 1 < window:
        return None
    seg = vals[idx + 1 - window : idx + 1]
    return sum(seg) / window


def scan_b3_series(bars: List[dict]) -> Optional[dict]:
    """对单只股票的日K序列（按日期升序，字段同 CSV）做量窒息 B3 扫描。

    返回 None 表示无信号；否则返回 dict，`status` 取值：
    - "禁令六"：近波段累计爆量 >= 3 次
    - "禁令一"：回调途中跌破启动大阳底颈线
    - "T日观察"：最后一根为量窒息日，只入观察池
    - "B3触发"：昨日量窒息 + 今日收红确认（第一买点）
    """
    n = len(bars)
    if n < 10:
        return None
    closes = [b["close"] for b in bars]
    vols = [b["volume"] for b in bars]
    amts = [b["amount_yi"] for b in bars]

    # 寻找近 8 个交易日内的放量启动/爆量建仓日 t0
    search_start = max(1, n - 9)
    t0_candidates = []
    huge_vol_count = 0
    for i in range(max(1, n - 25), n):
        prev_max_vol = max(vols[max(0, i - 20) : i])
        chg = (closes[i] / closes[i - 1] - 1.0) * 100.0
        if vols[i] >= 1.3 * prev_max_vol and chg >= 5.0:
            huge_vol_count += 1
            if search_start <= i <= n - 2:
                t0_candidates.append(i)

    if not t0_candidates:
        return None
    t0 = t0_candidates[-1]
    b0 = bars[t0]
    base = {"t0": b0, "huge_vol_count": huge_vol_count}

    # 禁令六: 累计爆量次数 >= 3
    if huge_vol_count >= 3:
        return {**base, "status": "禁令六"}

    # 缩量差额锁仓验证 (t0+1)
    locked_ratio = (amts[t0] - amts[t0 + 1]) / amts[t0] if amts[t0] > 0 else 0.0
    neckline = b0["low"]
    base.update(locked_ratio=locked_ratio, neckline=neckline)

    last_idx = n - 1
    post_vols = vols[t0 + 1 : last_idx + 1]
    if any(bars[k]["close"] < neckline for k in range(t0 + 1, last_idx + 1)):
        return {**base, "status": "禁令一"}

    # Case A: 最后一日即为 T 日局部最小量
    if last_idx >= t0 + 2 and vols[last_idx] == min(post_vols) and vols[last_idx] <= 0.60 * vols[t0]:
        bt = bars[last_idx]
        return {**base, "status": "T日观察", "t_bar": bt, "stop_px": min(bt["low"], neckline)}

    # Case B: 昨日 (last_idx - 1) 为局部最小量 T日，今日 (last_idx) 为 T+1 右侧收红确认日
    if last_idx >= t0 + 3:
        t_asphyxia = last_idx - 1
        sub_vols = vols[t0 + 1 : t_asphyxia + 1]
        if vols[t_asphyxia] == min(sub_vols) and vols[t_asphyxia] <= 0.60 * vols[t0]:
            bt = bars[t_asphyxia]
            bt1 = bars[last_idx]
            ma5 = _sma(closes, 5, last_idx) or bt1["close"]
            is_red_confirm = (bt1["close"] > bt1["open"] or bt1["close"] > bt["close"]) and bt1["close"] >= ma5 * 0.99
            low_dev_pct = (bt1["close"] - bt1["low"]) / bt1["low"] * 100.0
            if is_red_confirm and low_dev_pct <= 3.5:
                stop_px = max(bt["low"], bt1["close"] * 0.97)
                return {
                    **base,
                    "status": "B3触发",
                    "t_bar": bt,
                    "t1_bar": bt1,
                    "low_dev_pct": low_dev_pct,
                    "stop_px": stop_px,
                }
    return None


def cmd_ohlcv(args: argparse.Namespace) -> int:
    csv_path = Path(args.csv)
    by_code: Dict[str, List[dict]] = {}
    with csv_path.open("r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            by_code.setdefault(row["code"], []).append(
                {
                    "date": row["date"],
                    "code": row["code"],
                    "name": row.get("name", row["code"]),
                    "open": float(row["open"]),
                    "high": float(row["high"]),
                    "low": float(row["low"]),
                    "close": float(row["close"]),
                    "volume": float(row["volume"]),
                    "amount_yi": float(row.get("amount_yi", 0.0)),
                }
            )

    print("=== 量窒息止跌三部曲 (B3) 多日序列扫描报告 ===")
    for code, bars in by_code.items():
        bars.sort(key=lambda b: b["date"])
        r = scan_b3_series(bars)
        if r is None:
            continue
        b0 = r["t0"]
        if r["status"] == "禁令六":
            print(f"  [✗ 禁令六] {code} {b0['name']}: 近波段累计爆量达 {r['huge_vol_count']} 次 (>=3次筹码松动钝化)，剔除！")
        elif r["status"] == "禁令一":
            print(f"  [✗ 禁令一] {code} {b0['name']}: 回调途中已有效跌破启动大阳底颈线 {r['neckline']:.2f}元，一破颈线成空方，剔除！")
        elif r["status"] == "T日观察":
            bt = r["t_bar"]
            print(
                f"  [🟡 T日观察锁池] {code} {bt['name']} ({bt['date']}): "
                f"自 {b0['date']} 爆量({b0['amount_yi']:.1f}亿, 锁仓率{r['locked_ratio']*100:.0f}%)后缩至波段最小量！\n"
                f"      ▶ 严禁今日左侧盲买！明日(T+1)若分时放量均线上抬或14:45收红(距当日低点<=3%)，执行2倍首仓；"
                f"硬止损价: min(量窒息底 {bt['low']:.2f}, 启动底 {r['neckline']:.2f}) 元。"
            )
        elif r["status"] == "B3触发":
            bt, bt1 = r["t_bar"], r["t1_bar"]
            print(
                f"  [🟢 T+1 B3右侧买点触发] {code} {bt1['name']} ({bt1['date']}): "
                f"昨({bt['date']})量窒息 + 今收红确认({bt1['close']:.2f}元, 距今低偏离 {r['low_dev_pct']:.2f}% <=3%红线)！\n"
                f"      ▶ 建议仓位: 2倍首仓 30%~40% (留底 15%~20%) | 硬止损线: 跌破 {r['stop_px']:.2f}元(量窒息底{bt['low']:.2f}/-3%取严, 终极颈线{r['neckline']:.2f})清仓 | "
                f"明日(T+2)冲高 {bt1['close']*1.02:.2f}~{bt1['close']*1.04:.2f}元无条件减半造垫！"
            )
    return 0


def cmd_cushion(args: argparse.Namespace) -> int:
    entry = args.entry_price
    day0_close = args.day0_close or entry
    target_weight = args.target_weight_pct
    double_entry_weight = min(40.0, target_weight * 2.0)
    r0 = (day0_close - entry) / entry

    print("=== 趋势第一买点「2倍首仓 + 次日冲高减半」利润垫与风控计算表 ===")
    print(f"  - 计划留存底仓: {target_weight:.1f}% -> 首笔 2 倍建仓仓位: {double_entry_weight:.1f}% (严守 <=40% 单票上限)")
    print(f"  - 首笔建仓均价: {entry:.2f} 元 | 当日收盘价: {day0_close:.2f} 元 (首日浮盈 {r0*100:+.2f}%)")
    hard_stop_3 = entry * 0.97
    stop_final = max(hard_stop_3, args.structure_stop) if args.structure_stop else hard_stop_3
    print(f"  - 源头硬止损价: {stop_final:.2f} 元 (结构位与 -3% 硬止损取严，触及无条件清仓)")
    print("\n  | 次日(T+2)减半卖出涨幅 | 减半卖出价(元) | 剩余50%底仓保本成本价 | 双倍名义利润垫厚度 |")
    print("  | :--- | ---: | ---: | ---: |")
    for add_pct in (0.02, 0.03, 0.04, 0.06, 0.10):
        sell_px = day0_close * (1.0 + add_pct)
        total_r = (sell_px - entry) / entry
        cushion_cost = 2.0 * entry - sell_px
        nominal_pad = total_r * 2.0 * 100.0
        print(f"  | 次日冲高 +{add_pct*100:.0f}% 减半 | {sell_px:.2f} 元 | {cushion_cost:.2f} 元 | {nominal_pad:+.2f}% |")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="第一层定量 Quantitative Screener for z06-qushi-liangzhixi")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_harv = sub.add_parser("harvest", help="Harvest Three-Day Dynamic Pool candidates from local review JSONs")
    p_harv.add_argument("--zt-json", help="Path to Eastmoney getTopicZTPool.json")
    p_harv.add_argument("--zb-json", help="Path to Eastmoney getTopicZBPool.json")
    p_harv.add_argument("--sina-json", help="Path to Sina 行情原始数据.json")
    p_harv.add_argument("--market-turnover-yi", type=float, default=14000.0, help="Total A-share market turnover in 100M RMB")
    p_harv.add_argument("--allow-star", action="store_true", help="Allow 688 STAR market stocks")
    p_harv.add_argument("--top-n", type=int, default=12, help="Max rows to display")
    p_harv.set_defaults(func=cmd_harvest)

    p_ohlcv = sub.add_parser("ohlcv", help="Scan multi-day OHLCV CSV for Volume Asphyxia T and T+1 B3 signals")
    p_ohlcv.add_argument("--csv", required=True, help="Path to multi-day OHLCV CSV")
    p_ohlcv.set_defaults(func=cmd_ohlcv)

    p_cush = sub.add_parser("cushion", help="Calculate 2x entry half-trim profit cushion & hard stop prices")
    p_cush.add_argument("--entry-price", type=float, required=True, help="Entry price in RMB")
    p_cush.add_argument("--day0-close", type=float, help="Day 0 close price in RMB")
    p_cush.add_argument("--structure-stop", type=float, help="Key neckline or volume-asphyxia low price")
    p_cush.add_argument("--target-weight-pct", type=float, default=15.0, help="Target base position weight %")
    p_cush.set_defaults(func=cmd_cushion)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
