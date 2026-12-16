"""完整 20 个模拟交易日，含一次缺口、一次晚到和重复运行。"""

# ruff: noqa: E402
import contextlib
import datetime as dt
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import 选股跟踪 as auto
from 跟踪调度 import spec
from 选股建池 import read


def instant(day, hm):
    return dt.datetime.strptime(day + hm, "%Y-%m-%d%H%M").replace(tzinfo=auto.ZONE)


def sample(base, day):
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
    return {"交易日": plan["交易日"], "行情": data, "错误": {}}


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

    def test_v1_height_sort_and_short_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            sample(root, auto.SEED)
            f = auto.source_pool(root, auto.SEED)
            data = read(f)
            a, b, c, high = data["data"]["pool"][:4]
            high.update(c="300123", lbc=5)
            a.update(lbc=3, hs=1)
            b.update(lbc=3, hs=5)
            c.update(lbc=3, hs=35)
            data["data"].update(tc=4, pool=[a, b, c, high])
            auto.store(f, data)
            p = auto.build(auto.DAYS[0], auto.SEED, f)
            self.assertEqual(p["目标板数"], 3)
            self.assertEqual([x["代码"] for x in p["候选"]], ["600002", "600003", "600001"])
            with self.assertRaises(ValueError):
                auto.build(auto.DAYS[1], auto.DAYS[0], f)

    def test_no_late_plan_or_cross_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            d = auto.DAYS[0]
            sample(base, auto.SEED)
            sample(base, d)
            auto.store(base / "选股研究" / d / "候选.json", {"候选": [{"代码": "600099"}]})
            with patch.object(auto, "now", return_value=instant(d, "0945")):
                with self.assertRaises(FileNotFoundError):
                    auto.run_node(base, d, "0945")
                with self.assertRaises(ValueError):
                    auto.prepare(base, d, auto.SEED, seal=True)
            with contextlib.redirect_stdout(io.StringIO()):
                auto.handle(base, instant(d, "1510"))
            self.assertFalse((base / "V1" / d / "候选.json").exists())
            self.assertFalse(read(base / "进度.json")["逐日"][0]["已封存"])

    def test_quote_cutoff(self):
        d = auto.DAYS[0]
        data = tape({"交易日": d, "候选": [{"代码": "600001"}]})
        data["行情"]["600001"]["分钟低"] = {"0935": 9, "0936": 8}
        rec = auto.trim(data, d, "0935")["行情"]["600001"]
        self.assertEqual(rec["分钟"][-1][0], "0935")
        self.assertEqual(rec["分钟低"], {"0935": 9})
        with self.assertRaises(ValueError):
            auto.trim(data, auto.DAYS[1], "0935")

    def test_schedule(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()), patch.object(
            auto, "now"
        ) as clock, patch.object(auto, "collect", side_effect=tape), patch.object(
            auto.time, "sleep"
        ), patch.object(auto, "fetch_sina_quotes") as fetch:
            root = Path(tmp)
            for d in auto.DATES:
                sample(root, d)
            for d in auto.DATES:
                for t in auto.TIMES:
                    if d == auto.DAYS[0] and t == "0925":
                        continue
                    clock.return_value = instant(d, t)
                    q = [""] * 32
                    q[1] = q[2] = "10"
                    q[8] = "100"
                    q[9] = "1000"
                    q[30:32] = [d, "09:25:05"]
                    fetch.side_effect = lambda codes: {sym: q for sym in codes}
                    auto.handle(root, clock.return_value)
            for i, d in enumerate(auto.DAYS):
                folder = root / "V1" / d
                plan = read(folder / "候选.json")
                self.assertEqual(plan, read(folder / "初稿.json"))
                self.assertEqual([s["代码"] for s in plan["候选"]], [f"60000{j}" for j in range(1, 7)])
                for n in (*auto.NODES, "1500"):
                    path = folder / (n + "-行情.json")
                    if not i and n == "0925":
                        self.assertFalse(path.exists())
                        continue
                    self.assertEqual(read(path)["行情"]["600001"]["分钟"][-1][0], n)
                self.assertFalse(list(folder.glob("*排名*")))
            self.assertEqual(len(read(root / "进度.json")["逐日"][0]["缺行情"]["0925"]), 6)
            self.assertTrue((root / "20日总结.md").exists())
