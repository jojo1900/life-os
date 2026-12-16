"""原定 20 个交易日，仅封存 V1 顺序和当时可见的公开行情。"""

from __future__ import annotations

import datetime as dt
import fcntl
import os
import sys
import tempfile
import time
import traceback
from pathlib import Path
from zoneinfo import ZoneInfo

from 选股建池 import ROOT, NODES, build, checked_pool, read, symbol, dump, freeze, load_plan
from 选股行情 import collect, fetch_sina_quotes, auction, trim
from 拉取每日复盘数据 import pull_eastmoney_pools  # noqa: E402

ZONE = ZoneInfo("Asia/Shanghai")
BASE = ROOT / "复盘" / "影子盘" / "自动跟踪-20261217"
SEED = "2026-12-16"
# 2026 上交所休市安排、2027 国办元旦安排。日期显式锁定，失败不向后挑补。
DAYS = (
    "2026-12-17 2026-12-18 2026-12-21 2026-12-22 2026-12-23 2026-12-24 2026-12-25 "
    "2026-12-28 2026-12-29 2026-12-30 2026-12-31 2027-01-04 2027-01-05 2027-01-06 "
    "2027-01-07 2027-01-08 2027-01-11 2027-01-12 2027-01-13 2027-01-14"
).split()
DATES = [SEED] + DAYS
TIMES = ("0755", "0830", "0910", "0925", "0935", "0945", "1015", "1510", "1530")
LABEL = "cn.life-os.selection20.20261217"


def now():
    return dt.datetime.now(ZONE)


