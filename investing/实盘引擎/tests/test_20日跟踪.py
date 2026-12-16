"""完整 20 个模拟交易日，含一次缺口、一次晚到和重复运行。"""

# ruff: noqa: E402
import contextlib
import datetime as dt
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import 选股跟踪 as auto
from 跟踪调度 import spec
from 跟踪统计 import compare
from 选股建池 import read
from 主程序 import default_paths


def instant(day, hm):
    return dt.datetime.strptime(day + hm, "%Y-%m-%d%H%M").replace(tzinfo=auto.ZONE)


def sample(base, day, today):
    pool = base / "复盘" / "涨停股池" / day
    candidates = [
        dict(
            c=f"60000{i}",
            n=f"样本{i}",
            p=10000,
            m=1,
            lbc=2,
            zbc=0,
            hs=10,
            amount=(8 - i) * 1e8,
            ltsz=4e9,
            fund=1e8,
            hybk="测试",
            fbt=93500,
        )
        for i in range(1, 7)
    ]
    for k in ["ZT", "ZB", "DT"]:
        rows = candidates if k == "ZT" else []
        auto.store(
            pool / f"getTopic{k}Pool.json",
            dict(data=dict(qdate=day.replace("-", ""), tc=len(rows), pool=rows)),
        )


def tape(plan):
    data = {}
    for r in plan["候选"]:
        i = int(r["代码"][-1])
        rows = [["0930", 10, 0, 0]]
        for minute in range(1, 46):
            price = 10 + minute * i / 500
            rows.append(
                [
                    f"{9+(30+minute)//60:02d}{(30+minute)%60:02d}",
                    price,
                    minute * 100,
                    rows[-1][-1] + price * 100,
                ]
            )
        rows.append(["1500", 9.8 + i / 5, 4600, rows[-1][-1] + 100 * (9.8 + i / 5)])
        data[r["代码"]] = {"昨收": 10, "分钟": rows}
    return {"交易日": plan["交易日"], "行情": data}


