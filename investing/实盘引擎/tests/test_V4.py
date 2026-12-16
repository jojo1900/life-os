"""组合规格和数据时点的独立离线样例。"""

# ruff: noqa: E402
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from V4选股 import select, confirm
from V4对照 import value, compare, VERSIONS

D = "2026-12-15"
P = "2026-12-14"


def row(i, level=2):
    return SimpleNamespace(
        code=f"60000{i}",
        name="样本",
        lbc=level,
        pool_type="ZT",
        is_bj=False,
        is_st_or_new=False,
        float_cap_yi=50,
        is_gem=False,
        is_star=False,
        seal_fund_yi=1,
        turnover_pct=6,
        amount_yi=100 - i,
    )


def plan(*indices):
    return dict(
        版本="V3",
        证据日期=[P],
        前交易日=P,
        交易日=D,
        题材=[dict(题材="主线", 标的=[dict(code=row(i).code) for i in indices])],
    )


class Filter(unittest.TestCase):
    def test_height_from_market(self):
        result = select(D, P, plan(1, 2), [row(1), row(2, 3), row(3, 9)])
        self.assertEqual(result["目标板数"], 3)
        self.assertEqual([r["代码"] for r in result["候选"]], ["600002"])

    def test_filter_before_cutoff(self):
        result = select(D, P, plan(7), [row(i) for i in range(1, 9)])
        self.assertEqual(result["候选"][0]["梯队顺位"], 7)
        self.assertEqual(select(D, P, plan(9), [row(1)])["候选"], [])

    def test_no_future(self):
        with self.assertRaises(ValueError):
            select(D, D, plan(1), [row(1)])
        with self.assertRaises(ValueError):
            select(D, P, plan(1, 1), [row(1)])


class Signal(unittest.TestCase):
    def setUp(self):
        self.prefix = [[f"09{30+i}", 10 + i * 0.01, i * 100, 1000 * i] for i in range(16)]

    def test_boundary(self):
        self.assertTrue(confirm(10, self.prefix)["确认"])
        self.prefix[-1][1] = 10.8
        self.assertFalse(confirm(10, self.prefix)["确认"])
        self.prefix[-1][1] = 10.1
        self.assertIn("近五分钟未上涨", confirm(10, self.prefix)["未通过"])

    def test_no_lookahead(self):
        with self.assertRaises(ValueError):
            confirm(10, self.prefix + [["0946", 11, 1600, 16000]])
        with self.assertRaises(ValueError):
            confirm(10, self.prefix[:-1])

    def test_activity_and_vwap(self):
        self.prefix[-1][-2:] = [1000, 10000]
        self.assertFalse(confirm(10, self.prefix)["确认"])
        self.prefix[-1][-2:] = [1500, 16000]
        self.assertFalse(confirm(10, self.prefix)["确认"])

    def test_empty_seats_never_replace(self):
        slots = [dict(估值=i, 信号=dict(确认=i != 2)) for i in (1, 2, 3, 20)]
        self.assertEqual(value(slots, 3, "估值", True), 4 / 3)
        self.assertEqual(value(slots[:1], 3, "估值", True), 1 / 3)
        self.assertEqual(value([], 3, "估值", True), 0)

    def test_missing_exit_is_not_cash(self):
        d = dict(
            交易日=D,
            节点={
                "0945": {v: [dict(估值=None if v == "V4" else 1, 信号=dict(确认=False))] for v in VERSIONS}
            },
        )
        self.assertEqual(compare([d], field="估值")["天数"], 0)
        self.assertEqual(compare([d], field="估值", gate="V4")["均值"]["V4"], 0)
        self.assertEqual(compare([d], field="估值", gate="V4", complete=True)["天数"], 0)
