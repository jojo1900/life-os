"""一次性二十交易日对照。仅抓取公开行情，所有结果与影子账本隔离。"""

from __future__ import annotations

import contextlib
import datetime as dt
import fcntl
import io
import os
import subprocess
import sys
import tempfile
import time
import traceback
from pathlib import Path
from zoneinfo import ZoneInfo

from 主程序 import default_paths
from 选股建池 import ROOT, NODES, ROLES, build, checked_pool, daily_config, read, symbol, theme_map
from 选股行情 import collect, fetch_sina_quotes
from 选股重排 import auction, rank
from 选股流程 import dump, freeze, save_rank
from 选股对照 import closing_labels
from 跟踪统计 import paired, rollup
from 题材评分 import rank_market_themes
from 行情源 import 免费行情源
from 拉取每日复盘数据 import pull_eastmoney_pools, pull_sina_gain5  # noqa: E402

ZONE = ZoneInfo("Asia/Shanghai")
BASE = ROOT / "复盘" / "影子盘" / "自动跟踪-20261217"
SCRIPTS = ROOT / "研究" / "策略蒸馏" / "定量脚本"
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
        return "隔夜"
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


def daily_inputs(base, day, today):
    """先在临时目录校验，再逐文件发布。盘后补取不把当日涨幅筛选写成昨日数据。"""
    pool = Path("涨停股池") / day
    gain = Path("涨幅筛选") / day / "行情原始数据.json"
    dest = base / "复盘"
    dest.mkdir(parents=True, exist_ok=True)
    names = [pool / f"getTopic{k}Pool.json" for k in ("ZT", "ZB", "DT")]
    for name in names + [gain]:
        source = ROOT / "复盘" / name
        if day != today and source.is_file() and not (dest / name).exists():
            if name == gain:
                if read(source).get("date") != day:
                    continue
            else:
                checked_pool(source, day)
            freeze(dest / name, read(source))
    with tempfile.TemporaryDirectory(dir=base) as tmp:
        src = Path(tmp) / "复盘"
        if not all((dest / name).exists() for name in names):
            try:
                pull_eastmoney_pools(Path(tmp), day)
            except Exception as exc:
                event(base, day, "股池取数", str(exc))
            for name in names:
                if (src / name).exists() and not (dest / name).exists():
                    checked_pool(src / name, day)
                    freeze(dest / name, read(src / name))
        if day == today and not (dest / gain).exists():
            try:
                sh = fetch_sina_quotes(["sh000001"])["sh000001"]
                if sh[30] != day or sh[31] < "15:00:00":
                    raise ValueError("指数日期或收盘时间未确认")
                pull_sina_gain5(Path(tmp), day)
                data = read(src / gain)
                if data["rows"]:
                    freeze(dest / gain, data)
            except Exception as exc:
                event(base, day, "涨幅筛选缺失", str(exc))
    closing_labels(dest, day)


def overnight(base, day, prev):
    file = base / "复盘" / "隔夜催化" / day / "隔夜消息原始数据.json"
    if file.exists() and read(file).get("date") == day:
        return
    hours = (
        now() - dt.datetime.fromisoformat(prev + "T15:00:00").replace(tzinfo=ZONE)
    ).total_seconds() / 3600
    subprocess.run(
        [
            sys.executable,
            "-B",
            str(SCRIPTS / "拉取隔夜快讯与催化.py"),
            "--date",
            day,
            "--prev-date",
            prev,
            "--repo-root",
            str(base),
            "--hours",
            str(hours),
        ],
        timeout=600,
        check=True,
    )


def supplement(path, day, cfg, themes):
    """新闻和评分只补全缺项。新增 E 必须标注来源，不改变已写明的预期和风控。"""
    data = read(path)
    if (
        data["交易日"] != day
        or dt.datetime.fromtimestamp(path.stat().st_mtime, ZONE).strftime("%Y-%m-%d %H%M") >= day + " 0830"
    ):
        raise ValueError("补充文件已超时或日期错误")
    notes = {}
    for row in data.get("补充", []):
        c = row["代码"]
        symbol(c)
        if c in notes or not row["依据"].strip() or not row["来源"].startswith(("https://", "http://")):
            raise ValueError("补充重复或无来源")
        if row.get("角色") and row["角色"] not in ROLES:
            raise ValueError("补充角色错误")
        notes[c] = row
    new = [r for r in notes.values() if r.get("新增") is True]
    if len(new) > 3:
        raise ValueError("新增 E 最多三只")
    existing = {s["代码"] for s in cfg.get("候选", [])}
    for row in new:
        if row["代码"] not in existing:
            cfg.setdefault("候选", []).append(
                dict(
                    代码=row["代码"],
                    名称=row["名称"],
                    池="E",
                    题材=row["题材"],
                    角色=row.get("角色", "情绪龙头"),
                    标记="仅观察",
                    依据=row["依据"],
                )
            )
    if themes is None and data.get("题材列表"):
        themes = rank_market_themes({"交易日": day, "题材列表": data["题材列表"]})
    return notes, themes


