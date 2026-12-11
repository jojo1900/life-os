#!/usr/bin/env python3
"""实盘引擎 P0 影子盘主程序。

每日流程（详见同目录 README.md）：
  08:30  python3 主程序.py 预案            生成当日预案参数（画线、情绪/题材/个股分需人工填写）
  09:25  python3 主程序.py 定性 --节点 0925 竞价初定指数 A/B/C/D 与仓位上限
  09:45  python3 主程序.py 定性 --节点 0945 前 15 分钟终评
  14:45  python3 主程序.py 扫描             z06 B3 信号 → 委托单草稿 → 风控闸门 → 影子成交
  15:10  python3 主程序.py 收盘             持仓卖出规则、三日池纳新、净值与日报
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path
from typing import Dict, List, Optional

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from 战法z06 import POOL_KEEP_DAYS, harvest_pool, manage_position, signal_to_order  # noqa: E402
from 影子账本 import ShadowLedger  # noqa: E402
from 环境引擎 import IndexInputs, KeyLines, classify_index, estimate_full_day_turnover, plan_position  # noqa: E402
from 行情源 import BANK_BOARD, BROKER_BOARD, SH_INDEX, SZ_COMPOSITE, MarketData, merge_today_bar, secid_of, 免费行情源  # noqa: E402
from 风控闸门 import AccountView, RiskLimits, check_buy, check_sell  # noqa: E402

INVESTING = HERE.parent
SHADOW_DIR = INVESTING / "复盘" / "影子盘"
PLAN_DIR = SHADOW_DIR / "预案参数"
STATE_DIR = SHADOW_DIR / "状态"
LEDGER_PATH = SHADOW_DIR / "账本.json"

PLAN_TEMPLATE = {
    "说明": "盘前填写；null 表示未填。关键位单位为上证点数，分数按 z00 三维基础分。",
    "关键位": {"平衡线": None, "上轨": None, "下轨": None, "强压力": None, "强支撑": None},
    "盘势覆盖": None,
    "情绪分": None,
    "题材分": None,
    "个股分": 1,
    "题材共振": None,
    "权重托盘": False,
    "熔断禁令": [],
    "攻击盘量能阈值_亿": 12000,
    "单日亏损熔断_百分比": 3.0,
}


def today_str() -> str:
    return dt.date.today().isoformat()


def load_plan(date: str) -> dict:
    p = PLAN_DIR / f"{date}.json"
    if not p.exists():
        raise SystemExit(f"缺少当日预案参数：{p}\n请先运行：python3 主程序.py 预案 --date {date}")
    plan = json.loads(p.read_text(encoding="utf-8"))
    missing = [k for k in ("情绪分", "题材分") if plan.get(k) is None]
    lines = plan.get("关键位") or {}
    if lines.get("平衡线") is None and not plan.get("盘势覆盖"):
        missing.append("关键位.平衡线 或 盘势覆盖")
    if missing:
        raise SystemExit(f"预案参数未填完：{', '.join(missing)}（文件 {p}）")
    return plan


def load_state(date: str) -> dict:
    p = STATE_DIR / f"{date}.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else {"date": date, "环境": []}


def save_state(date: str, state: dict) -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    (STATE_DIR / f"{date}.json").write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def append_report(date: str, text: str) -> Path:
    p = SHADOW_DIR / f"{date}.md"
    SHADOW_DIR.mkdir(parents=True, exist_ok=True)
    if not p.exists():
        p.write_text(
            f"# 影子盘日志 {date}\n\n> P0 影子盘：只模拟、不下真单。每笔模拟成交请在「人工意见」栏填 同意/拒绝/改小，用于对照系统与人工判断。\n\n",
            encoding="utf-8",
        )
    with p.open("a", encoding="utf-8") as f:
        f.write(text.rstrip() + "\n\n")
    return p


# ---------------- 子命令 ----------------


def cmd_plan(args, md: MarketData) -> int:
    PLAN_DIR.mkdir(parents=True, exist_ok=True)
    p = PLAN_DIR / f"{args.date}.json"
    if p.exists():
        print(f"已存在：{p}")
        return 0
    plan = json.loads(json.dumps(PLAN_TEMPLATE))
    try:
        sh = [b for b in md.daily_bars(SH_INDEX, 5) if b.date < args.date]
        if sh:
            last = sh[-1]
            hist = ShadowLedger(LEDGER_PATH).data.get("两市成交", {})
            plan["参考_昨日"] = {
                "日期": last.date,
                "上证收盘": last.close,
                "两市成交_亿": hist.get(last.date),  # 由「收盘」子命令记录；首日为 null 时请手填
            }
    except RuntimeError as e:
        print(f"[提示] 未能拉取昨日数据：{e}")
    p.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"已生成：{p}\n请填写 关键位 / 情绪分 / 题材分 / 题材共振 后再运行 定性。")
    return 0


def cmd_env(args, md: MarketData) -> int:
    plan = load_plan(args.date)
    q = md.quotes([SH_INDEX, SZ_COMPOSITE, BANK_BOARD, BROKER_BOARD])
    sh, sz = q.get(SH_INDEX), q.get(SZ_COMPOSITE)
    if not sh or not sz:
        raise SystemExit("未取到上证/深证综指行情")
    hhmm = args.时间 or dt.datetime.now().strftime("%H%M")
    turnover_now = sh.amount_yi + sz.amount_yi
    predicted = args.预测量能 or estimate_full_day_turnover(turnover_now, hhmm)
    yesterday = (plan.get("参考_昨日") or {}).get("两市成交_亿")

    # 权重托盘自动提示：指数红、银行或证券涨 ≥1%，但上涨家数不足一半
    hints: List[str] = []
    auto_prop = False
    bank, broker = q.get(BANK_BOARD), q.get(BROKER_BOARD)
    ups = (sh.up_count or 0) + (sz.up_count or 0)
    downs = (sh.down_count or 0) + (sz.down_count or 0)
    breadth = ups / (ups + downs) if ups + downs else None
    if sh.pct > 0 and breadth is not None and breadth < 0.5 and any(b and b.pct >= 1.0 for b in (bank, broker)):
        auto_prop = True
        hints.append(f"疑似权重托盘：上证 {sh.pct:+.2f}% 但上涨家数占比 {breadth:.0%}，银行 {bank.pct if bank else 0:+.2f}% / 证券 {broker.pct if broker else 0:+.2f}%")

    lines = KeyLines(**{k: v for k, v in (plan.get("关键位") or {}).items() if k in KeyLines.__dataclass_fields__})
    inp = IndexInputs(
        price=sh.price,
        prev_close=sh.prev_close,
        lines=lines,
        predicted_turnover_yi=predicted,
        yesterday_turnover_yi=yesterday,
        emotion_score=float(plan["情绪分"]),
        theme_resonance=plan.get("题材共振"),
        weight_propping=bool(plan.get("权重托盘")) or auto_prop,
        attack_turnover_yi=float(plan.get("攻击盘量能阈值_亿", 12000)),
        trend_override=plan.get("盘势覆盖"),
    )
    v = classify_index(inp)
    pp = plan_position(float(plan["情绪分"]), float(plan["题材分"]), float(plan.get("个股分", 1)), v.category)
    if plan.get("熔断禁令"):
        hints.append("命中熔断禁令：" + "、".join(plan["熔断禁令"]) + "（禁止开新仓）")

    rec = {
        "节点": args.节点,
        "时间": hhmm,
        "上证": sh.price,
        "上证涨跌": sh.pct,
        "当前成交_亿": round(turnover_now, 0),
        "预测量能_亿": round(predicted, 0) if predicted else None,
        "上涨占比": round(breadth, 3) if breadth is not None else None,
        "定性": v.category,
        "系数": v.coefficient,
        "理由": v.reasons,
        "基础分": pp.base_score,
        "基础仓位": pp.base_pct,
        "总仓位上限": pp.total_cap_pct,
        "单票上限": pp.single_cap_pct,
        "持股上限": pp.max_holdings,
        "提示": hints,
    }
    state = load_state(args.date)
    state["环境"].append(rec)
    save_state(args.date, state)

    text = (
        f"## {args.节点} 指数定性（{hhmm[:2]}:{hhmm[2:]}）\n\n"
        f"- 上证 {sh.price:.2f}（{sh.pct:+.2f}%），当前两市成交 {turnover_now:.0f} 亿，预测量能 {rec['预测量能_亿'] or '未知'} 亿\n"
        f"- **定性 {v.category}（系数 {v.coefficient}）**：{'；'.join(v.reasons)}\n"
        f"- 基础分 {pp.base_score:g} → 基础仓位 {pp.base_pct:g}% × {v.coefficient} = **总仓位上限 {pp.total_cap_pct:g}%**，单票 ≤ {pp.single_cap_pct:g}%，持股 ≤ {pp.max_holdings} 只\n"
        + "".join(f"- ⚠️ {h}\n" for h in hints)
    )
    path = append_report(args.date, text)
    print(text)
    print(f"已写入 {path}")
    return 0


def latest_env(date: str) -> dict:
    envs = load_state(date)["环境"]
    if not envs:
        raise SystemExit("今日尚未运行 定性，无法确定仓位上限。请先运行：python3 主程序.py 定性")
    return envs[-1]


def cmd_scan(args, md: MarketData) -> int:
    plan = load_plan(args.date)
    env = latest_env(args.date)
    ledger = ShadowLedger(LEDGER_PATH, args.初始资金)
    pool = ledger.data["pool"]
    if not pool:
        print("三日池为空（需先运行 收盘 纳新），本次无信号。")
        return 0
    secids = [secid_of(c) for c in pool]
    quotes = md.quotes(secids)
    prices = {qq.code: qq.price for qq in quotes.values()}
    equity = ledger.equity(prices)
    lim = RiskLimits(
        total_cap_pct=env["总仓位上限"],
        single_cap_pct=env["单票上限"],
        max_holdings=env["持股上限"],
        daily_loss_limit_pct=float(plan.get("单日亏损熔断_百分比", 3.0)),
        bans=list(plan.get("熔断禁令") or []),
        index_category=env["定性"],
    )
    rows: List[str] = []
    for code, info in pool.items():
        q = quotes.get(secid_of(code))
        if not q:
            continue
        try:
            bars = md.daily_bars(secid_of(code), 60)
        except RuntimeError as e:
            rows.append(f"| `{code}` | {info['name']} | 取数失败 | {e} | | |")
            continue
        bars = merge_today_bar(bars, q, args.date)
        order = signal_to_order(code, info["name"], bars, env["定性"])
        if not order:
            continue
        acct = AccountView(
            equity=equity,
            cash=ledger.cash,
            exposure=ledger.exposure(prices),
            holdings=list(ledger.positions),
            today_pnl=equity - ledger.last_equity(),
        )
        g = check_buy(order, acct, lim, day_low=q.low)
        if g.approved:
            ledger.buy(args.date, code, info["name"], order.price, g.shares, order.reason, order.stop_px, order.neckline)
        rows.append(
            f"| `{code}` | {info['name']} | {'✅ 模拟买入 ' + str(g.shares) + ' 股 @' + format(order.price, '.2f') if g.approved else '❌ 未成交'} "
            f"| {order.reason}；止损 {order.stop_px} | {'；'.join(g.messages)} | 待填 |"
        )
    ledger.save()
    head = f"## 14:45 z06 扫描（指数 {env['定性']}，总仓上限 {env['总仓位上限']}%）\n\n"
    if rows:
        text = head + "| 代码 | 名称 | 结果 | 信号与止损 | 风控闸门 | 人工意见 |\n| :--- | :--- | :--- | :--- | :--- | :--- |\n" + "\n".join(rows)
    else:
        text = head + f"三日池 {len(pool)} 只，无 B3 触发。"
    append_report(args.date, text)
    print(text)
    return 0


def _trading_dates(md: MarketData, n: int = 40) -> List[str]:
    return [b.date for b in md.daily_bars(SH_INDEX, n)]


def cmd_close(args, md: MarketData) -> int:
    ledger = ShadowLedger(LEDGER_PATH, args.初始资金)
    lines: List[str] = [f"## 收盘结算 {args.date}\n"]

    # 1) 持仓卖出规则（T+1：只处理今日之前买入的）
    prices: Dict[str, float] = {}
    for code, pos in list(ledger.positions.items()):
        bars = md.daily_bars(secid_of(code), 30)
        today_bars = [b for b in bars if b.date == args.date]
        if not today_bars:
            lines.append(f"- `{code}` {pos['name']}：未取到今日 K 线（停牌？）")
            continue
        bar = today_bars[0]
        prices[code] = bar.close
        if pos["entry_date"] >= args.date:
            continue
        closes = [b.close for b in bars if b.date <= args.date][-5:]
        ma5 = sum(closes) / 5 if len(closes) == 5 else None
        for order in manage_position(pos, bar, ma5):
            g = check_sell(order, pos["shares"], sellable=True)
            if g.approved:
                f = ledger.sell(args.date, code, order.price, g.shares, order.reason)
                lines.append(f"- 模拟卖出 `{code}` {f.name} {f.shares} 股 @{f.price:.2f}：{order.reason}（人工意见：待填）")

    # 2) 三日池纳新与过期（两市成交取收盘后实时报价的全天成交额，并记入账本供次日预案使用）
    zt_dir = INVESTING / "复盘" / "涨停股池" / args.date
    gain_dir = INVESTING / "复盘" / "涨幅筛选" / args.date
    turnover: Optional[float] = None
    if args.date == today_str():
        iq = md.quotes([SH_INDEX, SZ_COMPOSITE])
        if SH_INDEX in iq and SZ_COMPOSITE in iq:
            turnover = round(iq[SH_INDEX].amount_yi + iq[SZ_COMPOSITE].amount_yi, 0)
            ledger.data.setdefault("两市成交", {})[args.date] = turnover
    turnover = turnover or ledger.data.get("两市成交", {}).get(args.date)
    if not (zt_dir / "getTopicZTPool.json").exists():
        lines.append(f"- ⚠️ 缺少 {zt_dir}，请先运行 `研究/策略蒸馏/定量脚本/拉取每日复盘数据.py --date {args.date}`，本次跳过纳新")
    else:
        if turnover is None:
            turnover = 14000.0
            lines.append("- ⚠️ 未取到当日两市成交，按 14000 亿默认值筛选")
        picked = harvest_pool(zt_dir, gain_dir, turnover)
        added = ledger.add_to_pool(args.date, picked)
        removed = ledger.expire_pool(_trading_dates(md), POOL_KEEP_DAYS)
        lines.append(f"- 三日池：两市成交 {turnover:.0f} 亿，新入池 {len(added)} 只，过期移出 {len(removed)} 只，当前 {len(ledger.data['pool'])} 只")
        if added:
            lines.append("  - 新入池：" + "、".join(f"{ledger.data['pool'][c]['name']}({c})" for c in added))

    # 3) 净值
    for code in ledger.positions:
        if code not in prices:
            try:
                q = md.quotes([secid_of(code)]).get(secid_of(code))
                if q:
                    prices[code] = q.price
            except RuntimeError:
                pass
    eq = ledger.mark(args.date, prices)
    init = ledger.data["initial_cash"]
    lines.append(f"- 影子盘净值 {eq:,.2f}（累计 {(eq / init - 1) * 100:+.2f}%），现金 {ledger.cash:,.2f}，持仓 {len(ledger.positions)} 只")
    for c, p in ledger.positions.items():
        lines.append(
            f"  - `{c}` {p['name']} {p['shares']} 股，成本 {p['avg_cost']:.2f}，现价 {p.get('last_price', 0):.2f}，"
            f"{'保本线 ' + str(p['breakeven']) if p['trimmed'] else '止损 ' + str(p['stop_px'])}"
        )
    ledger.save()
    text = "\n".join(lines)
    append_report(args.date, text)
    print(text)
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="实盘引擎 P0 影子盘")
    ap.add_argument("--date", default=today_str(), help="交易日 YYYY-MM-DD，默认今天")
    ap.add_argument("--初始资金", type=float, default=100000.0, help="影子盘初始资金（仅首次创建账本时生效）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("预案", help="生成当日预案参数模板")
    p_env = sub.add_parser("定性", help="指数 A/B/C/D 定性与仓位上限")
    p_env.add_argument("--节点", default="盘中", choices=["0925", "0945", "盘中"])
    p_env.add_argument("--预测量能", type=float, help="两市预测全天成交额（亿），不填则按经验分布估算（09:45 前无法估算）")
    p_env.add_argument("--时间", help="HHMM，默认当前时间（用于回放）")
    sub.add_parser("扫描", help="z06 B3 信号 → 风控闸门 → 影子成交")
    sub.add_parser("收盘", help="持仓卖出规则、三日池纳新、净值")
    args = ap.parse_args(argv)
    md = 免费行情源()
    return {"预案": cmd_plan, "定性": cmd_env, "扫描": cmd_scan, "收盘": cmd_close}[args.cmd](args, md)


if __name__ == "__main__":
    raise SystemExit(main())
