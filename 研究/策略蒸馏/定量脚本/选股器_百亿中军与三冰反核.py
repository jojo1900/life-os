#!/usr/bin/env python3
"""
战法04 (`z04-baiyi-zhongjun`) 与 战法03 (`z03-sanbing-fanhe`) 第一层定量 联合定量筛选与算账器

功能子命令：
1. `capacity-scan`（【04·百亿中军爆量】盘后初筛与高开/巨震排雷）：
   读取本地 `getTopicZTPool.json`、`getTopicZBPool.json`、`行情原始数据.json`，根据两市成交额自动切换容量门禁（`<1.2万亿` 砍掉 `>=50亿` 滞重股），筛选成交 `>=20亿` 且静态流通盘 `>=70亿` 的容量核心，并自动标注次日 `+1%~+3%` 黄金表态区、`+5%~+6%` 高危缩量冲板区与振幅 `>=15%` 顶部信号线预警。
2. `capacity-math`（【04·百亿中军爆量】浮盈乖离算账 + 套牢量首5m/15m消化率算账 + 机构话语权与 5% 举牌条件排除算子）。
3. `anti-nuclear-calc`（【03·三冰反核地天板】09:24:45 同额涨价未成交踏空委买算账 + 30cm空间感与距地板 <=1%/<=2% 极限挂单价测算）。
"""

import argparse
import sys
from pathlib import Path
from typing import List, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
from 数据加载器 import NormalizedStockSnapshot, load_merged_snapshots  # noqa: E402


def cmd_capacity_scan(args: argparse.Namespace) -> int:
    snaps = load_merged_snapshots(
        zt_json=Path(args.zt_json) if args.zt_json else None,
        zb_json=Path(args.zb_json) if args.zb_json else None,
        sina_json=Path(args.sina_json) if args.sina_json else None,
    )
    mkt_yi = args.market_turnover_yi
    print(f"=== 【04·百亿中军爆量】 第一层定量 扫描报告 (两市成交额基准: {mkt_yi:.0f}亿) ===")
    if mkt_yi < 12000.0:
        print("  [⚠️ 环境门禁降级] 两市成交 < 1.2万亿：强制触发规则剔除单日成交 >= 50亿 的滞重大票，容量上限锁死 20~49亿！\n")

    candidates: List[Tuple[NormalizedStockSnapshot, str, str]] = []
    vetoed_heavy = 0
    for s in snaps:
        if s.is_bj or s.is_st_or_new:
            continue
        if s.amount_yi < 20.0 or s.float_cap_yi < 70.0:
            continue
        if mkt_yi < 12000.0 and s.amount_yi >= 50.0:
            vetoed_heavy += 1
            continue

        # 定性分类与次日应对提示
        amp = s.amplitude_pct or 0.0
        if s.pool_type == "ZB" and amp >= 14.0:
            role = "⚠️ 巨量炸板宽幅震荡"
            plan = f"套牢额{s.amount_yi:.1f}亿：明日首5分钟需>{s.amount_yi*0.25:.1f}亿消化，低开贴边杀必清"
        elif s.pool_type == "ZT":
            seal_warn = " [封单<4000万防核!]" if s.seal_fund_yi < 0.40 and s.zbc > 0 else ""
            role = f"🟢 容量涨停中军({s.lbc}板){seal_warn}"
            plan = (
                f"明日+1%~+3%({s.close*1.01:.2f}~{s.close*1.03:.2f})小高开舒适；"
                f"忌+5%~+6%缩量<=1/5({s.amount_yi*0.2:.1f}亿)冲板必卖"
            )
        else:
            s3_str = f"{s.low_px:.2f}" if s.low_px else "N/A"
            role = "🔵 大容量放量趋势中军"
            plan = f"核验是否250日真爆量(>=1.3x次高)；守第三道支撑(爆量最低价){s3_str}元，偏均线>=5%分批减"
        candidates.append((s, role, plan))

    candidates.sort(key=lambda x: -x[0].amount_yi)
    print(f"符合容量中军门槛: {len(candidates)} 只 (因缩量门禁剔除 >=50亿 大票: {vetoed_heavy} 只)\n")
    print("| 代码 | 名称 | 行业 | 状态定性 | 收盘(元) | 涨幅 | 成交额 | 流通市值 | 次日定量算账与风控基准 |")
    print("| :--- | :--- | :--- | :--- | ---: | ---: | ---: | ---: | :--- |")
    for s, role, plan in candidates[: args.top_n]:
        print(
            f"| `{s.code}` | {s.name} | {s.industry or '-'} | {role} | {s.close:.2f} | "
            f"{s.change_pct:+.2f}% | **{s.amount_yi:.1f}亿** | {s.float_cap_yi:.0f}亿 | {plan} |"
        )
    return 0


