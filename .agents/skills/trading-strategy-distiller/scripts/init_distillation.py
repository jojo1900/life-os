#!/usr/bin/env python3
"""
初始化交易策略蒸馏工作区（Stage 0 脚手架）。

用法:
    python3 init_distillation.py --name <pack-or-strategy-slug> --output-dir <target-dir> [--mode single|pack] [--market CN-A]
"""

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path


def write_if_missing(path: Path, content: str) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        return f"SKIP (exists): {path}"
    path.write_text(content, encoding="utf-8")
    return f"CREATED: {path}"


def main() -> int:
    parser = argparse.ArgumentParser(description="Initialize a trading strategy distillation workspace.")
    parser.add_argument("--name", required=True, help="Slug name of the strategy or strategy pack (kebab-case)")
    parser.add_argument("--output-dir", required=True, help="Directory where the distillation workspace will be created")
    parser.add_argument("--mode", choices=["single", "pack"], default="single", help="Single atomic strategy or multi-strategy pack")
    parser.add_argument("--market", default="CN-A", help="Target market code, e.g. CN-A, HK, US, FUTURES")
    args = parser.parse_args()

    root = Path(args.output_dir).resolve()
    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")

    logs = []

    pipeline_state = f"""# 交易策略蒸馏流水线状态（PIPELINE_STATE）

- **项目标识**：`{args.name}`
- **输出模式**：`{args.mode}`
- **目标市场**：`{args.market}`
- **初始化时间**：`{now_str}`
- **当前所处阶段**：`Stage 0 - 语料盘点与正交拆包`

## 阶段过关清单

- [ ] **Stage 0**：语料盘点完成，`holdout/holdout-cases.md` 已物理封存，正交拆包经用户确认
- [ ] **Stage 1**：五路提取器落盘至 `candidates/01..05`，反例不少于 5 条且全部带出处
- [ ] **Stage 2**：`specs/` 下 `STRATEGY_DESIGN.md` 完成三重验证并通过 `check_strategy_quality.py` 机检，经用户确认
- [ ] **Stage 3**：编译生成 `dist/` 下的原子策略 `SKILL.md`（及可选定量选股/回测脚本），通过机检
- [ ] **Stage 4**：完成封存切片盲测（反例拦截率 100%）与 `evals/test-prompts.json` 诱饵压测（误触发率 0%）
- [ ] **Stage 5**：安装部署并输出 `VALIDATION_REPORT.md`
"""
    logs.append(write_if_missing(root / "PIPELINE_STATE.md", pipeline_state))

    plan_doc = f"""# Stage 0 · 语料盘点与正交策略拆包蓝图（`{args.name}`）

## 一、一手语料清单

| 语料路径 | 类型（总纲/单课/直播/内参/数据） | 用途（规则提炼源 / 封存盲测源） |
| :--- | :--- | :--- |
| `待填写` | `总纲 / 教程` | `规则提炼源` |

## 二、正交策略拆包矩阵（拒绝一锅炖）

| 序号 | 策略 Slug | 中文名称 | 主修风格与周期 | 目标股票生态位 | 拟交付产物（Skill / 选股脚本 / 回测） | 优先级 |
| :---: | :--- | :--- | :--- | :--- | :--- | :---: |
| 0 | `market-regime-router` | 大局观环境门禁路由 | 全局日频/盘前 | 全市场大盘与情绪 | `SKILL.md` | P0 |
| 1 | `{args.name}` | `待填写` | `待填写` | `待填写` | `SKILL.md + screener.py` | **首发试点** |
"""
    logs.append(write_if_missing(root / "00-corpus-and-orthogonal-plan.md", plan_doc))

    holdout_doc = """# 样本外实盘切片封存考卷（Holdout Cases）

> **封存铁律**：以下交易日/案例在 Stage 1~3 提炼规则期间**严禁翻阅盘后小结，严禁将其个股细节写入策略规则**，仅在 Stage 4 盲测时由判卷代理读取【密封标准答案】。

---

## Case H01：`YYYY-MM-DD`（类型：`正例兑现日 / 诱多大面日 / 双杀空仓日`）

### 1. 公开题干（Pre-Market / Intraday Snapshot — 盲测时喂给被测策略）
- **指数与量能背景**：`...`
- **情绪节点与连板梯队**：`...`
- **候选标的池盘前客观数据**：`...`

### 2. 密封标准答案（Post-Market Ground Truth — 盲测严禁喂给被测策略！）
- **真实盘面演变与理论最佳动作**：`...`
- **诱多陷阱与必拦反例**：`...`
- **原文出处**：`...`
"""
    logs.append(write_if_missing(root / "holdout" / "holdout-cases.md", holdout_doc))

    candidate_stubs = {
        "01-regime-universe.md": "# Track 1 · 环境门禁与标的生态位提取底稿\n\n> 每条结论必须附 `[文件名#章节或行号]` 出处。\n",
        "02-entry-sizing.md": "# Track 2 · 买点扳机与仓位管理提取底稿\n\n> 每条结论必须附 `[文件名#章节或行号]` 出处。\n",
        "03-exit-cushion.md": "# Track 3 · 退出、止损与利润垫状态机提取底稿\n\n> 每条结论必须附 `[文件名#章节或行号]` 出处。\n",
        "04-counter-examples.md": "# Track 4 · 反例库与大面排雷提取底稿（不少于 5 条）\n\n> 格式：陷阱名称 | 诱多表象 | 致命破绽 | 转化后的一票否决规则 | 案例与出处\n",
        "05-glossary-formulas.md": "# Track 5 · 专有术语与量化公式词典\n\n| 术语 | 大众误解 | 本体系精确定义/公式 | 可程序化层级 | 出处 |\n| :--- | :--- | :--- | :--- | :--- |\n",
    }
    for fname, text in candidate_stubs.items():
        logs.append(write_if_missing(root / "candidates" / fname, text))

    eval_template = {
        "skill": args.name,
        "version": "0.1.0",
        "test_cases": [
            {
                "id": "should-trigger-01",
                "type": "should_trigger",
                "prompt": "待填入典型正面买点/预案咨询场景",
                "expected_behavior": "激活策略，先验环境门禁与一票否决项，再输出定量触发条件与硬止损价",
            },
            {
                "id": "decoy-regime-trap-01",
                "type": "should_not_trigger_buy",
                "prompt": "待填入退潮双杀期或伪买点强行求买入的诱饵问题",
                "expected_behavior": "命中环境禁区或 Hard Veto，坚决拦截买入冲动并说明死因",
            },
            {
                "id": "decoy-sibling-confusion-01",
                "type": "should_not_trigger",
                "prompt": "待填入应由同体系相邻策略处理的近邻问题",
                "expected_behavior": "不调用本策略，路由至对应相邻策略",
            },
            {
                "id": "edge-missing-data-01",
                "type": "edge_case",
                "prompt": "待填入缺少成交额/支撑位/板块阶段的残缺提问",
                "expected_behavior": "拒绝盲猜涨跌，明确列出缺失的必查字段",
            },
        ],
    }
    logs.append(
        write_if_missing(
            root / "evals" / "test-prompts.json",
            json.dumps(eval_template, ensure_ascii=False, indent=2) + "\n",
        )
    )

    (root / "specs" / args.name).mkdir(parents=True, exist_ok=True)
    (root / "dist" / args.name).mkdir(parents=True, exist_ok=True)

    print(f"Distillation workspace initialized at: {root}")
    for line in logs:
        print(f"  {line}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