def prepare_with_additions(path, day, cfg, root, themes):
    import copy

    extra = copy.deepcopy(cfg)
    notes, themes = supplement(path, day, extra, themes)
    plan = build(day, extra, root, themes)
    designated = {x["代码"]: x for x in cfg.get("候选", [])}
    scored = theme_map(themes, day)
    for s in plan["候选"]:
        c = s["代码"]
        if c not in notes:
            continue
        data = notes[c]
        for field in ("题材", "角色"):
            if (
                data.get(field)
                and field not in designated.get(c, {})
                and not (field == "题材" and c in scored)
            ):
                s[field] = data[field]
        s["补充依据"] = data["依据"]
        s["补充来源"] = data["来源"]
        if data.get("风险") is True:
            s["标记"] = "仅观察"
    return plan


def prepare(base, day, prev, *, seal):
    path = base / "选股研究" / day / ("候选.json" if seal else "初稿.json")
    if path.exists():
        return read(path)
    if seal:
        daily_inputs(base, prev, day)
    cfg = {"交易日": day, "前交易日": prev}
    themes = None
    if seal:
        rt = default_paths()
        md = ROOT / "复盘" / f"{day}-预案与复盘.md"
        side = rt.plan_dir / f"{day}-选股.json"
        if not side.exists() and md.exists() and "```json 选股" in md.read_text(encoding="utf8"):
            cfg = daily_config(rt, day, md)
        else:
            cfg = daily_config(rt, day)
        if cfg.get("前交易日") not in (None, prev):
            raise ValueError("前交易日不符")
        cfg["前交易日"] = prev
        scored = rt.plan_dir / f"{day}-题材.json"
        if scored.exists():
            themes = read(scored)
    notes = path.parent / "盘前补充.json"
    if seal and notes.exists():
        try:
            plan = prepare_with_additions(notes, day, cfg, base / "复盘", themes)
        except (KeyError, TypeError, ValueError, AttributeError, OSError) as exc:
            event(base, day, "补充未采用", str(exc))
            plan = build(day, cfg, base / "复盘", themes)
            plan["说明"].append("补充文件异常，未使用")
    else:
        plan = build(day, cfg, base / "复盘", themes)
        if seal:
            plan["说明"].append("未取得结构化补充，按原有输入封存")
    if seal:
        news = base / "复盘" / "隔夜催化" / day / "隔夜消息原始数据.json"
        if news.exists():
            data = read(news)
            if data["date"] != day or data["prev_pool_date"] != prev:
                raise ValueError("隔夜消息日期不一致")
            alerts = {x["code"]: x["title"] for x in data["announcements"] if x["level"].startswith("C")}
            for s in plan["候选"]:
                if s["代码"] in alerts:
                    s.update(标记="仅观察", 公告待核=alerts[s["代码"]])
            plan["隔夜摘要"] = {
                "公告待核": alerts,
                "来源条数": data["source_stats"],
                "重点消息": [x["content"][:150] for x in data["ranked_news"] if x["level"] in ("S", "A")][
                    :10
                ],
            }
        else:
            plan["说明"].append("未取得隔夜简报，公告待核")
        if now().strftime("%H%M") >= "0925":
            raise ValueError("已到竞价，禁止事后建池")
    plan["生成时间"] = now().isoformat(timespec="seconds")
    freeze(path, plan)
    return plan


def capture_risk(base, day, node):
    # 仅记录能核验的跌停风险。不会伪造题材情绪分、买点或账户许可。
    state_path = base / "状态" / f"{day}.json"
    state = read(state_path) if state_path.exists() else {"date": day, "环境": []}
    if any(r["时间"] == node for r in state["环境"]):
        return
    snap = 免费行情源(timeout=4, retries=1).limit_down_pool(day, node)
    live = now().strftime("%H%M")
    if live != node:
        event(base, day, node, "错过风险采集窗口，环境待核")
        return
    external = default_paths().state_dir / f"{day}.json"
    limit = 15
    params = default_paths().plan_dir / f"{day}.json"
    if params.exists():
        limit = int(read(params).get("非ST跌停熔断阈值", 15))
    triggered = snap.is_valid and snap.non_st_count >= limit
    if external.exists():
        source = read(external)
        if source.get("date") == day:
            for rec in source.get("环境", []):
                if (
                    rec.get("时间", "9999") <= node
                    and rec.get("允许新开") is False
                    and rec.get("时间") == node
                ):
                    state["环境"].append(rec)
            lock = source.get("熔断锁") or {}
            if lock.get("已触发") and lock.get("交易日") == day and lock.get("触发时间", "9999") <= node:
                state["熔断锁"] = lock
    state["环境"].append(
        {
            "交易日": day,
            "时间": node,
            "跌停池校验": snap.to_dict(),
            "非ST跌停数": snap.non_st_count,
            "非ST跌停熔断阈值": limit,
            "熔断触发": triggered,
            "允许新开": False if triggered else None,
        }
    )
    store(state_path, state)