class TestTracking(unittest.TestCase):
    def test_windows_and_termination(self):
        self.assertEqual(len(set(auto.DAYS)), 20)
        self.assertEqual(auto.DAYS[-1], "2027-01-14")
        self.assertEqual(len(spec()["StartCalendarInterval"]), 182)
        for day in ["2027-01-01", "2026-12-19", "2027-01-15", "2027-12-17", auto.SEED]:
            self.assertIsNone(auto.task_at(instant(day, "0925")))
        day = auto.DAYS[0]
        self.assertIsNone(auto.task_at(instant(day, "0926")))
        self.assertEqual(auto.task_at(instant(day, "0945")), "0945")
        self.assertEqual(auto.task_at(instant(day, "1530")), "收盘")
        self.assertEqual(auto.task_at(instant(auto.SEED, "1510")), "收盘")

    def test_fixed_comparison(self):
        pair = {"同池新序": {"节点后涨幅": 2}, "同池旧序": {"节点后涨幅": -1}}
        samples = [{"同池配对": {"3": pair}}, {"同池配对": {}}]
        self.assertEqual(compare(samples, 3)["平均差百分点"], 3)
        self.assertEqual(compare(samples, 3)["有效天数"], 1)
        self.assertEqual(compare(samples, 5)["有效天数"], 0)

    def test_frozen_price_and_no_replacement(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            day = auto.DAYS[0]
            sample(root, auto.SEED, auto.SEED)
            plan = auto.prepare(root, day, auto.SEED, seal=False)
            quotes = tape(plan)
            result = auto.rank(plan, quotes, "0945")
            code = plan["旧版"][0]
            before = auto.paired(plan, result, quotes, ({}, {}))
            self.assertIn("3", before["全池配对"])
            quotes["行情"][code]["分钟"][15][1] = 8
            after = auto.paired(plan, result, quotes, ({}, {}))
            self.assertEqual(before["逐股"], after["逐股"])
            del quotes["行情"][code]
            missing = auto.paired(plan, result, quotes, ({}, {}))
            self.assertNotIn("3", missing["全池配对"])
            self.assertIn("3", missing["同池配对"])

    def test_expanded_pool_picks_do_not_have_to_be_old_members(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            day = auto.DAYS[0]
            sample(root, auto.SEED, auto.SEED)
            plan = auto.prepare(root, day, auto.SEED, seal=False)
            quotes = tape(plan)
            result = auto.rank(plan, quotes, "0945")
            plan["旧版"] = [r["代码"] for r in result["排名"][1:]]
            comparison = auto.paired(plan, result, quotes, ({}, {}))
            self.assertEqual(comparison["共同比较数"], 5)
            self.assertIn("3", comparison["全池配对"])
            self.assertNotEqual(comparison["名单"]["新版"][:3], comparison["名单"]["旧版"][:3])
            result["排名"] = result["排名"][:1] + result["排名"][2:]
            self.assertNotIn("3", auto.paired(plan, result, quotes, ({}, {}))["全池配对"])

    def test_overnight_cutoff(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "补充.json"
            day = auto.DAYS[0]
            auto.store(
                file,
                {
                    "交易日": day,
                    "补充": [
                        {
                            "代码": "600002",
                            "题材": "示例",
                            "风险": True,
                            "来源": "https://example.org",
                            "依据": "示例",
                        }
                    ],
                },
            )
            sample(Path(tmp), auto.SEED, auto.SEED)
            cfg = {"前交易日": auto.SEED}
            for t in ("0828", "0830"):
                stamp = instant(day, t).timestamp()
                os.utime(file, (stamp, stamp))
                args = (file, day, cfg, Path(tmp) / "复盘", None)
                if t == "0828":
                    plan = auto.prepare_with_additions(*args)
                    self.assertEqual(next(r for r in plan["候选"] if r["代码"] == "600002")["标记"], "仅观察")
                else:
                    with self.assertRaises(ValueError):
                        auto.prepare_with_additions(*args)

    def test_twenty_days(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(
            io.StringIO()
        ), contextlib.ExitStack() as stack:
            base = Path(tmp)
            clock = instant(auto.SEED, "1510")

            def l1(symbols):
                q = ["0"] * 32
                q[1:3] = ["10", "10"]
                q[8:10] = ["100", "1000"]
                q[30:] = [clock.date().isoformat(), "09:25:03"]
                return {s: q for s in symbols}

            for name, fn in [
                ("daily_inputs", sample),
                ("collect", tape),
                ("now", lambda: clock),
                ("fetch_sina_quotes", l1),
                ("overnight", lambda *_: None),
                ("capture_risk", lambda *_: None),
                ("default_paths", lambda p=None: default_paths(p or base / "独立目录")),
            ]:
                stack.enter_context(patch.object(auto, name, fn))
            stack.enter_context(patch.object(auto.time, "sleep"))
            auto.handle(base, clock)
            self.assertEqual(read(base / "进度.json")["交易日"], [])
            for day in auto.DAYS:
                for t in auto.TIMES:
                    if day == auto.DAYS[0] and t in ("0925", "0945"):
                        continue
                    clock = instant(day, t)
                    auto.handle(base, clock)
            summary = read(base / "进度.json")
            self.assertEqual(summary["交易日"], auto.DAYS)
            self.assertEqual(summary["缺口"], {auto.DAYS[0]: ["0925", "0945回补"]})
            self.assertEqual(summary["同池配对"]["0945"]["3"]["有效天数"], 19)
            self.assertEqual(summary["全池配对"]["0945"]["3"]["有效天数"], 19)
            self.assertEqual(summary["同池配对"]["0935"]["3"]["有效天数"], 20)
            self.assertEqual(summary["统计"]["0925"]["交易日数"], 19)
            self.assertTrue((base / "20日总结.md").exists())
            self.assertTrue((base / "结束.json").exists())
            self.assertFalse((base / "账本.json").exists())
            self.assertFalse((base / "选股研究" / auto.SEED / "候选.json").exists())
            self.assertEqual(len(list(base.glob("选股研究/*/候选.json"))), 20)
            freeze = (base / "进度.json").read_bytes()
            auto.handle(base, clock)
            self.assertEqual((base / "进度.json").read_bytes(), freeze)
