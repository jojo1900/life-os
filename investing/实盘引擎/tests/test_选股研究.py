"""模拟行情，不依赖当天联网，也不使用任何真实账户。"""

# ruff: noqa: E402
import contextlib
import copy
import io
import json
import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

ENGINE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE))
import 主程序 as app
from 选股建池 import build, read, theme_map
from 选股重排 import auction, rank, risk_label, series
from 选股行情 import decode_sina, decode_minutes, collect
from 选股对照 import evaluate, aggregate
from 选股流程 import get_plan

DAY = "2026-12-16"
PREV = "2026-12-15"
A, B, C, D, E = "600001", "600002", "600003", "600004", "600005"


def write(path, raw):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf8")


def quote(code, price, day=DAY):
    return dict(
        c=code,
        n="样本" + code,
        p=int(price * 1000),
        hs=11,
        m=1,
        zdp=10,
        lbc=2,
        fbt=94000,
        zbc=3 if code == B else 0,
        fund=2e7 if code == B else 1e8,
        amount=1e9 if code == A else 5e8,
        ltsz=8e9,
        hybk="设备",
    )


def stock(op, steps):
    ticks = [["0930", op, 100, 100 * op]]
    for i in range(1, 46):
        px = steps.get(i, ticks[-1][1])
        ticks.append([f"{9+(30+i)//60:02d}{(30+i)%60:02d}", px, 100 * (i + 1), ticks[-1][-1] + px * 100])
    ticks.append(["1500", ticks[-1][1], 4700, ticks[-1][-1] + ticks[-1][1] * 100])
    return {"昨收": 10, "分钟": ticks}


