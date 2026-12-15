#!/usr/bin/env python3
"""独立六维题材评分与市场/账户分离模块（离线可复跑，标准库零外部依赖）。

核心原则：
1. 六维题材排序（赚钱及亏钱效应 25% / 持续性与回流 20% / 容量核心 15% / 高度与梯队 15% / 弹性与扩散 15% / 催化与预期差 10%），
   每项 0~100 附证据、日期、样本与缺口；权重可调，保留各项贡献。
2. 缺项不得默认为满分（按 0 计贡献并显式标注），证据不足单列；不把人工打分包装成自动行情。
3. 跨题材交叉标的标明主归属，避免重复用同一只票证明多个方向独立走强。
4. 市场排序与账户完全分离：`rank_market_themes` 不读取持仓与资金；`overlay_account` 在排序后独立叠加旧仓、可卖数、成本与剩余风险额度。
   持仓未知时标「待核」，不推断成交；每只持仓仅留一条优先级明确的硬退出规则，观察位另列，写清跳空/不可成交/T+1 处理。
"""

from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

DIMENSIONS: Tuple[str, ...] = (
    "赚钱及亏钱效应",
    "持续性与回流",
    "容量核心",
    "高度与梯队",
    "弹性与扩散",
    "催化与预期差",
)

DEFAULT_THEME_WEIGHTS: Dict[str, float] = {
    "赚钱及亏钱效应": 0.25,
    "持续性与回流": 0.20,
    "容量核心": 0.15,
    "高度与梯队": 0.15,
    "弹性与扩散": 0.15,
    "催化与预期差": 0.10,
}

VALID_STOCK_ROLES = ("风标", "候选", "已触发")


def validate_weights(weights: Optional[Dict[str, float]] = None) -> Dict[str, float]:
    w = dict(DEFAULT_THEME_WEIGHTS if weights is None else weights)
    if set(w.keys()) != set(DIMENSIONS):
        missing = [d for d in DIMENSIONS if d not in w]
        extra = [k for k in w if k not in DIMENSIONS]
        raise ValueError(f"六维权重键不匹配：缺少 {missing}，多余 {extra}")
    for k, v in w.items():
        if isinstance(v, bool) or not isinstance(v, (int, float)) or v < 0:
            raise ValueError(f"维度 {k} 权重非法：{v}")
    total = sum(float(v) for v in w.values())
    if abs(total - 1.0) > 1e-6:
        raise ValueError(f"六维权重之和必须为 1.0，当前为 {total:.6f}")
    return {k: round(float(w[k]), 6) for k in DIMENSIONS}


def _norm_stock(item: Any, theme_name: str) -> dict:
    if isinstance(item, str):
        parts = item.split(":", 1)
        code = parts[0].strip()
        name = parts[1].strip() if len(parts) > 1 else code
        return {
            "code": code,
            "name": name,
            "role": "候选",
            "primary_theme": None,
            "theme": theme_name,
        }
    if not isinstance(item, dict):
        raise ValueError(f"标的记录格式非法：{item}")
    code = str(item.get("code") or item.get("代码") or "").strip()
    name = str(item.get("name") or item.get("名称") or code).strip()
    role = str(item.get("role") or item.get("角色") or "候选").strip()
    if role not in VALID_STOCK_ROLES:
        raise ValueError(f"标的 {code} {name} 角色必须为 {VALID_STOCK_ROLES} 之一，收到 {role}")
    primary = item.get("primary_theme") or item.get("主归属")
    out = {
        "code": code,
        "name": name,
        "role": role,
        "primary_theme": str(primary).strip() if primary else None,
        "theme": theme_name,
    }
    for key_cn, key_en in (
        ("触发条件", "trigger"),
        ("取消条件", "cancel"),
        ("最迟时间", "deadline"),
        ("备注", "note"),
    ):
        val = item.get(key_cn) if item.get(key_cn) is not None else item.get(key_en)
        if val is not None:
            out[key_cn] = val
    return out


