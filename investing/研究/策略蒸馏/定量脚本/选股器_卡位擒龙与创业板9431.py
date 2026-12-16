#!/usr/bin/env python3
"""
战法05 (`z05-chuangyeban-9431`) 与 战法01 (`z01-jingjia-kawei`) 第一层定量 联合定量筛选器

功能子命令：
1. `gem-9431`（【05·创业板9431弹性】 20cm 9431 五剔除两加分筛选 + 仙人指路候选 + 三拍 15+ 减仓测算）：
   - 严格剔除：688科创、北交所30cm、ST/次新N/C、流通盘 < 17亿微盘庄股、流通盘 >= 1000亿超级白马；
   - 环境与天数门禁：题材第3天起 触发硬红线禁止新开仓；两市 < 1.2万亿拦截 2连板+（>=40cm获利盘）；
   - 标注：+3.5%~+5.5% 竞价黄金甜点位、距低点 <=3% 成本红线、20cm 跨板高度折算 (2 * lbc)、上影线【仙人指路】次日备选与 +15%~+19% 锁顶区间。
2. `relay-ladder`（【01·竞价卡位擒龙】高低相对论空间裁决 + 能量源节点检测 + 换手卡一字 / 便宜老大 / 炸板三一备选）：
   - 自动计算全场最高连板 全场最高连板（主板 10cm 与 20cm 2x 折算），输出 9~13板（解锁 3进4 / 禁 4~8板挡刀区）vs 6~8板（下移 2进3）vs <=5板（禁盲切 3进4，满6天破局例外）空间指令；
   - 检测单梯队涨停 >= 10只 或封单合计 >= 30亿 的「能量源节点」（看一字买换手）；
   - 输出梯队换手活口、强势板次日零溢价「两步逃生法」风控表与左峰 +0.01元 暗号校验。
"""

import argparse
import sys
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
from 数据加载器 import NormalizedStockSnapshot, load_merged_snapshots  # noqa: E402


def cmd_gem_9431(args: argparse.Namespace) -> int:
    snaps = load_merged_snapshots(
        zt_json=Path(args.zt_json) if args.zt_json else None,
        zb_json=Path(args.zb_json) if args.zb_json else None,
        sina_json=Path(args.sina_json) if args.sina_json else None,
    )
    mkt_yi = args.market_turnover_yi
    t_day = args.theme_day

    print(f"=== 【05·创业板9431弹性】 20cm·9431 弹性筛选报告 (两市成交: {mkt_yi:.0f}亿 | 题材运行第 D{t_day} 天) ===")
    if t_day >= 3:
        print(
            "  [🔴 禁令一 硬熔断] 题材已进入 D3+：严禁新开仓追高任何 300 弹性票！"
            "以下列表仅用于先手底仓执行 D3 回流「15+ 减仓法」与二次背离清仓审计。\n"
        )
    elif mkt_yi < 10000.0:
        print("  [🔴 环境熔断] 两市成交 < 1.0万亿：存量电风扇轮动，全局封禁 300 追涨开仓！\n")
    elif mkt_yi < 12000.0:
        print("  [🟡 缩量降级] 两市处于 1.0~1.2万亿：强制压至极小仓，且 禁令二 严禁接力 >=2连板(40cm获利盘)标的！\n")

    passed: List[Tuple[NormalizedStockSnapshot, float, str, str]] = []
    excl_stats = {"star_bj_st": 0, "micro_cap": 0, "mega_cap": 0, "weak_40cm": 0}

    for s in snaps:
        if s.is_star or s.is_bj or s.is_st_or_new:
            if s.is_star or s.is_bj:
                excl_stats["star_bj_st"] += 1
            continue
        if not s.is_gem:
            continue
        if s.float_cap_yi < 17.0:
            excl_stats["micro_cap"] += 1
            continue
        if s.float_cap_yi >= 1000.0:
            excl_stats["mega_cap"] += 1
            continue
        if mkt_yi < 12000.0 and s.lbc >= 2:
            excl_stats["weak_40cm"] += 1
            continue

        open_pct = s.open_pct
        low_dev = ((s.open_px - s.low_px) / s.prev_close * 100.0) if (s.open_px and s.low_px and s.prev_close) else None
        upper_sh = s.upper_shadow_pct or 0.0
        eq_height = max(1, s.lbc) * 2 if s.pool_type == "ZT" else 0

        score = s.amount_yi
        tags: List[str] = []
        if open_pct is not None and 3.5 <= open_pct <= 5.8:
            score += 15.0
            tags.append(f"🎯黄金高开({open_pct:+.2f}%)")
        elif open_pct is not None:
            tags.append(f"开{open_pct:+.1f}%")

        if low_dev is not None and low_dev <= 3.0:
            score += 5.0
            tags.append(f"距低点{low_dev:.1f}%<=3%")

        if s.pool_type == "ZT":
            tags.append(f"20cm-{s.lbc}板(折主板{eq_height}板)")
        elif upper_sh >= 4.0 and s.change_pct >= 5.0:
            score += 6.0
            tags.append(f"🧭上影{upper_sh:.1f}%【仙人指路备选】")
        elif s.change_pct >= 15.0:
            tags.append("⚡触15+减仓区")

        trim_15_low = s.close * 1.15
        trim_15_high = s.close * 1.19
        stop_px = s.close * 0.96
        action = (
            f"次日15+减仓区:{trim_15_low:.2f}~{trim_15_high:.2f}元 | "
            f"-4%止损参考:{stop_px:.2f}元"
        )
        passed.append((s, score, " / ".join(tags), action))

    passed.sort(key=lambda x: -x[1])
    print(
        f"五剔除统计 -> 剔除688/北交: {excl_stats['star_bj_st']}只 | 剔除<17亿微盘: {excl_stats['micro_cap']}只 | "
        f"剔除>=1000亿白马: {excl_stats['mega_cap']}只 | 缩量剔除40cm获利盘: {excl_stats['weak_40cm']}只"
    )
    print(f"入选健康 300 弹性池: {len(passed)} 只 (展示前 {args.top_n} 只)\n")
    print("| 代码 | 名称 | 行业 | 收盘 | 涨幅 | 成交额 | 流通盘 | 9431/仙人指路特征标签 | 次日三拍风控锚点 |")
    print("| :--- | :--- | :--- | ---: | ---: | ---: | ---: | :--- | :--- |")
    for s, _, tag_str, act in passed[: args.top_n]:
        print(
            f"| `{s.code}` | {s.name} | {s.industry or '-'} | {s.close:.2f} | "
            f"{s.change_pct:+.2f}% | {s.amount_yi:.1f}亿 | {s.float_cap_yi:.1f}亿 | {tag_str} | {act} |"
        )
    return 0


