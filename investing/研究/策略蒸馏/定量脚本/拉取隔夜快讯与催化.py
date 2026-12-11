#!/usr/bin/env python3
"""
每日盘前「九路全覆盖」隔夜消息、外围期货、社区题材与公告排雷采集脚本。

严格仅使用公开免登录接口，自动跨源合并去重，并按【00·大局观环境门禁】S/A/B/C 四级初筛：
1. 外围指数与大宗商品期货（新浪公开行情）：纳指/道指/标普/费半/中概金龙/富时A50/金银油铜农产品
2. 华尔街见闻 7x24（A股 + 全球双频道，带官方重要度 score）
3. 东方财富 7x24 快讯（带标红 titleColor）
4. 同花顺 7x24 财经快讯（带关联股票与摘要）
5. 新浪 7x24 财经直播
6. 金十数据 7x24 全球宏观快讯（过滤付费锁帖）
7. 韭研公社公开首页 SSR 精选热帖与题材逻辑
8. 东方财富股吧全市场人气榜 Top 20
9. 东方财富官方公告中心（自动读取昨日涨停池/炸板池，精准排查异动/澄清/减持/停牌核查）

注：财联社滚动接口需前端签名、开盘啦 App 接口需客户端鉴权，本脚本不绕过任何鉴权，
并在简报末尾附带 `08:30` 财联社/开盘啦协同补核指引。

输出落盘：
- investing/复盘/隔夜催化/<YYYY-MM-DD>/隔夜消息原始数据.json
- investing/复盘/隔夜催化/<YYYY-MM-DD>/隔夜消息催化简报.md
"""

from __future__ import annotations

import argparse
import datetime as dt
import html as html_mod
import json
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

# S/A/C 级初筛关键词规则（第一层定量预标，最终由大局观与人工/AI二次审定）
S_KEYWORDS = [
    "DeepSeek", "深度求索", "科创板上市", "递表", "拟IPO", "国务院", "中央经济工作会议",
    "政治局会议", "十五五", "央企重组", "中国特化", "重磅规划", "国家级", "千亿融资",
    "降准", "降息", "平准基金", "颠覆性", "商业航天", "量子计算",
    "抗量子", "后量子", "光刻机", "昇腾", "OpenAI", "重大资产重组",
]
A_KEYWORDS = [
    "发改委", "工信部", "能源局", "商务部", "证监会", "央行", "财政部", "文旅部",
    "印发", "管理办法", "实施意见", "出口管制", "关税", "反倾销", "涨价", "提价",
    "缺口", "厄尔尼诺", "拉尼娜", "粮食安全", "售电", "虚拟电厂", "算力", "存储",
    "半导体", "芯片", "机器人", "人形机器人", "低空", "固态电池", "回购", "增持",
    "中标", "大单", "业绩预增", "扭亏",
]
C_KEYWORDS = [
    "立案调查", "停牌核查", "风险提示", "股票交易异常波动", "严重异常波动",
    "澄清", "未产生", "无在手订单", "占比不足", "减持", "暴跌", "重挫",
    "加息", "制裁", "实体清单", "退市", "司法变卖", "重点监控", "问询函",
]

TOPIC_RULES: List[Tuple[str, List[str]]] = [
    ("AI/DeepSeek/算力", ["DeepSeek", "深度求索", "算力", "AI", "人工智能", "大模型", "智算", "数据中心", "昇腾", "机器人", "人形机器人"]),
    ("半导体/芯片/存储", ["半导体", "芯片", "光刻", "存储", "美光", "英伟达", "晶圆", "封测", "电子特气", "出口管制"]),
    ("量子/信创/通信", ["量子", "密码", "信创", "鸿蒙", "自主可控", "数字货币", "通信", "6G", "卫星"]),
    ("大消费/旅游/白酒", ["旅游", "文旅", "消费", "免税", "冰雪", "白酒", "食品", "餐饮", "酒店", "促消费"]),
    ("农业/气象/大宗涨价", ["厄尔尼诺", "农业", "粮食", "种业", "农产品", "涨价", "提价", "黄金", "白银", "原油", "稀土", "铜"]),
    ("电力/能源/公用避险", ["售电", "电力", "电网", "热电", "虚拟电厂", "特高压", "核电", "新能源", "储能"]),
    ("宏观/政策/资本市场", ["中央经济工作会议", "国务院", "央行", "证监会", "上交所", "深交所", "美联储", "CPI", "PPI", "降息", "加息", "社融", "国债"]),
]