def cmd_capacity_math(args: argparse.Namespace) -> int:
    print("=== 【04·百亿中军爆量】「浮盈/套牢两本大账 & 机构 5% 举牌条件排除」核算报告 ===")
    prev_c = args.prev_close
    vwap = args.intraday_vwap
    cur_p = args.current_price
    est_amt = args.est_daily_turnover_yi

    vwap_pct = (vwap / prev_c - 1.0) * 100.0
    cur_pct = (cur_p / prev_c - 1.0) * 100.0
    dev_pct = cur_pct - vwap_pct
    limit_px = round(prev_c * (1.20 if args.is_20cm else 1.10), 2)
    gift_yi = est_amt * ((limit_px - vwap) / vwap)

    print("\n[1] 百亿浮盈算账法（分时均价黄线乖离审计）：")
    print(f"  - 昨收: {prev_c:.2f}元 | 当前分时均价(VWAP): {vwap:.2f}元 ({vwap_pct:+.2f}%) | 现价: {cur_p:.2f}元 ({cur_pct:+.2f}%)")
    print(f"  - 实时均线乖离度: {dev_pct:+.2f}% | 若强封涨停({limit_px:.2f}元)需向场内 {est_amt:.0f}亿 资金白送浮盈: 约 {gift_yi:.2f} 亿元")
    if est_amt >= 50.0 and dev_pct >= 5.0 and cur_p < limit_px:
        print("  ▶ 裁决: [🔴 立即分批减仓!] 日成交>=50亿大票乖离>=5%且未秒封，99.5%遭获利盘砸落，严禁幻想格局！")
    else:
        print(f"  ▶ 裁决: [🟢 乖离可控] 未达 >=5% 强制减仓阈值（上方预警减仓价: {vwap + prev_c*0.05:.2f} 元）。")

    if args.prev_trapped_yi and args.first_5m_yi is not None:
        ratio_5m = args.first_5m_yi / args.prev_trapped_yi * 100.0
        print("\n[2] 隔日巨量套牢盘消化算账法：")
        print(
            f"  - 昨日套牢成交额: {args.prev_trapped_yi:.1f}亿 | 今日首 5分K 成交: {args.first_5m_yi:.2f}亿 "
            f"(消化率 {ratio_5m:.1f}%，剩余约 {max(0.0, args.prev_trapped_yi - args.first_5m_yi):.1f}亿 未表态)"
        )
        if ratio_5m <= 25.0:
            print("  ▶ 裁决: [🔴 缩量冲解套区必减!] 首5m消化率<=25%，除非30亿+巨单焊死涨停，否则早盘冲高必减仓/解套出局！")
        else:
            print("  ▶ 裁决: [🟢 攻击量能充沛] 首5m消化率>25%，可继续观察分时均线承接。")

    if args.inst_cum_buy_yi and args.inst_today_sell_yi is not None:
        net_pct = (args.inst_cum_buy_yi / est_amt * 100.0) if est_amt > 0 else 0.0
        retain_pct = (args.inst_cum_buy_yi - args.inst_today_sell_yi) / args.inst_cum_buy_yi * 100.0
        print("\n[3] 正规机构话语权与突发跌停「5% 举牌锁仓半年」条件排除推导：")
        print(f"  - 机构前期累计净买: {args.inst_cum_buy_yi:.2f}亿 (参考成交占比 {net_pct:.1f}%) | 跌停日机构卖出: {args.inst_today_sell_yi:.2f}亿")
        if args.inst_cum_buy_yi >= 20.0:
            print("  ▶ 裁决: [✗ 禁令三 弹药透支] 单日净买>=20亿打光多头弹药，次日严禁接力防闷杀！")
        elif args.inst_cum_buy_yi <= 0.75:
            print("  ▶ 裁决: [✗ 禁令四 鸡肋小榜] 机构买额<=7500万无主导话语权，放弃！")
        elif args.inst_today_sell_yi > 0 and retain_pct >= 85.0:
            print(
                f"  ▶ 数学排除结论: ① 卖出 {args.inst_today_sell_yi:.2f}亿 > 0 -> 100%反证收盘持股<=5%未触发举牌锁半年；"
                f"② 底仓留存率高达 {retain_pct:.1f}% (>=85%) -> 100%排除割肉A杀！\n"
                f"  ▶ 唯一锁定解: [🟢 次日必高开自救修复] 在机构成本线及以下低吸，T+2大幅高开重仓兑现！"
            )
    return 0


