"""V1 仅用上一交易日涨停池。沿用原 relay-ladder 的入选规则和顺序。"""

from __future__ import annotations

import datetime as dt
import json
import math
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "研究" / "策略蒸馏" / "定量脚本"))
from 数据加载器 import load_merged_snapshots  # noqa: E402
from 选股器_卡位擒龙与创业板9431 import relay_baseline  # noqa: E402

NODES = ("0925", "0935", "0945", "1015")


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def number(v):
    if isinstance(v, bool) or not math.isfinite(float(v)):
        raise ValueError(f"非法数值 {v}")
    return float(v)


def symbol(code):
    if not re.fullmatch(r"[036][0-9]{5}", code):
        raise ValueError(f"需要沪深六位股票代码 {code}")
    return ("sh" if code[0] == "6" else "sz") + code


def checked_pool(path, day):
    raw = read(path)
    d = raw.get("data") or {}
    rows = d.get("pool")
    if (
        raw.get("rc", 0) != 0
        or str(d.get("qdate")) != day.replace("-", "")
        or not isinstance(rows, list)
        or str(len(rows)) != str(d.get("tc"))
        or len({x["c"] for x in rows}) != len(rows)
    ):
        raise ValueError(f"股池日期、总数或去重校验失败 {path}")
    return rows


def dump(payload):
    return json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n"


def freeze(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    body = payload if isinstance(payload, str) else dump(payload)
    if path.exists() and path.read_text(encoding="utf8") == body:
        return
    if path.exists():
        raise ValueError(f"{path} 已封存，禁止覆盖")
    with path.open("x", encoding="utf8") as f:
        f.write(body)


def build(day, prev, source):
    if dt.date.fromisoformat(prev) >= dt.date.fromisoformat(day):
        raise ValueError("必须使用此前的涨停池")
    checked_pool(source, prev)
    _, _, height, _, level, ordered = relay_baseline(load_merged_snapshots(zt_json=source))
    return dict(
        版本="V1",
        交易日=day,
        前交易日=prev,
        全场折算高度=height,
        目标板数=level,
        候选=[
            dict(顺位=i, 代码=x.code, 名称=x.name, 昨连板=x.lbc, 换手率=x.turnover_pct, 成交亿=x.amount_yi)
            for i, x in enumerate(ordered[:6], 1)
        ],
    )


def load_plan(base, day):
    p = read(base / "V1" / day / "候选.json")
    if p["版本"] != "V1" or p["交易日"] != day or p["前交易日"] >= day:
        raise ValueError("V1 名单版本或日期错误")
    return p