GLOBAL_SYMBOLS = [
    ("gb_ixic", "纳斯达克", "美股"),
    ("gb_dji", "道琼斯", "美股"),
    ("gb_inx", "标普500", "美股"),
    ("gb_sox", "费城半导体", "芯片映射"),
    ("gb_hxc", "纳指金龙中国", "中概映射"),
    ("hf_CHA50CFD", "富时A50期货", "A股映射"),
    ("hf_GC", "COMEX黄金", "贵金属"),
    ("hf_SI", "COMEX白银", "贵金属"),
    ("hf_CL", "WTI原油", "能源"),
    ("hf_CAD", "LME伦铜", "有色"),
    ("hf_S", "CBOT大豆", "农产品"),
]


def http_get(url: str, headers: Optional[Dict[str, str]] = None, timeout: int = 10, encoding: str = "utf-8") -> str:
    hdrs = {"User-Agent": UA, "Accept": "application/json, text/plain, */*", "Connection": "close"}
    if headers:
        hdrs.update(headers)
    last_err: Optional[Exception] = None
    for i in range(3):
        try:
            req = urllib.request.Request(url, headers=hdrs)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read().decode(encoding, errors="replace")
        except Exception as e:
            last_err = e
            time.sleep(0.35 * (i + 1))
    raise last_err or RuntimeError(f"Failed GET {url}")


def http_post_json(url: str, payload: Dict[str, Any], headers: Optional[Dict[str, str]] = None, timeout: int = 10) -> Any:
    hdrs = {
        "User-Agent": UA,
        "Content-Type": "application/json",
        "Accept": "application/json, text/plain, */*",
        "Connection": "close",
    }
    if headers:
        hdrs.update(headers)
    body = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=body, headers=hdrs, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def clean_text(raw: str) -> str:
    text = html_mod.unescape(raw or "")
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def parse_ts_str(s: str) -> Optional[dt.datetime]:
    s = (s or "").strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return dt.datetime.strptime(s[:len(fmt) + 2].strip(), fmt)
        except Exception:
            continue
    return None


def norm_fingerprint(text: str) -> str:
    t = re.sub(r"^【[^】]{1,40}】", "", text).strip()
    t = re.sub(r"[^\u4e00-\u9fa5A-Za-z0-9]", "", t).lower()
    return t[:26] if len(t) >= 12 else re.sub(r"[^\u4e00-\u9fa5A-Za-z0-9]", "", text).lower()[:26]


# ==============================================================================
# 九路采集器
# ==============================================================================

def fetch_global_quotes() -> List[Dict[str, Any]]:
    codes = ",".join(s[0] for s in GLOBAL_SYMBOLS)
    url = f"https://hq.sinajs.cn/list={codes}"
    raw = http_get(url, headers={"Referer": "https://finance.sina.com.cn/"}, encoding="gbk")
    meta = {s[0]: (s[1], s[2]) for s in GLOBAL_SYMBOLS}
    results: List[Dict[str, Any]] = []
    for line in raw.splitlines():
        m = re.match(r'var hq_str_([^=]+)="([^"]*)";', line.strip())
        if not m:
            continue
        sym, val = m.group(1), m.group(2)
        if not val or sym not in meta:
            continue
        parts = val.split(",")
        name, cat = meta[sym]
        try:
            if sym.startswith("gb_"):
                price = float(parts[1])
                chg_pct = float(parts[2])
                quote_time = parts[3] if len(parts) > 3 else ""
            else:
                # hf_ 期货格式: 0现价, 1?, 2买, 3卖, 4高, 5低, 6时间, 7昨结, 8开, ...
                price = float(parts[0])
                prev_settle = float(parts[7]) if len(parts) > 7 and parts[7] else 0.0
                chg_pct = ((price / prev_settle - 1.0) * 100.0) if prev_settle > 0 else 0.0
                quote_time = f"{parts[12]} {parts[6]}" if len(parts) > 12 else (parts[6] if len(parts) > 6 else "")
            results.append(
                {
                    "symbol": sym,
                    "name": name,
                    "category": cat,
                    "price": round(price, 3),
                    "change_pct": round(chg_pct, 2),
                    "quote_time": quote_time,
                }
            )
        except Exception:
            continue
    return results


