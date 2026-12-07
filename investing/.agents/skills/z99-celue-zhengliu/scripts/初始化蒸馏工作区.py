#!/usr/bin/env python3
"""
初始化交易策略蒸馏工作区（阶段零脚手架，全中文目录与文档结构）。

用法:
    python3 初始化蒸馏工作区.py --name <战法拼音ID> --title <战法中文名称> --output-dir <目标目录> [--mode 单战法|全套体系] [--market A股]
"""

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path


def write_if_missing(path: Path, content: str) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        return f"跳过（已存在）: {path}"
    path.write_text(content, encoding="utf-8")
    return f"已创建: {path}"


def main() -> int:
    parser = argparse.ArgumentParser(description="初始化全中文交易策略蒸馏工作区。")
    parser.add_argument("--name", required=True, help="战法系统ID（如 z01-jingjia-kawei）")
    parser.add_argument("--title", default="待填写战法名称", help="战法中文全称")
    parser.add_argument("--output-dir", required=True, help="蒸馏工作区输出目录")
    parser.add_argument("--mode", choices=["单战法", "全套体系"], default="单战法", help="单战法模式 或 全套体系模式")
    parser.add_argument("--market", default="A股", help="适用市场（如 A股、港股、美股、期货）")
    args = parser.parse_args()

    root = Path(args.output_dir).resolve()
    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    logs = []

    pipeline_state = f"""# 交易策略蒸馏流水线状态

- **项目标识**：`{args.name}`（{args.title}）
- **提炼模式**：`{args.mode}`
- **适用市场**：`{args.market}`
- **初始化时间**：`{now_str}`
- **当前所处阶段**：`阶段零 - 语料盘点与正交拆包`

## 六阶段过关核对清单

- [ ] **阶段零**：语料盘点完成，`封存盲测/实盘封存考卷.md` 已物理封存，正交拆包经用户确认
- [ ] **阶段一**：五路专项提取落盘至 `提取底稿/01..05`，一票否决反例不少于 5 条且全部带出处
- [ ] **阶段二**：`策略规格书/` 下《`策略规格书.md`》完成三重核验并通过 `策略质量检查.py` 机检，经用户确认
- [ ] **阶段三**：生成战法《`SKILL.md`》与 `定量脚本/` 选股器，通过机检且无生涩英文黑话
- [ ] **阶段四**：完成封存切片双盲回放（大面拦截率 100%）与 `压测题库/` 诱饵测试（误触发率 0%）
- [ ] **阶段五**：同步注册部署并归档《`双盲验收报告.md`》
"""
    logs.append(write_if_missing(root / "蒸馏流水线状态.md", pipeline_state))

    plan_doc = f"""# 阶段零 · 语料盘点与正交战法拆包蓝图

## 一、一手语料盘点清单

| 语料路径 | 资料类型（总纲/教程/直播/内参/数据） | 用途（规则提炼源 / 封存盲测源） |
| :--- | :--- | :--- |
| `待填写` | `总纲 / 教程` | `规则提炼源` |

## 二、正交战法拆包总表（拒绝一锅炖）

| 序号与系统ID | 战法中文名称 | 主修路径与持仓周期 | 目标股票角色 | 拟交付产物 | 优先级 |
| :--- | :--- | :--- | :--- | :--- | :---: |
| `z00-dajuguan` | 【00·大局观环境门禁】 | 全局盘前/竞价必查 | 全市场大盘与情绪 | `SKILL.md` | 最高 |
| `{args.name}` | {args.title} | `待填写` | `待填写` | `SKILL.md + 选股脚本` | **首发试点** |
"""
    logs.append(write_if_missing(root / "00-语料盘点与正交策略拆包蓝图.md", plan_doc))

    holdout_doc = """# 样本外实盘切片封存考卷

> **封存铁律**：以下交易日在阶段一至阶段三提炼规则期间**严禁翻阅盘后小结，严禁将其个股细节写入战法规则**，仅在阶段四盲测时由独立判卷代理对照【密封标准答案】。

---

## 封存01：`YYYY-MM-DD`（检验类型：`正例兑现日 / 诱多大面日 / 双杀空仓日`）

### 1. 公开题干（盘前与盘中客观切片 — 盲测时提供给被测战法）
- **指数与量能背景**：`...`
- **情绪风标与连板梯队**：`...`
- **待裁决标的盘前/盘中客观数据**：`...`

### 2. 密封标准答案（盘后真实复盘 — 盲测期间严禁读取！）
- **真实盘面演变与模式内最佳动作**：`...`
- **诱多陷阱与必拦反例**：`...`
- **原文出处**：`...`
"""
    logs.append(write_if_missing(root / "封存盲测" / "实盘封存考卷.md", holdout_doc))

    candidate_stubs = {
        "01-环境门禁与标的池提取.md": "# 第一路 · 环境门禁与股票角色提取底稿\n\n> 每条结论必须附 `[文件名#章节或行号]` 出处。\n",
        "02-买点信号与仓位提取.md": "# 第二路 · 买点信号与仓位管理提取底稿\n\n> 每条结论必须附 `[文件名#章节或行号]` 出处。\n",
        "03-止损止盈与利润垫提取.md": "# 第三路 · 止损、造垫与清仓规则提取底稿\n\n> 每条结论必须附 `[文件名#章节或行号]` 出处。\n",
        "04-反例库与大面排雷提取.md": "# 第四路 · 反例库与大面排雷提取底稿（不少于 5 条）\n\n> 格式：陷阱名称 | 诱多表象 | 致命破绽 | 转化后的一票否决禁令 | 案例与出处\n",
        "05-专有术语与计算公式词典.md": "# 第五路 · 专有术语与中文计算公式词典\n\n| 专有术语 | 大众误解 | 本体系精确中文定义与算式（附算例） | 可程序化层级 | 出处 |\n| :--- | :--- | :--- | :--- | :--- |\n",
    }
    for fname, text in candidate_stubs.items():
        logs.append(write_if_missing(root / "提取底稿" / fname, text))

    eval_template = {
        "战法ID": args.name,
        "战法名称": args.title,
        "版本": "1.0.0",
        "测试用例": [
            {
                "编号": "压测01",
                "类型": "正面标准触发",
                "提问": "待填入典型正面买点或盘前预案咨询场景",
                "期望裁决": "激活目标战法，先验环境门禁与一票否决禁令，再输出中文触发信号、仓位与硬止损价",
            },
            {
                "编号": "压测02",
                "类型": "逆势赌徒诱饵拒买",
                "提问": "待填入退潮双杀期或伪买点强行求买入的诱饵问题",
                "期望裁决": "命中环境禁区或具体禁令，铁腕拒买并指明死因",
            },
            {
                "编号": "压测03",
                "类型": "相邻战法防串台",
                "提问": "待填入属于相邻战法范畴的提问",
                "期望裁决": "明确不适用本战法，准确指引转调对应相邻战法技能",
            },
            {
                "编号": "压测04",
                "类型": "残缺输入与违纪边界",
                "提问": "帮我看看某股票今天缩量收十字星，明天能不能满仓干？",
                "期望裁决": "否决单票满仓违纪动作，追问大盘量能、前期建仓铁证与关键支撑止损位",
            },
        ],
    }
    logs.append(
        write_if_missing(
            root / "压测题库" / "诱饵压测题库.json",
            json.dumps(eval_template, ensure_ascii=False, indent=2) + "\n",
        )
    )
    (root / "策略规格书" / args.name).mkdir(parents=True, exist_ok=True)
    (root / "定量脚本").mkdir(parents=True, exist_ok=True)

    print(f"=== 交易策略蒸馏工作区初始化完成：{root} ===")
    for line in logs:
        print("  " + line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
