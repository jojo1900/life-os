#!/usr/bin/env python3
"""
交易策略蒸馏产物质量机检脚本（支持检查 STRATEGY_DESIGN.md 规格书 或 产出的策略 SKILL.md 目录/文件）。

检查维度：
1. YAML Frontmatter 合规度（针对 SKILL.md：name 格式、description 长度与触发清晰度）
2. 上下文体积预算（SKILL.md <= 380 行软限制 / <= 500 行硬上限）
3. 可移植性检查（禁止残留本地个人绝对路径如 /home/xxx、/Users/xxx、C:\\xxx）
4. 交易策略六大核心支柱完备性（环境门禁 / 股池生态位 / 定量买点与仓位 / 一票否决反例 >=3条 / 止损与利润垫状态机 / 正反案例溯源）
5. 未量化模糊交易词扫描（如孤立出现“适量”“逢高”“看情况”“凭感觉”且同行无数值/结构锚点）
6. 未来函数与微观摩擦检查（拦截“按当日最低价买入”等前视表述；检查是否声明滑点/T+1/止损数值）

用法:
    python3 check_strategy_quality.py <STRATEGY_DESIGN.md 路径 或 策略 Skill 目录/SKILL.md 路径>
"""

import re
import sys
from pathlib import Path
from typing import Dict, List, Tuple

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

OK, WARN, BAD = "✓", "!", "✗"

DESC_MIN = 60
DESC_SOFT = 350
DESC_HARD = 1024
SKILL_LINES_SOFT = 380
SKILL_LINES_HARD = 500

ABS_PATH_RE = re.compile(r"(/Users/[^\s/`)\"']+|/home/[^\s/`)\"']+|\b[A-Za-z]:\\\\[^\s`)\"']+)")
QUANT_ANCHOR_RE = re.compile(
    r"(\d+\s*%|\d+\s*[亿万手板天日秒分倍点成]|MA\d+|\d+日线|均线|颈线|开盘价|最低价|成本线|涨停|跌停|DDE|L2|参数约定|主观语义)",
    re.IGNORECASE,
)
VAGUE_ALWAYS_PATTERNS = [
    (re.compile(r"适量|适当仓位|适当控制|看情况|酌情"), "未定量的仓位/动作词（适量/适当/酌情/看情况）"),
]
VAGUE_CONTEXT_PATTERNS = [
    (re.compile(r"逢高(?:减仓|卖出|出局|兑现)|逢低(?:买入|吸纳|关注|布局)"), "未锚定具体价位/信号的“逢高/逢低”"),
    (re.compile(r"企稳后(?:买入|介入|低吸)"), "未定义右侧确认信号的“企稳后买入”"),
]
LOOKAHEAD_PATTERNS = [
    (re.compile(r"以当日最低价买入|在全天最低点买入|收盘确认涨停后当日买入"), "疑似未来函数（事后极值/收盘确认后穿越回盘中买入）"),
]


def split_frontmatter(text: str) -> Tuple[Dict[str, str], str]:
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n", text, re.DOTALL)
    if not m:
        return {}, text
    fm_raw, body = m.group(1), text[m.end():]
    data: Dict[str, str] = {}
    cur_key = None
    for line in fm_raw.splitlines():
        km = re.match(r"^([A-Za-z_][\w-]*):\s*(.*)$", line)
        if km and not line.startswith(" "):
            cur_key = km.group(1)
            val = km.group(2).strip()
            data[cur_key] = "" if val in ("|", ">", "|-", ">-") else val.strip("\"'")
        elif cur_key and line.startswith(" ") and not line.strip().startswith("-"):
            data[cur_key] = (data[cur_key] + " " + line.strip()).strip()
    return data, body


def strip_fenced_code(text: str) -> List[Tuple[int, str]]:
    """返回去除代码块后的 (行号, 文本) 列表，避免误报模板代码块或示例注释。"""
    out: List[Tuple[int, str]] = []
    in_fence = False
    for idx, line in enumerate(text.splitlines(), start=1):
        if line.lstrip().startswith("```"):
            in_fence = not in_fence
            continue
        if not in_fence:
            out.append((idx, line))
    return out


