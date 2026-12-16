"""从通达信不复权日线取出 21 个盘后截面及各股前收，按日名册排除 ST 和新股。"""

import datetime as dt
import re
import struct
import sys
import zipfile

from 历史采集 import DAYS, RAW, write


def extract(archive):
    daily = {d: {} for d in DAYS}
    with zipfile.ZipFile(archive) as z:
        for n in z.namelist():
            match = re.search(r"(?:sh(6[08]\d{4})|sz((?:00|30)\d{4}))\.day$", n)
            if not match:
                continue
            c = match[1] or match[2]
            buf = z.read(n)
            rows = list(struct.iter_unpack("<IIIIIfII", buf))
            for i, (d, o, h, low, k, a, v, _) in enumerate(rows):
                if not 20261117 <= d <= 20261215:
                    continue
                date = str(dt.date.fromisoformat(str(d)))
                if date in daily and v > 0 and i > 0:
                    daily[date][c] = [o, h, low, k, a, v, rows[i - 1][4], i + 1]
    for date, m in daily.items():
        if len(m) < 4800:
            raise ValueError((date, len(m)))
        write(RAW / date / "日线.json", m)
        print(date, len(m))


def catalog(all_days=False):
    import baostock as b

    if b.login().error_code != "0":
        raise IOError("BaoStock 未连接")
    try:
        from baostock.security.history import query_daily_history_k_AStock

        for day in DAYS:
            if all_days:
                path = RAW / day / "全市场.json"
                if not path.exists():
                    res = query_daily_history_k_AStock(day)
                    if res.error_code != "0" or len(res.data) < 4800:
                        raise ValueError((day, res.error_msg))
                    write(path, {"字段": res.fields, "数据": res.data})
                    print(day, len(res.data))
                continue
            for key, f in [("名册", b.query_all_stock), ("行业", b.query_stock_industry)]:
                if day > "2026-11-25" and key == "行业":
                    continue
                path = RAW / day / (key + ".json")
                if path.exists():
                    continue
                res = f(day=day) if key == "名册" else f(date=day)
                if res.error_code != "0":
                    print(res.error_msg)
                    continue
                recs = []
                while res.next():
                    recs.append(res.get_row_data())
                print(day, key, len(recs), recs[:1])
                if len(recs) >= 4500:
                    write(path, {"字段": res.fields, "数据": recs})
    finally:
        b.logout()


if __name__ == "__main__":
    if sys.argv[1] in ("名册", "全市场"):
        catalog(sys.argv[1] == "全市场")
    else:
        extract(sys.argv[1])
