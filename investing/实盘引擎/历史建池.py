"""按当日截面恢复建池入参。绝不篡改旧文件的 qdate。"""

from datetime import datetime

from zoneinfo import ZoneInfo

from 历史采集 import BASE, DAYS, RAW, read, write
from 选股建池 import build, eligible, relay_baseline, source_data, symbol

ZONE = ZoneInfo("Asia/Shanghai")


def limits(c, prev):
    r = 20 if c.startswith(("30", "68")) else 10
    return (prev * (100 + r) + 50) // 100, (prev * (100 - r) + 50) // 100


def load_day(day):
    folder = RAW / day
    data = read(folder / "日线.json")
    snapshot = folder / "全市场.json"
    source = read(snapshot)["数据"]
    if len(source) < 4800 or any(x[0] != day or x[9] != "3" for x in source):
        raise ValueError(day + " 日线日期、样本或复权有误")
    bs = {x[1][3:]: x for x in source if x[1][:2] in ("sh", "sz")}
    names = {x[0][3:]: x[2] for x in read(folder / "名册.json")["数据"]}
    # 早期截面用截至当日可查的历史分类，其后使用当日东方财富池的行业。
    industries = (
        {}
        if day >= "2026-11-26"
        else {x[1][3:]: x[3] for x in read(folder / "行业.json")["数据"] if x[0] <= day}
    )
    results = {}
    for c, (o, h, low, k, a, v, p, i) in data.items():
        row = bs.get(c)
        if not row or row[11] != "1" or not row[6] or not names.get(c):
            raise ValueError(f"{day} {c} 日线或名称缺失")
        if round(float(row[5]) * 100) != k:
            raise ValueError(f"{day} {c} 两源收盘不一致")
        p = round(float(row[6]) * 100)
        if not p:
            continue
        results[c] = dict(
            o=o,
            h=h,
            l=low,
            k=k,
            p=p,
            a=a,
            v=v,
            i=i,
            n=names.get(c, ""),
            st=bool(row and row[-1] == "1"),
            industry=industries.get(c),
            checked=bool(row and row[11] == "1" and row[6]),
        )
    return results


def normalize(day):
    folder = RAW / day
    stocks = load_day(day)
    ths = read(folder / "涨停.json")["原始"]["data"]
    ladder = read(folder / "连板.json")["原始"]["data"]
    levels = {s["code"]: s["continue_num"] for r in ladder for s in r["code_list"]}
    dtup = {}
    for x in ths["info"]:
        c = x["code"]
        t = datetime.fromtimestamp(int(x["first_limit_up_time"]), ZONE)
        if t.date().isoformat() != day or round(x["latest"] * 100) != stocks[c]["k"]:
            raise ValueError(f"{day} {c} 同花顺封板时间或价不符")
        dtup[c] = x
    em = {}
    for key in ("ZT", "ZB", "DT"):
        file = folder / (key + ".json")
        if file.exists():
            payload = read(file)
            if not payload["请求"].endswith(day.replace("-", "")):
                raise ValueError(day)
            info = payload["原始"]["data"]
            cn = {s["c"]: s for s in info["pool"] if s["c"][0] in "036"}
            if any(stocks[c]["k"] * 10 != s["p"] for c, s in cn.items()):
                raise ValueError(day + " 东财收盘价不符")
            em[key] = cn
    if day >= "2026-11-26" and set(em) != {"ZT", "ZB", "DT"}:
        raise ValueError(day + " 东财历史池缺失")
    if em and len(set(em["ZT"]) & set(dtup)) < 0.95 * len(dtup):
        raise ValueError(day + " 涨停股池交叉验证失败")
    arrays = {k: [] for k in ("ZT", "ZB", "DT")}
    gains = []
    for c, row in sorted(stocks.items()):
        o, h, low, k, p, a, v, i, n, st, industry = (
            row[q] for q in ("o", "h", "l", "k", "p", "a", "v", "i", "n", "st", "industry")
        )
        if i <= 5 or st or not eligible(c, n):
            continue
        up, down = limits(c, p)
        pct = 100 * (k / p - 1)
        if k * 100 > p * 105:
            gains.append(
                dict(
                    code=c,
                    symbol=symbol(c),
                    name=n,
                    trade=k / 100,
                    settlement=p / 100,
                    open=o / 100,
                    high=h / 100,
                    low=low / 100,
                    amount=a,
                    changepercent=pct,
                )
            )
        if em:
            for key, group in em.items():
                if c in group:
                    arrays[key].append(group[c])
            continue
        s = dict(c=c, n=n, m=int(c[0] == "6"), p=k * 10, amount=a, hybk=industry, zdp=pct)
        if c in dtup:
            x = dtup[c]
            fbt = int(datetime.fromtimestamp(int(x["first_limit_up_time"]), ZONE).strftime("%H%M%S"))
            hs = x["turnover_rate"]
            if not hs:
                raise ValueError("缺换手率")
            s.update(
                lbc=levels.get(c, 1),
                hs=hs,
                ltsz=v / hs * k,
                zbc=x["open_num"] or 0,
                fund=x["order_amount"] or 0,
                fbt=fbt,
                zttj={"ct": int(x["high_days_value"] or 0) % 65536},
            )
            arrays["ZT"].append(s)
        elif h == up and k < h:
            s.update(ztp=up * 10, zbc=1)
            arrays["ZB"].append(s)
        elif k == down:
            arrays["DT"].append(s)
    for kind, rows in arrays.items():
        # 原始响应独立留存，标准化后的日期由请求、时间戳及日线核验共同确定。
        write(
            BASE / "复盘" / "涨停股池" / day / f"getTopic{kind}Pool.json",
            {
                "来源": "东财交叉核验" if em else "同花顺和日线重建",
                "data": {"qdate": day.replace("-", ""), "tc": len(rows), "pool": rows},
            },
        )
    write(
        BASE / "复盘" / "涨幅筛选" / day / "行情原始数据.json",
        {"date": day, "rows": sorted(gains, key=lambda s: -s["changepercent"])},
    )
    return {
        "日期": day,
        "沪深": len(stocks),
        "昨收已核": sum(x["checked"] for x in stocks.values()),
        "口径": "东财交叉核验" if em else "同花顺和日线重建",
        **{k: len(r) for k, r in arrays.items()},
        "涨幅过5": len(gains),
    }


def plans():
    rows = []
    for i, d in enumerate(DAYS):
        r = normalize(d)
        if i < 20:
            day = DAYS[i + 1]
            plan = build(day, {"前交易日": d}, BASE / "复盘")
            # C 对照，按原规则重新扫描新版池中的原始涨停记录。
            pool = {x["代码"] for x in plan["候选"]}
            raw = source_data(BASE / "复盘", d)[0]
            plan["扩池用旧法"] = [x.code for x in relay_baseline([s for s in raw if s.code in pool])[-1][:6]]
            write(BASE / "选股研究" / day / "候选.json", plan)
            r.update(次日旧版=len(plan["旧版"]), 次日新版=len(plan["候选"]))
        rows.append(r)
        print(*r.values())
    write(BASE / "覆盖.json", rows)


if __name__ == "__main__":
    plans()
