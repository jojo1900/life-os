"""盘前预案与影子盘优化方案（astra v1）离线单元测试与回放集成测试。

运行方式：
  python3 -m unittest discover -s investing/实盘引擎/tests -v

所有测试均使用标准库离线运行，文件读写严格隔离在 tempfile.TemporaryDirectory() 中，
绝不修改真实账本或既有带日期预案/快照/参数。
"""

from __future__ import annotations

import copy
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ENGINE_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ENGINE_DIR))

import 主程序  # noqa: E402
from 影子账本 import ShadowLedger  # noqa: E402
from 战法z06 import OrderDraft  # noqa: E402
from 题材评分 import (  # noqa: E402
    DEFAULT_THEME_WEIGHTS,
    overlay_account,
    rank_market_themes,
    render_theme_report,
)
from 环境引擎 import (  # noqa: E402
    IndexInputs,
    KeyLines,
    adjudicate_risk,
    classify_index,
    compute_key_line_bands,
    plan_position,
)
from 行情源 import (  # noqa: E402
    BANK_BOARD,
    BROKER_BOARD,
    SH_INDEX,
    SZ_COMPOSITE,
    Bar,
    LimitDownSnapshot,
    Quote,
    load_limit_down_file,
    manual_limit_down_snapshot,
    parse_eastmoney_dt_pool,
)
from 风控闸门 import AccountView, RiskLimits, check_buy, check_sell  # noqa: E402


def make_b3_bars(last_date: str = "2026-12-15") -> list[Bar]:
    """构造标准 z06 B3 触发序列（末尾日期可指定）。"""
    bars = []
    px = 10.0
    for i in range(20):
        bars.append(Bar(f"2026-11-{i + 1:02d}", px, px, px * 1.01, px * 0.99, 1000, 1.0))
    bars.append(Bar("2026-12-09", 10.0, 10.8, 10.9, 9.95, 3000, 3.2))  # t0 爆量 +8%
    bars.append(Bar("2026-12-10", 10.8, 10.7, 10.9, 10.5, 1800, 1.9))
    bars.append(Bar("2026-12-11", 10.7, 10.6, 10.75, 10.45, 1300, 1.4))
    bars.append(Bar("2026-12-14", 10.6, 10.55, 10.65, 10.40, 900, 0.95))  # 量窒息 T
    bars.append(Bar(last_date, 10.55, 10.75, 10.78, 10.50, 1100, 1.2))  # T+1 收红
    return bars


class FakeMarketData:
    """完全离线的模拟行情源。"""

    def __init__(
        self,
        quotes_map: dict[str, Quote] | None = None,
        bars_map: dict[str, list[Bar]] | None = None,
        dt_snap: LimitDownSnapshot | None = None,
    ):
        self._quotes = quotes_map or {}
        self._bars = bars_map or {}
        self._dt_snap = dt_snap

    def quotes(self, secids: list[str]) -> dict[str, Quote]:
        return {s: self._quotes[s] for s in secids if s in self._quotes}

    def daily_bars(self, secid: str, limit: int = 120) -> list[Bar]:
        return list(self._bars.get(secid, []))[-limit:]

    def limit_down_pool(self, date: str, eval_time: str | None = None) -> LimitDownSnapshot:
        if self._dt_snap is not None:
            return self._dt_snap
        return LimitDownSnapshot(date=date, source="fake", status="missing", non_st_count=None, reason="模拟缺失")


