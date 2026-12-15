"""跌停池文件与临时影子账本的独立回归测试。"""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import 主程序 as app
from 行情源 import Quote, load_limit_down_file, parse_eastmoney_dt_pool
from 影子账本 import ShadowLedger
from 战法z06 import OrderDraft

DATE = "2026-12-15"


class SnapshotTests(unittest.TestCase):
    def test_time_boundary_and_missing_total(self):
        raw = {"data": {"qdate": 20261215, "tc": 0, "pool": []}}

        def read(hhmm):
            return parse_eastmoney_dt_pool(raw, DATE, snapshot_time=hhmm, eval_time="1001")

        self.assertTrue(read("0956").is_valid)
        self.assertEqual(read("0955").status, "stale")
        del raw["data"]["tc"]
        self.assertFalse(read("1001").is_valid)

    def test_file_integrity(self):
        row = {"c": "600001", "n": "样本"}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "pool.json"

            def read(rows, **metadata):
                data = {"qdate": 20261215, "tc": len(rows), "pool": rows}
                path.write_text(json.dumps({"data": data, **metadata}), encoding="utf8")
                return load_limit_down_file(path, DATE, "1445")

            self.assertTrue(read([row], time="1445").is_valid)
            for rows, meta in [
                ([{}], {"time": "1445"}), ([row, row], {"time": "1445"}),
                ([row], {"time": "1445", "stale": True}), ([row], {}),
                ([row], {"time": "1265"}), ([row], {"time": "1500"}),
                ([row], {"time": "0925"}),
            ]:
                with self.subTest(rows=rows, meta=meta):
                    self.assertFalse(read(rows, **meta).is_valid)

    def test_reject_stale_scan_when_signal_would_otherwise_fill(self):
        class Stub:
            def quotes(self, codes):
                return {c: Quote(c[2:], "模拟", 10, 10, 10, 10, 10, 0, 1) for c in codes}

            def daily_bars(self, *args):
                return []

        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            paths = app.default_paths(tmp)
            paths.plan_dir.mkdir()
            plan = dict(app.PLAN_TEMPLATE, 关键位={"平衡线": 3638, "下轨": 3622, "上轨": 3648},
                        情绪分=1.5, 题材分=1.5, 个股分=0.5)
            (paths.plan_dir / f"{DATE}.json").write_text(json.dumps(plan), encoding="utf8")
            book = ShadowLedger(paths.ledger_path)
            book.data["pool"] = {"600001": {"name": "模拟"}}
            book.save()
            argv = ["--date", DATE, "--数据目录", tmp]
            app.main(argv + ["定性", "--时间", "1130", "--上证点位", "3626.56",
                             "--上证昨收", "3632.59", "--当前成交", "8390", "--非ST跌停数", "4"], md=Stub())
            order = OrderDraft("600001", "模拟", "买入", 10, 10, "测试", 9.7)
            with patch.object(app, "signal_to_order", return_value=order):
                for snap_time, count in [("0925", 0), ("1445", 1)]:
                    app.main(argv + ["扫描", "--时间", "1445", "--非ST跌停数", "4",
                                     "--跌停快照时间", snap_time], md=Stub())
                    self.assertEqual(len(ShadowLedger(paths.ledger_path).data["fills"]), count)