def store(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(data if isinstance(data, str) else dump(data), encoding="utf8")
    tmp.replace(path)


def task_at(stamp):
    day = stamp.date().isoformat()
    t = stamp.strftime("%H%M")
    if day not in DATES:
        return None
    if t >= "1510":
        return "收盘"
    if day == SEED:
        return None
    if "0755" <= t < "0830":
        return "核对"
    if "0830" <= t < "0925":
        return "建池"
    if t == "0925":
        return t
    for n in ("0935", "0945", "1015"):
        if n <= t <= str(int(n) + 3).zfill(4):
            return n
    return None


def event(base, day, task, msg):
    target = base / "执行日志" / f"{day}.log"
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf8") as f:
        print(now().isoformat(timespec="seconds"), task, msg, file=f, flush=True)
    print(day, task, msg, flush=True)


def source_pool(base, prev):
    rel = Path("复盘") / "涨停股池" / prev / "getTopicZTPool.json"
    path = base / rel
    if not path.exists():
        existing = ROOT / rel
        if existing.exists() and prev < now().date().isoformat():
            checked_pool(existing, prev)
            freeze(path, read(existing))
        else:
            with tempfile.TemporaryDirectory(dir=base) as tmp:
                pull_eastmoney_pools(Path(tmp), prev)
                source = Path(tmp) / rel
                checked_pool(source, prev)
                freeze(path, read(source))
    return path


def prepare(base, day, prev, *, seal):
    folder = base / "V1" / day
    if (folder / "候选.json").exists():
        return load_plan(base, day)
    plan = build(day, prev, source_pool(base, prev))
    if seal and now().strftime("%Y-%m-%d %H%M") >= day + " 0925":
        raise ValueError("已过盘前封存时间，禁止事后补选")
    freeze(folder / "初稿.json", plan)
    if seal:
        freeze(folder / "候选.json", plan)
    return plan


def record(base, day, node, tape):
    target = base / "V1" / day / (node + "-行情.json")
    data = trim(tape, day, node)
    expected = {x["代码"] for x in load_plan(base, day)["候选"]}
    if not (set(data["行情"]) | set(data["错误"])) <= expected:
        raise ValueError("收到 V1 名单外的记录")
    if not data["行情"]:
        raise ValueError(f"{node} 没有有效行情 {data['错误']}")
    data["记录时间"] = now().isoformat(timespec="seconds")
    freeze(target, data)
    event(base, day, node, f"行情 {len(data['行情'])} 只，缺失 {len(data['错误'])} 只")


def run_node(base, day, node):
    folder = base / "V1" / day
    if (folder / f"{node}-行情.json").exists():
        return
    plan = load_plan(base, day)
    if not plan["候选"]:
        return
    if node == "0925":
        # 报价优先。收集窗口限 09:25 这一分钟，严禁用 09:30 的开盘成交额回填。
        codes = [symbol(s["代码"]) for s in plan["候选"]]
        tape = {"交易日": day, "来源": "新浪 09:25 L1", "行情": {}, "错误": {}}
        if now().second < 4:
            time.sleep(4)
        for i in range(6):
            if now().strftime("%H%M") != node:
                break
            try:
                part = auction(plan, fetch_sina_quotes(codes))
                tape["行情"].update({c: q for c, q in part["行情"].items() if min(q["分钟"][0][1:]) > 0})
                tape["错误"] = {c: v for c, v in part["错误"].items() if c not in tape["行情"]}
            except OSError as e:
                event(base, day, node, str(e))
            if len(tape["行情"]) == len(codes):
                break
            time.sleep(4)
        if not tape["行情"]:
            raise ValueError("09:25 竞价未取得，单独记录缺口")
        tape["错误"] = {s["代码"]: "缺少有效竞价" for s in plan["候选"] if s["代码"] not in tape["行情"]}
    elif node == "1500":
        tape = collect(plan)
    else:
        ready = dt.datetime.strptime(day + node, "%Y-%m-%d%H%M").replace(tzinfo=ZONE) + dt.timedelta(
            seconds=64
        )
        time.sleep(max(0, (ready - now()).total_seconds()))
        if now().date().isoformat() != day or (now() - ready).total_seconds() > 180:
            raise ValueError("已过现场采集时间")
        tape = collect(plan)
    record(base, day, node, tape)


def publish(base, elapsed):
    nodes = (*NODES, "1500")
    rows = []
    lines = [
        "# V1 名单和行情",
        "",
        f"已到收盘的计划交易日 {len(elapsed)}/{len(DAYS)}。各时点显示有效行情只数，缺失不补选。",
        "",
        "| 交易日 | 原始顺位 | 09:25 | 09:35 | 09:45 | 10:15 | 收盘 |",
        "|---|---|---:|---:|---:|---:|---:|",
    ]
    for d in elapsed:
        folder = base / "V1" / d
        plan = load_plan(base, d) if (folder / "候选.json").exists() else None
        members = plan["候选"] if plan else []
        names = "、".join(x["名称"] for x in members) or ("无候选" if plan else "名单缺失")
        missing = {}
        counts = []
        for n in nodes:
            f = folder / f"{n}-行情.json"
            tape = read(f)["行情"] if f.exists() else {}
            missing[n] = [x["代码"] for x in members if x["代码"] not in tape]
            counts.append(str(len(members) - len(missing[n])) if members else "—")
        rows.append(dict(交易日=d, 已封存=plan is not None, 名单=members, 缺行情=missing))
        lines.append("| " + " | ".join([d, names, *counts]) + " |")
    md = "\n".join(lines) + "\n"
    store(base / "进度.json", dict(版本="V1", 已到收盘=len(elapsed), 逐日=rows))
    store(base / "进度.md", md)
    if len(elapsed) == len(DAYS):
        store(base / "20日总结.md", md)


def handle(base, stamp):
    day = stamp.date().isoformat()
    task = task_at(stamp)
    if not task or (base / "结束.json").exists():
        return
    idx = DATES.index(day)
    event(base, day, task, "开始")
    if task in ("核对", "建池"):
        prepare(base, day, DATES[idx - 1], seal=task == "建池")
    elif task == "收盘":
        try:
            if idx:
                if (base / "V1" / day / "候选.json").exists():
                    run_node(base, day, "1500")
                else:
                    event(base, day, "缺口", "没有事前名单，不补选")
        finally:
            publish(base, DAYS[:idx])
            if idx < len(DAYS):
                prepare(base, DATES[idx + 1], day, seal=False)
    else:
        run_node(base, day, task)
    event(base, day, task, "完成")


def status(base=BASE):
    print("V1", DAYS[0], DAYS[-1], base)
    if (base / "进度.md").exists():
        print((base / "进度.md").read_text(encoding="utf8"))


def run(base=BASE):
    stamp = now()
    if not task_at(stamp):
        print(f"{stamp.isoformat()} 当前不在跟踪窗口")
        return
    base.mkdir(parents=True, exist_ok=True)
    with (base / ".lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        try:
            handle(base, stamp)
        except Exception:
            event(base, stamp.date().isoformat(), task_at(stamp), traceback.format_exc())
            raise


if __name__ == "__main__":
    os.environ["TZ"] = "Asia/Shanghai"
    time.tzset()
    if sys.argv[1:] == ["总结"]:
        if now() < dt.datetime.fromisoformat(DAYS[-1] + "T15:10").replace(tzinfo=ZONE):
            raise SystemExit("尚未到最后一个交易日收盘")
        publish(BASE, DAYS)
        store(BASE / "结束.json", {"截止": DAYS[-1], "交易日数": 20})
    elif sys.argv[1:] == ["执行"]:
        run()
    elif sys.argv[1:] == ["状态"]:
        status()
    else:
        raise SystemExit("参数为 执行、状态 或 总结")