class KeyLineBandTest(unittest.TestCase):
    LINES_1215 = KeyLines(平衡线=3638.0, 上轨=3648.0, 下轨=3622.0, 强压力=3674.0, 强支撑=3600.0)

    def _inp(self, price: float, prev: float = 3632.59, lines: KeyLines | None = None, **kw) -> IndexInputs:
        base = dict(
            price=price,
            prev_close=prev,
            lines=self.LINES_1215 if lines is None else lines,
            predicted_turnover_yi=16000.0,
            yesterday_turnover_yi=14895.0,
            emotion_score=2.0,
            theme_resonance=True,
            attack_turnover_yi=16500.0,
        )
        base.update(kw)
        return IndexInputs(**base)

    def test_midpoints_3630_and_3643_are_B_and_near_lines_are_C(self):
        # 3622/3638/3648 间距分别为 16 点与 10 点，中点 3630 与 3643 应为 B
        v3630 = classify_index(self._inp(3630.0))
        v3643 = classify_index(self._inp(3643.0))
        self.assertEqual(v3630.category, "B")
        self.assertEqual(v3643.category, "B")

        # 贴线仍为 C，且输出命中线与判定依据
        for px, expected_line in [(3622.5, "下轨"), (3638.0, "平衡线"), (3647.5, "上轨")]:
            vc = classify_index(self._inp(px))
            self.assertEqual(vc.category, "C", f"price={px}")
            self.assertEqual(vc.hit_line, expected_line)
            self.assertIsNotNone(vc.hit_band_pts)
            self.assertIn(expected_line, vc.basis)

    def test_bands_never_overlap(self):
        bands = compute_key_line_bands(self.LINES_1215, near_pct=0.30, band_gap_ratio=0.25)
        for a, b in zip(bands, bands[1:]):
            self.assertLess(a.high, b.low)

    def test_duplicate_levels_deduplicated(self):
        dup = KeyLines(平衡线=3638.0, 下轨=3638.0, 上轨=3648.0)
        bands = compute_key_line_bands(dup)
        self.assertEqual(len(bands), 2)
        v = classify_index(self._inp(3638.5, lines=dup))
        self.assertEqual(v.category, "C")
        self.assertEqual(v.hit_line, "平衡线/下轨")

    def test_missing_lines_and_single_line(self):
        # 缺项（全空）
        v_empty = classify_index(self._inp(3630.0, lines=KeyLines(), trend_override="多头势"))
        self.assertEqual(v_empty.category, "B")
        self.assertIsNone(v_empty.hit_line)

        # 单线：使用固定百分比上界（3638 * 0.30% ≈ 10.91 点）
        single = KeyLines(平衡线=3638.0)
        self.assertEqual(classify_index(self._inp(3645.0, prev=3640.0, lines=single)).category, "C")
        self.assertEqual(classify_index(self._inp(3655.0, prev=3640.0, lines=single)).category, "B")

    def test_order_hard_risk_before_near_line_and_bear_gap_up_and_propping(self):
        # 放量跌破强支撑（即便贴近强支撑也先判硬风险 D）
        v_break = classify_index(self._inp(3598.0, predicted_turnover_yi=17000.0, yesterday_turnover_yi=14895.0))
        self.assertEqual(v_break.category, "D")
        self.assertEqual(v_break.hit_line, "强支撑")

        # 空头势高开 +0.6%（落于中点 3630，未贴线）→ C
        v_gap = classify_index(self._inp(3630.0, prev=3608.0))
        self.assertEqual(v_gap.trend, "空头势")
        self.assertEqual(v_gap.category, "C")

        # 多头势 + 站上上轨 + 量能达标 + 共振，但权重托盘 → A 降为 B
        v_prop = classify_index(
            self._inp(3660.0, prev=3640.0, predicted_turnover_yi=17000.0, weight_propping=True)
        )
        self.assertEqual(v_prop.category, "B")
        self.assertIn("权重托盘", v_prop.basis)


