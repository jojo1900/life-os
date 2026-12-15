"""Read course study.jsonl files and derive review dates without changing history."""
import argparse
import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

GAPS = (1, 3, 7, 14, 30)


def schedule(path, today):
    states = {}
    last = {}
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            day = date.fromisoformat(row["date"])
            key = row["id"]
            level, hint, result = row["level"], row["hint"], row["result"]
            if not isinstance(key, str) or not key.strip() or not row["evidence"].strip():
                raise ValueError("缺少能力编号或证据")
            if any(type(x) is not int or x not in range(6) for x in (level, hint)):
                raise ValueError("等级或提示超出范围")
            if result not in ("pass", "retry") or (hint and result == "pass"):
                raise ValueError("通过必须独立完成")
            if key in last and day < last[key]:
                raise ValueError("同一能力的记录需按日期追加")
            last[key] = day
            if day > today:
                continue
            due, stage, _ = states.get(key, (day, -1, None))
            if result == "retry":
                due, stage = day + timedelta(days=1), -1
            elif day >= due:
                stage = min(stage + 1, len(GAPS) - 1)
                due = day + timedelta(days=GAPS[stage])
            states[key] = due, stage, level
        except (ValueError, KeyError, TypeError, AttributeError) as error:
            raise ValueError(f"{path}:{n} {error}") from error
    return states


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("paths", nargs="*", type=Path, default=[Path("learning"), Path("investing/研究")])
    parser.add_argument("--date", type=date.fromisoformat, default=datetime.now(timezone(timedelta(hours=8))).date())
    parser.add_argument("--all", action="store_true")
    args = parser.parse_args()
    queue = []
    for path in args.paths:
        if not path.exists():
            parser.error(f"路径不存在 {path}")
        for file in ([path] if path.is_file() else path.rglob("study.jsonl")):
            try:
                for key, (due, _, level) in schedule(file, args.date).items():
                    if args.all or due <= args.date:
                        queue.append((due, str(file.parent), key, level))
            except ValueError as error:
                parser.error(str(error))
    for due, course, key, level in sorted(queue):
        print(due, course, key, f"等级 {level}", "到期" if due <= args.date else "待复习")
    if not queue:
        print("暂无符合条件的复习记录")
