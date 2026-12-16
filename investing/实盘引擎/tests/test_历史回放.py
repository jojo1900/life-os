"""不联网，验证历史回放的时钟、竞价、不可交易和归因边界。"""

# ruff: noqa: E402
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import 历史回放 as hist
import 选股跟踪 as forward
from 历史建池 import limits


class ReplayTest(unittest.TestCase):
    def setUp(self):
        self.day = "2026-12-15"
        self.c = "600001"
        self.stock = {"p": 1000, "o": 1010, "k": 1050}
        self.raw = {
            "day": self.day,
            "code": self.c,
            "bid": [{"time": "09:25", "price": 10.10, "vol": 3}],
            "tape": [[10.5, 5] for i in range(240)],
        }
        self.bars = [
            [
                self.day,
                "20261215" + hist.hhmm(5 * i) + "00000",
                "sh." + self.c,
                10.10,
                10.6,
                10.1,
                10.5,
                2500,
                26000,
            ]
            for i in range(1, 49)
        ]

    def convert(self, stock):
        with patch.object(hist, "read", side_effect=[self.raw, self.bars]):
            return hist.convert(self.day, self.c, stock, "五分")

    def test_dated_scope(self):
        self.assertEqual(hist.DAYS[1], "2026-11-18")
        self.assertEqual(hist.DAYS[20], self.day)
        self.assertEqual(len(hist.DAYS), 21)
        self.assertFalse(set(hist.DAYS) & set(forward.DATES))
        self.assertNotEqual(hist.BASE, forward.BASE)

    def test_time_and_volume(self):
        b, t = self.convert(self.stock)
        self.assertEqual(b["分钟"], [["0925", 10.1, 300, 3030]])
        self.assertEqual(t["分钟"][15], ["0945", 10.5, 7500, 78000])
        self.assertEqual([hist.hhmm(i) for i in (120, 121, 240)], ["1130", "1301", "1500"])
        self.bars[3][8] = 3000000
        self.raw["tape"][15][0] = 10.7
        self.assertEqual(self.convert(self.stock)[1]["分钟"][:16], t["分钟"][:16])

    def test_no_substitute_for_auction(self):
        self.raw["bid"][0]["time"] = "09:30"
        with self.assertRaises(ValueError):
            self.convert(self.stock)

    def test_wrong_date_and_suspension(self):
        self.bars[3][0] = "2026-12-16"
        with self.assertRaises(ValueError):
            self.convert(self.stock)
        with self.assertRaises(ValueError):
            self.convert(None)
        self.raw["bid"] = []
        self.raw["tape"] = [[10.5, 0]] * 240
        for row in self.bars:
            row[7] = 0
        self.assertEqual(self.convert(None), (None, None))

    def test_scenario_locked_and_sell_limit(self):
        _, t = self.convert(self.stock)
        s = {"代码": self.c, "池": "A", "标记": "候选", "全程同价": False}
        following = {"p": 1050, "o": 1050}
        self.assertAlmostEqual(hist.scenario(s, t, self.stock, following)[1], -0.15)
        following["o"] = 945
        self.assertIsNone(hist.scenario(s, t, self.stock, following)[1])
        self.assertEqual(hist.scenario({**s, "池": "D"}, t, self.stock, following)[1], 0)
        t["分钟"][16][1] = 11.0
        self.assertEqual(hist.scenario(s, t, self.stock, following)[1], 0)
        self.assertEqual(limits("300001", 1050), (1260, 840))
        self.assertEqual(limits("600001", 1055), (1161, 950))

    def test_actual_close_overrides_vendor_label(self):
        row = dict(i=200, st=False, n="示例", p=1000, k=1100, h=1100)
        plan = {"昨日连板梯队": {self.c: 1}}
        z, b = hist.labels_at_close({self.c: row}, plan, ({}, {self.c: {}}))
        self.assertEqual(z[self.c]["lbc"], 2)
        self.assertFalse(b)
