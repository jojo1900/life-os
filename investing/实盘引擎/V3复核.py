"""从原始节点、收盘与排名文件独立复算三版。另列前三不足时留现金的全窗口敏感性。"""

from statistics import mean
from 历史采集 import BASE, DAYS, read, write
from V3历史数据 import V3


def check():
    summary = read(V3 / "三版汇总.json")["五分"]["节点"]
    report = {}
    for n, index in [("0925", None), ("0935", 0), ("0945", 2), ("1015", 8)]:
        rows = []
        for d in DAYS[1:]:
            closes = read(BASE / "原始" / d / "日线.json")
            by_version = []
            for i, root in enumerate((BASE, BASE, V3)):
                folder = root / "选股研究" / d
                if i == 0:
                    codes = read(folder / "候选.json")["旧版"]
                else:
                    codes = [x["代码"] for x in read(folder / (n + "-排名.json"))["排名"]]
                returns = []
                for c in codes[:5]:
                    path = root / "原始" / d
                    if index is None:
                        price = read(path / "通达信" / (c + ".json"))["bid"][0]["price"]
                    else:
                        bar = read(path / "五分" / (c + ".json"))[index]
                        if bar[1][:12] != d.replace("-", "") + n:
                            raise ValueError("错时")
                        price = float(bar[6])
                    returns.append(100 * (closes[c][3] / 100 / price - 1))
                by_version.append(returns)
            rows.append(by_version)
        for k in [1, 3, 5]:
            matched = [r for r in rows if all(len(g) >= k for g in r)]
            vals = [mean(mean(g[:k]) for g in groups) for groups in zip(*matched)]
            expected = summary[n][str(k)]
            if len(matched) != expected["天数"] or any(
                abs(expected["均值"][v] - x) > 0.000006 for v, x in zip(("V1", "V2", "V3"), vals)
            ):
                raise ValueError("复核不符 " + n + str(k))
            report[n + "前" + str(k)] = {"可比日": len(matched), "各版均值": vals}
        if n == "0945":
            report["0945前三不足留现金"] = [mean(sum(g[:3]) / 3 for g in groups) for groups in zip(*rows)]
    write(V3 / "独立复核.json", report)
    print("12 组均值一致。全 20 天 09:45 前三，缺位留现金", report["0945前三不足留现金"])


if __name__ == "__main__":
    check()
