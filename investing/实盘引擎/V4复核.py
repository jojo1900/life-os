"""从各版原始名单及行情独立检查节点涨幅、确认判据与 V4 次开估值。"""

from statistics import mean
from 历史采集 import BASE, DAYS, read, write
from V4历史数据 import V3, V4


def match(a, b):
    if abs(a - b) > 0.000006:
        raise ValueError(f"复核不符 {a} {b}")


def run():
    results = read(V4 / "四版汇总.json")["五分"]
    days = read(V4 / "逐日.json")
    if [x["交易日"] for x in days] != DAYS[1:]:
        raise ValueError("日期错误")
    summary = {}
    audit = []
    for day in days:
        d = day["交易日"]
        data = read(BASE / "原始" / d / "日线.json")
        prev = {r[1][3:]: float(r[6]) for r in read(BASE / "原始" / d / "全市场.json")["数据"] if r[6]}
        for v, root in zip(("V1", "V2", "V3", "V4"), (BASE, BASE, V3, V4)):
            folder = root / "选股研究" / d
            plan = read(folder / "候选.json")
            for n, i in [("0925", None), ("0935", 0), ("0945", 2), ("1015", 8)]:
                if v == "V1":
                    codes = plan["旧版"]
                elif v == "V4":
                    codes = [x["代码"] for x in plan["候选"]]
                else:
                    codes = [x["代码"] for x in read(folder / (n + "-排名.json"))["排名"]]
                group = day["节点"][n][v]
                if codes[:5] != [x["代码"] for x in group]:
                    raise ValueError("顺序错误")
                moves = []
                net = 0
                for j, x in enumerate(group):
                    c = x["代码"]
                    raw = root / "原始" / d
                    bars = read(raw / "五分" / (c + ".json"))
                    ticks = read(raw / "通达信" / (c + ".json"))
                    price = ticks["bid"][0]["price"] if i is None else float(bars[i][6])
                    move = data[c][3] / price - 100
                    moves.append(move)
                    match(x["涨幅"], move)
                    if n != "0945" or j >= 3:
                        continue
                    avg = sum(float(b[8]) for b in bars[:3]) / sum(float(b[7]) for b in bars[:3])
                    ok = (
                        max(avg, float(bars[1][6]), ticks["bid"][0]["price"]) < price
                        and price / prev[c] < 1.08 - 1e-9
                        and float(bars[2][7]) > 0
                        and float(bars[2][8]) > 0
                    )
                    if ok != x["信号"]["确认"]:
                        raise ValueError(d + c + "买点不符")
                    if v != "V4" or not ok:
                        continue
                    px, volume = ticks["tape"][15]
                    rate = 20 if c.startswith(("30", "68")) else 10
                    base = round(prev[c] * 100)
                    if not volume or not (
                        int(base * (100 - rate) / 100 + 0.5)
                        < round(px * 100)
                        < int(base * (100 + rate) / 100 + 0.5)
                    ):
                        continue
                    if d == DAYS[-1]:
                        op = read(V4 / "原始" / "次日开盘.json")[c]["开盘"]
                    else:
                        following = read(BASE / "原始" / DAYS[DAYS.index(d) + 1] / "日线.json")
                        op = following[c][0] / 100
                    ret = op / px * 100 - 100.15
                    match(x["估值"], ret)
                    audit.append([d, c, ret])
                    net += ret / 3
                for k in [1, 3, 5]:
                    for tag in ("固定席位", "足额"):
                        expected = results[tag][n][str(k)]["逐日"]
                        if tag == "足额" and min(map(len, day["节点"][n].values())) < k:
                            if d in expected:
                                raise ValueError("不满足配对")
                            continue
                        val = sum(moves[:k]) / k
                        match(expected[d][v], val)
                        summary.setdefault((tag, n, k, v), []).append(val)
                if n == "0945" and v == "V4":
                    match(results["估值全部"]["逐日"][d][v], net)
    for (tag, n, k, v), values in summary.items():
        match(results[tag][n][str(k)]["均值"][v], mean(values))
    match(results["参与度"]["V4"]["确认"]["固定席位均值"], sum(r[2] for r in audit) / (len(days) * 3))
    write(V4 / "独立复核.json", dict(通过的均值组数=len(summary), V4确认估值=audit))
    print("均值通过", len(summary), "V4可估值", len(audit))


if __name__ == "__main__":
    run()