def fetch_wscn(since_dt: dt.datetime, until_dt: dt.datetime) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    for channel, label in [("a-stock-channel", "华尔街见闻·A股"), ("global-channel", "华尔街见闻·全球")]:
        cursor = ""
        for _ in range(4):
            q = f"https://api-one-wscn.awtmt.com/apiv1/content/lives?channel={channel}&limit=40"
            if cursor:
                q += f"&cursor={urllib.parse.quote(cursor)}"
            data = json.loads(http_get(q))
            batch = (data.get("data") or {}).get("items") or []
            if not batch:
                break
            oldest_dt = None
            for it in batch:
                ts = it.get("display_time")
                if not ts:
                    continue
                t = dt.datetime.fromtimestamp(int(ts))
                oldest_dt = t if oldest_dt is None else min(oldest_dt, t)
                if t < since_dt or t > until_dt:
                    continue
                title = clean_text(it.get("title") or "")
                content = clean_text(it.get("content_text") or it.get("content") or "")
                text = f"【{title}】{content}" if title and title not in content else (content or title)
                if not text:
                    continue
                score = int(it.get("score") or 1)
                symbols = [s.get("name", "") for s in (it.get("symbols") or []) if isinstance(s, dict) and s.get("name")]
                items.append(
                    {
                        "source": label,
                        "time": t.strftime("%Y-%m-%d %H:%M:%S"),
                        "important": score >= 2,
                        "title": title or text[:45],
                        "content": text,
                        "tags": symbols[:6],
                    }
                )
            cursor = (data.get("data") or {}).get("next_cursor") or ""
            if not cursor or (oldest_dt and oldest_dt < since_dt):
                break
            time.sleep(0.1)
    return items


def fetch_eastmoney_fastnews(since_dt: dt.datetime, until_dt: dt.datetime) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    sort_end = ""
    for _ in range(6):
        params = urllib.parse.urlencode(
            {
                "client": "web",
                "biz": "web_724",
                "fastColumn": "102",
                "sortEnd": sort_end,
                "pageSize": 50,
                "req_trace": str(int(time.time() * 1000)),
            }
        )
        data = json.loads(http_get(f"https://np-listapi.eastmoney.com/comm/web/getFastNewsList?{params}"))
        d = data.get("data") or {}
        batch = d.get("fastNewsList") or []
        if not batch:
            break
        oldest_dt = None
        for it in batch:
            t = parse_ts_str(it.get("showTime") or "")
            if not t:
                continue
            oldest_dt = t if oldest_dt is None else min(oldest_dt, t)
            if t < since_dt or t > until_dt:
                continue
            summary = clean_text(it.get("summary") or "")
            title = clean_text(it.get("title") or "")
            text = summary or title
            if not text:
                continue
            imp = int(it.get("titleColor") or 0) > 0
            items.append(
                {
                    "source": "东方财富7x24",
                    "time": t.strftime("%Y-%m-%d %H:%M:%S"),
                    "important": imp,
                    "title": title or text[:45],
                    "content": text,
                    "tags": [],
                }
            )
        sort_end = d.get("sortEnd") or ""
        if not sort_end or (oldest_dt and oldest_dt < since_dt):
            break
        time.sleep(0.1)
    return items


def fetch_ths_724(since_dt: dt.datetime, until_dt: dt.datetime) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    for page in range(1, 6):
        url = f"https://news.10jqka.com.cn/tapp/news/push/stock/?page={page}&tag=&track=website&pagesize=40"
        data = json.loads(http_get(url))
        batch = (data.get("data") or {}).get("list") or []
        if not batch:
            break
        oldest_dt = None
        for it in batch:
            ctime = it.get("ctime")
            if not ctime:
                continue
            t = dt.datetime.fromtimestamp(int(ctime))
            oldest_dt = t if oldest_dt is None else min(oldest_dt, t)
            if t < since_dt or t > until_dt:
                continue
            title = clean_text(it.get("title") or "")
            digest = clean_text(it.get("digest") or "")
            text = f"【{title}】{digest}" if title and digest and title not in digest else (digest or title)
            if not text:
                continue
            imp = str(it.get("import") or "0") in ("1", "2", "3") or str(it.get("color") or "") not in ("", "0", "1")
            tags = [x.get("name", "") for x in (it.get("tags") or []) if isinstance(x, dict) and x.get("name")]
            items.append(
                {
                    "source": "同花顺7x24",
                    "time": t.strftime("%Y-%m-%d %H:%M:%S"),
                    "important": imp,
                    "title": title or text[:45],
                    "content": text,
                    "tags": tags[:6],
                }
            )
        if oldest_dt and oldest_dt < since_dt:
            break
        time.sleep(0.1)
    return items