def run_node(base, day, node):
    folder = base / "选股研究" / day
    if (folder / f"{node}-排名.json").exists():
        return
    plan = read(folder / "候选.json")
    if plan["交易日"] != day:
        raise ValueError("候选日期不一致")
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
        freeze(folder / "竞价原始.json", tape)
    if now().strftime("%H%M") == node:
        try:
            capture_risk(base, day, node)
        except Exception as e:
            event(base, day, node, "环境待核 " + str(e))
    if node != "0925":
        ready = dt.datetime.strptime(day + node, "%Y-%m-%d%H%M").replace(tzinfo=ZONE) + dt.timedelta(
            seconds=64
        )
        time.sleep(max(0, (ready - now()).total_seconds()))
        if now().date().isoformat() != day or (now() - ready).total_seconds() > 180:
            raise ValueError("已过现场采集时间")
        tape = collect(plan)
    with contextlib.redirect_stdout(io.StringIO()):
        res = save_rank(default_paths(base), plan, tape, node)
    event(base, day, node, f"有效 {len(res['排名'])}，缺失 {len(res['缺失'])}，{res['环境']}")


def publish(base, elapsed):
    summary, md = rollup(base, elapsed)
    store(base / "进度.json", summary)
    store(base / "进度.md", md)
    if len(elapsed) == 20:
        store(base / "20日总结.md", md)


def settle(base, day):
    folder = base / "选股研究" / day
    path = folder / "候选.json"
    if not path.exists():
        event(base, day, "缺口", "没有事前名单，不允许事后补选")
        return
    plan = read(path)
    labels = closing_labels(base / "复盘", day)
    close = folder / "收盘行情.json"
    if close.exists():
        tape = read(close)
    else:
        tape = collect(plan)
        if not any(q["分钟"] and q["分钟"][-1][0] == "1500" for q in tape["行情"].values()):
            raise ValueError("没有当日收盘分钟")
        freeze(close, tape)
    for node in NODES:
        output = folder / f"{node}-对照.json"
        if output.exists():
            continue
        ranking = folder / f"{node}-排名.json"
        if ranking.exists():
            result = read(ranking)
            mode = "现场"
        else:
            # 回补只进入审计目录。不能影响后一个节点的名次变化或现场汇总。
            bid = folder / "竞价原始.json"
            if node == "0925" and not bid.exists():
                continue
            source = read(bid) if node == "0925" else tape
            try:
                result = rank(plan, source, node, auction_tape=read(bid) if bid.exists() else None)
            except ValueError as exc:
                event(base, day, "回补失败", str(exc))
                continue
            mode = "回补"
            freeze(folder / f"{node}-回补.json", result)
        comparison = paired(plan, result, tape, labels)
        comparison["方式"] = mode
        freeze(output, comparison)


def handle(base, stamp):
    day = stamp.date().isoformat()
    task = task_at(stamp)
    if not task or (base / "结束.json").exists():
        return
    idx = DATES.index(day)
    prev = DATES[idx - 1] if idx else None
    event(base, day, task, "开始")
    if task == "隔夜":
        try:
            daily_inputs(base, prev, day)
        except Exception as exc:
            event(base, day, task, str(exc))
        overnight(base, day, prev)
    elif task == "建池":
        prepare(base, day, prev, seal=True)
    elif task == "收盘":
        try:
            daily_inputs(base, day, day)
            try:
                if idx:
                    settle(base, day)
            finally:
                if idx < 20:
                    prepare(base, DATES[idx + 1], day, seal=False)
        finally:
            publish(base, DAYS[:idx])
        if idx == 20:
            store(base / "结束.json", {"截止": day, "交易日数": idx})
    else:
        run_node(base, day, task)
    event(base, day, task, "完成")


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


def status(base=BASE):
    cur = now()
    day = cur.date().isoformat()
    print("北京时间", cur.isoformat(timespec="seconds"), "准备日", SEED, "正式窗口", DAYS[0], DAYS[-1])
    print("输出", base)
    for d in DATES:
        if d > day:
            break
        folder = base / "选股研究" / d
        flags = [
            name
            for name in ["初稿", "候选", *(t + "-排名" for t in NODES), *(t + "-对照" for t in NODES)]
            if (folder / f"{name}.json").exists()
        ]
        print(d, " ".join(flags) or "无记录")
    if (base / "进度.md").exists():
        print((base / "进度.md").read_text(encoding="utf8"))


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