class LimitDownPoolTest(unittest.TestCase):
    def _em_payload(self, qdate: int, names: list[str], tc: int | None = None) -> dict:
        pool = [{"c": f"{100000 + i:06d}", "n": n} for i, n in enumerate(names)]
        return {"rc": 0, "data": {"qdate": qdate, "tc": len(pool) if tc is None else tc, "pool": pool}}

    def test_valid_pool_filters_st(self):
        raw = self._em_payload(20261215, ["常山北明", "*ST退市", "ST某股", "华东重机"])
        snap = parse_eastmoney_dt_pool(raw, expected_date="2026-12-15")
        self.assertTrue(snap.is_valid)
        self.assertEqual(snap.non_st_count, 2)
        self.assertEqual(snap.st_filtered_count, 2)

    def test_zero_limit_downs_with_valid_date_is_ok(self):
        raw = self._em_payload(20261215, [], tc=0)
        snap = parse_eastmoney_dt_pool(raw, expected_date="2026-12-15")
        self.assertTrue(snap.is_valid)
        self.assertEqual(snap.non_st_count, 0)

    def test_wrong_date_incomplete_missing_future_stale_are_invalid(self):
        # 错误日期
        wrong = parse_eastmoney_dt_pool(self._em_payload(20261214, ["甲"]), expected_date="2026-12-15")
        self.assertFalse(wrong.is_valid)
        self.assertEqual(wrong.status, "wrong_date")
        self.assertIsNone(wrong.non_st_count)

        # 不完整（tc > len(pool)）
        inc = parse_eastmoney_dt_pool(self._em_payload(20261215, ["甲", "乙"], tc=20), expected_date="2026-12-15")
        self.assertFalse(inc.is_valid)
        self.assertEqual(inc.status, "incomplete")
        self.assertIsNone(inc.non_st_count)

        # data 缺失（未知不等于零）
        no_data = parse_eastmoney_dt_pool({"rc": 0, "data": None}, expected_date="2026-12-15")
        self.assertFalse(no_data.is_valid)
        self.assertIsNone(no_data.non_st_count)

        # 未来快照（拿 1500 收盘用于 1130 午盘）
        fut = parse_eastmoney_dt_pool(
            self._em_payload(20261215, [f"票{i}" for i in range(31)]),
            expected_date="2026-12-15",
            snapshot_time="1500",
            eval_time="1130",
        )
        self.assertFalse(fut.is_valid)
        self.assertEqual(fut.status, "future_data")
        self.assertIsNone(fut.non_st_count)

        # 过期快照
        stale = manual_limit_down_snapshot(5, "2026-12-15", stale=True)
        self.assertFalse(stale.is_valid)
        self.assertEqual(stale.status, "stale")
        self.assertIsNone(stale.non_st_count)

    def test_load_limit_down_file_missing_and_valid(self):
        with tempfile.TemporaryDirectory() as d:
            missing = load_limit_down_file(Path(d) / "none.json", "2026-12-15")
            self.assertFalse(missing.is_valid)
            self.assertEqual(missing.status, "missing")

            fp = Path(d) / "dt.json"
            fp.write_text(json.dumps(self._em_payload(20261215, [f"股{i}" for i in range(15)])), encoding="utf-8")
            ok = load_limit_down_file(fp, "2026-12-15")
            self.assertTrue(ok.is_valid)
            self.assertEqual(ok.non_st_count, 15)


class RiskAdjudicationTest(unittest.TestCase):
    def setUp(self):
        self.v_b = classify_index(
            IndexInputs(
                price=3630.0,
                prev_close=3632.59,
                lines=KeyLines(平衡线=3638.0, 上轨=3648.0, 下轨=3622.0, 强压力=3674.0, 强支撑=3600.0),
                predicted_turnover_yi=14500.0,
                yesterday_turnover_yi=14895.0,
                emotion_score=2.0,
            )
        )
        self.pp_b = plan_position(2.0, 1.5, 0.5, self.v_b.category)

    def test_threshold_14_15_20_31(self):
        d14 = adjudicate_risk(self.v_b, self.pp_b, 14, limit_down_threshold=15)
        self.assertEqual(d14.index_category, "B")
        self.assertEqual(d14.final_category, "B")
        self.assertTrue(d14.allow_new_open)
        self.assertGreater(d14.total_cap_pct, 0)
        self.assertFalse(d14.fuse_active)

        for cnt in (15, 20, 31):
            d = adjudicate_risk(self.v_b, self.pp_b, cnt, limit_down_threshold=15)
            self.assertEqual(d.index_category, "B")
            self.assertEqual(d.final_category, "D", f"count={cnt}")
            self.assertEqual(d.total_cap_pct, 0.0)
            self.assertFalse(d.allow_new_open)
            self.assertTrue(d.fuse_triggered_now)
            self.assertTrue(d.fuse_active)

    def test_personal_bans_take_strictest_and_gate_blocks_buy_but_allows_sell(self):
        d_ban = adjudicate_risk(self.v_b, self.pp_b, 5, bans=["禁令二：猛烈退潮前3天"])
        self.assertEqual(d_ban.final_category, "D")
        self.assertEqual(d_ban.total_cap_pct, 0.0)
        self.assertFalse(d_ban.allow_new_open)

        buy_order = OrderDraft("600001", "测试", "买入", 10.0, 20.0, "b3", stop_px=9.7)
        sell_order = OrderDraft("600001", "测试", "卖出", 9.6, 100.0, "硬止损")
        acct = AccountView(100000, 100000, 0, [], 0)

        for lim in (
            RiskLimits(20, 10, 2, non_st_limit_down=15, limit_down_threshold=15),
            RiskLimits(20, 10, 2, fuse_latched=True),
            RiskLimits(20, 10, 2, risk_input_valid=False, risk_input_reason="错日"),
            RiskLimits(20, 10, 2, non_st_limit_down=None, require_limit_down_check=True),
        ):
            self.assertFalse(check_buy(buy_order, acct, lim).approved)

        # 卖出不受买入熔断影响，仅校 T+1
        self.assertTrue(check_sell(sell_order, 1000, sellable=True).approved)
        self.assertFalse(check_sell(sell_order, 1000, sellable=False).approved)


