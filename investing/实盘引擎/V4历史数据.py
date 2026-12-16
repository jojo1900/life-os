"""V4 仅写独立的回测目录。优先使用旧缓存，缺失标的另行补采。"""

import sys
from 历史采集 import BASE, DAYS, read, write
from 历史分时 import download_five, download_minutes, members, next_open
from 选股建池 import source_data, relay_baseline
from V3历史数据 import V3
from V4选股 import select

V4 = BASE.parent / "历史回测-V4-20261118"


def plans():
    for prev, d in zip(DAYS, DAYS[1:]):
        v3 = read(V3 / "选股研究" / d / "候选.json")
        rows = source_data(BASE / "复盘", prev)[0]
        old = read(BASE / "选股研究" / d / "候选.json")
        if [s.code for s in relay_baseline(rows)[-1][:6]] != old["旧版"]:
            raise ValueError("V1 梯队已变化")
        write(V4 / "选股研究" / d / "候选.json", select(d, prev, v3, rows))
    missing = []
    for d, c in members(V4):
        for cat in ("通达信", "五分"):
            rel = f"原始/{d}/{cat}/{c}.json"
            if (V4 / rel).exists():
                continue
            src = next((base / rel for base in [BASE, V3] if (base / rel).exists()), None)
            if src:
                write(V4 / rel, read(src))
            else:
                missing.append((d, c, cat))
    print("候选股日", len(list(members(V4))), "缺少文件", len(missing))


if __name__ == "__main__":
    {
        "建池": plans,
        "分时": lambda: download_minutes(V4),
        "五分": lambda: download_five(V4),
        "次开": lambda: next_open(V4),
    }[sys.argv[1]]()
