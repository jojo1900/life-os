"""实盘引擎单元测试：python3 -m unittest discover -s 实盘引擎/tests -v"""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from 战法z06 import OrderDraft, bars_to_dicts, manage_position, signal_to_order  # noqa: E402
from 影子账本 import ShadowLedger, fee  # noqa: E402
from 环境引擎 import IndexInputs, KeyLines, classify_index, estimate_full_day_turnover, plan_position  # noqa: E402
from 行情源 import Bar, Quote, merge_today_bar  # noqa: E402
from 风控闸门 import AccountView, RiskLimits, check_buy, check_sell  # noqa: E402

LINES = KeyLines(平衡线=3700, 上轨=3760, 下轨=3720, 强压力=3800, 强支撑=3680)


def inp(price, prev=3740, **kw):
    base = dict(
        price=price,
        prev_close=prev,
        lines=LINES,
        predicted_turnover_yi=13000,
        yesterday_turnover_yi=12000,
        emotion_score=2,
        theme_resonance=True,
    )
    base.update(kw)
    return IndexInputs(**base)


class ClassifyTest(unittest.TestCase):
    def test_A_resonance(self):
        self.assertEqual(classify_index(inp(3775)).category, "A")

    def test_A_downgraded_when_propping(self):
        v = classify_index(inp(3775, weight_propping=True))
        self.assertEqual(v.category, "B")
        self.assertIn("权重托盘", v.reasons[-1])

    def test_A_needs_volume_and_theme(self):
        self.assertEqual(classify_index(inp(3775, predicted_turnover_yi=10000)).category, "B")
        self.assertEqual(classify_index(inp(3775, theme_resonance=None)).category, "B")

    def test_B_range(self):
        self.assertEqual(classify_index(inp(3740)).category, "B")

    def test_C_near_key_line(self):
        v = classify_index(inp(3758))
        self.assertEqual(v.category, "C")
        self.assertIn("上轨", v.reasons[-1])

    def test_C_bear_trend_gap_up(self):
        v = classify_index(inp(3745, prev=3690, trend_override=None))
        # 昨收 3690 < 平衡线 3700 → 空头势；高开 +1.5% → C
        self.assertEqual(v.trend, "空头势")
        self.assertEqual(v.category, "C")

    def test_D_kill_below_strong_support(self):
        self.assertEqual(classify_index(inp(3660)).category, "D")

    def test_strong_support_break_without_volume_not_D(self):
        self.assertNotEqual(classify_index(inp(3660, predicted_turnover_yi=9000)).category, "D")

    def test_D_bear_trend_double_kill(self):
        v = classify_index(inp(3690, prev=3695, emotion_score=1, predicted_turnover_yi=9000,
                               lines=KeyLines(平衡线=3750, 上轨=3740, 下轨=3710, 强支撑=3600)))
        self.assertEqual(v.category, "D")

    def test_bear_trend_strong_emotion_is_B(self):
        v = classify_index(inp(3725, prev=3720, emotion_score=3, predicted_turnover_yi=9000,
                               lines=KeyLines(平衡线=3800, 上轨=3760, 下轨=3700, 强支撑=3600)))
        self.assertEqual(v.category, "B")
        self.assertIn("结构行情", v.reasons[-1])


class PositionTest(unittest.TestCase):
    def test_examples_from_skill(self):
        self.assertEqual(plan_position(3, 2, 1, "B").total_cap_pct, 50)
        self.assertEqual(plan_position(3, 2, 1, "A").total_cap_pct, 75)
        self.assertEqual(plan_position(3, 2, 1, "C").total_cap_pct, 25)
        self.assertEqual(plan_position(2, 1, 0, "B").total_cap_pct, 20)
        self.assertEqual(plan_position(3, 2, 1, "D").total_cap_pct, 0)

    def test_single_limits(self):
        self.assertEqual(plan_position(2, 1, 0, "B").single_cap_pct, 10)
        self.assertEqual(plan_position(3, 2, 1, "B").single_cap_pct, 20)
        self.assertEqual(plan_position(3, 2, 1, "A").single_cap_pct, 40)

    def test_low_score_zero(self):
        self.assertEqual(plan_position(1, 0.5, 0, "A").total_cap_pct, 0)

    def test_score_range_validation(self):
        with self.assertRaises(ValueError):
            plan_position(4, 1, 1, "B")