class Study(unittest.TestCase):
    def pool(self, day, kind, rows):
        path = self.root / "涨停股池" / day / f"getTopic{kind}Pool.json"
        write(path, dict(data=dict(qdate=int(day.replace("-", "")), tc=len(rows), pool=rows)))
        return path

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.rt = app.default_paths(self.root / "研究输出")
        self.pool(PREV, "ZT", [quote(A, 10), quote(B, 10)])
        self.pool(PREV, "ZB", [])
        self.pool(PREV, "DT", [quote(D, 10)])
        self.cfg = {
            "交易日": DAY,
            "前交易日": PREV,
            "候选": [
                {"代码": C, "名称": "样本丙", "池": "C", "题材": "设备", "角色": "容量核心"},
                {"代码": E, "名称": "样本戊", "池": "E", "题材": "新催化", "标记": "风标"},
            ],
        }
        self.plan = build(DAY, self.cfg, self.root)
        self.tape = {
            "交易日": DAY,
            "行情": {
                A: stock(10.4, {4: 10.6, 7: 10, 10: 9.2}),
                B: stock(9.5, {4: 9.6, 8: 10.2, 15: 10.6, 17: 10.9, 22: 10.1, 33: 11}),
                C: stock(10, {12: 10.1}),
                D: stock(9, {}),
                E: stock(10, {5: 10.1}),
            },
        }
        self.risk = {
            "date": DAY,
            "环境": [
                {
                    "交易日": DAY,
                    "时间": "0945",
                    "风控输入有效": True,
                    "跌停池校验": {"快照时间": "0945"},
                    "总仓位上限": 10,
                    "允许新开": True,
                }
            ],
        }
        self.labels = ({B: dict(lbc=3)}, {A: {}})

    def run_cli(self, *args):
        with contextlib.redirect_stdout(io.StringIO()) as buf:
            app.main(
                [
                    "--date",
                    DAY,
                    "--数据目录",
                    str(self.rt.shadow_dir),
                    "选股",
                    *args,
                    "--复盘目录",
                    str(self.root),
                ]
            )
        return buf.getvalue()

    def test_build_and_legacy(self):
        self.assertEqual(set(self.plan["各池数量"].values()), {1})
        self.assertEqual(self.plan["旧版"], [A, B])
        self.assertEqual({r["代码"]: r["池"] for r in self.plan["候选"]}[B], "B")

    def test_missing_or_wrong_day(self):
        for prev in [None, DAY]:
            with self.assertRaises(ValueError):
                build(DAY, {"前交易日": prev}, self.root)
        bad = copy.deepcopy(self.cfg)
        bad["候选"] *= 2
        with self.assertRaises(ValueError):
            build(DAY, bad, self.root)
        self.pool(PREV, "ZT", [quote(A, 10)] * 2)
        with self.assertRaises(ValueError):
            build(DAY, self.cfg, self.root)

    def test_markdown_and_frozen(self):
        md = self.root / f"{DAY}-预案与复盘.md"
        md.write_text("```json 选股\n" + json.dumps(self.cfg) + "\n```\n")
        self.assertEqual(get_plan(self.rt, DAY, root=self.root), self.plan)
        changed = copy.deepcopy(self.cfg)
        changed["候选"][0]["题材"] = "盘后改名"
        write(self.root / "edit.json", changed)
        with self.assertRaises(ValueError):
            get_plan(self.rt, DAY, root=self.root, cfg_path=self.root / "edit.json")

    def test_ignore_account_and_duplicate_proof(self):
        m = {
            "交易日": DAY,
            "有效题材排序": [
                {
                    "题材": "设备",
                    "综合分": 70,
                    "标的": [
                        {"code": A, "role": "候选", "counts_as_independent_proof": True},
                        {"code": B, "role": "风标", "counts_as_independent_proof": False},
                    ],
                }
            ],
        }
        self.assertEqual(list(theme_map({"market": m, "account": {"holdings": [D]}}, DAY)), [A])
        m["有效题材排序"][0]["维度明细"] = {"催化": {"date": "2026-12-17"}}
        with self.assertRaises(ValueError):
            theme_map(m, DAY)

    def test_auction_exact_time_no_personal_extras(self):
        def raw(tm):
            f = [""] * 32
            f[1:3] = ["10.1", "10"]
            f[8:10] = ["1000", "10100"]
            f[30:] = [DAY, tm]
            return f

        tape = auction(
            self.plan, {"sh" + A: raw("09:25:03"), "sh" + B: raw("09:30:00"), "sh600999": raw("09:25:00")}
        )
        self.assertEqual(list(tape["行情"]), [A])
        sample = rank(self.plan, tape, "0925")["排名"][0]
        self.assertTrue(sample["竞价量额已核"])
        self.assertIsNone(sample["贡献"]["开盘承接"])
        self.assertIsNone(sample["贡献"]["资金持续性"])
        with self.assertRaises(ValueError):
            rank(self.plan, self.tape, "0925")

    def test_future_ticks_do_not_change_rank(self):
        result = rank(self.plan, self.tape, "0945")
        for record in self.tape["行情"].values():
            record["分钟"] = [x for x in record["分钟"] if x[0] <= "0945"]
        self.assertEqual(result, rank(self.plan, self.tape, "0945"))
        self.assertEqual(result["环境"], "待核")
        self.tape["交易日"] = PREV
        with self.assertRaises(ValueError):
            rank(self.plan, self.tape, "0945")

    def test_invalid_quotes(self):
        for bad in [float("inf"), float("nan"), -1, 0]:
            q = copy.deepcopy(self.tape["行情"][B])
            q["分钟"][2][1] = bad
            with self.assertRaises(ValueError):
                series(q, "0945")
        self.tape["行情"][A]["分钟"].pop(13)
        result = rank(self.plan, self.tape, "0945")
        self.assertIn(A, result["缺失"])
        self.assertNotIn(A, result["聚焦"])

    def test_shift_and_permission_separate(self):
        am = rank(self.plan, self.tape, "0935")
        pm = rank(self.plan, self.tape, "0945", previous=am, state=self.risk)
        self.assertEqual(pm["板块"]["设备"]["顺位"][0], B)
        self.assertEqual(pm["板块"]["设备"]["上次首位"], A)
        rows = {r["代码"]: r for r in pm["排名"]}
        self.assertEqual(rows[B]["表现"], "弱转强")
        self.assertGreater(rows[B]["名次提升"], 0)
        self.assertEqual(rows[A]["表现"], "冲高回落")
        self.assertEqual(rows[D]["交易许可"], "仅观察")
        self.assertEqual(rows[E]["交易许可"], "仅观察")
        with self.assertRaises(ValueError):
            rank(self.plan, self.tape, "0935", previous=pm)
        self.risk["熔断锁"] = {"交易日": DAY, "已触发": True, "触发时间": "0950"}
        self.assertNotEqual(risk_label(self.risk, DAY, "0945"), "禁止新增")
        self.assertEqual(risk_label(self.risk, DAY, "1015"), "禁止新增")
        self.risk["熔断锁"]["触发时间"] = "0935"
        blocked = rank(self.plan, self.tape, "0945", state=self.risk)
        self.assertEqual(blocked["聚焦"], pm["聚焦"])
        self.assertEqual(blocked["环境"], "禁止新增")

    def test_sina_and_tencent_units(self):
        q = [""] * 32
        q[1:3] = ["10", "10"]
        q[30:] = [DAY, "09:35:03"]
        bars = [
            {"day": DAY + " 09:31:00", "open": 10, "close": 10, "low": 9.9, "volume": 200, "amount": 2000}
        ]
        rec = decode_sina(bars, q, DAY)
        self.assertEqual(rec["分钟"], [["0930", 10, 0, 0], ["0931", 10, 200, 2000]])
        q[2], q[4], q[30] = A, "10", "20261216093500"
        raw = {
            "data": {
                "sh" + A: {"qt": {"sh" + A: q}, "data": {"date": "20261216", "data": ["0931 10 2 2000"]}}
            }
        }
        self.assertEqual(decode_minutes(raw, A, DAY)["分钟"], rec["分钟"][1:])
        with self.assertRaises(ValueError):
            decode_minutes(raw, A, PREV)
        with self.assertRaises(ValueError):
            collect(self.plan, lambda *_: (_ for _ in ()).throw(OSError("断网")))

    def test_signal_and_block_audit(self):
        r = rank(self.plan, self.tape, "0945", state=self.risk)
        sig = {
            "交易日": DAY,
            "节点": "0945",
            "次交易日": "2026-12-17",
            "信号": [
                {
                    "代码": B,
                    "战法": "测试",
                    "依据": "模拟",
                    "模拟成交": {
                        "入场价": 10.6,
                        "入场时间": "0946",
                        "退出日期": "2026-12-17",
                        "退出价": 11,
                        "双边总成本bp": 10,
                        "可成交依据": "假设",
                        "原闸门通过": True,
                    },
                }
            ],
        }
        stats = evaluate(self.plan, r, self.tape, self.labels, sig)
        self.assertEqual(stats["弱转强识别率"]["比例"], 1)
        self.assertEqual(stats["对比"]["新版"]["前五炸板率"]["比例"], 0.5)
        self.assertAlmostEqual(stats["买点复核"][0]["T1净收益"], 3.674, 3)
        self.assertLess(stats["买点复核"][0]["最大回撤"], 0)
        with self.assertRaises(ValueError):
            aggregate([stats, stats])
        sig["信号"][0]["模拟成交"]["退出日期"] = DAY
        with self.assertRaises(ValueError):
            evaluate(self.plan, r, self.tape, self.labels, sig)
        sig["信号"][0]["模拟成交"]["退出日期"] = "2026-12-17"
        self.risk["环境"][0]["允许新开"] = False
        blocked = rank(self.plan, self.tape, "0945", state=self.risk)
        with self.assertRaises(ValueError):
            evaluate(self.plan, blocked, self.tape, self.labels, sig)
        del sig["信号"][0]["模拟成交"]
        out = evaluate(self.plan, blocked, self.tape, self.labels, sig)
        summary = aggregate([out])["0945"]["统计"]
        self.assertEqual(summary["T1净收益"]["样本"], 0)
        self.assertEqual(summary["被拦截后最大上行"]["样本"], 1)

    def test_discovery_is_forward_only(self):
        write(self.rt.plan_dir / f"{DAY}-选股.json", self.cfg)
        self.tape["行情"]["600007"] = stock(10, {12: 10.6})
        tape = self.root / "行情.json"
        write(tape, self.tape)
        event = self.root / "新增.json"
        write(
            event,
            dict(
                交易日=DAY, 节点="0945", 新增=[dict(代码="600007", 名称="样本七", 题材="事件", 依据="测试")]
            ),
        )
        self.run_cli("重排", "--行情", str(tape), "--节点", "0935")
        self.run_cli("重排", "--行情", str(tape), "--节点", "0945", "--发现", str(event))
        self.run_cli("重排", "--行情", str(tape), "--节点", "1015")
        dest = self.rt.shadow_dir / "选股研究" / DAY
        self.assertNotIn("600007", read(dest / "0935-行情.json")["行情"])
        for t in ["0945", "1015"]:
            row = next(r for r in read(dest / f"{t}-排名.json")["排名"] if r["代码"] == "600007")
            self.assertIsNone(row["贡献"]["竞价预期差"])
            self.assertEqual(row["交易许可"], "仅观察")

    def test_scanner_uses_daily_list_not_holdings(self):
        import 竞价0925闪电扫描 as scanner

        folder = self.rt.shadow_dir / "选股研究" / DAY
        write(folder / "候选.json", self.plan)

        def mock_fetch(symbols):
            self.assertIn("sh" + B, symbols)
            self.assertNotIn("sz002226", symbols)
            data = {}
            for sym in symbols:
                row = ["0"] * 32
                row[0:4] = ["模拟", "10", "10", "10"]
                row[8:10] = ["100", "1000"]
                row[30:] = [DAY, "09:25:03"]
                data[sym] = row
            return data

        argv = [
            "scan",
            "--date",
            DAY,
            "--数据目录",
            str(self.rt.shadow_dir),
            "--holdings",
            "600999:123.41:7%",
            "--extra",
            "600777",
        ]
        with patch.object(scanner.dt, "date") as mock_date, patch.object(
            scanner, "fetch_sina_quotes", mock_fetch
        ), patch.object(sys, "argv", argv), contextlib.redirect_stdout(io.StringIO()):
            mock_date.today.return_value.isoformat.return_value = DAY
            self.assertEqual(scanner.main(), 0)
        report = read(folder / "0925-排名.json")
        self.assertEqual(len(report["排名"]), 5)
        for path in folder.glob("*"):
            self.assertNotIn("600999", path.read_text())
            self.assertNotIn("600777", path.read_text())
            self.assertNotIn("123.41", path.read_text())

    def test_cannot_backfill_and_missing_close(self):
        write(self.rt.plan_dir / f"{DAY}-选股.json", self.cfg)
        tape = self.root / "行情.json"
        for record in self.tape["行情"].values():
            record["分钟"].pop()
        write(tape, self.tape)
        self.run_cli("重排", "--行情", str(tape), "--节点", "1015")
        with self.assertRaises(SystemExit):
            self.run_cli("重排", "--行情", str(tape), "--节点", "0945")
        with self.assertRaises(SystemExit):
            self.run_cli("采集", "--行情", str(tape))
        with self.assertRaises(ValueError):
            evaluate(self.plan, rank(self.plan, self.tape, "0945"), self.tape, self.labels)

    def test_daily_cli_without_ledger(self):
        write(self.rt.plan_dir / f"{DAY}-选股.json", self.cfg)
        self.run_cli("建池")
        self.pool(DAY, "ZT", [dict(quote(B, 11), lbc=3)])
        self.pool(DAY, "ZB", [quote(A, 10)])
        tape = self.root / "行情.json"
        write(tape, self.tape)
        for t in ("0935", "0945", "1015"):
            self.run_cli("重排", "--行情", str(tape), "--节点", t)
        dest = self.rt.shadow_dir / "选股研究" / DAY
        saved = read(dest / "0945-行情.json")
        self.assertEqual(saved["行情"][A]["分钟"][-1][0], "0945")
        self.run_cli("采集", "--行情", str(tape))
        self.run_cli("对照", "--节点", "0945")
        self.assertEqual(json.loads(self.run_cli("汇总"))["0945"]["交易日数"], 1)
        self.assertFalse(self.rt.ledger_path.exists())
        self.assertFalse(self.rt.state_dir.exists())