def relay_baseline(snaps):
    """原版梯队与候选排序，同时供次日研究对照使用。"""
    valid_zt = [
        s for s in snaps
        if s.pool_type == "ZT" and not s.is_bj and not s.is_st_or_new and s.float_cap_yi < 1000.0
    ]
    by_tier: Dict[int, List[NormalizedStockSnapshot]] = defaultdict(list)
    max_main_lbc = 0
    max_eq_lbc = 0
    top_leaders: List[NormalizedStockSnapshot] = []

    for s in valid_zt:
        by_tier[s.lbc].append(s)
        eq = s.lbc * 2 if (s.is_gem or s.is_star) else s.lbc
        if not (s.is_gem or s.is_star) and s.lbc > max_main_lbc:
            max_main_lbc = s.lbc
        if eq > max_eq_lbc:
            max_eq_lbc = eq

    h_max = max(max_main_lbc, max_eq_lbc)
    if max_main_lbc > 0:
        top_leaders = sorted(by_tier[max_main_lbc], key=lambda x: -x.seal_fund_yi)

    target_tier = 3 if h_max >= 9 else 2
    pool_cands = sorted(
        by_tier.get(target_tier, []),
        key=lambda x: (-(1 if 5.0 <= x.turnover_pct <= 35.0 else 0), -x.amount_yi),
    )
    return by_tier, max_main_lbc, h_max, top_leaders, target_tier, pool_cands