def _detect_cross_theme_stocks(themes_raw: List[dict]) -> Tuple[Dict[str, dict], List[str]]:
    """识别出现在 >=2 个题材中的交叉标的，校验主归属并避免重复计数。"""
    occurrences: Dict[str, dict] = {}
    for t in themes_raw:
        t_name = str(t.get("name") or t.get("题材") or "").strip()
        for raw_s in t.get("stocks") or t.get("标的") or []:
            s = _norm_stock(raw_s, t_name)
            code = s["code"]
            if not code:
                continue
            entry = occurrences.setdefault(
                code,
                {"code": code, "name": s["name"], "themes": [], "primary_themes_declared": set()},
            )
            if t_name not in entry["themes"]:
                entry["themes"].append(t_name)
            if s["primary_theme"]:
                entry["primary_themes_declared"].add(s["primary_theme"])

    cross: Dict[str, dict] = {}
    warnings: List[str] = []
    for code, info in occurrences.items():
        if len(info["themes"]) < 2:
            continue
        declared = sorted(info["primary_themes_declared"])
        if len(declared) == 1 and declared[0] in info["themes"]:
            primary = declared[0]
            status = "已标主归属"
        elif len(declared) > 1:
            primary = None
            status = "主归属冲突"
            warnings.append(
                f"交叉标的 {code} {info['name']} 在 {info['themes']} 中声明了冲突主归属 {declared}，禁止用于证明多方向独立走强"
            )
        else:
            primary = None
            status = "未标主归属"
            warnings.append(
                f"交叉标的 {code} {info['name']} 同时出现在 {info['themes']} 但未标明主归属，禁止重复用于证明多个方向独立走强"
            )
        cross[code] = {
            "code": code,
            "name": info["name"],
            "themes": info["themes"],
            "primary_theme": primary,
            "status": status,
        }
    return cross, warnings


