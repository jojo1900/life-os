"""原始分时仅下载事前名单，保留 09:25 独立成交和 5 分钟量额校验。"""

import sys
import time

from 历史采集 import BASE, DAYS, read, write


def members(base=BASE):
    for d in DAYS[1:]:
        plan = read(base / "选股研究" / d / "候选.json")
        for s in plan["候选"]:
            yield d, s["代码"]


def download_minutes(base=BASE):
    from tdxpy.constants import hq_hosts
    from tdxpy.hq import TdxHq_API

    api = None
    try:
        for j, (d, c) in enumerate(members(base)):
            path = base / "原始" / d / "通达信" / (c + ".json")
            if path.exists():
                continue
            market = int(c[0] == "6")
            date = int(d.replace("-", ""))
            for attempt in range(3):
                try:
                    if not api:
                        api = TdxHq_API(raise_exception=True)
                        api.connect(*hq_hosts[[5, 12, 5][attempt]][1:], time_out=6)
                    minutes = api.get_history_minute_time_data(market, c, date)
                    if not minutes:
                        print(d, c, "无分时")
                        break
                    if len(minutes) != 240:
                        raise ValueError("分钟不完整")
                    bid = []
                    for pos in (4000, 2000, 0):
                        tx = api.get_history_transaction_data(market, c, pos, 2000, date)
                        bid = [
                            x
                            for x in tx
                            if x["time"] == "09:25" and x["vol"] > 0 and x["buyorsell"] in (0, 1, 2)
                        ]
                        if bid:
                            break
                    write(
                        path,
                        dict(
                            day=d, code=c, bid=bid, tape=[[round(x["price"], 3), x["vol"]] for x in minutes]
                        ),
                    )
                    if not bid:
                        print(d, c, "无竞价成交")
                    time.sleep(0.05)
                    break
                except Exception as e:
                    print(d, c, str(e))
                    if api:
                        api.disconnect()
                    api = None
                    time.sleep(0.8)
            if j % 40 == 0:
                print(j, d)
    finally:
        if api:
            api.disconnect()


def download_five(base=BASE):
    import baostock as b

    if b.login().error_code != "0":
        raise RuntimeError("BaoStock 未连接")
    try:
        for j, (d, c) in enumerate(members(base)):
            path = base / "原始" / d / "五分" / (c + ".json")
            if path.exists():
                continue
            code = ("sh." if c[0] == "6" else "sz.") + c
            res = b.query_history_k_data_plus(
                code,
                "date,time,code,open,high,low,close,volume,amount",
                start_date=d,
                end_date=d,
                frequency="5",
                adjustflag="3",
            )
            if res.error_code != "0" or len(res.data) != 48:
                print(d, c, res.error_msg, len(res.data))
                continue
            if any(r[0] != d or r[2] != code or not r[1].startswith(d.replace("-", "")) for r in res.data):
                raise ValueError("错日")
            write(path, res.data)
            if j % 40 == 0:
                print(j, d)
            time.sleep(0.05)
    finally:
        b.logout()


def next_open(base=BASE):
    """12月16日只保存开盘。后续重建可使用 BaoStock 当日不复权日线的昨收和开盘。"""
    from 选股行情 import fetch_sina_quotes
    from 选股建池 import symbol

    dest = base / "原始" / "次日开盘.json"
    if dest.exists():
        return
    codes = [c for d, c in members(base) if d == DAYS[-1]]
    q = fetch_sina_quotes([symbol(c) for c in codes])
    rows = {
        c: {"开盘": float(v[1]), "昨收": float(v[2]), "日期": v[30], "时刻": v[31]}
        for c in codes
        if (v := q.get(symbol(c))) and v[30] == "2026-12-16" and v[31] > "09:30:00"
    }
    if len(rows) != len(codes):
        raise ValueError("需要补充12月16日开盘资料，禁止替换成其他日期")
    write(dest, rows)


if __name__ == "__main__":
    {"分时": download_minutes, "五分": download_five, "次开": next_open}[sys.argv[1]]()
