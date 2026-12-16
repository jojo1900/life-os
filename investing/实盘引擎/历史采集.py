"""A 股历史研究数据，独立缓存，禁止由本程序写入实盘采集区。"""

import datetime as dt
import json
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from 选股建池 import ROOT, read

BASE = ROOT / "复盘" / "影子盘" / "历史回测-20261118"
RAW = BASE / "原始"
DAYS = [
    str(dt.date(2026, 11, 17) + dt.timedelta(days=i))
    for i in range(29)
    if (dt.date(2026, 11, 17) + dt.timedelta(days=i)).weekday() < 5
]
assert len(DAYS) == 21 and DAYS[-1] == "2026-12-15"


def write(p, obj):
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(
        json.dumps(obj, ensure_ascii=False, allow_nan=False, separators=(",", ":")), encoding="utf8"
    )
    tmp.replace(p)


def pools(day):
    d = day.replace("-", "")
    ths = "https://data.10jqka.com.cn/dataapi/limit_up/"
    params = (
        "?page=1&limit=200&field=199112,10,9001,330323,330324,330325,330329,9002,133971,133970,133969,1968584,1968585,1968586&filter=HS,GEM2STAR&order_field=330324&order_type=0&date="
        + d
    )
    urls = {
        "涨停": ths + "limit_up_pool" + params,
        "连板": ths + "continuous_limit_up?filter=HS,GEM2STAR&date=" + d,
    }
    if day >= "2026-11-26":
        for t in ["ZT", "ZB", "DT"]:
            order = "fund%3Adesc" if t == "DT" else "fbt%3Aasc"
            urls[t] = (
                f"https://push2ex.eastmoney.com/getTopic{t}Pool?ut=7eea3edcaed734bea9cbfc24409ed989&dpt=wz.ztzt&Pageindex=0&pagesize=1000&sort={order}&date={d}"
            )
    for key, url in urls.items():
        dest = RAW / day / (key + ".json")
        if dest.exists():
            continue
        for i in range(3):
            try:
                req = urllib.request.Request(
                    url,
                    headers={
                        "User-Agent": "Mozilla/5.0",
                        "Referer": "https://data.10jqka.com.cn/"
                        if "10jqka" in url
                        else "https://quote.eastmoney.com/",
                    },
                )
                with urllib.request.urlopen(req, timeout=12) as f:
                    data = json.load(f)
                info = data["data"]
                if key == "涨停":
                    for page in range(2, info["page"]["count"] + 1):
                        more = urllib.request.Request(
                            url.replace("page=1&", f"page={page}&"), headers=req.headers
                        )
                        with urllib.request.urlopen(more, timeout=12) as f:
                            info["info"].extend(json.load(f)["data"]["info"])
                    if not info["info"] or len(set(x["code"] for x in info["info"])) != info["page"]["total"]:
                        raise ValueError(str(info["page"]))
                elif key == "连板":
                    if not isinstance(info, list):
                        raise ValueError("连板结构异常")
                elif len(info["pool"]) != info["tc"]:
                    raise ValueError("股池截断")
                write(dest, dict(请求=url, 原始=data))
                break
            except Exception as e:
                if i == 2:
                    print(day, key, str(e))
                time.sleep(1 + i)
        time.sleep(0.28)
    if (RAW / day / "涨停.json").exists():
        print(day, len(read(RAW / day / "涨停.json")["原始"]["data"]["info"]), flush=True)


if __name__ == "__main__":
    with ThreadPoolExecutor(2) as ex:
        list(ex.map(pools, DAYS))
