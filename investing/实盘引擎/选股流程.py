"""选股研究命令。与影子账本隔离，按交易日和节点留存原始输入和结果。"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

from 选股建池 import NODES, ROOT, ROLES, build, daily_config, eligible, read
from 选股行情 import collect
from 选股重排 import rank
from 选股对照 import aggregate, closing_labels, evaluate


def register(sub):
    p = sub.add_parser("选股", help="五池建池、分钟重排和新旧对照，只写研究目录")
    p.add_argument("动作", choices=["建池", "重排", "采集", "对照", "汇总"])
    p.add_argument("--前交易日")
    p.add_argument("--预案", type=Path, help="当日选股 JSON，缺省读预案参数")
    p.add_argument("--题材", type=Path, help="题材评分 --输出json 的结果")
    p.add_argument("--复盘目录", type=Path, default=ROOT / "复盘")
    p.add_argument("--节点", choices=list(NODES))
    p.add_argument("--行情", type=Path, help="已采集行情，传入后不联网")
    p.add_argument("--发现", type=Path, help="当前节点有证据的新方向，追加到 E 池，只作观察")
    p.add_argument("--信号", type=Path, help="人工核实的原战法信号和可选模拟成交")


def dump(payload):
    return json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n"


def freeze(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    body = payload if isinstance(payload, str) else dump(payload)
    if path.exists() and path.read_text(encoding="utf8") == body:
        return
    if path.exists():
        raise ValueError(f"{path} 已封存。试验不同参数请另用 --数据目录")
    with path.open("x", encoding="utf8") as f:
        f.write(body)


def research(rt, day):
    dt.date.fromisoformat(day)
    return rt.shadow_dir / "选股研究" / day


def get_plan(rt, day, *, cfg_path=None, prev=None, root=ROOT / "复盘", theme_path=None):
    folder = research(rt, day)
    path = folder / "候选.json"
    if path.exists():
        saved = read(path)
        if saved["交易日"] != day:
            raise ValueError("已存候选池日期错误")
        if not (cfg_path or prev or theme_path):
            return saved
    md = root / f"{day}-预案与复盘.md"
    if (
        not cfg_path
        and not (rt.plan_dir / f"{day}-选股.json").exists()
        and md.exists()
        and "```json 选股" in md.read_text(encoding="utf8")
    ):
        cfg_path = md
    cfg = daily_config(rt, day, cfg_path)
    if prev:
        cfg["前交易日"] = prev
    p = rt.plan_dir / f"{day}-题材.json"
    theme_path = theme_path or (p if p.exists() else None)
    plan = build(day, cfg, root, read(theme_path) if theme_path else None)
    freeze(path, plan)
    return plan


def with_discoveries(folder, plan, node, source=None):
    """节点新增只能从该时刻开始参与，未做过盘前预期的股票不给竞价分。"""
    candidates = {r["代码"]: r for r in plan["候选"]}
    for t in NODES:
        if t > node:
            continue
        path = folder / f"{t}-发现.json"
        if t == node and source:
            data = read(source)
            if (folder / f"{t}-排名.json").exists() or any(
                (folder / f"{u}-排名.json").exists() for u in NODES if u > t
            ):
                raise ValueError("已有当时或更晚的排名，不能事后新增发现")
        elif path.exists():
            data = read(path)
        else:
            continue
        if data["交易日"] != plan["交易日"] or data["节点"] != t or t == "0925":
            raise ValueError("新增发现必须匹配盘中节点")
        additions = []
        for entry in data["新增"]:
            c, name, theme, reason = (entry[k] for k in ("代码", "名称", "题材", "依据"))
            role = entry.get("角色", "情绪龙头")
            if (
                not eligible(c, name)
                or c in candidates
                or not theme.strip()
                or not reason.strip()
                or role not in ROLES
            ):
                raise ValueError("新增方向缺少必要依据、股票重复或角色不符")
            candidates[c] = dict(
                代码=c,
                名称=name,
                题材=theme,
                角色=role,
                依据=reason,
                标记="仅观察",
                池="E",
                发现节点=t,
                预期开幅=None,
                题材分=None,
                昨日封板=None,
                封板质量=None,
                昨成交亿=None,
            )
            additions.append(dict(代码=c, 名称=name, 题材=theme, 角色=role, 依据=reason))
        if t == node and source:
            freeze(path, dict(交易日=plan["交易日"], 节点=t, 新增=additions))
    return {**plan, "候选": list(candidates.values())}


def describe(report):
    lines = [
        f'# {report["交易日"]} {report["节点"]} 选股研究',
        f'环境 {report["环境"]}。共 {len(report["排名"])} 只有效，{len(report["缺失"])} 只缺数据。排名仅用于观察。',
        "聚焦 " + "、".join(s["名称"] for s in report["排名"] if s["代码"] in report["聚焦"]),
        "缺竞价量共 "
        + str(sum(not s["竞价量额已核"] for s in report["排名"]))
        + " 只。仅预案内的股票按开盘价评价预期差。",
        "",
        "|排名|池|代码与名称|板块与角色|强度 / 有效权重|竞价|涨幅|承接|名次提升|买点|交易许可|",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for s in report["排名"]:
        delta = s["名次提升"]
        lines.append(
            f'|{s["排名"]}|{s["池"]}|{s["代码"]} {s["名称"]}|{s["题材"]} {s["角色"]}|'
            f'{s["强度"]} / {s["有效权重"]}|{s["竞价判断"]}|{s["涨幅"]:+.2f}%|{s["表现"]}|'
            f'{delta if delta is not None else "—"}|{s["买点"]}|{s["交易许可"]}|'
        )
    names = {r["代码"]: r["名称"] for r in report["排名"]}
    lines.extend(["", "## 题材内部比较", ""])
    for name, s in sorted(report["板块"].items(), key=lambda x: -x[1]["均幅"]):
        lead = s["顺位"][0]
        before = s["上次首位"]
        change = f"（上次首位 {names.get(before,before)}）" if before and before != lead else ""
        lines.append(
            f'- {name} 组均幅 {s["均幅"]:+.2f}%　' + " › ".join(names[c] for c in s["顺位"]) + change
        )
        for role, (prior, new) in s["角色变化"].items():
            lines.append(f"  - {role}从 {names.get(prior,prior)} 变为 {names[new]}")
    if report["缺失"]:
        lines.extend(["", "## 未入排名", ""] + [f"- {c}　{msg}" for c, msg in report["缺失"].items()])
    return "\n".join(lines) + "\n"


def save_rank(rt, plan, tape, node):
    day = plan["交易日"]
    folder = research(rt, day)
    if (
        any((folder / f"{t}-排名.json").exists() for t in NODES if t > node)
        and not (folder / f"{node}-排名.json").exists()
    ):
        raise ValueError("已有更晚排名，请在独立目录按时间顺序回放")
    prior = [folder / f"{t}-排名.json" for t in NODES if t < node]
    previous = next((read(p) for p in reversed(prior) if p.exists()), None)
    bid = folder / "0925-行情.json"
    state = rt.state_dir / f"{day}.json"
    result = rank(
        plan,
        tape,
        node,
        state=read(state) if state.exists() else None,
        auction_tape=read(bid) if bid.exists() and node != "0925" else None,
        previous=previous,
    )
    # 回放只归档可见前缀，禁止将当日收盘字段夹带进早盘快照。
    visible = {"交易日": day, "来源": tape.get("来源", "外部回放"), "行情": {}, "错误": result["缺失"]}
    for s in result["排名"]:
        c = s["代码"]
        q = tape["行情"][c]
        visible["行情"][c] = {
            "昨收": q["昨收"],
            "分钟": [r for r in q["分钟"] if r[0] <= node],
            "来源": q.get("来源", visible["来源"]),
            "分钟低": {k: v for k, v in q.get("分钟低", {}).items() if k <= node},
        }
    body = describe(result)
    freeze(folder / f"{node}-行情.json", visible)
    freeze(folder / f"{node}-排名.json", result)
    freeze(folder / f"{node}-排名.md", body)
    print(body)
    return result


def run(args, md, rt):
    day = args.date
    action = args.动作
    try:
        folder = research(rt, day)
        if action == "汇总":
            paths = {
                p.name[:4] + p.parent.name: p
                for p in sorted(folder.parent.glob("*/????-对照.json"))
                if p.parent.name <= day
            }
            for p in sorted(folder.parent.glob("*/????-复核.json")):
                if p.parent.name <= day:
                    paths[p.name[:4] + p.parent.name] = p
            days = [read(p) for p in paths.values()]
            if not days:
                raise ValueError("尚无已完成的节点对照")
            print(dump(aggregate(days)))
            return 0
        if action in ("重排", "对照") and not args.节点:
            raise ValueError("需要 --节点")
        if args.发现 and (action != "重排" or args.节点 == "0925"):
            raise ValueError("仅盘中重排支持 --发现")
        plan = get_plan(
            rt, day, cfg_path=args.预案, prev=args.前交易日, root=args.复盘目录, theme_path=args.题材
        )
        if action == "建池":
            print(folder / "候选.json", plan["各池数量"], *plan["说明"], sep="\n")
            for s in plan["候选"]:
                lo, hi = s["预期开幅"]
                print(f'{s["池"]} {s["代码"]} {s["名称"]} {s["题材"]} {s["角色"]} 预期开幅 {lo:g}%～{hi:g}%')
            return 0
        node = args.节点
        plan = with_discoveries(folder, plan, "1500" if action == "采集" else node, args.发现)
        if action == "对照":
            report = read(folder / f"{node}-排名.json")
            close = read(args.行情 or folder / "收盘行情.json")
            if report["节点"] != node:
                raise ValueError("节点不匹配")
            output = evaluate(
                plan,
                report,
                close,
                closing_labels(args.复盘目录, day),
                read(args.信号) if args.信号 else None,
            )
            suffix = "复核" if args.信号 else "对照"
            freeze(folder / f"{node}-{suffix}.json", output)
            print(dump(output))
            return 0
        if args.行情:
            tape = read(args.行情)
        else:
            now = dt.datetime.now()
            if now.date().isoformat() != day:
                raise ValueError("历史日期请明确传入 --行情")
            if node == "0925" and action == "重排":
                raise ValueError("实时候选请在 09:25 运行竞价0925闪电扫描.py，历史节点须传入真实竞价")
            if now.strftime("%H%M") <= (node if action == "重排" else "1500"):
                raise ValueError("请在该分钟结束后采集")
            tape = collect(plan)
        if tape["交易日"] != day:
            raise ValueError("行情日期错误")
        if action == "采集":
            tape = {
                **tape,
                "行情": {
                    c: tape["行情"][c]
                    for c in sorted({s["代码"] for s in plan["候选"]}.union(plan["旧版"]))
                    if c in tape["行情"]
                },
            }
            if not any(any(row[0] == "1500" for row in q["分钟"]) for q in tape["行情"].values()):
                raise ValueError("无收盘分钟，禁止冒充收盘行情")
            freeze(folder / "收盘行情.json", tape)
            print(folder / "收盘行情.json", tape.get("错误", {}))
        else:
            save_rank(rt, plan, tape, node)
        return 0
    except (KeyError, ValueError, OSError, TypeError, IndexError) as e:
        raise SystemExit(f"选股研究未完成，{e}") from e