def cmd_anti_nuclear(args: argparse.Namespace) -> int:
    print("=== S3 三冰反核与地天板确定性算账报告 ===")
    peak = args.peak_price
    prev_c = args.prev_close
    floor_px = round(prev_c * 0.90, 2)
    drawdown_pct = (peak - floor_px) / peak * 100.0
    max_std_buy = round(floor_px + prev_c * 0.02, 2)
    max_retreat_buy = round(floor_px + prev_c * 0.01, 2)

    print(f"  - 阶段最高价: {peak:.2f}元 | 昨收: {prev_c:.2f}元 | 今日跌停地板价: {floor_px:.2f}元")
    print(f"  - 触及跌停累计回撤幅度: -{drawdown_pct:.2f}% (30cm空间感门槛 >=30%，量化/地天基因下限 >=20%)")
    if drawdown_pct < 20.0 and not args.has_umbrella:
        print("  ▶ 空间审计: [✗ 禁令二 拦截!] 回撤不足20%且无主升强一字保护伞，拉升5%~6%必遭微亏解套盘砸死，严禁翘板！")
    else:
        print("  ▶ 空间审计: [🟢 通过] 场内套牢盘拉地天仍未回本(或具强一字保护伞)，拉升途中解套抛压极轻。")

    print(f"  - 常规四大模型极限买入红线 (距地板 <=2%): <= {max_std_buy:.2f} 元 (超过此价原则放弃)")
    print(f"  - A杀期撤退龙极限首翘红线 (距地板 <=1%): <= {max_retreat_buy:.2f} 元 (翻红出水 >{prev_c:.2f}元 绝对禁追!)")

    if args.auction_match_yi is not None and args.unfilled_bid_yi is not None:
        real_rush = max(0.0, args.auction_match_yi - args.stack_up_yi) + args.unfilled_bid_yi
        print("\n  [09:24:45 同额涨价抢筹真实资金核算]:")
        print(
            f"  - 09:25匹配成交: {args.auction_match_yi:.2f}亿 | 下方水下未成交踏空委买: {args.unfilled_bid_yi:.2f}亿 "
            f"-> 真实抢筹总资金约 {real_rush:.2f} 亿元！"
        )
        if args.unfilled_bid_yi >= args.auction_match_yi:
            print("  ▶ 竞价裁决: [🟢 强反核信号确立] 踏空委买盘充沛，09:30核验首分钟成交额 > 竞价额且开盘涨幅<+3%即可介入！")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="第一层定量 Screener & Math Engine for S4 Capacity Core 与 战法03 Anti-Nuclear")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_scan = sub.add_parser("capacity-scan", help="Scan local review JSONs for S4 capacity cores")
    p_scan.add_argument("--zt-json", help="Path to Eastmoney getTopicZTPool.json")
    p_scan.add_argument("--zb-json", help="Path to Eastmoney getTopicZBPool.json")
    p_scan.add_argument("--sina-json", help="Path to Sina 行情原始数据.json")
    p_scan.add_argument("--market-turnover-yi", type=float, default=16000.0, help="Total market turnover in 100M RMB")
    p_scan.add_argument("--top-n", type=int, default=12)
    p_scan.set_defaults(func=cmd_capacity_scan)

    p_math = sub.add_parser("capacity-math", help="Run S4 floating-profit, trapped-digestion, and 5% placard math")
    p_math.add_argument("--prev-close", type=float, required=True)
    p_math.add_argument("--intraday-vwap", type=float, required=True)
    p_math.add_argument("--current-price", type=float, required=True)
    p_math.add_argument("--est-daily-turnover-yi", type=float, required=True)
    p_math.add_argument("--is-20cm", action="store_true")
    p_math.add_argument("--prev-trapped-yi", type=float)
    p_math.add_argument("--first-5m-yi", type=float)
    p_math.add_argument("--inst-cum-buy-yi", type=float)
    p_math.add_argument("--inst-today-sell-yi", type=float)
    p_math.set_defaults(func=cmd_capacity_math)

    p_anti = sub.add_parser("anti-nuclear-calc", help="Run S3 30cm space & 09:24:45 unfilled bid math")
    p_anti.add_argument("--peak-price", type=float, required=True)
    p_anti.add_argument("--prev-close", type=float, required=True)
    p_anti.add_argument("--has-umbrella", action="store_true")
    p_anti.add_argument("--auction-match-yi", type=float)
    p_anti.add_argument("--unfilled-bid-yi", type=float)
    p_anti.add_argument("--stack-up-yi", type=float, default=0.30)
    p_anti.set_defaults(func=cmd_anti_nuclear)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