def _score_single_theme(
    raw_theme: dict,
    weights: Dict[str, float],
    cross_stocks: Dict[str, dict],
    default_date: str,
    min_coverage_weight: float,
) -> dict:
    name = str(raw_theme.get("name") or raw_theme.get("题材") or "").strip()
    if not name:
        raise ValueError("题材名称不能为空")

    dims_input = raw_theme.get("dimensions") or raw_theme.get("维度") or {}
    if not isinstance(dims_input, dict):
        raise ValueError(f"题材 {name} 的维度数据必须为对象")

    breakdown: Dict[str, dict] = {}
    missing_dims: List[str] = []
    evidence_gaps: List[str] = []
    weighted_score = 0.0
    coverage_weight = 0.0

    for dim in DIMENSIONS:
        w = weights[dim]
        item = dims_input.get(dim)
        if item is None:
            missing_dims.append(dim)
            breakdown[dim] = {
                "score": None,
                "weight": w,
                "contribution": 0.0,
                "status": "缺项",
                "evidence": "",
                "date": "",
                "sample": "",
                "gap": "未提供该维度打分（按 0 计贡献，不得默认满分）",
            }
            continue
        if not isinstance(item, dict):
            raise ValueError(f"题材 {name} 维度 {dim} 必须为对象（含 score/evidence/date/sample/gap）")

        score = item.get("score") if "score" in item else item.get("分数")
        evidence = str(item.get("evidence", item.get("证据")) or "").strip()
        dim_date = str(item.get("date", item.get("日期")) or "").strip()
        sample = str(item.get("sample", item.get("样本")) or "").strip()
        gap = str(item.get("gap", item.get("缺口")) or "").strip()

        if score is None:
            missing_dims.append(dim)
            breakdown[dim] = {
                "score": None,
                "weight": w,
                "contribution": 0.0,
                "status": "缺项",
                "evidence": evidence,
                "date": dim_date,
                "sample": sample,
                "gap": gap or "分值为空（按 0 计贡献，不得默认满分）",
            }
            continue

        if isinstance(score, bool) or not isinstance(score, (int, float)) or not (0 <= float(score) <= 100):
            raise ValueError(f"题材 {name} 维度 {dim} 分数必须在 0~100 之间，收到 {score}")

        sc = round(float(score), 2)
        contrib = round(sc * w, 4)
        weighted_score += contrib
        coverage_weight += w

        missing_meta = []
        if not evidence:
            missing_meta.append("证据")
        if not dim_date:
            missing_meta.append("日期")
        if not sample:
            missing_meta.append("样本")
        if missing_meta:
            evidence_gaps.append(f"{dim}缺{'/'.join(missing_meta)}")

        breakdown[dim] = {
            "score": sc,
            "weight": w,
            "contribution": contrib,
            "status": "有效" if not missing_meta else "证据不全",
            "evidence": evidence,
            "date": dim_date or default_date,
            "sample": sample,
            "gap": gap or ("缺少" + "/".join(missing_meta) if missing_meta else "无"),
        }

    # 处理题材下属标的与跨题材归属
    stocks_out: List[dict] = []
    independent_count = 0
    for raw_s in raw_theme.get("stocks") or raw_theme.get("标的") or []:
        s = _norm_stock(raw_s, name)
        code = s["code"]
        if code in cross_stocks:
            cs = cross_stocks[code]
            is_primary = cs["primary_theme"] == name
            s["is_cross_theme"] = True
            s["attribution_status"] = "主归属" if is_primary else f"交叉引用（主归属：{cs['primary_theme'] or '未定'}，不计独立证明）"
            s["counts_as_independent_proof"] = is_primary
        else:
            s["is_cross_theme"] = False
            s["attribution_status"] = "独立归属"
            s["counts_as_independent_proof"] = True
        if s["counts_as_independent_proof"]:
            independent_count += 1
        stocks_out.append(s)

    coverage_weight = round(coverage_weight, 4)
    weighted_score = round(weighted_score, 2)
    known_only_avg = round(weighted_score / coverage_weight, 2) if coverage_weight > 0 else None
    insufficient_reasons: List[str] = []
    if coverage_weight < min_coverage_weight:
        insufficient_reasons.append(f"有效权重覆盖仅 {coverage_weight * 100:.0f}% < {min_coverage_weight * 100:.0f}%")
    if len(missing_dims) >= 2:
        insufficient_reasons.append(f"缺少 {len(missing_dims)} 项维度（{'、'.join(missing_dims)}）")
    if evidence_gaps:
        insufficient_reasons.append("元数据缺口：" + "；".join(evidence_gaps))

    is_insufficient = bool(insufficient_reasons)
    return {
        "题材": name,
        "综合分": weighted_score,
        "已填维度均分_仅供参考": known_only_avg,
        "权重覆盖": coverage_weight,
        "缺项": missing_dims,
        "证据缺口": evidence_gaps,
        "证据不足": is_insufficient,
        "证据不足原因": insufficient_reasons,
        "维度明细": breakdown,
        "原始标的数": len(stocks_out),
        "独立证明标的数": independent_count,
        "标的": stocks_out,
        "阶段": raw_theme.get("阶段") or raw_theme.get("stage") or "未标明",
    }