class TurnoverEstimateTest(unittest.TestCase):
    def test_too_early(self):
        self.assertIsNone(estimate_full_day_turnover(1500, "0935"))

    def test_0945(self):
        self.assertAlmostEqual(estimate_full_day_turnover(1300, "0945"), 10000, places=0)

    def test_lunch_break(self):
        self.assertAlmostEqual(estimate_full_day_turnover(5000, "1200"), 10000, places=0)


def order(**kw):
    base = dict(code="600001", name="测试", side="买入", price=10.0, target_pct=40.0, reason="t", stop_px=9.7)
    base.update(kw)
    return OrderDraft(**base)


def acct(**kw):
    base = dict(equity=100000, cash=100000, exposure=0, holdings=[], today_pnl=0)
    base.update(kw)
    return AccountView(**base)


class GateTest(unittest.TestCase):
    lim = RiskLimits(total_cap_pct=50, single_cap_pct=20, max_holdings=2)

    def test_shrinks_to_single_cap(self):
        g = check_buy(order(), acct(), self.lim)
        self.assertTrue(g.approved)
        self.assertEqual(g.shares, 2000)
        self.assertIn("改小", g.messages[0])

    def test_never_enlarges(self):
        g = check_buy(order(target_pct=5), acct(), self.lim)
        self.assertEqual(g.shares, 500)

    def test_total_cap_used(self):
        g = check_buy(order(), acct(exposure=45000, cash=55000, holdings=["000001"]), self.lim)
        self.assertEqual(g.shares, 500)  # 只剩 5%

    def test_rejects(self):
        cases = [
            (dict(), RiskLimits(50, 20, 2, index_category="D"), "D"),
            (dict(), RiskLimits(50, 20, 2, bans=["禁令二"]), "禁令"),
            (dict(today_pnl=-3000), self.lim, "熔断"),
            (dict(holdings=["600001"]), self.lim, "禁令七"),
            (dict(holdings=["a", "b"]), self.lim, "持股数"),
        ]
        for a, lim, word in cases:
            g = check_buy(order(), acct(**a), lim)
            self.assertFalse(g.approved, word)
            self.assertIn(word, g.messages[-1])

    def test_rejects_far_from_low_and_no_stop(self):
        self.assertFalse(check_buy(order(), acct(), self.lim, day_low=9.6).approved)
        self.assertFalse(check_buy(order(stop_px=None), acct(), self.lim).approved)

    def test_sell(self):
        self.assertFalse(check_sell(order(side="卖出"), 1000, sellable=False).approved)
        self.assertEqual(check_sell(order(side="卖出", target_pct=50), 1000, True).shares, 500)
        self.assertEqual(check_sell(order(side="卖出", target_pct=50), 100, True).shares, 100)


def make_b3_bars():
    """构造：平稳 → 爆量大阳 → 缩量回调到最小量 → 今日收红确认。"""
    bars = []
    px = 10.0
    for i in range(20):
        bars.append(Bar(f"2026-11-{i + 1:02d}", px, px, px * 1.01, px * 0.99, 1000, 1.0))
    bars.append(Bar("2026-11-21", 10.0, 10.8, 10.9, 9.95, 3000, 3.2))  # t0 爆量 +8%
    bars.append(Bar("2026-11-22", 10.8, 10.7, 10.9, 10.5, 1800, 1.9))
    bars.append(Bar("2026-11-23", 10.7, 10.6, 10.75, 10.45, 1300, 1.4))
    bars.append(Bar("2026-11-24", 10.6, 10.55, 10.65, 10.40, 900, 0.95))  # 量窒息 T
    bars.append(Bar("2026-11-25", 10.55, 10.75, 10.78, 10.50, 1100, 1.2))  # T+1 收红
    return bars