def fetch_sina_724(since_dt: dt.datetime, until_dt: dt.datetime) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    for page in range(1, 6):
        url = (
            f"https://zhibo.sina.com.cn/api/zhibo/feed?page={page}&page_size=40"
            "&zhibo_id=152&tag_id=0&dire=f&dpc=1"
        )
        data = json.loads(http_get(url, headers={"Referer": "https://finance.sina.com.cn/7x24/"}))
        batch = (((data.get("result") or {}).get("data") or {}).get("feed") or {}).get("list") or []
        if not batch:
            break
        oldest_dt = None
        for it in batch:
            t = parse_ts_str(it.get("create_time") or "")
            if not t:
                continue
            oldest_dt = t if oldest_dt is None else min(oldest_dt, t)
            if t < since_dt or t > until_dt:
                continue
            text = clean_text(it.get("rich_text") or "")
            if not text:
                continue
            tags = [x.get("name", "") for x in (it.get("tag") or []) if isinstance(x, dict) and x.get("name")]
            imp = "焦点" in tags or int(it.get("top_value") or 0) > 0
            items.append(
                {
                    "source": "新浪7x24",
                    "time": t.strftime("%Y-%m-%d %H:%M:%S"),
                    "important": imp,
                    "title": text[:48],
                    "content": text,
                    "tags": tags[:6],
                }
            )
        if oldest_dt and oldest_dt < since_dt:
            break
        time.sleep(0.1)
    return items


def fetch_jin10(since_dt: dt.datetime, until_dt: dt.datetime) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    max_time = ""
    for _ in range(4):
        url = "https://flash-api.jin10.com/get_flash_list?channel=-8200&vip=1"
        if max_time:
            url += f"&max_time={urllib.parse.quote(max_time)}"
        data = json.loads(
            http_get(
                url,
                headers={"x-app-id": "bVBF4FyRTn5NJF5n", "x-version": "1.0.0"},
            )
        )
        batch = data.get("data") or []
        if not batch:
            break
        oldest_dt = None
        for it in batch:
            t_str = it.get("time") or ""
            t = parse_ts_str(t_str)
            if not t:
                continue
            oldest_dt = t if oldest_dt is None else min(oldest_dt, t)
            if t < since_dt or t > until_dt:
                continue
            d = it.get("data") or {}
            if d.get("lock"):
                continue
            content = clean_text(d.get("content") or d.get("vip_title") or "")
            if not content or len(content) < 8:
                continue
            imp = int(it.get("important") or 0) > 0
            items.append(
                {
                    "source": "金十数据",
                    "time": t.strftime("%Y-%m-%d %H:%M:%S"),
                    "important": imp,
                    "title": content[:48],
                    "content": content,
                    "tags": [],
                }
            )
        if oldest_dt:
            max_time = oldest_dt.strftime("%Y-%m-%d %H:%M:%S")
        if not max_time or (oldest_dt and oldest_dt < since_dt):
            break
        time.sleep(0.1)
    return items


def fetch_jiuyangongshe_ssr() -> List[Dict[str, Any]]:
    """从韭研公社公开免登录 SSR 首页提取社区热帖、研报精选与题材逻辑标题。"""
    raw = http_get("https://www.jiuyangongshe.com/")
    titles = re.findall(r'title:"([^"\\]{6,100})"', raw)
    skip_words = ("站规", "清朗", "招聘", "工分指南", "官方合集", "长韭杯", "免责声明", "使用协议")
    seen = set()
    posts: List[Dict[str, Any]] = []
    for t in titles:
        t_clean = clean_text(t)
        if not t_clean or any(sw in t_clean for sw in skip_words):
            continue
        if t_clean in seen:
            continue
        seen.add(t_clean)
        posts.append({"source": "韭研公社·公开精选", "title": t_clean})
    return posts[:35]