def rank_market_themes(
    market_payload: dict,
    weights: Optional[Dict[str, float]] = None,
    min_coverage_weight: float = 0.70,
) -> dict:
    """第一阶段：纯市场独立排序。严禁读取持仓、资金或账户字段，保证持仓变动不改变市场排序。"""
    if not isinstance(market_payload, dict):
        raise ValueError("market_payload 必须为 JSON 对象")

    w = validate_weights(weights if weights is not None else market_payload.get("weights") or market_payload.get("权重"))
    date = str(market_payload.get("date") or market_payload.get("交易日") or "").strip()
    data_nature = str(market_payload.get("data_nature") or market_payload.get("数据性质") or "未标明（请显式区分示例与实测）")
    input_mode = str(
        market_payload.get("input_mode")
        or market_payload.get("输入来源性质")
        or "结构化人工打分（离线可复跑，非自动实时行情）"
    )
    themes_raw = market_payload.get("themes") or market_payload.get("题材列表") or []
    if not isinstance(themes_raw, list):
        raise ValueError("题材列表必须为数组")

    cross_stocks, overlap_warnings = _detect_cross_theme_stocks(themes_raw)
    scored = [
        _score_single_theme(t, w, cross_stocks, default_date=date, min_coverage_weight=min_coverage_weight)
        for t in themes_raw
    ]

    # 排序：先按综合分降序，再按独立证明标的数、权重覆盖、题材名稳定排序（完全可复算）
    def sort_key(item: dict):
        return (-item["综合分"], -item["独立证明标的数"], -item["权重覆盖"], item["题材"])

    confirmed = sorted([x for x in scored if not x["证据不足"]], key=sort_key)
    insufficient = sorted([x for x in scored if x["证据不足"]], key=sort_key)
    for idx, item in enumerate(confirmed, start=1):
        item["排名"] = idx
    for item in insufficient:
        item["排名"] = None

    # 区分风标 / 候选 / 已触发（严格分开）
    role_buckets: Dict[str, List[dict]] = {"风标": [], "候选": [], "已触发": []}
    for theme_item in confirmed + insufficient:
        for s in theme_item["标的"]:
            role_buckets[s["role"]].append(
                {
                    "题材": theme_item["题材"],
                    "代码": s["code"],
                    "名称": s["name"],
                    "归属": s["attribution_status"],
                    "独立证明": s["counts_as_independent_proof"],
                    **({k: s[k] for k in ("触发条件", "取消条件", "最迟时间", "备注") if k in s}),
                }
            )

    strongest = confirmed[0]["题材"] if confirmed else None
    standby = confirmed[1]["题材"] if len(confirmed) >= 2 else None
    worst_loss = market_payload.get("最大亏钱方向") or market_payload.get("worst_loss_theme")
    if worst_loss is None and confirmed:
        # 若未显式填写，则取赚钱及亏钱效应分最低者作为参考标注
        by_loss = min(
            confirmed,
            key=lambda x: (
                x["维度明细"]["赚钱及亏钱效应"]["score"]
                if x["维度明细"]["赚钱及亏钱效应"]["score"] is not None
                else 999.0
            ),
        )
        worst_loss = f"{by_loss['题材']}（按赚钱及亏钱效应最低分参考）"

    market_summary = {
        "最强方向": strongest,
        "备选回流方向": standby,
        "备选成立前提": "主线失效不等于备选成立；备选至少需前排、容量与同伴独立确认，两边均弱则不参与",
        "最大亏钱方向": worst_loss or "未填（请盘前明确最大亏钱源）",
        "独立抱团核心": list(market_payload.get("独立抱团核心") or market_payload.get("independent_cores") or []),
        "主要风险": list(market_payload.get("主要风险") or market_payload.get("risks") or []),
        "风标口径": "风标仅作情绪温度计，风标上涨不计作交易成功",
    }

    return {
        "交易日": date,
        "数据性质": data_nature,
        "输入来源性质": input_mode,
        "是否读取持仓": False,
        "权重": w,
        "市场排序摘要": market_summary,
        "有效题材排序": confirmed,
        "证据不足单列": insufficient,
        "角色分层": role_buckets,
        "交叉标的归属": list(cross_stocks.values()),
        "交叉警示": overlap_warnings,
        "资金对流预案": copy.deepcopy(market_payload.get("资金对流预案") or market_payload.get("flow_plan") or []),
    }


