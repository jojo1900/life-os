#!/usr/bin/env python3
"""
试点策略二 Layer 1 定量梯队排位与炸板防核筛查器：`front-row-board-dip`（前排被动首炸低接 · 炸板6原则）

严格对应 `specs/front-row-board-dip/STRATEGY_DESIGN.md` Layer 1 职责：
1. 同行业/同身位四步精准排序（连板身位 lbc -> 首次封板时间 fbt -> 10分钟内按封单额 fund 修正 -> 全程未开板 zbc==0 优先）；
2. 对当日开板回封（T字板/烂板）与未回封炸板股执行「三一成本红线（距日内低点<=3%）」与 Hard Veto 定量审计：
   - 自动拦截 Veto 1（水下 <=-3% 深拉摸板再炸板，潜伏盘手握 12%+ 暴利浮盈）；
   - 自动拦截 Veto 5（14:30 后尾盘偷袭回封离别钩）；
   - 自动拦截 Veto 6（单日反复开板 zbc >= 2 触发爆量不买）；
3. 输出次日早盘 `09:19:48` 隔夜防核读秒高危预警池（收盘封单 `<4000万` 的高位烂板、以及炸板池中高位断板巨震股）。
"""

import argparse
import sys
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
from data_loader import NormalizedStockSnapshot, load_merged_snapshots  # noqa: E402


def _hhmmss_to_minutes(hhmmss: str) -> int:
    if not hhmmss or len(hhmmss) != 6:
        return 9999
    return int(hhmmss[:2]) * 60 + int(hhmmss[2:4])


def rank_key_four_step(s: NormalizedStockSnapshot) -> Tuple:
    """
    同梯队四步排序键（越小越靠前）：
    1. 连板身位越高越前 (-lbc)
    2. 首次封板时间越早越前（按 10 分钟桶聚类，桶内比较封单额！）
    3. 近时（同 10 分钟桶内）封单金额越大越前 (-seal_fund_yi)
    4. 全程未开板 (zbc == 0) 优于开过板 (zbc > 0)
    """
    mins = _hhmmss_to_minutes(s.first_seal_hhmmss or "150000")
    ten_min_bucket = mins // 10
    return (-s.lbc, ten_min_bucket, -round(s.seal_fund_yi, 2), 0 if s.zbc == 0 else 1, mins)


def audit_board_dip_eligibility(s: NormalizedStockSnapshot) -> Tuple[str, str]:
    """对开板股（zbc > 0 的回封股或 ZBPool 未回封股）做硬规则排雷审计。"""
    if s.is_bj or s.is_st_or_new:
        return "✗ 剔除", "北交所/ST/无涨跌幅次新股不参与"

    # Veto 1: 水下深拉摸板再炸板
    if s.low_pct is not None and s.low_pct <= -3.0:
        return "✗ Veto 1 拦截", f"水下深拉摸板(日内最低{s.low_pct:+.2f}%<=-3%)，潜伏盘浮盈12%+严禁板上接飞刀"

    dev = s.board_from_low_pct
    if dev is not None and dev > 4.5:
        return "✗ Veto 1 拦截", f"板上距日内最低点偏离 {dev:.2f}% (>3%~4.5%红线)，非一字/大幅高开倒三角筹码"

    # Veto 5: 尾盘偷袭回封
    if s.last_seal_hhmmss and s.last_seal_hhmmss >= "143000" and (s.first_seal_hhmmss or "150000") >= "140000":
        return "✗ Veto 5 拦截", f"尾盘偷袭上板(首封{s.first_seal_hhmmss}/末封{s.last_seal_hhmmss})，90%为次日跌停留空间"

    # Veto 6: 多次反复开板乱筹码
    if s.zbc >= 2:
        return "✗ Veto 6 拦截", f"当日开板达 {s.zbc} 次(>=2次触发二次炸板爆量不买红线)"

    # 早盘首封真前排被动T字回封检验
    if s.pool_type == "ZT" and s.zbc == 1 and (s.first_seal_hhmmss or "150000") <= "100000":
        dev_str = f"{dev:.2f}%" if dev is not None else "待核分时"
        return (
            "🟢 符合首炸T字结构",
            f"{s.lbc}板 | 首封{s.first_seal_hhmmss}仅炸1次 | 距低点偏离{dev_str} | 收盘封单{s.seal_fund_yi:.2f}亿(需核L2净额>=20%)",
        )

    return "🟡 观察/待核L2", f"开板{s.zbc}次 | 首封{s.first_seal_hhmmss} | 需结合板块龙一是否10亿+焊死与L2净额核验"