def fetch_em_hot_rank() -> List[Dict[str, Any]]:
    data = http_post_json(
        "https://emappdata.eastmoney.com/stockrank/getAllCurrentList",
        {"appId": "appId01", "globalId": "786e4c21-70dc-435a-93bb-38", "marketType": "", "pageNo": 1, "pageSize": 20},
    )
    rows = data.get("data") or []
    if not rows:
        return []
    # 用新浪行情批量补充中文名与现涨跌幅
    sina_syms = []
    for r in rows:
        sc = str(r.get("sc", "")).lower()
        if sc.startswith(("sh", "sz")):
            sina_syms.append(sc)
    names: Dict[str, Tuple[str, float]] = {}
    if sina_syms:
        try:
            raw = http_get(
                f"https://hq.sinajs.cn/list={','.join(sina_syms)}",
                headers={"Referer": "https://finance.sina.com.cn/"},
                encoding="gbk",
            )
            for line in raw.splitlines():
                m = re.match(r'var hq_str_([^=]+)="([^"]*)";', line.strip())
                if not m or not m.group(2):
                    continue
                p = m.group(2).split(",")
                if len(p) > 3 and float(p[2]) > 0:
                    chg = (float(p[3]) / float(p[2]) - 1.0) * 100.0
                    names[m.group(1).upper()] = (p[0], round(chg, 2))
        except Exception:
            pass
    out: List[Dict[str, Any]] = []
    for r in rows:
        sc = str(r.get("sc", "")).upper()
        nm, chg = names.get(sc, ("", 0.0))
        out.append({"rank": r.get("rk"), "code": sc, "name": nm, "change_pct": chg, "rank_delta": r.get("hisRc", 0)})
    return out


def fetch_stock_announcements(codes: List[str], since_date: str) -> List[Dict[str, Any]]:
    """精确查询昨日连板/涨停/炸板核心股的官方最新公告（异动/澄清/减持/停牌/业绩）。"""
    if not codes:
        return []
    anns: List[Dict[str, Any]] = []
    # 分批每批 25 只，防止 URL 过长
    for i in range(0, len(codes), 25):
        batch = codes[i : i + 25]
        params = urllib.parse.urlencode(
            {
                "sr": -1,
                "page_size": 50,
                "page_index": 1,
                "ann_type": "A",
                "client_source": "web",
                "stock_list": ",".join(batch),
            }
        )
        data = json.loads(http_get(f"https://np-anotice-stock.eastmoney.com/api/security/ann?{params}"))
        for it in (data.get("data") or {}).get("list") or []:
            dtime = str(it.get("display_time") or it.get("notice_date") or "")
            if dtime[:10] < since_date:
                continue
            code_info = (it.get("codes") or [{}])[0]
            col_info = (it.get("columns") or [{}])[0]
            title = clean_text(it.get("title") or "")
            col_name = clean_text(col_info.get("column_name") or "")
            # 排除券商日常保荐核查意见与募集资金三方监管协议噪音
            if any(noise in title for noise in ("核查意见", "三方监管协议", "四方监管协议", "法律意见书")):
                continue
            key_hit = any(
                k in (title + col_name)
                for k in (
                    "异常波动", "风险提示", "澄清", "减持", "停牌", "停牌核查", "重组", "并购",
                    "收购", "转让", "立案", "处罚", "问询", "监管函", "监管工作函", "业绩", "中标",
                    "合同", "回购", "增持", "解禁", "冻结", "诉讼",
                )
            )
            if not key_hit:
                continue
            risk_flag = any(
                k in (title + col_name)
                for k in ("异常波动", "风险提示", "澄清", "减持", "停牌", "立案", "处罚", "问询", "监管函", "监管工作函", "冻结", "诉讼")
            )
            anns.append(
                {
                    "code": code_info.get("stock_code", ""),
                    "name": code_info.get("short_name", ""),
                    "time": dtime[:19],
                    "column": col_name,
                    "title": title,
                    "level": "C-排雷预警" if risk_flag else "A/B-催化公告",
                }
            )
        time.sleep(0.1)
    anns.sort(key=lambda x: (0 if x["level"].startswith("C") else 1, x["time"]), reverse=False)
    return anns


def load_prev_pool_codes(repo_root: Path, prev_date: str) -> List[str]:
    """读取上一交易日东财涨停池（全部连板+高封单首板）与炸板池股票代码用于公告排雷。"""
    codes: List[str] = []
    seen = set()
    zt_path = repo_root / "复盘" / "涨停股池" / prev_date / "getTopicZTPool.json"
    zb_path = repo_root / "复盘" / "涨停股池" / prev_date / "getTopicZBPool.json"
    for p in (zt_path, zb_path):
        if not p.exists():
            continue
        raw = json.loads(p.read_text(encoding="utf-8"))
        pool = (raw.get("data") or {}).get("pool") or []
        # 优先连板与大成交标的
        pool_sorted = sorted(pool, key=lambda x: (-int(x.get("lbc", 0)), -float(x.get("amount", 0))))
        for it in pool_sorted:
            c = str(it.get("c", "")).zfill(6)
            if c.startswith(("92", "8", "4")) or c in seen:
                continue
            seen.add(c)
            codes.append(c)
    return codes[:80]