def overlay_account(market_result: dict, account_payload: Optional[dict]) -> dict:
    """第二阶段：账户叠加。在市场排序完成后运行，不修改市场排序结果。持仓未知时标待核，不推断成交。"""
    if account_payload is None:
        return {
            "状态": "待核",
            "说明": "未提供账户与持仓数据，明确标为待核；不推断成交、不默认空仓、不自动放行新开仓。",
            "持仓明细": [],
            "规则告警": ["持仓未知：请先核对真实持仓、可卖数量与成本后再决定新开仓"],
        }

    if not isinstance(account_payload, dict):
        raise ValueError("account_payload 必须为 JSON 对象")

    known = account_payload.get("持仓已知")
    if known is None:
        known = account_payload.get("holdings_known", True)
    if not known:
        return {
            "状态": "待核",
            "说明": "持仓标记为未知，明确标为待核；不推断成交与剩余风险额度。",
            "持仓明细": [],
            "规则告警": ["持仓状态待核：严禁在持仓未核清前推断成交或新开仓"],
        }

    equity = float(account_payload.get("总资产") if account_payload.get("总资产") is not None else account_payload.get("equity", 0.0))
    cash = float(account_payload.get("现金") if account_payload.get("现金") is not None else account_payload.get("cash", 0.0))
    total_cap_pct = float(
        account_payload.get("当日总仓位上限_百分比")
        if account_payload.get("当日总仓位上限_百分比") is not None
        else account_payload.get("total_cap_pct", 0.0)
    )
    single_cap_pct = float(
        account_payload.get("单票上限_百分比")
        if account_payload.get("单票上限_百分比") is not None
        else account_payload.get("single_cap_pct", 0.0)
    )

    holdings_raw = account_payload.get("持仓") if "持仓" in account_payload else account_payload.get("holdings")
    if holdings_raw is None:
        return {
            "状态": "待核",
            "说明": "持仓列表缺失或为 null，明确标为待核；不推断空仓或已成交。",
            "持仓明细": [],
            "规则告警": ["持仓列表缺失，需人工核对"],
        }

    positions_out: List[dict] = []
    rule_warnings: List[str] = []
    exposure_val = 0.0

    for h in holdings_raw:
        code = str(h.get("code") or h.get("代码") or "").strip()
        name = str(h.get("name") or h.get("名称") or code).strip()
        shares = int(h.get("shares") if h.get("shares") is not None else h.get("持仓数量", 0))
        sellable = h.get("sellable_shares") if "sellable_shares" in h else h.get("可卖数量")
        cost = h.get("cost") if "cost" in h else h.get("成本")
        last_px = h.get("last_price") if "last_price" in h else h.get("现价", cost)
        mv = float(shares) * float(last_px) if last_px is not None else 0.0
        exposure_val += mv

        # 每只票仅保留一个优先级明确的硬退出规则；观察位另列
        hard_exit = h.get("硬退出规则") if "硬退出规则" in h else h.get("hard_exit_rule")
        watch_levels = h.get("观察位") if "观察位" in h else h.get("watch_levels", [])
        if isinstance(hard_exit, list):
            if len(hard_exit) != 1:
                rule_warnings.append(f"{code} {name}：硬退出规则数量为 {len(hard_exit)}（每只票必须且仅保留 1 条优先级明确的硬退出规则）")
            hard_exit_norm = hard_exit[0] if len(hard_exit) == 1 else hard_exit
        elif not hard_exit or not str(hard_exit).strip():
            rule_warnings.append(f"{code} {name}：缺少硬退出规则（必须写死唯一硬退出线，不得与观察位混用）")
            hard_exit_norm = None
        else:
            hard_exit_norm = hard_exit

        gap_plan = h.get("跳空处理") or h.get("gap_handling") or "未写明（需明确低开破硬退出线时竞价/开盘直接市价出局，不幻想反抽）"
        unfillable_plan = (
            h.get("不可成交处理")
            or h.get("unfillable_handling")
            or "未写明（跌停封死/停牌无法成交时记为待处理挂单，严禁写成已成交清仓）"
        )
        t1_locked = sellable is not None and int(sellable) == 0 and shares > 0
        t1_plan = h.get("T+1处理") or h.get("t_plus_1_handling") or (
            "当日买入可卖=0，受 T+1 锁定不可卖出，列为次日开盘第一优先处置（不记为当日已卖出）"
            if t1_locked
            else "可卖数量充足，盘中触硬退出线立即执行卖出"
        )
        if sellable is None:
            rule_warnings.append(f"{code} {name}：可卖数量未知（待核），禁止推断可立即卖出")

        positions_out.append(
            {
                "代码": code,
                "名称": name,
                "持仓数量": shares,
                "可卖数量": sellable,
                "成本": cost,
                "现价": last_px,
                "持仓市值": round(mv, 2),
                "仓位占比_百分比": round(mv / equity * 100.0, 2) if equity > 0 else None,
                "T+1锁定": t1_locked,
                "硬退出规则": hard_exit_norm,
                "观察位": watch_levels,
                "跳空处理": gap_plan,
                "不可成交处理": unfillable_plan,
                "T+1处理": t1_plan,
            }
        )

    exposure_pct = round(exposure_val / equity * 100.0, 2) if equity > 0 else 0.0
    remaining_pct = round(max(0.0, total_cap_pct - exposure_pct), 2)
    over_cap = exposure_pct > total_cap_pct
    if over_cap:
        rule_warnings.append(
            f"当前持仓占比 {exposure_pct:.2f}% 高于当日总仓位上限 {total_cap_pct:.2f}%（需先按可卖规则减仓，严禁把目标仓位写成已成交）"
        )

    return {
        "状态": "已核对",
        "关联市场排序日期": market_result.get("交易日"),
        "总资产": round(equity, 2),
        "现金": round(cash, 2),
        "当前持仓市值": round(exposure_val, 2),
        "当前仓位_百分比": exposure_pct,
        "当日总仓位上限_百分比": total_cap_pct,
        "单票上限_百分比": single_cap_pct,
        "剩余风险额度_百分比": remaining_pct,
        "是否超上限": over_cap,
        "持仓明细": positions_out,
        "规则告警": rule_warnings,
    }


