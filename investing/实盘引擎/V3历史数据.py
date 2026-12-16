"""独立准备 V3 的题材快照、名单和补充分钟数据。"""

import json
import sys
import time
import urllib.request
from 历史采集 import BASE, DAYS, RAW, read, write
from 历史建池 import load_day
from 历史分时 import download_five, download_minutes, members, next_open
from 选股建池 import source_data
from 题材优先 import prepare

V3 = BASE.parent / "历史回测-V3-20261118"
LOOKBACK = ["2026-11-13", "2026-11-16"] + DAYS[:-1]


def download():
    for d in LOOKBACK:
        path = V3 / "题材原始" / (d + ".json")
        if path.exists():
            continue
        url = "https://data.10jqka.com.cn/dataapi/limit_up/block_top?filter=HS,GEM2STAR&date=" + d.replace(
            "-", ""
        )
        req = urllib.request.Request(
            url, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://data.10jqka.com.cn/"}
        )
        with urllib.request.urlopen(req, timeout=12) as f:
            data = json.load(f)["data"]
        if not data:
            raise ValueError(d)
        write(
            path,
            dict(
                日期=d,
                来源=url,
                板块=[
                    {
                        k: x.get(k)
                        for k in [
                            "code",
                            "name",
                            "change",
                            "limit_up_num",
                            "continuous_plate_num",
                            "days",
                            "high_num",
                        ]
                    }
                    | {
                        "标的": [
                            {
                                k: m.get(k)
                                for k in [
                                    "code",
                                    "name",
                                    "first_limit_up_time",
                                    "reason_type",
                                    "continue_num",
                                    "is_st",
                                    "is_new",
                                ]
                            }
                            for m in x["stock_list"]
                        ]
                    }
                    for x in data
                ],
            ),
        )
        time.sleep(0.35)


def plans():
    for i, d in enumerate(DAYS[1:]):
        prev = DAYS[i]
        dates = LOOKBACK[i : i + 3]
        assert dates[-1] == prev
        snapshots = [read(V3 / "题材原始" / (t + ".json")) for t in dates]
        if any(len(x["板块"]) != 20 for x in snapshots):
            raise ValueError("历史题材榜覆盖不足或接口口径已变")
        codes = {x["code"] for x in read(RAW / prev / "涨停.json")["原始"]["data"]["info"]}
        if any(x["code"] not in codes for b in snapshots[-1]["板块"] for x in b["标的"]):
            raise ValueError("题材成员与涨停名单不一致")
        rows = source_data(BASE / "复盘", prev)[0]
        plan = prepare(d, dates, snapshots, load_day(prev), BASE / "复盘", {s.code: s for s in rows})
        write(V3 / "选股研究" / d / "候选.json", plan)
        print(d, " ".join(t["题材"] for t in plan["题材"]), len(plan["候选"]))


def reuse():
    n = 0
    for d, c in members(V3):
        for category in ["通达信", "五分"]:
            rel = f"{d}/{category}/{c}.json"
            src = RAW / rel
            dest = V3 / "原始" / rel
            if src.exists() and not dest.exists():
                write(dest, read(src))
                n += 1
    print("复用行情文件", n)


if __name__ == "__main__":
    {
        "题材": download,
        "建池": plans,
        "复用": reuse,
        "分时": lambda: download_minutes(V3),
        "五分": lambda: download_five(V3),
        "次开": lambda: next_open(V3),
    }[sys.argv[1]]()