class IntegrationReplayTest(unittest.TestCase):
    PLAN_1215 = {
        "说明": "测试隔离副本：12-15 盘前参数",
        "关键位": {"平衡线": 3638.0, "上轨": 3648.0, "下轨": 3622.0, "强压力": 3674.0, "强支撑": 3600.0},
        "盘势覆盖": None,
        "情绪分": 1.5,
        "题材分": 1.5,
        "个股分": 0.5,
        "题材共振": None,
        "权重托盘": False,
        "熔断禁令": [],
        "非ST跌停熔断阈值": 15,
        "攻击盘量能阈值_亿": 16500,
        "单日亏损熔断_百分比": 3.0,
        "参考_昨日": {"日期": "2026-12-14", "上证收盘": 3632.59, "两市成交_亿": 14895.0},
    }

    def _write_plan(self, root: Path, date: str, plan: dict | None = None) -> None:
        pdir = root / "预案参数"
        pdir.mkdir(parents=True, exist_ok=True)
        (pdir / f"{date}.json").write_text(
            json.dumps(plan or self.PLAN_1215, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def _run_cli(self, argv: list[str], md: FakeMarketData) -> tuple[int, str]:
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = 主程序.main(argv, md=md)
        return rc, buf.getvalue()

    def test_1215_lunch_replay_3626_56_and_20_limit_downs_not_close_31(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            self._write_plan(root, "2026-12-15")
            md = FakeMarketData()

            # 1) 12-15 午盘 11:30，上证 3626.56，两市成交 8390.31 亿，非 ST 跌停 20 家
            rc, out = self._run_cli(
                [
                    "--date", "2026-12-15",
                    "--数据目录", str(root),
                    "定性",
                    "--节点", "盘中",
                    "--时间", "1130",
                    "--上证点位", "3626.56",
                    "--上证昨收", "3632.59",
                    "--当前成交", "8390.31",
                    "--非ST跌停数", "20",
                    "--跌停快照时间", "1130",
                    "--跌停数据来源", "replay:1215-lunch",
                ],
                md,
            )
            self.assertEqual(rc, 0)
            state = json.loads((root / "状态" / "2026-12-15.json").read_text(encoding="utf-8"))
            rec = state["环境"][-1]
            self.assertEqual(rec["指数定性"], "B")  # 3626.56 处于去重叠中段，指数本身为 B
            self.assertEqual(rec["最终定性"], "D")  # 跌停 20 >= 15，最终裁决 D
            self.assertEqual(rec["总仓位上限"], 0.0)
            self.assertFalse(rec["允许新开"])
            self.assertEqual(rec["非ST跌停数"], 20)
            self.assertTrue(rec["熔断已锁"])
            self.assertTrue(state["熔断锁"]["已触发"])
            self.assertIn("未采集项", out)

            # 2) 不能把收盘 31 家（15:00）用于午盘 11:30 节点
            self._write_plan(root, "2026-12-15")
            rc2, _ = self._run_cli(
                [
                    "--date", "2026-12-15",
                    "--数据目录", str(root),
                    "定性",
                    "--节点", "盘中",
                    "--时间", "1130",
                    "--上证点位", "3626.56",
                    "--上证昨收", "3632.59",
                    "--当前成交", "8390.31",
                    "--非ST跌停数", "31",
                    "--跌停快照时间", "1500",
                ],
                md,
            )
            self.assertEqual(rc2, 0)
            state2 = json.loads((root / "状态" / "2026-12-15.json").read_text(encoding="utf-8"))
            rec2 = state2["环境"][-1]
            self.assertEqual(rec2["跌停池校验"]["状态"], "future_data")
            self.assertIsNone(rec2["非ST跌停数"])
            self.assertEqual(rec2["最终定性"], "D")

    def test_fuse_latch_persists_on_intraday_drop_and_resets_next_day(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            self._write_plan(root, "2026-12-15")
            self._write_plan(root, "2026-12-16")
            md = FakeMarketData()

            # 11:30 触发 20 家硬熔断
            self._run_cli(
                [
                    "--date", "2026-12-15", "--数据目录", str(root),
                    "定性", "--节点", "盘中", "--时间", "1130",
                    "--上证点位", "3630", "--上证昨收", "3632.59", "--当前成交", "8390",
                    "--非ST跌停数", "20",
                ],
                md,
            )
            # 14:00 跌停回落到 10 家且人为调高动态情绪分，仍不可自动解除
            self._run_cli(
                [
                    "--date", "2026-12-15", "--数据目录", str(root),
                    "定性", "--节点", "盘中", "--时间", "1400",
                    "--上证点位", "3643", "--上证昨收", "3632.59", "--当前成交", "10861",
                    "--非ST跌停数", "10", "--动态情绪分", "3",
                ],
                md,
            )
            s15 = json.loads((root / "状态" / "2026-12-15.json").read_text(encoding="utf-8"))
            self.assertEqual(s15["环境"][-1]["指数定性"], "B")
            self.assertEqual(s15["环境"][-1]["最终定性"], "D")
            self.assertEqual(s15["环境"][-1]["总仓位上限"], 0.0)
            self.assertTrue(s15["环境"][-1]["熔断已锁"])

            # 模拟有人手工删除熔断锁字段，仍不能绕过历史记录中的触发事实
            s15["熔断锁"]["已触发"] = False
            (root / "状态" / "2026-12-15.json").write_text(json.dumps(s15, ensure_ascii=False), encoding="utf-8")
            self._run_cli(
                [
                    "--date", "2026-12-15", "--数据目录", str(root),
                    "定性", "--节点", "盘中", "--时间", "1430",
                    "--上证点位", "3643", "--上证昨收", "3632.59", "--当前成交", "12000",
                    "--非ST跌停数", "8",
                ],
                md,
            )
            s15_after = json.loads((root / "状态" / "2026-12-15.json").read_text(encoding="utf-8"))
            self.assertEqual(s15_after["环境"][-1]["最终定性"], "D")
            self.assertEqual(s15_after["环境"][-1]["总仓位上限"], 0.0)

            # 次日 2026-12-16 独立，跌停 8 家可恢复正常 B
            self._run_cli(
                [
                    "--date", "2026-12-16", "--数据目录", str(root),
                    "定性", "--节点", "0935", "--时间", "0935",
                    "--上证点位", "3643", "--上证昨收", "3627.56", "--当前成交", "3000",
                    "--非ST跌停数", "8",
                    "--昨涨停溢价", "2.1", "--昨一字溢价", "3.0",
                    "--高位股反馈", "活口换手", "--题材前排反馈", "前排稳健",
                ],
                md,
            )
            s16 = json.loads((root / "状态" / "2026-12-16.json").read_text(encoding="utf-8"))
            self.assertEqual(s16["环境"][-1]["最终定性"], "B")
            self.assertGreater(s16["环境"][-1]["总仓位上限"], 0.0)
            self.assertFalse(s16["环境"][-1]["熔断已锁"])
            self.assertEqual(s16["环境"][-1]["未采集项"], [])

    def test_scan_blocks_bypass_from_early_snapshot_and_keeps_existing_holding_unfilled(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            self._write_plan(root, "2026-12-15")
            # 构造账本：已有昨日持仓 600999 + 三日池中有触发 B3 的 600001
            lg = ShadowLedger(root / "账本.json", 100000.0)
            lg.buy("2026-12-14", "600999", "旧仓股", 10.0, 1000, "旧仓", 9.5, 9.4)
            lg.add_to_pool("2026-12-14", {"600001": {"name": "信号股"}})
            lg.save()

            q_sh = Quote("000001", "上证", 3630.0, 3632.59, 3628.0, 3635.0, 3625.0, -0.07, 4000.0, 2000, 1500)
            q_sz = Quote("399106", "深证", 2040.0, 2050.81, 2040.0, 2050.0, 2030.0, -0.5, 4500.0, 1500, 1400)
            q_b3 = Quote("600001", "信号股", 10.75, 10.55, 10.55, 10.78, 10.50, 1.90, 1.2)
            q_old = Quote("600999", "旧仓股", 9.40, 10.0, 9.90, 9.95, 9.30, -6.0, 2.0)

            # 09:25 正常（跌停 6 家 → B 档 20%）
            md_ok = FakeMarketData(
                quotes_map={SH_INDEX: q_sh, SZ_COMPOSITE: q_sz, "1.600001": q_b3, "1.600999": q_old},
                bars_map={"1.600001": make_b3_bars("2026-12-15")},
                dt_snap=manual_limit_down_snapshot(6, "2026-12-15", source="eastmoney:getTopicDTPool"),
            )
            self._run_cli(
                ["--date", "2026-12-15", "--数据目录", str(root), "定性", "--节点", "0925", "--预测量能", "15000"],
                md_ok,
            )
            s = json.loads((root / "状态" / "2026-12-15.json").read_text(encoding="utf-8"))
            self.assertEqual(s["环境"][-1]["最终定性"], "B")
            self.assertEqual(s["环境"][-1]["总仓位上限"], 20.0)

            # 14:45 未重跑定性直接扫描，但实时跌停池已增至 20 家 → 扫描前二次核验拦截，不成交且不把旧仓写成已平仓
            md_surge = FakeMarketData(
                quotes_map={SH_INDEX: q_sh, SZ_COMPOSITE: q_sz, "1.600001": q_b3, "1.600999": q_old},
                bars_map={"1.600001": make_b3_bars("2026-12-15")},
                dt_snap=manual_limit_down_snapshot(20, "2026-12-15", source="eastmoney:getTopicDTPool"),
            )
            rc, out = self._run_cli(
                ["--date", "2026-12-15", "--数据目录", str(root), "扫描"],
                md_surge,
            )
            self.assertEqual(rc, 0)
            self.assertIn("❌ 未成交", out)
            self.assertIn("硬熔断阈值", out)
            lg_after = ShadowLedger(root / "账本.json")
            self.assertEqual(len(lg_after.data["fills"]), 1)  # 仍只有昨日 1 笔买入，没有新增买单也没有伪造卖单
            self.assertIn("600999", lg_after.positions)
            self.assertNotIn("600001", lg_after.positions)

            # 收盘阶段：即使当日已触发买入熔断，既有 T+1 可卖持仓触硬止损仍可正常处理卖出
            md_close = FakeMarketData(
                quotes_map={"1.600999": q_old},
                bars_map={
                    "1.600999": [
                        Bar("2026-12-14", 10.0, 10.0, 10.1, 9.9, 1000, 1.0),
                        Bar("2026-12-15", 9.9, 9.4, 9.95, 9.3, 1200, 1.1),
                    ]
                },
            )
            rc_c, out_c = self._run_cli(["--date", "2026-12-15", "--数据目录", str(root), "收盘"], md_close)
            self.assertEqual(rc_c, 0)
            self.assertIn("模拟卖出 `600999`", out_c)
            lg_closed = ShadowLedger(root / "账本.json")
            self.assertNotIn("600999", lg_closed.positions)

    def test_scan_blocks_when_limit_down_missing_or_wrong_date_and_allows_when_safe(self):
        for case_name, snap, should_buy in [
            ("missing", LimitDownSnapshot("2026-12-15", "eastmoney", "missing", None, reason="断网"), False),
            ("wrong_date", manual_limit_down_snapshot(5, "2026-12-15", observed_date="2026-12-14"), False),
            ("safe_14", manual_limit_down_snapshot(14, "2026-12-15", source="eastmoney"), True),
        ]:
            with tempfile.TemporaryDirectory() as d:
                root = Path(d)
                self._write_plan(root, "2026-12-15")
                lg = ShadowLedger(root / "账本.json", 100000.0)
                lg.add_to_pool("2026-12-14", {"600001": {"name": "信号股"}})
                lg.save()

                q_sh = Quote("000001", "上证", 3630.0, 3632.59, 3628.0, 3635.0, 3625.0, -0.07, 4000.0, 2000, 1500)
                q_sz = Quote("399106", "深证", 2040.0, 2050.81, 2040.0, 2050.0, 2030.0, -0.5, 4500.0, 1500, 1400)
                q_b3 = Quote("600001", "信号股", 10.75, 10.55, 10.55, 10.78, 10.50, 1.90, 1.2)

                md_env = FakeMarketData(
                    quotes_map={SH_INDEX: q_sh, SZ_COMPOSITE: q_sz},
                    dt_snap=manual_limit_down_snapshot(6, "2026-12-15"),
                )
                self._run_cli(["--date", "2026-12-15", "--数据目录", str(root), "定性", "--节点", "0945"], md_env)

                md_scan = FakeMarketData(
                    quotes_map={SH_INDEX: q_sh, SZ_COMPOSITE: q_sz, "1.600001": q_b3},
                    bars_map={"1.600001": make_b3_bars("2026-12-15")},
                    dt_snap=snap,
                )
                self._run_cli(["--date", "2026-12-15", "--数据目录", str(root), "扫描"], md_scan)
                lg_after = ShadowLedger(root / "账本.json")
                self.assertEqual(len(lg_after.data["fills"]), 1 if should_buy else 0, case_name)

    def test_scan_blocks_wrong_date_state_file(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            self._write_plan(root, "2026-12-15")
            lg = ShadowLedger(root / "账本.json", 100000.0)
            lg.add_to_pool("2026-12-14", {"600001": {"name": "信号股"}})
            lg.save()

            # 写入一份错日状态文件（date=2026-12-14）试图冒充当日 B 档
            sdir = root / "状态"
            sdir.mkdir(parents=True, exist_ok=True)
            (sdir / "2026-12-15.json").write_text(
                json.dumps(
                    {
                        "date": "2026-12-14",
                        "环境": [{"交易日": "2026-12-14", "节点": "0945", "指数定性": "B", "定性": "B", "总仓位上限": 20.0, "单票上限": 10.0, "持股上限": 2}],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            q_b3 = Quote("600001", "信号股", 10.75, 10.55, 10.55, 10.78, 10.50, 1.90, 1.2)
            md = FakeMarketData(
                quotes_map={"1.600001": q_b3},
                bars_map={"1.600001": make_b3_bars("2026-12-15")},
                dt_snap=manual_limit_down_snapshot(5, "2026-12-15"),
            )
            rc, out = self._run_cli(["--date", "2026-12-15", "--数据目录", str(root), "扫描"], md)
            self.assertEqual(rc, 0)
            self.assertIn("❌ 未成交", out)
            self.assertIn("不一致", out)
            self.assertEqual(len(ShadowLedger(root / "账本.json").data["fills"]), 0)


class ThemeScoringTest(unittest.TestCase):
    EXAMPLE_MARKET = ENGINE_DIR / "examples" / "题材评分-示例输入.json"
    EXAMPLE_ACCOUNT = ENGINE_DIR / "examples" / "账户叠加-示例输入.json"

    def test_reproducible_missing_not_full_and_insufficient_separated(self):
        payload = json.loads(self.EXAMPLE_MARKET.read_text(encoding="utf-8"))
        r1 = rank_market_themes(payload)
        r2 = rank_market_themes(copy.deepcopy(payload))
        self.assertEqual(r1, r2)  # 严格可复算

        # 示例方向A 缺「催化与预期差」，贡献为 0 而非 10（82*0.25+78*0.20+75*0.15+70*0.15+72*0.15 = 68.65）
        top = r1["有效题材排序"][0]
        self.assertEqual(top["题材"], "示例方向A-机器人执行器")
        self.assertAlmostEqual(top["综合分"], 68.65, places=2)
        self.assertEqual(top["缺项"], ["催化与预期差"])
        self.assertEqual(top["维度明细"]["催化与预期差"]["contribution"], 0.0)
        self.assertAlmostEqual(top["权重覆盖"], 0.90, places=2)

        # 示例方向D 缺 3 项，覆盖率 50% → 必须单列在「证据不足单列」
        insuff_names = [x["题材"] for x in r1["证据不足单列"]]
        self.assertEqual(insuff_names, ["示例方向D-信息不全小分支"])

        # 交叉标的 900005 主归属方向A，在方向B不计入独立证明
        theme_b = r1["有效题材排序"][1]
        self.assertEqual(theme_b["独立证明标的数"], 1)
        self.assertEqual(theme_b["原始标的数"], 2)

    def test_unknown_holdings_and_null_evidence(self):
        payload = json.loads(self.EXAMPLE_MARKET.read_text(encoding="utf-8"))
        first = payload["题材列表"][0]
        first["维度"]["赚钱及亏钱效应"]["evidence"] = None
        result = rank_market_themes(payload)
        self.assertIn(first["题材"], [row["题材"] for row in result["证据不足单列"]])
        for account in (None, {}, {"总资产": 100000}, {"持仓": None}):
            self.assertEqual(overlay_account(result, account)["状态"], "待核")

    def test_holdings_changes_do_not_change_market_ranking(self):
        payload = json.loads(self.EXAMPLE_MARKET.read_text(encoding="utf-8"))
        base = rank_market_themes(payload)

        # 即便输入字典中意外夹带不同持仓，市场排序完全不受影响
        p_with_holdings = copy.deepcopy(payload)
        p_with_holdings["holdings"] = [{"code": "900010", "shares": 50000}]
        p_with_holdings["持仓"] = [{"代码": "900010", "持仓数量": 50000}]
        with_h = rank_market_themes(p_with_holdings)
        self.assertEqual(base, with_h)
        self.assertFalse(base["是否读取持仓"])

        # 叠加不同账户也不篡改市场结果
        snap_before = copy.deepcopy(base)
        acc_known = json.loads(self.EXAMPLE_ACCOUNT.read_text(encoding="utf-8"))
        ov_known = overlay_account(base, acc_known)
        ov_unknown = overlay_account(base, {"持仓已知": False})
        self.assertEqual(base, snap_before)
        self.assertEqual(ov_known["状态"], "已核对")
        self.assertTrue(ov_known["是否超上限"])
        self.assertEqual(ov_unknown["状态"], "待核")

    def test_hard_exit_rule_and_cross_overlap_warning(self):
        payload = json.loads(self.EXAMPLE_MARKET.read_text(encoding="utf-8"))
        # 去掉交叉标的主归属，应触发交叉警示且两方向均不计独立证明
        for t in payload["题材列表"]:
            for s in t.get("标的", []):
                if s["代码"] == "900005":
                    s.pop("主归属", None)
        res = rank_market_themes(payload)
        self.assertTrue(any("900005" in w for w in res["交叉警示"]))

        # 账户持仓缺少硬退出规则或写两条硬退出规则均告警；T+1 锁定正确识别
        acc = {
            "持仓已知": True,
            "总资产": 100000,
            "现金": 80000,
            "当日总仓位上限_百分比": 20,
            "单票上限_百分比": 10,
            "持仓": [
                {
                    "代码": "900001",
                    "名称": "测试票",
                    "持仓数量": 1000,
                    "可卖数量": 0,
                    "成本": 20.0,
                    "现价": 20.0,
                    "硬退出规则": ["规则1", "规则2"],
                    "观察位": ["观察1"],
                }
            ],
        }
        ov = overlay_account(res, acc)
        self.assertTrue(ov["持仓明细"][0]["T+1锁定"])
        self.assertTrue(any("硬退出规则数量" in w for w in ov["规则告警"]))

    def test_example_cli_runs_into_temp_dir(self):
        with tempfile.TemporaryDirectory() as d:
            out_json = Path(d) / "out.json"
            out_md = Path(d) / "out.md"
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = 主程序.main(
                    [
                        "题材评分",
                        "--输入", str(self.EXAMPLE_MARKET),
                        "--账户", str(self.EXAMPLE_ACCOUNT),
                        "--输出json", str(out_json),
                        "--输出md", str(out_md),
                    ],
                    md=FakeMarketData(),
                )
            self.assertEqual(rc, 0)
            self.assertTrue(out_json.exists())
            self.assertTrue(out_md.exists())
            md_text = out_md.read_text(encoding="utf-8")
            self.assertIn("示例（非实测", md_text)
            self.assertIn("是否读取持仓 = `False`", md_text)
            # 验证自定义权重仍受约束
            bad_w = dict(DEFAULT_THEME_WEIGHTS, 催化与预期差=0.5)
            with self.assertRaises(ValueError):
                rank_market_themes(json.loads(self.EXAMPLE_MARKET.read_text(encoding="utf-8")), weights=bad_w)
            self.assertIn("独立市场摘要", render_theme_report(rank_market_themes(json.loads(self.EXAMPLE_MARKET.read_text(encoding="utf-8")))))


if __name__ == "__main__":
    unittest.main()