def render_theme_report(market_result: dict, account_overlay: Optional[dict] = None) -> str:
    lines: List[str] = [
        f"# 六维题材独立排序报告（{market_result.get('交易日') or '未填日期'}）",
        "",
        f"- **数据性质**：{market_result['数据性质']}",
        f"- **输入来源性质**：{market_result['输入来源性质']}",
        f"- **账户隔离校验**：是否读取持仓 = `{market_result['是否读取持仓']}`（市场排序独立于持仓）",
        "",
        "## 一、独立市场摘要（不读持仓）",
        "",
    ]
    summary = market_result["市场排序摘要"]
    lines.append(f"- **最强方向**：{summary['最强方向'] or '无有效确认方向'}")
    lines.append(f"- **备选回流方向**：{summary['备选回流方向'] or '无'}（{summary['备选成立前提']}）")
    lines.append(f"- **最大亏钱方向**：{summary['最大亏钱方向']}")
    lines.append(f"- **独立抱团核心**：{'、'.join(summary['独立抱团核心']) if summary['独立抱团核心'] else '无'}")
    lines.append(f"- **主要风险**：{'；'.join(summary['主要风险']) if summary['主要风险'] else '无'}")
    lines.append(f"- **风标口径**：{summary['风标口径']}")
    lines.append("")

    lines.append("## 二、六维题材有效排序")
    lines.append("")
    if market_result["有效题材排序"]:
        lines.append("| 排名 | 题材 | 综合分 | 权重覆盖 | 缺项 | 独立证明标的/总数 | 各项贡献 |")
        lines.append("| :---: | :--- | :---: | :---: | :--- | :---: | :--- |")
        for t in market_result["有效题材排序"]:
            contribs = " / ".join(
                f"{d[:2]}:{t['维度明细'][d]['contribution']:.1f}"
                if t["维度明细"][d]["score"] is not None
                else f"{d[:2]}:缺"
                for d in DIMENSIONS
            )
            miss = "、".join(t["缺项"]) if t["缺项"] else "无"
            lines.append(
                f"| {t['排名']} | {t['题材']} | **{t['综合分']:.2f}** | {t['权重覆盖']*100:.0f}% | {miss} | "
                f"{t['独立证明标的数']}/{t['原始标的数']} | {contribs} |"
            )
    else:
        lines.append("（无满足证据完整度阈值的有效题材）")
    lines.append("")

    if market_result["证据不足单列"]:
        lines.append("## 三、证据不足单列（不参与主排序）")
        lines.append("")
        for t in market_result["证据不足单列"]:
            lines.append(
                f"- **{t['题材']}**：已计分 {t['综合分']:.2f}（权重覆盖 {t['权重覆盖']*100:.0f}%）｜ 原因：{'；'.join(t['证据不足原因'])}"
            )
        lines.append("")

    if market_result["交叉标的归属"]:
        lines.append("## 四、跨题材交叉标的归属核查")
        lines.append("")
        for cs in market_result["交叉标的归属"]:
            lines.append(
                f"- `{cs['code']}` {cs['name']}：涉及 {' / '.join(cs['themes'])} → 主归属：**{cs['primary_theme'] or '未定'}**（{cs['status']}）"
            )
        for w in market_result["交叉警示"]:
            lines.append(f"- ⚠️ {w}")
        lines.append("")

    lines.append("## 五、角色分层（风标 / 候选 / 已触发）")
    lines.append("")
    for role in VALID_STOCK_ROLES:
        items = market_result["角色分层"][role]
        desc = "、".join(f"{x['名称']}({x['代码']}/{x['题材']})" for x in items) if items else "无"
        lines.append(f"- **{role}**：{desc}")
    lines.append("")

    if account_overlay is not None:
        lines.append("## 六、账户与旧仓叠加（独立于市场排序之后）")
        lines.append("")
        lines.append(f"- **账户状态**：{account_overlay['状态']}")
        if account_overlay["状态"] == "待核":
            lines.append(f"- 说明：{account_overlay['说明']}")
        else:
            lines.append(
                f"- 总资产 {account_overlay['总资产']:,.2f} ｜ 当前仓位 {account_overlay['当前仓位_百分比']:.2f}% ｜ "
                f"当日上限 {account_overlay['当日总仓位上限_百分比']:.2f}% ｜ 剩余风险额度 **{account_overlay['剩余风险额度_百分比']:.2f}%**"
            )
            for p in account_overlay["持仓明细"]:
                lines.append(
                    f"  - `{p['代码']}` {p['名称']}：持仓 {p['持仓数量']}（可卖 {p['可卖数量']}），成本 {p['成本']}，"
                    f"硬退出规则：{p['硬退出规则'] or '⚠️缺失'} ｜ 观察位：{p['观察位']}"
                )
        for w in account_overlay.get("规则告警") or []:
            lines.append(f"- ⚠️ {w}")
        lines.append("")

    return "\n".join(lines)