# ==============================================================================
# 跨源去重 + S/A/B/C 分级初筛
# ==============================================================================

def classify_and_dedupe(all_items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    merged: Dict[str, Dict[str, Any]] = {}
    for it in all_items:
        fp = norm_fingerprint(it["content"])
        if not fp:
            continue
        if fp in merged:
            m = merged[fp]
            if it["source"] not in m["sources"]:
                m["sources"].append(it["source"])
            m["important"] = m["important"] or it["important"]
            if len(it["content"]) > len(m["content"]):
                m["content"] = it["content"]
            for tg in it.get("tags") or []:
                if tg and tg not in m["tags"]:
                    m["tags"].append(tg)
            if it["time"] < m["time"]:
                m["time"] = it["time"]
        else:
            merged[fp] = {
                "time": it["time"],
                "sources": [it["source"]],
                "important": bool(it["important"]),
                "title": it["title"],
                "content": it["content"],
                "tags": list(it.get("tags") or []),
            }

    scored: List[Dict[str, Any]] = []
    for m in merged.values():
        txt = m["content"]
        s_hits = [k for k in S_KEYWORDS if k.lower() in txt.lower()]
        a_hits = [k for k in A_KEYWORDS if k.lower() in txt.lower()]
        c_hits = [k for k in C_KEYWORDS if k.lower() in txt.lower()]
        src_cnt = len(m["sources"])

        topics = [name for name, kws in TOPIC_RULES if any(k.lower() in txt.lower() for k in kws)]
        if not topics:
            topics = ["其他/综合"]

        # 初筛级别判定
        if c_hits and (m["important"] or src_cnt >= 2 or any(k in txt for k in ("暴跌", "重挫", "立案", "停牌", "澄清", "重点监控"))):
            level = "C"
            rank_score = 90 + src_cnt * 10 + len(c_hits) * 5
        elif s_hits and (m["important"] or src_cnt >= 2 or any(k in txt for k in ("DeepSeek", "IPO", "国务院", "中央经济工作会议", "央企重组", "十五五"))):
            level = "S"
            rank_score = 100 + src_cnt * 12 + len(s_hits) * 6
        elif (src_cnt >= 2 and (a_hits or m["important"])) or (m["important"] and a_hits):
            level = "A"
            rank_score = 70 + src_cnt * 10 + len(a_hits) * 4
        elif m["important"] or src_cnt >= 2 or s_hits or a_hits or c_hits:
            level = "B"
            rank_score = 40 + src_cnt * 8 + (10 if m["important"] else 0)
        else:
            continue  # 过滤低价值噪音流水

        m["level"] = level
        m["topics"] = topics
        m["hits"] = list(dict.fromkeys(s_hits + c_hits + a_hits))[:6]
        m["rank_score"] = rank_score
        scored.append(m)

    level_order = {"S": 0, "C": 1, "A": 2, "B": 3}
    scored.sort(key=lambda x: (level_order.get(x["level"], 9), -x["rank_score"], x["time"]))
    return scored


def render_markdown(
    target_date: str,
    since_dt: dt.datetime,
    until_dt: dt.datetime,
    global_quotes: List[Dict[str, Any]],
    ranked_news: List[Dict[str, Any]],
    jygs_posts: List[Dict[str, Any]],
    hot_rank: List[Dict[str, Any]],
    anns: List[Dict[str, Any]],
    source_stats: Dict[str, int],
) -> str:
    lines: List[str] = []
    lines.append(f"# {target_date} 盘前多源隔夜消息、外围行情与公告排雷简报")
    lines.append("")
    lines.append(
        f"> **扫描窗口**：`{since_dt.strftime('%Y-%m-%d %H:%M')}` ~ `{until_dt.strftime('%Y-%m-%d %H:%M')}` ｜ "
        f"**直连源统计**：" + " / ".join(f"{k}({v})" for k, v in source_stats.items())
    )
    lines.append("")

    # 1. 外围与大宗期货
    lines.append("## 一、外围指数与大宗商品隔夜行情（A 股 90% 映射锚点）")
    lines.append("")
    lines.append("| 品种 | 类别 | 最新价 | 涨跌幅 | 信号提示 |")
    lines.append("| :--- | :---: | ---: | ---: | :--- |")
    for q in global_quotes:
        chg = q["change_pct"]
        if chg <= -2.0:
            sig = "🔴 **C级外围重挫（防A股90%跟跌/压仓）**"
        elif chg >= 3.0:
            sig = "🔥 **强催化映射（防无量高开压力盘）**"
        elif chg >= 1.0:
            sig = "🟢 偏暖"
        elif chg <= -1.0:
            sig = "🟠 偏承压"
        else:
            sig = "⚪ 中性震荡"
        lines.append(f"| **{q['name']}** (`{q['symbol']}`) | {q['category']} | {q['price']} | **{chg:+.2f}%** | {sig} |")
    lines.append("")

    # 2. 昨日核心股官方公告排雷
    lines.append("## 二、昨日涨停/炸板核心股官方公告排雷（直接对接 `09:19:48` 防核名单）")
    lines.append("")
    if anns:
        lines.append("| 级别 | 代码 | 名称 | 发布时间 | 栏目 | 公告标题 |")
        lines.append("| :---: | :---: | :--- | :---: | :--- | :--- |")
        for a in anns[:35]:
            lines.append(f"| {a['level']} | `{a['code']}` | **{a['name']}** | {a['time']} | {a['column']} | {a['title']} |")
    else:
        lines.append("- *(当前窗口未检索到昨日核心股的异动/澄清/减持/停牌类公告，或未提供昨日股池目录)*")
    lines.append("")

    # 3. 跨源合并 S / C / A 级核心快讯
    for lv, title_txt, limit in [
        ("S", "三、🔥 S 级疑似大主线核弹催化（重点核验 09:25 是否满 3 家亿级封单）", 20),
        ("C", "四、🔴 C 级负向利空与黑天鹅预警（动态降分 + 排雷）", 15),
        ("A", "五、🟠 A 级强分支/行业新规/周期避险催化（只看龙一与第一轻盈换手）", 30),
    ]:
        bucket = [x for x in ranked_news if x["level"] == lv][:limit]
        lines.append(f"## {title_txt}（共 {len([x for x in ranked_news if x['level']==lv])} 条，展示前 {len(bucket)} 条）")
        lines.append("")
        if not bucket:
            lines.append("- *(本级暂无命中条目)*")
            lines.append("")
            continue
        for x in bucket:
            srcs = "+".join(x["sources"])
            tpc = "/".join(x["topics"][:2])
            star = "⭐" if x["important"] else ""
            snippet = x["content"][:220] + ("..." if len(x["content"]) > 220 else "")
            lines.append(f"- `{x['time'][5:16]}` {star}**[{tpc}]** `({len(x['sources'])}源: {srcs})` {snippet}")
        lines.append("")

    # 4. 韭研公社公开精选
    lines.append(f"## 六、韭研公社公开精选与题材逻辑（共 {len(jygs_posts)} 篇）")
    lines.append("")
    for p in jygs_posts[:25]:
        lines.append(f"- {p['title']}")
    lines.append("")

    # 5. 东财股吧人气榜 Top 20
    lines.append("## 七、东方财富股吧全市场人气榜 Top 20（短线注意力温度计）")
    lines.append("")
    if hot_rank:
        lines.append("| 人气排名 | 代码 | 名称 | 现涨跌幅 | 排名变化 |")
        lines.append("| :---: | :---: | :--- | ---: | ---: |")
        for r in hot_rank:
            lines.append(f"| #{r['rank']} | `{r['code']}` | **{r['name']}** | {r['change_pct']:+.2f}% | {r['rank_delta']:+d} |")
    lines.append("")

    # 6. 协同补核提示
    lines.append("## 八、协同补核清单（覆盖需签名/鉴权平台）")
    lines.append("")
    lines.append("- **财联社电报/早报**：盘前 `08:30` 用 `search_web` 补查「财联社早报 + 昨日晚间标红电报」；")
    lines.append("- **开盘啦 / 韭研公社深度异动**：盘前补查昨日复盘主题风口与核心涨停原因逻辑；")
    lines.append("- **写入预案**：综合上方 S/A/C 级条目，写入 `investing/复盘/<YYYY-MM-DD>-预案与复盘.md` 第 `1.4` 节，并为 S/A 级催化在 `1.6` 节预留至少 1 张独立作战卡。")
    lines.append("")
    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch multi-source overnight financial news, global futures, community posts, and announcements")
    parser.add_argument("--date", default=dt.date.today().strftime("%Y-%m-%d"), help="Target trading date YYYY-MM-DD (default: today)")
    parser.add_argument("--prev-date", default="", help="Previous trading date YYYY-MM-DD for ZT/ZB announcement screening (auto-detect latest if omitted)")
    parser.add_argument("--hours", type=float, default=20.0, help="Lookback hours from now (default: 20h, covering yesterday 15:00 to today 11:00)")
    parser.add_argument(
        "--repo-root",
        default=str(Path(__file__).resolve().parents[3]),
        help="Repository root containing 复盘/",
    )
    args = parser.parse_args()

    repo_root = Path(args.repo_root).resolve()
    now_dt = dt.datetime.now()
    since_dt = now_dt - dt.timedelta(hours=args.hours)
    until_dt = now_dt

    # 自动寻找最近一个历史涨停股池日期（严格早于或等于 target_date）
    prev_date = args.prev_date
    if not prev_date:
        zt_root = repo_root / "复盘" / "涨停股池"
        if zt_root.exists():
            dirs = sorted([d.name for d in zt_root.iterdir() if d.is_dir() and d.name < args.date], reverse=True)
            if dirs:
                prev_date = dirs[0]

    source_stats: Dict[str, int] = {}
    all_news: List[Dict[str, Any]] = []

    def safe_run(label: str, fn):
        try:
            res = fn()
            source_stats[label] = len(res)
            print(f"[OK] {label}: {len(res)} items")
            return res
        except Exception as e:
            source_stats[label] = -1
            print(f"[WARN] {label} failed: {e}")
            return []

    global_quotes = safe_run("外围期货", fetch_global_quotes)
    all_news.extend(safe_run("华尔街见闻", lambda: fetch_wscn(since_dt, until_dt)))
    all_news.extend(safe_run("东财7x24", lambda: fetch_eastmoney_fastnews(since_dt, until_dt)))
    all_news.extend(safe_run("同花顺7x24", lambda: fetch_ths_724(since_dt, until_dt)))
    all_news.extend(safe_run("新浪7x24", lambda: fetch_sina_724(since_dt, until_dt)))
    all_news.extend(safe_run("金十数据", lambda: fetch_jin10(since_dt, until_dt)))
    jygs_posts = safe_run("韭研公社", fetch_jiuyangongshe_ssr)
    hot_rank = safe_run("东财人气榜", fetch_em_hot_rank)

    prev_codes = load_prev_pool_codes(repo_root, prev_date) if prev_date else []
    since_ann_date = (since_dt - dt.timedelta(days=1)).strftime("%Y-%m-%d")
    anns = safe_run(f"官方公告({prev_date or '无池'})", lambda: fetch_stock_announcements(prev_codes, since_ann_date))

    ranked = classify_and_dedupe(all_news)
    print(f"[OK] 去重与分级完成: 原始 {len(all_news)} 条 -> 保留有效 {len(ranked)} 条 (S={sum(1 for x in ranked if x['level']=='S')}, C={sum(1 for x in ranked if x['level']=='C')}, A={sum(1 for x in ranked if x['level']=='A')}, B={sum(1 for x in ranked if x['level']=='B')})")

    out_dir = repo_root / "复盘" / "隔夜催化" / args.date
    out_dir.mkdir(parents=True, exist_ok=True)
    raw_payload = {
        "date": args.date,
        "prev_pool_date": prev_date,
        "window": {"since": since_dt.strftime("%Y-%m-%d %H:%M:%S"), "until": until_dt.strftime("%Y-%m-%d %H:%M:%S")},
        "source_stats": source_stats,
        "global_quotes": global_quotes,
        "announcements": anns,
        "ranked_news": ranked,
        "jiuyangongshe_ssr": jygs_posts,
        "em_hot_rank": hot_rank,
    }
    json_path = out_dir / "隔夜消息原始数据.json"
    md_path = out_dir / "隔夜消息催化简报.md"
    json_path.write_text(json.dumps(raw_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    md_path.write_text(
        render_markdown(args.date, since_dt, until_dt, global_quotes, ranked, jygs_posts, hot_rank, anns, source_stats),
        encoding="utf-8",
    )
    print(f"[DONE] JSON -> {json_path}")
    print(f"[DONE] MD   -> {md_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
