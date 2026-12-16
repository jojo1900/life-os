"""只管理本次试验的用户级 launchd 定时行情采集。"""

import os
import plistlib
import subprocess
import sys
from pathlib import Path
from 选股跟踪 import BASE, LABEL, TIMES, DATES, now, publish, store

SCRIPT = Path(__file__).resolve().with_name("选股跟踪.py")
PLIST = Path.home() / "Library" / "LaunchAgents" / (LABEL + ".plist")
DOMAIN = f"gui/{os.getuid()}"


def spec():
    return {
        "Label": LABEL,
        "ProgramArguments": [sys.executable, "-B", str(SCRIPT), "执行"],
        "WorkingDirectory": str(SCRIPT.parent),
        "ProcessType": "Background",
        "EnvironmentVariables": {"TZ": "Asia/Shanghai", "PYTHONUTF8": "1"},
        "StandardOutPath": str(BASE / "调度.log"),
        "StandardErrorPath": str(BASE / "异常.log"),
        "StartCalendarInterval": [
            dict(Month=int(day[5:7]), Day=int(day[8:]), Hour=int(t[:2]), Minute=int(t[2:]))
            for day in DATES
            for t in TIMES
            if day != DATES[0] or t >= "1510"
        ],
    }


def owned():
    if PLIST.is_symlink():
        return False
    if not PLIST.exists():
        return False
    raw = plistlib.loads(PLIST.read_bytes())
    return raw.get("Label") == LABEL and raw.get("ProgramArguments", [])[1:] == ["-B", str(SCRIPT), "执行"]


def installed():
    return (
        subprocess.run(["/bin/launchctl", "print", DOMAIN + "/" + LABEL], capture_output=True).returncode == 0
    )


def main(action):
    if action == "安装":
        if now().date().isoformat() > DATES[-1]:
            raise SystemExit("试验窗口已过")
        PLIST.parent.mkdir(parents=True, exist_ok=True)
        BASE.mkdir(parents=True, exist_ok=True)
        raw = plistlib.dumps(spec())
        if PLIST.exists():
            if not owned() or PLIST.read_bytes() != raw:
                raise SystemExit("同名配置不同，未覆盖")
        else:
            with PLIST.open("xb") as f:
                f.write(raw)
        subprocess.run(["/usr/bin/plutil", "-lint", str(PLIST)], check=True)
        if not installed():
            subprocess.run(["/bin/launchctl", "bootstrap", DOMAIN, str(PLIST)], check=True)
        if not installed():
            raise SystemExit("任务注册未成功")
        store(BASE / "日程.json", {"准备日": DATES[0], "交易日": DATES[1:], "时点": TIMES})
        if not (BASE / "进度.md").exists():
            publish(BASE, [])
    elif action == "停用":
        if not owned():
            raise SystemExit("未找到本次试验配置")
        if installed():
            subprocess.run(["/bin/launchctl", "bootout", DOMAIN + "/" + LABEL], check=True)
        PLIST.rename(PLIST.with_suffix(".plist.disabled"))
    elif action != "状态":
        raise SystemExit("安装 / 状态 / 停用")
    print(LABEL, "已加载" if installed() else "未加载", PLIST)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "状态")