def run_cli_from_args(args) -> int:
    in_path = Path(args.输入)
    if not in_path.exists():
        raise SystemExit(f"输入文件不存在：{in_path}")
    market_payload = json.loads(in_path.read_text(encoding="utf-8"))
    market_result = rank_market_themes(market_payload)

    account_payload = None
    if getattr(args, "账户", None):
        acc_path = Path(args.账户)
        if not acc_path.exists():
            raise SystemExit(f"账户文件不存在：{acc_path}")
        account_payload = json.loads(acc_path.read_text(encoding="utf-8"))
    # 账户仅来自显式指定的文件，未提供时按待核展示。
    account_overlay = overlay_account(market_result, account_payload)
    md_text = render_theme_report(market_result, account_overlay)
    print(md_text)

    if getattr(args, "输出json", None):
        out_json = Path(args.输出json)
        out_json.parent.mkdir(parents=True, exist_ok=True)
        payload = {"market": market_result, "account": account_overlay}
        out_json.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    if getattr(args, "输出md", None):
        out_md = Path(args.输出md)
        out_md.parent.mkdir(parents=True, exist_ok=True)
        out_md.write_text(md_text, encoding="utf-8")
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="六维题材独立评分与账户分离叠加工具")
    ap.add_argument("--输入", required=True, help="结构化人工输入的题材 JSON 路径")
    ap.add_argument("--账户", help="可选：账户与持仓 JSON 路径（排序后独立叠加）")
    ap.add_argument("--输出json", help="可选：输出结构化 JSON 路径")
    ap.add_argument("--输出md", help="可选：输出 Markdown 报告路径")
    args = ap.parse_args(argv)
    return run_cli_from_args(args)


if __name__ == "__main__":
    raise SystemExit(main())