def main() -> int:
    parser = argparse.ArgumentParser(description="Layer 1 Front-Row Ranking & Board-Break Veto Screener")
    parser.add_argument("--zt-json", required=True, help="Path to Eastmoney getTopicZTPool.json")
    parser.add_argument("--zb-json", help="Path to Eastmoney getTopicZBPool.json")
    parser.add_argument("--sina-json", help="Path to Sina 行情原始数据.json")
    args = parser.parse_args()

    snaps = load_merged_snapshots(
        zt_json=Path(args.zt_json),
        zb_json=Path(args.zb_json) if args.zb_json else None,
        sina_json=Path(args.sina_json) if args.sina_json else None,
    )

    zt_clean = [s for s in snaps if s.pool_type == "ZT" and not s.is_bj and not s.is_st_or_new]
    zb_clean = [s for s in snaps if s.pool_type == "ZB" and not s.is_bj and not s.is_st_or_new]

    # 1. 全场连板梯队与行业集群热点识别 (三家1亿+封单 / 板块涨停集中度)
    by_sector: Dict[str, List[NormalizedStockSnapshot]] = defaultdict(list)
    for s in zt_clean:
        by_sector[s.industry or "未分类"].append(s)

    hot_sectors = sorted(by_sector.items(), key=lambda kv: (-len(kv[1]), -sum(x.seal_fund_yi for x in kv[1])))
    max_lbc = max((s.lbc for s in zt_clean), default=0)
    seal_1yi_cnt = sum(1 for s in zt_clean if s.seal_fund_yi >= 1.0)

    print("=== 前排被动首炸低接 (front-row-board-dip) Layer 1 梯队与盘口排雷报告 ===")
    print(
        f"有效沪深涨停: {len(zt_clean)} 家 | 炸板未封: {len(zb_clean)} 家 | "
        f"最高连板身位: {max_lbc} 板 | 收盘封单>=1亿: {seal_1yi_cnt} 家\n"
    )

    print("## 一、热点行业前排四步精准排序（仅列涨停家数前 5 行业的前 3 排头兵）")
    print("| 行业板块 | 板块涨停数 | 排位 | 代码 | 名称 | 连板 | 首封时间 | 炸板次数 | 收盘封单 | 成交额 |")
    print("| :--- | :---: | :---: | :--- | :--- | :---: | :---: | :---: | ---: | ---: |")
    for sec, members in hot_sectors[:5]:
        members.sort(key=rank_key_four_step)
        for rank_idx, s in enumerate(members[:3], start=1):
            print(
                f"| {sec} | {len(members)} | **龙{rank_idx}** | `{s.code}` | {s.name} | "
                f"{s.lbc}板 | {s.first_seal_hhmmss} | {s.zbc}次 | {s.seal_fund_yi:.2f}亿 | {s.amount_yi:.1f}亿 |"
            )

    # 2. 当日开板股「三一成本红线 <=3%」与 Hard Veto 审计演示
    opened_pool = [s for s in (zt_clean + zb_clean) if s.zbc > 0 or s.pool_type == "ZB"]
    opened_pool.sort(key=lambda s: (-s.lbc, -s.amount_yi))
    pass_t_boards = []
    veto_examples = []
    for s in opened_pool:
        verdict, detail = audit_board_dip_eligibility(s)
        if verdict.startswith("🟢"):
            pass_t_boards.append((s, verdict, detail))
        elif verdict.startswith("✗"):
            veto_examples.append((s, verdict, detail))

    print("\n## 二、当日「首炸 T 字回封 & 距低点 <=3%」合规样本（盘后理论最佳值候选）")
    if pass_t_boards:
        print("| 代码 | 名称 | 行业 | 裁定结果 | 定量指标明细 |")
        print("| :--- | :--- | :--- | :--- | :--- |")
        for s, v, d in pass_t_boards[:10]:
            print(f"| `{s.code}` | {s.name} | {s.industry} | {v} | {d} |")
    else:
        print("  (当日无满足 <=3% 成本红线且仅首炸1次的早盘T字板样本)")

    print("\n## 三、Layer 1 自动拦截的典型炸板陷阱样本（Hard Veto 示范前 8 例）")
    print("| 代码 | 名称 | 池归属 | 拦截规则 | 致命破绽实测数据 |")
    print("| :--- | :--- | :---: | :--- | :--- |")
    for s, v, d in veto_examples[:8]:
        print(f"| `{s.code}` | {s.name} | {s.pool_type} | {v} | {d} |")

    # 3. 次日 09:19:48 隔夜防核读秒预警池 (高危烂板封单 <4000万 或 高位断板巨震股)
    nuclear_watch = []
    for s in zt_clean:
        if (s.lbc >= 2 or s.zt_count >= 3 or s.amount_yi >= 20.0) and s.zbc >= 2 and s.seal_fund_yi < 0.40:
            nuclear_watch.append(
                (s, "高位/大容量烂板封单<4000万(等同断板)", f"{s.lbc}板({s.zt_days}天{s.zt_count}板) | 炸{s.zbc}次 | 封单仅{s.seal_fund_yi*10000:.0f}万 | 成交{s.amount_yi:.1f}亿")
            )
    for s in zb_clean:
        if s.zt_count >= 2 or (s.amplitude_pct is not None and s.amplitude_pct >= 14.0):
            amp_s = f"{s.amplitude_pct:.1f}%" if s.amplitude_pct is not None else "-"
            nuclear_watch.append(
                (s, "前排/高标炸板断板或宽幅巨震(次日空头风标)", f"前期{s.zt_days}天{s.zt_count}板 | 收{s.change_pct:+.1f}% | 振幅{amp_s} | 成交{s.amount_yi:.1f}亿")
            )

    print("\n## 四、次日 `09:19:48` 竞价防核读秒 SOP 重点监控名单")
    print("| 代码 | 名称 | 风险等级说明 | 盘面实测依据（持仓须挂隔夜单并在 09:19:48 读秒决断） |")
    print("| :--- | :--- | :--- | :--- |")
    for s, risk, detail in nuclear_watch[:10]:
        print(f"| `{s.code}` | {s.name} | 🔴 {risk} | {detail} |")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