class Z06Test(unittest.TestCase):
    def test_b3_order(self):
        o = signal_to_order("600001", "测试", make_b3_bars(), "B")
        self.assertIsNotNone(o)
        self.assertEqual(o.target_pct, 20.0)
        self.assertEqual(o.price, 10.75)
        self.assertGreaterEqual(o.stop_px, 10.40)

    def test_no_order_when_D(self):
        self.assertIsNone(signal_to_order("600001", "测试", make_b3_bars(), "D"))

    def test_bars_to_dicts(self):
        d = bars_to_dicts("600001", "测试", make_b3_bars()[:1])[0]
        self.assertEqual(set(d), {"date", "code", "name", "open", "high", "low", "close", "volume", "amount_yi"})

    def pos(self, **kw):
        base = dict(code="600001", name="测试", avg_cost=10.0, stop_px=9.7, trimmed=False, breakeven=None, neckline=9.95)
        base.update(kw)
        return base

    def test_stop(self):
        o = manage_position(self.pos(), Bar("d", 9.9, 9.6, 10.0, 9.5, 0, 0), None)
        self.assertEqual((o[0].target_pct, o[0].price), (100.0, 9.7))

    def test_gap_down_below_stop_sells_at_open(self):
        o = manage_position(self.pos(), Bar("d", 9.5, 9.4, 9.6, 9.3, 0, 0), None)
        self.assertEqual(o[0].price, 9.5)

    def test_trim(self):
        o = manage_position(self.pos(), Bar("d", 10.1, 10.2, 10.4, 10.0, 0, 0), None)
        self.assertEqual((o[0].target_pct, o[0].price), (50.0, 10.3))

    def test_falsified(self):
        o = manage_position(self.pos(), Bar("d", 9.9, 9.8, 9.95, 9.75, 0, 0), None)
        self.assertEqual(o[0].target_pct, 100.0)

    def test_after_trim_breakeven(self):
        o = manage_position(self.pos(trimmed=True, breakeven=9.7), Bar("d", 9.9, 9.8, 9.95, 9.65, 0, 0), 10.0)
        self.assertIn("保本线", o[0].reason)


class LedgerTest(unittest.TestCase):
    def test_fee(self):
        self.assertEqual(fee(10000, "买入"), 5.1)
        self.assertEqual(fee(100000, "卖出"), 76.0)

    def test_buy_trim_sell(self):
        with tempfile.TemporaryDirectory() as d:
            lg = ShadowLedger(Path(d) / "账本.json", 100000)
            lg.buy("2026-12-01", "600001", "测试", 10.0, 2000, "t", 9.7, 9.5)
            self.assertAlmostEqual(lg.cash, 100000 - 20000 - 5.2, places=2)
            lg.sell("2026-12-02", "600001", 10.3, 1000, "减半")
            p = lg.positions["600001"]
            self.assertTrue(p["trimmed"])
            self.assertAlmostEqual(p["breakeven"], round(2 * p["avg_cost"] - 10.3, 2))
            lg.sell("2026-12-03", "600001", 10.5, 1000, "清仓")
            self.assertNotIn("600001", lg.positions)
            lg.mark("2026-12-03", {})
            lg.save()
            again = ShadowLedger(Path(d) / "账本.json")
            self.assertEqual(len(again.data["fills"]), 3)
            self.assertGreater(again.cash, 100000)

    def test_pool_expire(self):
        with tempfile.TemporaryDirectory() as d:
            lg = ShadowLedger(Path(d) / "账本.json")
            lg.add_to_pool("2026-12-01", {"600001": {"name": "a"}})
            dates = ["2026-12-01", "2026-12-02", "2026-12-03"]
            self.assertEqual(lg.expire_pool(dates, 3), [])
            self.assertEqual(lg.expire_pool(dates + ["2026-12-04"], 3), ["600001"])


class MergeBarTest(unittest.TestCase):
    def test_merge(self):
        q = Quote("600001", "测试", 10.5, 10.0, 10.1, 10.6, 10.0, 5.0, 1.05)
        bars = merge_today_bar([Bar("2026-12-10", 1, 1, 1, 1, 1, 1)], q, "2026-12-11")
        self.assertEqual(len(bars), 2)
        self.assertAlmostEqual(bars[-1].volume, 1.05e8 / 10.5 / 100)
        bars2 = merge_today_bar(bars, q, "2026-12-11")
        self.assertEqual(len(bars2), 2)


if __name__ == "__main__":
    unittest.main()
