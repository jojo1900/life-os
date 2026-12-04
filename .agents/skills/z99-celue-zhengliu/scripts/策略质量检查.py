#!/usr/bin/env python3
"""
交易策略蒸馏产物自动质量检查脚本（支持检查《策略规格书.md》或战法《SKILL.md》目录/文件）。

检查七大维度：
1. YAML 头部合规度（针对 SKILL.md：name 格式、description 长度、【中文战法名】醒目标识与互斥分流声明）
2. 篇幅体积预算（SKILL.md <= 380 行软上限 / <= 500 行硬上限）
3. 可移植性检查（禁止残留本地个人绝对路径如 /home/xxx、/Users/xxx、C:\\xxx）
4. 交易战法六大核心支柱完备度（环境门禁 / 选股池与角色 / 定量买点与仓位 / 一票否决禁令 >=3条 / 止损与利润垫规则 / 正反标杆案例）
5. 中文化纯净度检查（拦截残留的 Stage / Hard Veto / Veto 1 / Layer 1 / Regime Gate / Input Contract / If-Then 等生涩英文黑话）
6. 未量化模糊交易词扫描（拦截孤立无锚点的“适量”“逢高”“看情况”等空话）
7. 零未来函数与硬止损检查（拦截事后极值穿越买入，核验是否写明具体止损幅度或结构破位点）

用法:
    python3 策略质量检查.py <策略规格书.md 路径 或 战法技能目录/SKILL.md 路径>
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
DESC_SOFT = 360
DESC_HARD = 1024
SKILL_LINES_SOFT = 380
SKILL_LINES_HARD = 500

ABS_PATH_RE = re.compile(r"(/Users/[^\s/`)\"']+|/home/[^\s/`)\"']+|\b[A-Za-z]:\\\\[^\s`)\"']+)")
QUANT_ANCHOR_RE = re.compile(
    r"(\d+\s*%|\d+\s*[亿万手板天日秒分倍点成]|MA\d+|\d+日均?线|均线|颈线|开盘价|最低价|最低点|成本线|涨停|跌停|DDE|L2|参数约定|主观语义)",
    re.IGNORECASE,
)
VAGUE_ALWAYS_PATTERNS = [
    (re.compile(r"适量|适当仓位|适当控制|看情况|酌情"), "未定量的仓位/动作空话（适量/适当/酌情/看情况）"),
]
VAGUE_CONTEXT_PATTERNS = [
    (re.compile(r"逢高(?:减仓|卖出|出局|兑现)|逢低(?:买入|吸纳|关注|布局)"), "未锚定具体价位或信号的“逢高/逢低”"),
    (re.compile(r"企稳后(?:买入|介入|低吸)"), "未定义右侧确认信号的“企稳后买入”"),
]
LOOKAHEAD_PATTERNS = [
    (re.compile(r"以当日最低价买入|在全天最低点买入|收盘确认涨停后当日买入"), "疑似未来函数（事后极值或收盘确认后穿越回盘中买入）"),
]
ENGLISH_JARGON_PATTERNS = [
    (re.compile(r"\bStage\s*[0-9]\b", re.IGNORECASE), "残留英文阶段词 Stage（请改为“阶段零~五”）"),
    (re.compile(r"\bHard\s+Veto\b|\bVeto\s*[0-9]+\b", re.IGNORECASE), "残留英文否决词 Hard Veto / Veto（请改为“一票否决 / 禁令一~七”）"),
    (re.compile(r"\bLayer\s*[123]\b", re.IGNORECASE), "残留英文分层词 Layer（请改为“第一层/第二层/第三层”）"),
    (re.compile(r"\bRegime\s+Gate\b|\bInput\s+Contract\b|\bCase\s+Anchors\b|\bExit\s+State\s+Machine\b", re.IGNORECASE), "残留英文框架标题词（请改为纯中文标题）"),
    (re.compile(r"\bIf-Then\b|\bHoldout\b|\bDecoy\b", re.IGNORECASE), "残留英文方法词 If-Then/Holdout/Decoy（请改为“条件预案/封存盲测/诱饵测试”）"),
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

    is_meta_distiller = fm.get("name", "").endswith("celue-zhengliu")

    # 1. Frontmatter & line budget
    if mode == "skill":
        if not fm:
            add(BAD, "缺少 YAML 头部（必须包含 name 与 description）")
        else:
            name = fm.get("name", "")
            desc = fm.get("description", "")
            if not re.match(r"^[a-z][a-z0-9-]*$", name):
                add(BAD, f"name 字段格式不合规（须以小写字母开头，仅含小写字母/数字/连字符，如 z01-xxx）：'{name}'")
            else:
                add(OK, f"name 字段合规：'{name}'")

            dlen = len(desc)
            if dlen == 0:
                add(BAD, "description 字段为空")
            elif dlen > DESC_HARD:
                add(BAD, f"description 过长（{dlen} > {DESC_HARD} 硬上限）")
            elif dlen > DESC_SOFT:
                add(WARN, f"description 偏长（{dlen} > {DESC_SOFT} 建议上限）")
            elif dlen < DESC_MIN:
                add(WARN, f"description 偏短（{dlen} < {DESC_MIN}）")
            else:
                add(OK, f"description 长度适中（{dlen} 字符）")

            if desc.startswith("【") and "】" in desc[:20]:
                add(OK, "description 已在开头醒目标注【中文战法全称】")
            else:
                add(WARN, "建议在 description 最开头标注【序号·中文战法名】方便识别")

            if not is_meta_distiller:
                if not re.search(r"不适用|互斥|不要|切勿|转调", desc):
                    add(WARN, "description 未声明“不适用场景/转调相邻战法”边界")
                else:
                    add(OK, "description 已包含互斥与分流边界")

        if total_lines > SKILL_LINES_HARD:
            add(BAD, f"SKILL.md 行数超标（{total_lines} > {SKILL_LINES_HARD} 硬上限）")
        elif total_lines > SKILL_LINES_SOFT:
            add(WARN, f"SKILL.md 行数偏多（{total_lines} > {SKILL_LINES_SOFT} 建议上限）")
        else:
            add(OK, f"SKILL.md 篇幅精炼（{total_lines} 行）")
    else:
        add(OK, f"识别为策略规格书（{total_lines} 行）")

    # 2. Portability
    bad_paths = ABS_PATH_RE.findall(text)
    if bad_paths:
        sample = ", ".join(sorted(set(bad_paths))[:3])
        add(BAD, f"发现硬编码本地绝对路径（破坏可移植性）：{sample}")
    else:
        add(OK, "可移植性检查通过（无个人电脑绝对路径）")

    # 3. Trading strategy six pillars (skip for meta-distiller skill itself)
    if not is_meta_distiller:
        pillars = [
            ("环境门禁", r"环境门禁|环境准入|大局观|盘势|两市成交"),
            ("选股池与股票角色", r"标的池|选股池|股票角色|生态位|选股漏斗|流通盘|实市值|梯队"),
            ("定量买点与仓位", r"第一买点|买入信号|触发信号|仓位|最低点.*3%|滑点|总仓位"),
            ("一票否决禁令清单", r"一票否决|禁令一|禁令\s*1|熔断禁令"),
            ("止损与利润垫清仓规则", r"硬止损|止损线|利润垫|减半|不及预期|清仓"),
            ("正反实战标杆案例", r"正例|反例|标杆案例|原文溯源|出处"),
        ]
        for label, pattern in pillars:
            if re.search(pattern, body):
                add(OK, f"核心模块齐备：{label}")
            else:
                add(BAD, f"缺失核心模块：{label}")

        if mode == "spec":
            if re.search(r"第一层|人机三层|Python.*定量", body):
                add(OK, "已包含「人机三层职责分工表」")
            else:
                add(BAD, "《策略规格书.md》缺少「人机三层职责分工表」")

        veto_hits = re.findall(r"(?:禁令[一二三四五六七八九十\d]+|❌\s*\*\*禁令)", body)
        if len(veto_hits) >= 3:
            add(OK, f"一票否决禁令具体条目充足（检测到 {len(veto_hits)} 处禁令标记）")
        else:
            add(BAD, f"具体编号的「禁令」条目不足 3 条（仅检测到 {len(veto_hits)} 处）")

        stop_loss_re = re.compile(
            r"(?:止损|砍仓|清仓|立割|出局).{0,30}(?:-\d+(?:\.\d+)?\s*%|颈线|最低价|最低点|成本线|支撑)"
            r"|(?:跌破|有效破|双破).{0,25}(?:颈线|最低价|最低点|成本线|支撑).{0,25}(?:止损|砍仓|清仓|立割|出局)"
            r"|-\d+(?:\.\d+)?\s*%.*(?:止损|砍仓|清仓)"
        )
        if stop_loss_re.search(body):
            add(OK, "已包含明确的定量/结构位止损底线")
        else:
            add(BAD, "未检测到明确的止损百分比（如 -3%~-5%）或关键结构破位清仓底线")

    # 4. Pure Chinese terminology check
    jargon_hits: List[str] = []
    for lineno, line in prose_lines:
        if re.search(r"严禁出现|禁止|拦截|替换为", line):
            continue
        for rx, desc in ENGLISH_JARGON_PATTERNS:
            if rx.search(line):
                jargon_hits.append(f"第{lineno}行: {desc} -> 「{line.strip()[:55]}」")
    if jargon_hits:
        for jh in jargon_hits[:5]:
            add(BAD, f"中文化不彻底 {jh}")
    else:
        add(OK, "纯中文术语检查通过（零 Stage/Veto/Layer/If-Then 等英文黑话残留）")

    # 5. Vague trading words check
    vague_warnings: List[str] = []
    for lineno, line in prose_lines:
        if re.search(r"严禁|禁止|剔除|替换为|模糊词|空话", line):
            continue
        for rx, desc in VAGUE_ALWAYS_PATTERNS:
            if rx.search(line):
                vague_warnings.append(f"第{lineno}行: {desc} -> 「{line.strip()[:55]}」")
        for clause in re.split(r"[，,；;。！!]", line):
            for rx, desc in VAGUE_CONTEXT_PATTERNS:
                if rx.search(clause) and not QUANT_ANCHOR_RE.search(clause):
                    vague_warnings.append(f"第{lineno}行: {desc} -> 「{clause.strip()[:55]}」")
    if vague_warnings:
        for vw in vague_warnings[:5]:
            add(WARN, f"疑似未量化模糊表述 {vw}")
    else:
        add(OK, "模糊词扫描通过（无孤立无锚点的“适量/逢高/企稳”空话）")

    # 6. Lookahead check
    lookahead_hits: List[str] = []
    for lineno, line in prose_lines:
        if re.search(r"严禁|禁止|剔除|未来函数", line):
            continue
        for rx, desc in LOOKAHEAD_PATTERNS:
            if rx.search(line):
                lookahead_hits.append(f"第{lineno}行: {desc}")
    if lookahead_hits:
        for lh in lookahead_hits:
            add(BAD, lh)
    else:
        add(OK, "零未来函数初筛通过")

    bad_count = sum(1 for lv, _ in results if lv == BAD)
    warn_count = sum(1 for lv, _ in results if lv == WARN)
    print(f"\n=== 交易策略质量机检报告: {target_file.parent.name}/{target_file.name} ({mode.upper()}) ===")
    for lv, msg in results:
        print(f"  [{lv}] {msg}")
    print(f"--- 汇总: {bad_count} 个致命项 (✗), {warn_count} 个提醒项 (!) ---")
    return bad_count, warn_count


def main() -> int:
    if len(sys.argv) != 2:
        print("用法: python3 策略质量检查.py <策略规格书.md 或 战法技能目录/SKILL.md>", file=sys.stderr)
        return 2

    target = Path(sys.argv[1]).resolve()
    if not target.exists():
        print(f"错误: 路径不存在 -> {target}", file=sys.stderr)
        return 2

    files_to_check: List[Tuple[Path, str]] = []
    if target.is_dir():
        skill_md = target / "SKILL.md"
        spec_cn = target / "策略规格书.md"
        spec_en = target / "STRATEGY_DESIGN.md"
        if skill_md.exists():
            files_to_check.append((skill_md, "skill"))
        if spec_cn.exists():
            files_to_check.append((spec_cn, "spec"))
        elif spec_en.exists():
            files_to_check.append((spec_en, "spec"))
        if not files_to_check:
            print(f"错误: 目录 {target} 下未找到 SKILL.md 或 策略规格书.md", file=sys.stderr)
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
