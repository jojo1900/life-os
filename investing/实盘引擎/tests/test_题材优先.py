"""V3 离线回归，不请求行情。"""

# ruff: noqa: E402
import sys
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from 题材优先 import ZONE, choose_themes, prepare
from V3对照 import row_values, comparison

DATES = ["2026-11-13", "2026-11-16", "2026-11-17"]
DAY = "2026-11-18"
A, B, C, D, E, F = ["60000" + str(i) for i in range(1, 7)]


def snapshot(d, groups):
    stamp = int(datetime.fromisoformat(d + "T09:36:00").replace(tzinfo=ZONE).timestamp())
    return dict(
        日期=d,
        来源="example?date=" + d.replace("-", ""),
        板块=[
            dict(
                name=t,
                change=4 if t == "甲" else 1,
                limit_up_num=len(cs),
                标的=[dict(code=c, first_limit_up_time=stamp, continue_num=3 if c == A else 1) for c in cs],
            )
            for t, cs in groups.items()
        ],
    )


class Themes(unittest.TestCase):
    def setUp(self):
        self.snap = [snapshot(d, {"甲": [A, B, F]}) for d in DATES[:2]]
        self.snap.append(snapshot(DATES[-1], {"甲": [A, B], "乙": [A, C, D], "丙": [A, E]}))
        self.stats = {
            c: dict(n="样本" + c, st=False, i=10, k=1100, p=1000, h=1100, l=1040, a=5e8)
            for c in [A, B, C, D, E, F]
        }

    def test_exclusive_evidence_and_missing_catalyst(self):
        winners, _, _ = choose_themes(DATES, self.snap, self.stats)
        self.assertEqual([x["题材"] for x in winners], ["甲", "乙"])
        self.assertEqual([x["独立证明标的数"] for x in winners], [2, 2])
        self.assertEqual([x["排名"] for x in winners], [1, 2])
        self.assertEqual({s["code"] for s in winners[1]["标的"]}, {C, D})
        for x in winners:
            self.assertAlmostEqual(x["权重覆盖"], 0.9)
            self.assertIn("催化与预期差", x["缺项"])

    def test_cutoff_and_truncated_group(self):
        with self.assertRaises(ValueError):
            prepare(DATES[-1], DATES, self.snap, self.stats, None, {})
        self.snap[-1]["板块"][0]["limit_up_num"] = 9
        with self.assertRaises(ValueError):
            choose_themes(DATES, self.snap, self.stats)
        self.snap[-1] = snapshot(DATES[-1], {"甲": [A, B]})
        self.snap[-1]["板块"][0]["标的"][0]["first_limit_up_time"] += 86400
        with self.assertRaises(ValueError):
            choose_themes(DATES, self.snap, self.stats)

    def test_no_fallback(self):
        self.snap[-1] = snapshot(DATES[-1], {"甲": [A, B]})
        self.stats[B]["st"] = True
        plan = prepare(DAY, DATES, self.snap, self.stats, None, {})
        self.assertEqual(plan["候选"], [])

    def test_no_v2_backfill_and_role_order(self):
        def seed(day, cfg, root):
            return {"候选": [dict(s, 昨成交亿=None) for s in cfg["候选"]] + [dict(代码=E)]}

        with patch("题材优先.build", side_effect=seed):
            p = prepare(DAY, DATES, self.snap, self.stats, None, {})
        codes = [s["代码"] for s in p["候选"]]
        self.assertEqual(len(codes), len(set(codes)))
        self.assertEqual(codes[0], A)
        self.assertIn(F, codes)
        self.assertNotIn(E, codes)


class Triples(unittest.TestCase):
    def test_no_backfill(self):
        row = dict(
            名单=dict(旧版=[A, B], 新版=[B, A, C]),
            逐股={c: dict(节点后涨幅=i) for i, c in enumerate([A, B, C])},
        )
        self.assertIsNone(row_values((row, row), 3))
        self.assertEqual(row_values((row, row), 2), [0.5, 0.5, 0.5])
        del row["逐股"][A]
        self.assertIsNone(row_values((row, row), 2))

    def test_equal_day_and_ties(self):
        s = comparison([[1, 1, 2], [1, 0, 0]])
        self.assertEqual(s["V3减V1"]["均差"], 0)
        self.assertEqual(s["V3减V2"]["平"], 1)
        self.assertEqual(s["V3减V1"]["删一天范围"], [-1, 1])
