#!/usr/bin/env python3
"""
每日收盘复盘结构化行情自动拉取脚本（对齐 `复盘/` 目录既有 JSON 契约）：
1. 东方财富涨停池 `getTopicZTPool.json`、炸板池 `getTopicZBPool.json` 与跌停池 `getTopicDTPool.json` -> `复盘/涨停股池/<YYYY-MM-DD>/`
2. 新浪沪深 A 股涨幅 > 5% 四价快照 `行情原始数据.json` -> `复盘/涨幅筛选/<YYYY-MM-DD>/`
"""

import argparse
import datetime as dt
import json
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List


HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/plain, */*",
}


def fetch_json(url: str, timeout: int = 12) -> Any:
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def pull_eastmoney_pools(repo_root: Path, date_hyphen: str) -> None:
    qdate = date_hyphen.replace("-", "")
    out_dir = repo_root / "复盘" / "涨停股池" / date_hyphen
    out_dir.mkdir(parents=True, exist_ok=True)

    for endpoint, fname, sort_by in [
        ("getTopicZTPool", "getTopicZTPool.json", "fbt:asc"),
        ("getTopicZBPool", "getTopicZBPool.json", "fbt:asc"),
        ("getTopicDTPool", "getTopicDTPool.json", "fund:desc"),
    ]:
        params = urllib.parse.urlencode(
            {
                "ut": "7eea3edcaed734bea9cbfc24409ed989",
                "dpt": "wz.ztzt",
                "Pageindex": 0,
                "pagesize": 300,
                "sort": sort_by,
                "date": qdate,
            }
        )
        url = f"https://push2ex.eastmoney.com/{endpoint}?{params}"
        try:
            data = fetch_json(url)
            if endpoint == "getTopicDTPool":
                info = data.get("data") if isinstance(data, dict) else None
                if (not isinstance(info, dict) or data.get("rc") not in (None, 0)
                        or str(info.get("qdate")) != qdate or not isinstance(info.get("pool"), list)
                        or str(info.get("tc")) != str(len(info["pool"]))):
                    raise ValueError("跌停池日期或完整性校验失败")
                now = dt.datetime.now()
                if date_hyphen > now.date().isoformat():
                    raise ValueError("交易日尚未到达")
                # 历史及收盘后补采只能作为收盘数据，不允许回填到较早的盘中节点。
                data["snapshot_time"] = min(now.strftime("%H%M"), "1500") if date_hyphen == now.date().isoformat() else "1500"
        except (OSError, ValueError) as exc:
            if endpoint != "getTopicDTPool":
                raise
            print(f"[警告] 跌停池不可用，保留已有文件，继续其他复盘采集。{exc}")
            continue
        pool = (data.get("data") or {}).get("pool") or []
        target = out_dir / fname
        target.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"[OK] {fname}: qdate={(data.get('data') or {}).get('qdate')} | count={len(pool)} -> {target}")


def pull_sina_gain5(repo_root: Path, date_hyphen: str) -> None:
    out_dir = repo_root / "复盘" / "涨幅筛选" / date_hyphen
    out_dir.mkdir(parents=True, exist_ok=True)

    rows_hs: List[Dict[str, Any]] = []
    excluded_other: List[Dict[str, Any]] = []
    seen_codes = set()

    for page in range(1, 15):
        params = urllib.parse.urlencode(
            {
                "page": page,
                "num": 80,
                "sort": "changepercent",
                "asc": 0,
                "node": "hs_a",
                "symbol": "",
                "_s_r_a": "page",
            }
        )
        url = f"https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/Market_Center.getHQNodeData?{params}"
        batch = fetch_json(url)
        if not isinstance(batch, list) or not batch:
            break

        stop_after = False
        for item in batch:
            chg = float(item.get("changepercent", 0.0))
            if chg <= 5.0:
                stop_after = True
                break
            code = str(item.get("code", "")).zfill(6)
            if code in seen_codes:
                continue
            seen_codes.add(code)
            sym = str(item.get("symbol", ""))
            if sym.startswith(("sh", "sz")):
                rows_hs.append(item)
            else:
                excluded_other.append(item)
        if stop_after:
            break
        time.sleep(0.15)

    payload = {
        "source": "sina",
        "date": date_hyphen,
        "rows": rows_hs,
        "excluded_other_markets": excluded_other,
    }
    target = out_dir / "行情原始数据.json"
    target.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[OK] 行情原始数据.json: hs_a>5%={len(rows_hs)} | excluded_bj={len(excluded_other)} -> {target}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch daily Eastmoney ZT/ZB pools and Sina >5% snapshots")
    parser.add_argument("--date", required=True, help="Trading date in YYYY-MM-DD format, e.g. 2026-12-03")
    parser.add_argument(
        "--repo-root",
        default=str(Path(__file__).resolve().parents[3]),
        help="Repository root path containing 复盘/",
    )
    args = parser.parse_args()
    repo_root = Path(args.repo_root).resolve()
    pull_eastmoney_pools(repo_root, args.date)
    pull_sina_gain5(repo_root, args.date)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
