"""V4 盘前核心股与独立量价确认。模块不读收盘评价或账户。"""

from 选股建池 import relay_baseline, number


def select(day, previous, plan, rows):
    if (
        (day, previous) != (plan["交易日"], plan["前交易日"])
        or plan["版本"] != "V3"
        or plan["证据日期"][-1] != previous
        or previous >= day
    ):
        raise ValueError("V3 题材来自错误日期")
    themes = {}
    for t in plan["题材"]:
        for member in t["标的"]:
            c = member["code"]
            if c in themes:
                raise ValueError("交叉股重复归属")
            themes[c] = t["题材"]
    # 全市场高度决定目标梯队。在截取前六名之前用 V3 已确定的方向过滤。
    _, _, height, _, tier, ladder = relay_baseline(rows)
    picks = [
        dict(
            代码=s.code,
            名称=s.name,
            题材=themes[s.code],
            梯队顺位=i,
            换手率=s.turnover_pct,
            成交亿=s.amount_yi,
            昨连板=s.lbc,
        )
        for i, s in enumerate(ladder, 1)
        if s.code in themes
    ][:6]
    return dict(
        版本="V4",
        交易日=day,
        前交易日=previous,
        题材=[t["题材"] for t in plan["题材"]],
        全场高度=height,
        目标板数=tier,
        候选=picks,
    )


def confirm(previous, ticks):
    """只接收截至 09:45 的前缀，按累计成交额/股数求均价。信号不决定仓位。"""
    expected = ["0930"] + [str(931 + i).zfill(4) for i in range(15)]
    if [r[0] for r in ticks] != expected:
        raise ValueError("只接受 09:30 至 09:45 完整行情")
    opening = number(ticks[0][1])
    before, vol0, amt0 = map(number, ticks[10][1:])
    price, vol, amt = map(number, ticks[15][1:])
    if min(previous, opening, before, price, vol, amt) <= 0 or not 0 <= vol0 <= vol or not 0 <= amt0 <= amt:
        raise ValueError("无效价格或累计量额")
    vwap = amt / vol
    checks = {
        "涨幅达到8%": round(price * 100) * 100 < round(previous * 100) * 108,
        "未站上开盘价": price > opening,
        "未站上均价": price > vwap,
        "近五分钟未上涨": price > before,
        "近五分钟无成交": vol > vol0 and amt > amt0,
    }
    return dict(
        确认=all(checks.values()),
        未通过=[reason for reason, passed in checks.items() if not passed],
        开盘=opening,
        昨收=previous,
        前五分钟价=before,
        节点价=price,
        均价=vwap,
        五分钟成交额=amt - amt0,
    )