def check_file(target_file: Path, mode: str) -> Tuple[int, int]:
    text = target_file.read_text(encoding="utf-8")
    total_lines = len(text.splitlines())
    fm, body = split_frontmatter(text)
    if mode == "auto":
        mode = "skill" if ("name" in fm or target_file.name == "SKILL.md") else "spec"
    prose_lines = strip_fenced_code(body)

    results: List[Tuple[str, str]] = []

    def add(level: str, msg: str) -> None:
        results.append((level, msg))

    # 1. Frontmatter & line budget (SKILL.md only)
    if mode == "skill":
        if not fm:
            add(BAD, "缺少 YAML frontmatter（必须包含 name 与 description）")
        else:
            name = fm.get("name", "")
            desc = fm.get("description", "")
            if not re.match(r"^[a-z0-9][a-z0-9-]*$", name):
                add(BAD, f"frontmatter.name 格式不合规（应为 kebab-case 小写字母数字连字符）：'{name}'")
            else:
                add(OK, f"frontmatter.name 合规：'{name}'")

            dlen = len(desc)
            if dlen == 0:
                add(BAD, "frontmatter.description 为空")
            elif dlen > DESC_HARD:
                add(BAD, f"frontmatter.description 过长（{dlen} > {DESC_HARD} 硬上限）")
            elif dlen > DESC_SOFT:
                add(WARN, f"frontmatter.description 偏长（{dlen} > {DESC_SOFT} 建议上限），可能增加误触发与上下文开销")
            elif dlen < DESC_MIN:
                add(WARN, f"frontmatter.description 偏短（{dlen} < {DESC_MIN}），建议补齐适用场景、触发词与互斥边界")
            else:
                add(OK, f"frontmatter.description 长度适中（{dlen} 字符）")

            if not re.search(r"不适用|互斥|不要|切勿|转调|not for|except", desc, re.IGNORECASE):
                add(WARN, "frontmatter.description 未显式声明“不适用场景/互斥策略边界”，多策略并存时易抢调用")
            else:
                add(OK, "frontmatter.description 已包含互斥/边界限定")

        if total_lines > SKILL_LINES_HARD:
            add(BAD, f"SKILL.md 行数超标（{total_lines} > {SKILL_LINES_HARD} 硬上限），请将长案例拆入 references/")
        elif total_lines > SKILL_LINES_SOFT:
            add(WARN, f"SKILL.md 行数偏多（{total_lines} > {SKILL_LINES_SOFT} 建议上限）")
        else:
            add(OK, f"SKILL.md 体积精炼（{total_lines} 行）")
    else:
        add(OK, f"识别为策略设计规格书（{total_lines} 行）")

    # 2. Portability check (no hardcoded personal paths)
    bad_paths = ABS_PATH_RE.findall(text)
    if bad_paths:
        sample = ", ".join(sorted(set(bad_paths))[:3])
        add(BAD, f"发现硬编码本地绝对路径（破坏可移植性）：{sample}")
    else:
        add(OK, "可移植性检查通过（无硬编码个人绝对路径）")

    # 3. Six trading pillars check
    pillars = [
        ("环境门禁（Regime Gate）", r"环境门禁|激活环境|大局观|Regime Gate|盘势|两市成交"),
        ("标的池与生态位（Universe & Role）", r"标的池|生态位|选股漏斗|Universe|流通盘|实市值|梯队"),
        ("定量买点与仓位（Entry & Sizing）", r"第一买点|触发扳机|Entry Trigger|仓位|最低点.*3%|滑点"),
        ("一票否决反例防火墙（Hard Veto）", r"一票否决|Hard Veto|Veto\s*1|负面清单|反例防火墙"),
        ("止损与利润垫退出状态机（Exit & Cushion）", r"硬止损|止损线|利润垫|减半|不及预期|Exit"),
        ("正反标杆案例与溯源（Anchor Cases）", r"正例|反例|标杆案例|原文溯源|出处"),
    ]
    for label, pattern in pillars:
        if re.search(pattern, body, re.IGNORECASE):
            add(OK, f"核心支柱齐备：{label}")
        else:
            add(BAD, f"缺失核心支柱：{label}")

    if mode == "spec":
        if re.search(r"Layer\s*1|Python.*定量|三层.*切分", body, re.IGNORECASE):
            add(OK, "已包含人机三层职责切分（Python 硬筛 / Agent 审计 / 人工盘口）")
        else:
            add(BAD, "STRATEGY_DESIGN.md 缺少「人机三层职责切分矩阵」")

    # Check Veto item count (>= 3)
    veto_hits = re.findall(r"(?:Veto\s*\d+|❌\s*\*\*Veto|一票否决.*\d+)", body, re.IGNORECASE)
    if len(veto_hits) >= 3:
        add(OK, f"一票否决具体条目充足（检测到 {len(veto_hits)} 处 Veto 标记）")
    else:
        add(WARN, f"显式编号的 Veto 条目较少（检测到 {len(veto_hits)} 处，建议至少列出 3~5 条具体陷阱否决式）")

    # Check explicit quantitative stop-loss numbers
    stop_loss_re = re.compile(
        r"(?:止损|砍仓|清仓|立割|出局).{0,25}(?:-\d+(?:\.\d+)?\s*%|颈线|最低价|最低点|成本线|支撑)"
        r"|(?:跌破|有效破).{0,20}(?:颈线|最低价|最低点|成本线|支撑).{0,20}(?:止损|砍仓|清仓|立割|出局)"
        r"|-\d+(?:\.\d+)?\s*%.*(?:止损|砍仓|清仓)"
    )
    if stop_loss_re.search(body):
        add(OK, "已包含明确的定量/结构位止损锚点")
    else:
        add(BAD, "未检测到明确的止损百分比（如 -3%~-5%）或关键结构破位清仓锚点")

    # 4. Vague trading words check (clause-level)
    vague_warnings: List[str] = []
    for lineno, line in prose_lines:
        if re.search(r"严禁|禁止|剔除|替换为|模糊词", line):
            continue
        for rx, desc in VAGUE_ALWAYS_PATTERNS:
            if rx.search(line):
                vague_warnings.append(f"L{lineno}: {desc} -> 「{line.strip()[:60]}」")
        for clause in re.split(r"[，,；;。！!]", line):
            for rx, desc in VAGUE_CONTEXT_PATTERNS:
                if rx.search(clause) and not QUANT_ANCHOR_RE.search(clause):
                    vague_warnings.append(f"L{lineno}: {desc} -> 「{clause.strip()[:60]}」")
    if vague_warnings:
        for vw in vague_warnings[:5]:
            add(WARN, f"疑似未量化模糊表述 {vw}")
    else:
        add(OK, "模糊词扫描通过（未发现孤立无锚点的“适量/逢高/企稳”等空话）")

    # 5. Lookahead check
    lookahead_hits: List[str] = []
    for lineno, line in prose_lines:
        if re.search(r"严禁|禁止|剔除|未来函数", line):
            continue
        for rx, desc in LOOKAHEAD_PATTERNS:
            if rx.search(line):
                lookahead_hits.append(f"L{lineno}: {desc}")
    if lookahead_hits:
        for lh in lookahead_hits:
            add(BAD, lh)
    else:
        add(OK, "零未来函数初筛通过")

    # Print report
    bad_count = sum(1 for lv, _ in results if lv == BAD)
    warn_count = sum(1 for lv, _ in results if lv == WARN)
    print(f"\n=== 交易策略质量机检报告: {target_file.name} ({mode.upper()}) ===")
    for lv, msg in results:
        print(f"  [{lv}] {msg}")
    print(f"--- 汇总: {bad_count} 个致命项 (✗), {warn_count} 个提醒项 (!) ---")
    return bad_count, warn_count


def main() -> int:
    if len(sys.argv) != 2:
        print("用法: python3 check_strategy_quality.py <STRATEGY_DESIGN.md 或 策略Skill目录/SKILL.md>", file=sys.stderr)
        return 2

    target = Path(sys.argv[1]).resolve()
    if not target.exists():
        print(f"错误: 路径不存在 -> {target}", file=sys.stderr)
        return 2

    files_to_check: List[Tuple[Path, str]] = []
    if target.is_dir():
        skill_md = target / "SKILL.md"
        spec_md = target / "STRATEGY_DESIGN.md"
        if skill_md.exists():
            files_to_check.append((skill_md, "skill"))
        if spec_md.exists():
            files_to_check.append((spec_md, "spec"))
        if not files_to_check:
            print(f"错误: 目录 {target} 下未找到 SKILL.md 或 STRATEGY_DESIGN.md", file=sys.stderr)
            return 2
    else:
        files_to_check.append((target, "auto"))

    total_bad = 0
    for fpath, mode in files_to_check:
        bad, _ = check_file(fpath, mode)
        total_bad += bad

    return 1 if total_bad > 0 else 0


if __name__ == "__main__":
    raise SystemExit(main())
