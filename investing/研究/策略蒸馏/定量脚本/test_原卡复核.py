import unittest
from pathlib import Path

from 原卡复核 import ROOT, check_open, read, report


class AuditTests(unittest.TestCase):
    def setUp(self):
        self.plan = read(Path(__file__).resolve().parents[1] / "2026-12-16-原卡对照.json")

    def test_original_snapshot(self):
        result = report(self.plan)
        for value in ("175 条", "153/153", "603370 分类差异 涨停 → 炸板",
                      "首开股份 跨 1 亿线", "中恒电气、海马汽车、中旗新材、首开股份、利仁科技",
                      "赛力斯、先导基电、福莱新材、万向钱潮", "机器人 · 同组分歧",
                      "半导体 · 两版同选", "电力与电源反馈 · 单版提名"):
            self.assertIn(value, result)
        self.assertNotIn("事后", result)

    def test_date_and_duplicates(self):
        with self.assertRaises(ValueError):
            report(self.plan, opening=ROOT / "涨幅筛选/2026-12-15/行情原始数据.json")
        self.plan["分组"]["其他趋势苗"].append("603119")
        with self.assertRaises(ValueError):
            report(self.plan)
        self.plan["快照日"] = self.plan["预案日"]
        with self.assertRaises(ValueError):
            report(self.plan)

    def test_open_only(self):
        card = ["突破", 101.38, 103.88]
        for op in (101.38, 103.88):
            self.assertIn("区间内", check_open(card, {"open": op, "settlement": 99.88}, 99.88))
        self.assertIn("区间外", check_open(card, {"open": 108.01, "settlement": 99.88,
                                               "low": 103.29, "trade": 109.87}, 99.88))
        for row in (None, {"open": 102, "settlement": 98}, {"open": 0, "settlement": 99.88}):
            self.assertEqual("待核", check_open(card, row, 99.88))