def cmd_relay_ladder(args: argparse.Namespace) -> int:
    snaps = load_merged_snapshots(
        zt_json=Path(args.zt_json) if args.zt_json else None,
        zb_json=Path(args.zb_json) if args.zb_json else None,
        sina_json=Path(args.sina_json) if args.sina_json else None,
    )
    by_tier, max_main_lbc, h_max, top_leaders, target_tier, pool_cands = relay_baseline(snaps)
    print("=== 【01·竞价卡位擒龙】竞价三一与节点卡位擒龙 · 高低相对论梯队扫描报告 ===")
    leader_names = ", ".join(f"{x.name}({x.lbc}板/封{x.seal_fund_yi:.1f}亿)" for x in top_leaders[:3]) or "无"
    print(f"  - 主板最高连板: {max_main_lbc} 板 | 跨板折算最高空间 全场最高连板: {h_max} 板 | 最高活口: {leader_names}")

    # Space relativity verdict
    if h_max >= 9:
        print(
            "  ▶ [高低相对论: 9~13板高空间态] 4板次高确定性强；若总龙明日断板，【严禁碰 4~8板 挡刀炮灰区】，"
            "直接锁死 3板池博弈「3进4 准空间板」（选竞价秀肌肉放换手或老龙跳水同分钟分离点火）！"
        )
    elif h_max >= 6:
        print(
            "  ▶ [高低相对论: 6~8板中空间态] 若高标断板退潮，4~5板沦为主杀区，高低切重心强制下移至「2进3 节点池」！"
        )
    else:
        if args.compressed_days >= 6:
            print(
                f"  ▶ [高低相对论: 4~5板连续压制 {args.compressed_days} 天极值破局点!] "
                "解锁破局龙试错（须绑定次日次高梯队大单一字助攻预期，否则证伪离场）！"
            )
        else:
            print(
                "  ▶ [高低相对论: <=5板低空间压缩态] 常规禁套用切 3进4 公式（属摸顶天花板），聚焦首板/1进2或能量源换手前排！"
            )

    # Energy source tier check
    print("\n[1] 连板梯队分布与「能量源节点（>=10只涨停或封单>=30亿）」检测：")
    print("| 连板身位 | 涨停家数 | 梯队合计封单 | 能量源定性 | 梯队前排代表 (封单 / 换手率 / 首封时间) |")
    print("| :---: | :---: | ---: | :--- | :--- |")
    for tier in sorted(by_tier.keys(), reverse=True):
        group = sorted(by_tier[tier], key=lambda x: (-x.seal_fund_yi, x.first_seal_hhmmss or "999999"))
        tot_seal = sum(x.seal_fund_yi for x in group)
        is_energy = (len(group) >= 10 or tot_seal >= 30.0) and tier >= 2
        e_tag = "🔥 能量源梯队(看一字买换手!)" if is_energy else ("🛡️ 挡刀慎碰区" if (h_max >= 9 and 4 <= tier <= 8) else "常规梯队")
        reps = "；".join(
            f"{x.name}(封{x.seal_fund_yi:.1f}亿/换{x.turnover_pct:.1f}%/{(x.first_seal_hhmmss or '')[:4]})"
            for x in group[:3]
        )
        print(f"| **{tier}板** | {len(group)} 家 | {tot_seal:.1f}亿 | {e_tag} | {reps} |")

    # Turnover vs One-word & 3->4 / 2->3 candidates + Two-step escape reminders
    print(f"\n[2] 明日重点节点备选池（{target_tier}进{target_tier+1} 换手活口 & 强势板零溢价两步逃生监控）：")
    for x in pool_cands[:6]:
        mode_hint = (
            "一字/缩量强板 -> 明日若平低开0溢价：09:25砍50%、09:30不秒板清50%！"
            if x.turnover_pct < 5.0
            else f"充分换手({x.turnover_pct:.1f}%) -> 适合博弈换手卡一字 / 竞价秀肌肉晋级 (左峰暗号参考:{x.close + 0.01:.2f}元)"
        )
        print(f"  - `{x.code}` {x.name} ({x.industry or '-'}, 成交{x.amount_yi:.1f}亿, 流通{x.float_cap_yi:.0f}亿): {mode_hint}")

    # Fried-board 3-1 watch pool (ZBPool high turnover core)
    zb_cores = [
        s for s in snaps
        if s.pool_type == "ZB" and not s.is_bj and not s.is_st_or_new and 15.0 <= s.float_cap_yi < 500.0 and s.amount_yi >= 8.0
    ]
    zb_cores.sort(key=lambda x: -x.amount_yi)
    if zb_cores:
        print("\n[3] 明日「炸板三一（烂板弱转强）」观察池（须次日 09:25 爆量高开 + 静态DDE>=3000万确认）：")
        for z in zb_cores[:5]:
            print(
                f"  - `{z.code}` {z.name} (今日收{z.change_pct:+.2f}%, 爆量{z.amount_yi:.1f}亿, 换手{z.turnover_pct:.1f}%): "
                f"明日唯有竞价三一高开转强可看，低开贴边杀严禁接！"
            )

    if args.left_high is not None:
        print(f"\n[4] 能量源「左峰最高价 + 0.01元」操盘暗号校验：左峰 {args.left_high:.2f} 元 -> 精准目标竞价开盘价 = {args.left_high + 0.01:.2f} 元")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="第一层定量 Screener for S5 GEM 20cm 9431 与 战法01 Leader Relay")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_gem = sub.add_parser("gem-9431", help="Filter 300 GEM 20cm stocks under 9431 & Fairy-Guide rules")
    p_gem.add_argument("--zt-json", help="Path to Eastmoney getTopicZTPool.json")
    p_gem.add_argument("--zb-json", help="Path to Eastmoney getTopicZBPool.json")
    p_gem.add_argument("--sina-json", help="Path to Sina 行情原始数据.json")
    p_gem.add_argument("--market-turnover-yi", type=float, default=15000.0, help="Total market turnover in 100M RMB")
    p_gem.add_argument("--theme-day", type=int, default=1, help="Current day index of the major theme (1, 2, 3...)")
    p_gem.add_argument("--top-n", type=int, default=10)
    p_gem.set_defaults(func=cmd_gem_9431)

    p_rel = sub.add_parser("relay-ladder", help="Analyze board ladder space relativity, energy source tiers, and 3->4 / 2->3 pools")
    p_rel.add_argument("--zt-json", required=True, help="Path to Eastmoney getTopicZTPool.json")
    p_rel.add_argument("--zb-json", help="Path to Eastmoney getTopicZBPool.json")
    p_rel.add_argument("--sina-json", help="Path to Sina 行情原始数据.json")
    p_rel.add_argument("--compressed-days", type=int, default=0, help="Days consecutive max height compressed at 4~5 boards")
    p_rel.add_argument("--left-high", type=float, help="Optional left peak price to compute +0.01 RMB auction signal")
    p_rel.set_defaults(func=cmd_relay_ladder)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
