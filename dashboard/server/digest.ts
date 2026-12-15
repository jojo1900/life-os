import crypto from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { spawn } from "node:child_process";
import { DASHBOARD_ROOT, DAILY_LIFE_DIR, REPO_ROOT } from "./paths.js";
import { getNowTimeStr, getTodayDateStr, parseDailyLog } from "./markdown.js";
import {
  getActiveFocusSession,
  getAppSetting,
  getDigestItemsByDate,
  getDigestRunMeta,
  isDigestUidProcessedBefore,
  listDigestDates,
  replaceUnreadDigestForDate,
  setAppSetting,
  updateDigestItemStatus,
} from "./db.js";
import type {
  DigestItem,
  DigestPayload,
  DigestProvider,
  DigestProviderOption,
  DigestRunMeta,
  DigestSourceSummary,
} from "../shared/types.js";

const CONFIG_YAML_PATH = path.join(DASHBOARD_ROOT, "config", "digest-sources.yaml");
const DOTENV_PATH = path.join(DASHBOARD_ROOT, ".env");
const DIGEST_MD_DIR = path.join(DAILY_LIFE_DIR, "digest");

interface LiveFinanceSourceCfg {
  id: string;
  name: string;
  category: string;
  kind: "wscn" | "ths" | "jyg";
  enabled: boolean;
}

interface LocalSourceCfg {
  id: string;
  name: string;
  category: string;
  dir: string;
  enabled: boolean;
}

interface RssSourceCfg {
  id: string;
  name: string;
  category: string;
  url: string;
  weight: number;
  enabled: boolean;
}

interface ParsedDigestConfig {
  maxItems: number;
  localFreshnessHours: number;
  rssMaxAgeDays: number;
  focusTopics: string[];
  liveFinanceSources: LiveFinanceSourceCfg[];
  localSources: LocalSourceCfg[];
  rssSources: RssSourceCfg[];
}

interface RawCandidate {
  uid: string;
  category: string;
  title: string;
  sourceName: string;
  url: string;
  publishedAt: string;
  summary: string;
  weight: number;
}

interface SynthesizedItem {
  uid: string;
  category: string;
  title: string;
  whatHappened: string;
  whyRelevant: string;
  suggestedAction: string;
}

function findBinary(name: "codex" | "agy"): string | null {
  const candidates = [
    path.join(os.homedir(), ".local", "bin", name),
    `/opt/homebrew/bin/${name}`,
    `/usr/local/bin/${name}`,
  ];
  for (const p of candidates) {
    if (fs.existsSync(p)) return p;
  }
  return null;
}

function readDotEnvMap(): Record<string, string> {
  const out: Record<string, string> = {};
  if (fs.existsSync(DOTENV_PATH)) {
    for (const line of fs.readFileSync(DOTENV_PATH, "utf-8").split(/\r?\n/)) {
      const t = line.trim();
      if (!t || t.startsWith("#")) continue;
      const eq = t.indexOf("=");
      if (eq === -1) continue;
      const k = t.slice(0, eq).trim();
      const v = t.slice(eq + 1).trim().replace(/^['"]|['"]$/g, "");
      out[k] = v;
    }
  }
  return out;
}

function loadEnvVars() {
  const out = readDotEnvMap();
  const deepseekKey =
    process.env.DEEPSEEK_API_KEY ||
    out.DEEPSEEK_API_KEY ||
    process.env.LLM_API_KEY ||
    out.LLM_API_KEY ||
    "";
  const deepseekBaseUrl =
    process.env.DEEPSEEK_BASE_URL ||
    out.DEEPSEEK_BASE_URL ||
    out.LLM_BASE_URL ||
    "https://api.deepseek.com/v1";
  const deepseekModel =
    process.env.DEEPSEEK_MODEL ||
    out.DEEPSEEK_MODEL ||
    out.LLM_MODEL ||
    "deepseek-chat";

  return {
    DEEPSEEK_API_KEY: deepseekKey,
    DEEPSEEK_BASE_URL: deepseekBaseUrl,
    DEEPSEEK_MODEL: deepseekModel,
  };
}

export function saveDeepSeekConfig(input: {
  apiKey?: string;
  baseUrl?: string;
  model?: string;
}): void {
  const current = readDotEnvMap();
  if (input.apiKey !== undefined) {
    current.DEEPSEEK_API_KEY = input.apiKey.trim();
  }
  current.DEEPSEEK_BASE_URL = (input.baseUrl || current.DEEPSEEK_BASE_URL || "https://api.deepseek.com/v1").trim();
  current.DEEPSEEK_MODEL = (input.model || current.DEEPSEEK_MODEL || "deepseek-chat").trim();

  const lines = [
    "# life-os Signal Digest 本地密钥配置（已在 .gitignore 中忽略）",
    ...Object.entries(current).map(([k, v]) => `${k}=${v}`),
    "",
  ];
  fs.writeFileSync(DOTENV_PATH, lines.join("\n"), "utf-8");
}

export function getSelectedDigestProvider(): DigestProvider {
  const saved = getAppSetting("digest_provider", "") as DigestProvider;
  if (saved === "codex" || saved === "agy" || saved === "deepseek") {
    return saved;
  }
  if (findBinary("codex")) return "codex";
  if (findBinary("agy")) return "agy";
  return "deepseek";
}

export function setSelectedDigestProvider(provider: DigestProvider): void {
  setAppSetting("digest_provider", provider);
}

export function getProviderOptions(): DigestProviderOption[] {
  const codexBin = findBinary("codex");
  const agyBin = findBinary("agy");
  const env = loadEnvVars();

  return [
    {
      id: "codex",
      label: "Codex",
      modelHint: "本机 Codex CLI",
      ready: Boolean(codexBin),
      reason: codexBin ? undefined : "未检测到 ~/.local/bin/codex",
    },
    {
      id: "agy",
      label: "AGY",
      modelHint: "本机 Antigravity CLI",
      ready: Boolean(agyBin),
      reason: agyBin ? undefined : "未检测到 ~/.local/bin/agy",
    },
    {
      id: "deepseek",
      label: "DeepSeek",
      modelHint: env.DEEPSEEK_MODEL,
      ready: Boolean(env.DEEPSEEK_API_KEY),
      reason: env.DEEPSEEK_API_KEY ? undefined : "待配置 DEEPSEEK_API_KEY",
    },
  ];
}

export function parseDigestConfig(): ParsedDigestConfig {
  const cfg: ParsedDigestConfig = {
    maxItems: 10,
    localFreshnessHours: 48,
    rssMaxAgeDays: 7,
    focusTopics: [],
    liveFinanceSources: [],
    localSources: [],
    rssSources: [],
  };
  if (!fs.existsSync(CONFIG_YAML_PATH)) return cfg;

  const lines = fs.readFileSync(CONFIG_YAML_PATH, "utf-8").split(/\r?\n/);
  let section: "none" | "topics" | "live_finance" | "local" | "rss" = "none";
  let currentObj: Record<string, string> | null = null;

  const flushObj = () => {
    if (!currentObj || !currentObj.id) {
      currentObj = null;
      return;
    }
    if (section === "live_finance") {
      const kind = (currentObj.kind || "wscn") as LiveFinanceSourceCfg["kind"];
      cfg.liveFinanceSources.push({
        id: currentObj.id,
        name: currentObj.name || currentObj.id,
        category: currentObj.category || "投资实时催化",
        kind,
        enabled: currentObj.enabled !== "false",
      });
    } else if (section === "local") {
      cfg.localSources.push({
        id: currentObj.id,
        name: currentObj.name || currentObj.id,
        category: currentObj.category || "投资实时催化",
        dir: currentObj.dir || "",
        enabled: currentObj.enabled !== "false",
      });
    } else if (section === "rss") {
      cfg.rssSources.push({
        id: currentObj.id,
        name: currentObj.name || currentObj.id,
        category: currentObj.category || "X 热帖 & AI 前沿",
        url: currentObj.url || "",
        weight: Number(currentObj.weight || 5),
        enabled: currentObj.enabled !== "false",
      });
    }
    currentObj = null;
  };

  for (const rawLine of lines) {
    const line = rawLine.replace(/\s+#.*$/, "");
    const trimmed = line.trim();
    if (!trimmed || trimmed.startsWith("#")) continue;

    const maxMatch = trimmed.match(/^max_items_per_digest:\s*(\d+)/);
    if (maxMatch) {
      flushObj();
      cfg.maxItems = Math.max(1, Math.min(20, Number(maxMatch[1])));
      section = "none";
      continue;
    }
    const freshMatch = trimmed.match(/^local_freshness_hours:\s*(\d+)/);
    if (freshMatch) {
      flushObj();
      cfg.localFreshnessHours = Math.max(1, Number(freshMatch[1]));
      section = "none";
      continue;
    }
    const ageMatch = trimmed.match(/^rss_max_age_days:\s*(\d+)/);
    if (ageMatch) {
      flushObj();
      cfg.rssMaxAgeDays = Math.max(1, Number(ageMatch[1]));
      section = "none";
      continue;
    }

    if (trimmed === "focus_topics:") {
      flushObj();
      section = "topics";
      continue;
    }
    if (trimmed === "live_finance_sources:") {
      flushObj();
      section = "live_finance";
      continue;
    }
    if (trimmed === "local_sources:") {
      flushObj();
      section = "local";
      continue;
    }
    if (trimmed === "rss_sources:") {
      flushObj();
      section = "rss";
      continue;
    }

    if (section === "topics" && trimmed.startsWith("- ")) {
      cfg.focusTopics.push(trimmed.slice(2).trim());
      continue;
    }

    if (section === "live_finance" || section === "local" || section === "rss") {
      if (trimmed.startsWith("- ")) {
        flushObj();
        currentObj = {};
        const rest = trimmed.slice(2).trim();
        const kv = rest.match(/^([a-zA-Z0-9_]+):\s*(.*)$/);
        if (kv) currentObj[kv[1]] = kv[2].trim();
      } else if (currentObj) {
        const kv = trimmed.match(/^([a-zA-Z0-9_]+):\s*(.*)$/);
        if (kv) currentObj[kv[1]] = kv[2].trim();
      }
    }
  }
  flushObj();
  return cfg;
}

function makeUid(key: string): string {
  return crypto.createHash("sha1").update(key).digest("hex").slice(0, 16);
}

function decodeHtmlEntities(input: string): string {
  return input
    .replace(/&#(\d+);/g, (_, dec) => String.fromCodePoint(Number(dec)))
    .replace(/&#x([0-9a-fA-F]+);/g, (_, hex) => String.fromCodePoint(parseInt(hex, 16)))
    .replace(/&nbsp;/gi, " ")
    .replace(/&lt;/gi, "<")
    .replace(/&gt;/gi, ">")
    .replace(/&quot;/gi, '"')
    .replace(/&apos;/gi, "'")
    .replace(/&#39;/gi, "'")
    .replace(/&mdash;/gi, "—")
    .replace(/&ndash;/gi, "–")
    .replace(/&hellip;/gi, "...")
    .replace(/&amp;/gi, "&");
}

export function cleanXmlText(raw: string, titleToDedupe?: string): string {
  let s = raw.replace(/<!\[CDATA\[([\s\S]*?)\]\]>/g, "$1");
  s = decodeHtmlEntities(s);
  s = s.replace(/<script[\s\S]*?<\/script>/gi, " ");
  s = s.replace(/<style[\s\S]*?<\/style>/gi, " ");
  s = s.replace(/<[^>]+>/g, " ");
  s = s.replace(/<[^>]*$/g, " ");
  s = decodeHtmlEntities(s);
  s = s.replace(/<[^>]+>/g, " ");
  s = s.replace(/\s+/g, " ").trim();

  if (titleToDedupe && s.toLowerCase().startsWith(titleToDedupe.toLowerCase())) {
    s = s.slice(titleToDedupe.length).replace(/^[\s:：\-—|]+/, "").trim();
  }
  return s;
}

function extractXmlTag(block: string, tag: string, titleToDedupe?: string): string {
  const re = new RegExp(`<${tag}(?:\\s[^>]*)?>([\\s\\S]*?)<\\/${tag}>`, "i");
  const m = block.match(re);
  return m ? cleanXmlText(m[1], titleToDedupe) : "";
}

function formatFriendlyTime(dt: Date): string {
  const y = dt.getFullYear();
  const m = String(dt.getMonth() + 1).padStart(2, "0");
  const d = String(dt.getDate()).padStart(2, "0");
  const hh = String(dt.getHours()).padStart(2, "0");
  const mm = String(dt.getMinutes()).padStart(2, "0");
  return `${y}-${m}-${d} ${hh}:${mm}`;
}

function parsePubDateInfo(rawDate: string): { display: string; ageDays: number | null } {
  if (!rawDate) return { display: "", ageDays: null };
  const ts = Date.parse(rawDate);
  if (Number.isNaN(ts)) return { display: rawDate.slice(0, 16), ageDays: null };
  const dt = new Date(ts);
  const ageDays = (Date.now() - ts) / 86400000;
  return { display: formatFriendlyTime(dt), ageDays };
}

// ---- 1. Real-Time Live Finance Collectors (<= 24h High-Timeliness) ----

const FINANCE_HIGH_SIGNAL_RE =
  /DeepSeek|算力|AI|人工智能|大模型|机器人|芯片|半导体|光刻|存储|量子|电力|电网|虚拟电厂|消费|央行|证监会|国务院|发改委|工信部|美联储|降息|降准|关税|涨价|停牌|异常波动|立案|业绩预增|回购|重组/i;

async function fetchLiveFinanceCandidates(src: LiveFinanceSourceCfg): Promise<RawCandidate[]> {
  if (!src.enabled) return [];
  const ua =
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36";
  const cutoffSec = Math.floor(Date.now() / 1000) - 24 * 3600;

  try {
    if (src.kind === "wscn") {
      const out: RawCandidate[] = [];
      for (const ch of ["a-stock-channel", "global-channel"]) {
        const controller = new AbortController();
        const timer = setTimeout(() => controller.abort(), 6000);
        const res = await fetch(
          `https://api-one-wscn.awtmt.com/apiv1/content/lives?channel=${ch}&limit=30`,
          { signal: controller.signal, headers: { "User-Agent": ua } }
        );
        clearTimeout(timer);
        if (!res.ok) continue;
        const json = (await res.json()) as {
          data?: {
            items?: {
              id?: number | string;
              display_time?: number;
              score?: number;
              title?: string;
              content_text?: string;
              uri?: string;
            }[];
          };
        };
        for (const it of json.data?.items ?? []) {
          const ts = Number(it.display_time || 0);
          if (!ts || ts < cutoffSec) continue;
          const title = cleanXmlText(it.title || "");
          const content = cleanXmlText(it.content_text || "");
          const text = content || title;
          if (!text) continue;
          const score = Number(it.score || 1);
          if (score < 2 && !FINANCE_HIGH_SIGNAL_RE.test(title + text)) continue;
          out.push({
            uid: makeUid(`wscn:${it.id || title || text.slice(0, 40)}`),
            category: src.category,
            title: title || text.slice(0, 42),
            sourceName: src.name,
            url: it.uri || "https://wallstreetcn.com/live/a-stock",
            publishedAt: formatFriendlyTime(new Date(ts * 1000)),
            summary: text.slice(0, 420),
            weight: score >= 2 ? 10 : 9,
          });
          if (out.length >= 6) break;
        }
      }
      return out.slice(0, 6);
    }

    if (src.kind === "ths") {
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), 6000);
      const res = await fetch(
        "https://news.10jqka.com.cn/tapp/news/push/stock/?page=1&tag=&track=website&pagesize=30",
        { signal: controller.signal, headers: { "User-Agent": ua } }
      );
      clearTimeout(timer);
      if (!res.ok) return [];
      const json = (await res.json()) as {
        data?: {
          list?: {
            id?: string | number;
            ctime?: string | number;
            title?: string;
            digest?: string;
            import?: string | number;
            url?: string;
            tags?: { name?: string }[];
          }[];
        };
      };
      const out: RawCandidate[] = [];
      for (const it of json.data?.list ?? []) {
        const ts = Number(it.ctime || 0);
        if (!ts || ts < cutoffSec) continue;
        const title = cleanXmlText(it.title || "");
        const digest = cleanXmlText(it.digest || "");
        const text = digest || title;
        if (!text) continue;
        const imp = String(it.import || "0") !== "0";
        if (!imp && !FINANCE_HIGH_SIGNAL_RE.test(title + text)) continue;
        const tagNames = (it.tags ?? []).map((t) => t.name).filter(Boolean);
        const tagPrefix = tagNames.length > 0 ? `[关联:${tagNames.slice(0, 3).join("/")}] ` : "";
        out.push({
          uid: makeUid(`ths:${it.id || title}`),
          category: src.category,
          title: title || text.slice(0, 42),
          sourceName: src.name,
          url: it.url || "https://news.10jqka.com.cn/",
          publishedAt: formatFriendlyTime(new Date(ts * 1000)),
          summary: `${tagPrefix}${text}`.slice(0, 420),
          weight: imp ? 10 : 9,
        });
        if (out.length >= 5) break;
      }
      return out;
    }

    if (src.kind === "jyg") {
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), 6000);
      const res = await fetch("https://www.jiuyangongshe.com/", {
        signal: controller.signal,
        headers: { "User-Agent": ua },
      });
      clearTimeout(timer);
      if (!res.ok) return [];
      const html = await res.text();
      const matches = Array.from(html.matchAll(/title:"([^"\\]{8,90})"/g)).map((m) =>
        cleanXmlText(m[1])
      );
      const skipWords = ["站规", "清朗", "招聘", "工分指南", "官方合集", "长韭杯", "免责声明", "使用协议"];
      const unique: string[] = [];
      for (const t of matches) {
        if (!t || skipWords.some((w) => t.includes(w))) continue;
        if (!unique.includes(t)) unique.push(t);
        if (unique.length >= 12) break;
      }
      if (unique.length === 0) return [];
      const today = getTodayDateStr();
      return [
        {
          uid: makeUid(`jyg:${today}:${unique.slice(0, 5).join("|")}`),
          category: src.category,
          title: `韭研公社今日社区热议题材风向（Top ${unique.length} 热帖）`,
          sourceName: src.name,
          url: "https://www.jiuyangongshe.com/",
          publishedAt: `${today} ${getNowTimeStr()}`,
          summary: unique.map((t, i) => `${i + 1}) ${t}`).join("；").slice(0, 520),
          weight: 9,
        },
      ];
    }
  } catch {
    return [];
  }
  return [];
}

// ---- 2. External RSS / Atom / YouTube / GitHub Trending ----

async function fetchRssCandidates(
  src: RssSourceCfg,
  maxAgeDays: number
): Promise<RawCandidate[]> {
  if (!src.enabled || !src.url) return [];
  const isYouTube = src.url.includes("youtube.com/feeds");
  const effectiveMaxAge = isYouTube ? Math.max(maxAgeDays, 14) : maxAgeDays;

  try {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 7000);
    const res = await fetch(src.url, {
      signal: controller.signal,
      headers: { "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) life-os/0.3" },
    });
    clearTimeout(timer);
    if (!res.ok) return [];
    const xml = await res.text();

    const items: RawCandidate[] = [];
    // Cap 3 per RSS feed so 15 feeds give a rich, diverse candidate pool
    const rssBlocks = xml.match(/<item[\s>][\s\S]*?<\/item>/gi) ?? [];
    for (const blk of rssBlocks.slice(0, 4)) {
      const title = extractXmlTag(blk, "title");
      const link = extractXmlTag(blk, "link") || extractXmlTag(blk, "guid");
      const pubRaw = extractXmlTag(blk, "pubDate") || extractXmlTag(blk, "dc:date");
      const pubInfo = parsePubDateInfo(pubRaw);
      if (pubInfo.ageDays !== null && pubInfo.ageDays > effectiveMaxAge) continue;

      const desc =
        extractXmlTag(blk, "content:encoded", title) ||
        extractXmlTag(blk, "description", title);
      if (!title) continue;
      items.push({
        uid: makeUid(link || `${src.id}:${title}`),
        category: src.category,
        title,
        sourceName: src.name,
        url: link,
        publishedAt: pubInfo.display,
        summary: desc.slice(0, 520),
        weight: src.weight,
      });
      if (items.length >= 3) break;
    }

    if (items.length === 0) {
      const atomBlocks = xml.match(/<entry[\s>][\s\S]*?<\/entry>/gi) ?? [];
      for (const blk of atomBlocks.slice(0, 4)) {
        const title = extractXmlTag(blk, "title");
        const hrefMatch = blk.match(/<link[^>]*href=["']([^"']+)["']/i);
        const link = hrefMatch ? decodeHtmlEntities(hrefMatch[1]) : extractXmlTag(blk, "id");
        const pubRaw = extractXmlTag(blk, "published") || extractXmlTag(blk, "updated");
        const pubInfo = parsePubDateInfo(pubRaw);
        if (pubInfo.ageDays !== null && pubInfo.ageDays > effectiveMaxAge) continue;

        const mediaDesc = extractXmlTag(blk, "media:description", title);
        const content = extractXmlTag(blk, "content", title);
        const summary = extractXmlTag(blk, "summary", title);
        const bestText = [mediaDesc, content, summary].sort((a, b) => b.length - a.length)[0] || "";
        if (!title) continue;
        items.push({
          uid: makeUid(link || `${src.id}:${title}`),
          category: src.category,
          title,
          sourceName: src.name,
          url: link,
          publishedAt: pubInfo.display,
          summary: bestText.slice(0, 520),
          weight: src.weight,
        });
        if (items.length >= 2) break;
      }
    }

    return items;
  } catch {
    return [];
  }
}

// ---- 3. Local Repo Intelligence (Strictly Filtered by Freshness Hours) ----

function formatMarkdownSectionForSummary(lines: string[]): string {
  const out: string[] = [];
  for (const raw of lines) {
    const t = raw.trim();
    if (!t || /^\|[\s:-]+\|/.test(t)) continue;
    if (t.startsWith("|") && t.endsWith("|")) {
      const cells = t
        .slice(1, -1)
        .split("|")
        .map((c) => c.replace(/\*\*/g, "").replace(/`/g, "").trim())
        .filter(Boolean);
      if (cells[0] === "品种" || cells[0] === "级别" || cells[0] === "序号") continue;
      out.push(cells.join(" · "));
    } else {
      out.push(t.replace(/^[-*>]\s*/, "").replace(/\*\*/g, "").replace(/`/g, ""));
    }
    if (out.join("；").length > 480) break;
  }
  return out.join("；").slice(0, 500);
}

function collectLocalCandidates(
  src: LocalSourceCfg,
  freshnessHours: number
): RawCandidate[] {
  if (!src.enabled || !src.dir) return [];
  const baseDir = path.join(REPO_ROOT, src.dir);
  if (!fs.existsSync(baseDir)) return [];

  const cutoffMs = Date.now() - freshnessHours * 3600 * 1000;
  const mdFiles: { abs: string; rel: string; mtime: number }[] = [];

  function walk(dir: string) {
    for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
      const full = path.join(dir, entry.name);
      if (entry.isDirectory()) walk(full);
      else if (entry.isFile() && entry.name.endsWith(".md") && entry.name !== "README.md") {
        const mtime = fs.statSync(full).mtimeMs;
        // Enforce strict timeliness: ignore stale local files older than freshnessHours!
        if (mtime >= cutoffMs) {
          mdFiles.push({
            abs: full,
            rel: path.relative(REPO_ROOT, full),
            mtime,
          });
        }
      }
    }
  }
  walk(baseDir);
  mdFiles.sort((a, b) => b.mtime - a.mtime);

  const candidates: RawCandidate[] = [];
  for (const file of mdFiles.slice(0, 2)) {
    const raw = fs.readFileSync(file.abs, "utf-8");
    const lines = raw.split(/\r?\n/);
    const docTitle =
      lines.find((l) => l.trim().startsWith("# "))?.replace(/^#\s*/, "").trim() ||
      path.basename(file.rel, ".md");
    const pubDisplay = formatFriendlyTime(new Date(file.mtime));

    let secHeading = "";
    let secLines: string[] = [];
    const sections: { heading: string; lines: string[] }[] = [];

    for (const l of lines) {
      if (l.trim().startsWith("## ")) {
        if (secHeading && secLines.length > 0) {
          sections.push({ heading: secHeading, lines: secLines });
        }
        secHeading = l.trim().replace(/^##\s*/, "");
        secLines = [];
      } else if (secHeading) {
        secLines.push(l);
      }
    }
    if (secHeading && secLines.length > 0) {
      sections.push({ heading: secHeading, lines: secLines });
    }

    if (sections.length > 0) {
      for (const sec of sections.slice(0, 2)) {
        const summary = formatMarkdownSectionForSummary(sec.lines);
        if (!summary) continue;
        candidates.push({
          uid: makeUid(`${file.rel}#${sec.heading}`),
          category: src.category,
          title: `${docTitle.slice(0, 18)} · ${sec.heading}`,
          sourceName: src.name,
          url: file.rel,
          publishedAt: pubDisplay,
          summary,
          weight: 10,
        });
      }
    } else {
      const summary = formatMarkdownSectionForSummary(
        lines.filter((l) => !l.trim().startsWith("#"))
      );
      if (summary) {
        candidates.push({
          uid: makeUid(file.rel),
          category: src.category,
          title: docTitle,
          sourceName: src.name,
          url: file.rel,
          publishedAt: pubDisplay,
          summary,
          weight: 9,
        });
      }
    }
  }

  return candidates;
}

// ---- 4. Multi-Provider LLM Synthesis (Codex / AGY / DeepSeek) ----

function buildSynthesisPrompt(
  candidates: RawCandidate[],
  maxItems: number,
  focusTopics: string[]
): string {
  return `【系统硬约束：严禁调用任何工具、严禁读文件、严禁联网搜索或执行命令！仅基于下方提供的候选 JSON 文本直接推理并立刻返回结果！】

你是个人操作系统 life-os 的高信噪比情报分析师。请从下方最新实时候选池中，筛选并深度提炼出最具行动价值的最多 ${maxItems} 条情报。

【用户核心关注领域】
${focusTopics.map((t, i) => `${i + 1}. ${t}`).join("\n")}

【严格筛选与总结纪律】
1. 跨源均衡配额（极其重要）：候选池包含 4 个板块——「投资实时催化」、「X 热帖 & AI 前沿」、「GitHub 热门开源」、「YouTube 深度视频」。凡是有候选的板块都必须精选代表性条目覆盖（建议：投资催化 2~3 条、X 热帖与 AI 前沿 3 条、GitHub 热门开源 2~3 条、YouTube 深度视频 1~2 条），严禁单一信源霸榜！
2. 强时效与去水文：剔除琐碎日常小插件、纯营销广告、无实质信息量的水帖。
3. 全部输出地道简体中文（保留关键技术/开源库/股票专有名词）：
   - title：翻译或重写为一眼看懂重点的精炼中文标题（不超过 34 字）。
   - whatHappened：具体陈述发生了什么核心事实、项目解决了什么痛点、或具体行情/题材催化数据（45~110 字，严禁复读标题，严禁包含任何 HTML 标签）。
   - whyRelevant：针对该条具体内容，一针见血指出它与用户的 Agent 开发、前端/自动化工程提效、或 A 股短线主线风控有什么具体关联（严禁写万金油套话！每条必须具体且言之有物）。
   - suggestedAction：给出具体可执行的下一步建议（如：“盘前核对相关概念股竞价强度，必要时转入投资收集箱”、“值得转入学习 Inbox，抽 20 分钟克隆跑通 Demo”、“了解趋势即可，阅后点忽略”）。

请仅输出合法的 JSON 对象（不要加 \`\`\`json 围栏，不要任何额外寒暄），格式如下：
{
  "items": [
    {
      "uid": "必须精确等于原候选的 uid",
      "category": "投资实时催化 | X 热帖 & AI 前沿 | GitHub 热门开源 | YouTube 深度视频",
      "title": "精炼中文标题",
      "whatHappened": "...",
      "whyRelevant": "...",
      "suggestedAction": "..."
    }
  ]
}

【最新候选信息池】
${JSON.stringify(
  candidates.slice(0, 26).map((c) => ({
    uid: c.uid,
    category: c.category,
    source: c.sourceName,
    publishedAt: c.publishedAt,
    title: c.title,
    summary: c.summary.slice(0, 260),
  })),
  null,
  2
)}`;
}

function parseSynthesizedJson(rawText: string, maxItems: number): SynthesizedItem[] | null {
  const cleaned = rawText
    .trim()
    .replace(/^```(?:json)?\s*/i, "")
    .replace(/\s*```$/i, "")
    .trim();

  const firstBrace = cleaned.indexOf("{");
  const lastBrace = cleaned.lastIndexOf("}");
  if (firstBrace === -1 || lastBrace === -1 || lastBrace <= firstBrace) return null;

  try {
    const parsed = JSON.parse(cleaned.slice(firstBrace, lastBrace + 1)) as {
      items?: SynthesizedItem[];
    };
    if (!Array.isArray(parsed.items) || parsed.items.length === 0) return null;
    return parsed.items
      .filter((it) => it && it.uid && it.title && it.whatHappened)
      .slice(0, maxItems);
  } catch {
    return null;
  }
}

async function synthesizeWithDeepSeek(
  candidates: RawCandidate[],
  maxItems: number,
  focusTopics: string[]
): Promise<SynthesizedItem[]> {
  const env = loadEnvVars();
  if (!env.DEEPSEEK_API_KEY) {
    throw new Error("尚未配置 DEEPSEEK_API_KEY，请点击右上角钥匙按钮配置或先切换至 Codex / AGY");
  }
  const baseUrl = env.DEEPSEEK_BASE_URL.replace(/\/+$/, "");
  const prompt = buildSynthesisPrompt(candidates, maxItems, focusTopics);

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), 45000);
  try {
    const res = await fetch(`${baseUrl}/chat/completions`, {
      method: "POST",
      signal: controller.signal,
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${env.DEEPSEEK_API_KEY}`,
      },
      body: JSON.stringify({
        model: env.DEEPSEEK_MODEL,
        temperature: 0.2,
        response_format: { type: "json_object" },
        messages: [{ role: "user", content: prompt }],
      }),
    });
    if (!res.ok) {
      const errBody = await res.text().catch(() => "");
      throw new Error(`DeepSeek API 请求失败 (${res.status}): ${errBody.slice(0, 160)}`);
    }
    const json = (await res.json()) as {
      choices?: { message?: { content?: string } }[];
    };
    const content = json.choices?.[0]?.message?.content || "";
    const parsed = parseSynthesizedJson(content, maxItems);
    if (!parsed) throw new Error("DeepSeek 返回的内容未能解析为有效 JSON");
    return parsed;
  } finally {
    clearTimeout(timer);
  }
}

async function synthesizeWithCodex(
  candidates: RawCandidate[],
  maxItems: number,
  focusTopics: string[]
): Promise<SynthesizedItem[] | null> {
  const codexBin = findBinary("codex");
  if (!codexBin || candidates.length === 0) return null;

  const prompt = buildSynthesisPrompt(candidates, maxItems, focusTopics);
  const outFile = path.join(os.tmpdir(), `lifeos-digest-codex-${Date.now()}.json`);

  return new Promise((resolve) => {
    const child = spawn(
      codexBin,
      [
        "exec",
        "--skip-git-repo-check",
        "--sandbox",
        "read-only",
        "--output-last-message",
        outFile,
        "-",
      ],
      {
        cwd: os.tmpdir(),
        stdio: ["pipe", "pipe", "pipe"],
      }
    );

    let stdout = "";
    const timer = setTimeout(() => {
      child.kill("SIGTERM");
      resolve(null);
    }, 90000);

    child.stdout.on("data", (chunk: Buffer) => {
      stdout += chunk.toString("utf-8");
    });
    child.on("error", () => {
      clearTimeout(timer);
      resolve(null);
    });
    child.on("close", () => {
      clearTimeout(timer);
      let raw = "";
      if (fs.existsSync(outFile)) {
        raw = fs.readFileSync(outFile, "utf-8");
        fs.unlinkSync(outFile);
      } else {
        raw = stdout;
      }
      resolve(parseSynthesizedJson(raw, maxItems));
    });

    child.stdin.write(prompt);
    child.stdin.end();
  });
}

async function synthesizeWithAgy(
  candidates: RawCandidate[],
  maxItems: number,
  focusTopics: string[]
): Promise<SynthesizedItem[] | null> {
  const agyBin = findBinary("agy");
  if (!agyBin || candidates.length === 0) return null;

  const prompt = buildSynthesisPrompt(candidates, maxItems, focusTopics);

  return new Promise((resolve) => {
    const child = spawn(
      agyBin,
      ["--disable-slash-commands", "--effort", "low", "-p", prompt],
      {
        cwd: os.tmpdir(),
        stdio: ["ignore", "pipe", "pipe"],
      }
    );

    let stdout = "";
    const timer = setTimeout(() => {
      child.kill("SIGTERM");
      resolve(null);
    }, 120000);

    child.stdout.on("data", (chunk: Buffer) => {
      stdout += chunk.toString("utf-8");
    });
    child.on("error", () => {
      clearTimeout(timer);
      resolve(null);
    });
    child.on("close", () => {
      clearTimeout(timer);
      resolve(parseSynthesizedJson(stdout, maxItems));
    });
  });
}

function buildBalancedRuleFallback(
  candidates: RawCandidate[],
  maxItems: number
): SynthesizedItem[] {
  const buckets = new Map<string, RawCandidate[]>();
  for (const c of candidates) {
    const arr = buckets.get(c.category) ?? [];
    arr.push(c);
    buckets.set(c.category, arr);
  }

  const picked: RawCandidate[] = [];
  const keys = Array.from(buckets.keys());
  let idx = 0;
  while (picked.length < maxItems && keys.length > 0) {
    let addedAny = false;
    for (const k of keys) {
      const list = buckets.get(k)!;
      if (idx < list.length && picked.length < maxItems) {
        picked.push(list[idx]);
        addedAny = true;
      }
    }
    if (!addedAny) break;
    idx += 1;
  }

  return picked.map((c) => ({
    uid: c.uid,
    category: c.category,
    title: c.title,
    whatHappened: (c.summary || c.title).slice(0, 180),
    whyRelevant: `来自「${c.sourceName}」的最新实时信号（离线回退态）。`,
    suggestedAction: c.category.includes("投资")
      ? "对照盘前预案核查，必要时转入投资收集箱。"
      : "快速扫读，高价值项目转入学习 Inbox。",
  }));
}

function writeDigestMarkdown(
  date: string,
  items: Omit<DigestItem, "status" | "routedPath" | "createdAt">[],
  mode: DigestRunMeta["mode"]
): string {
  fs.mkdirSync(DIGEST_MD_DIR, { recursive: true });
  const relPath = path.join("daily-life", "digest", `${date}.md`);
  const absPath = path.join(REPO_ROOT, relPath);

  const modeLabel =
    mode === "codex"
      ? "Codex 大模型深度去噪"
      : mode === "agy"
        ? "AGY (Antigravity) 大模型深度去噪"
        : mode === "deepseek"
          ? "DeepSeek API 深度去噪"
          : "离线均衡规则回退";

  const lines: string[] = [
    `# ${date} 信号简报（Signal Digest）`,
    "",
    `> 生成时间：${date} ${getNowTimeStr()} ｜ 引擎：${modeLabel} ｜ 精选条目：${items.length} 条`,
    "",
  ];

  const byCategory = new Map<string, typeof items>();
  for (const item of items) {
    const arr = byCategory.get(item.category) ?? [];
    arr.push(item);
    byCategory.set(item.category, arr);
  }

  for (const [cat, list] of byCategory) {
    lines.push(`## ${cat}`, "");
    list.forEach((it, idx) => {
      const linkPart = it.url
        ? it.url.startsWith("http")
          ? `[原文链接](${it.url})`
          : `\`${it.url}\``
        : it.sourceName;
      const timePart = it.publishedAt ? ` · ${it.publishedAt}` : "";
      lines.push(`### ${idx + 1}. ${it.title}（${it.sourceName}${timePart} · ${linkPart}）`);
      lines.push(`- **发生了什么**：${it.whatHappened}`);
      lines.push(`- **为什么与我相关**：${it.whyRelevant}`);
      lines.push(`- **建议行动**：${it.suggestedAction}`);
      lines.push("");
    });
  }

  fs.writeFileSync(absPath, lines.join("\n"), "utf-8");
  return relPath;
}

export async function generateDailyDigest(
  targetDate?: string,
  providerOverride?: DigestProvider
): Promise<DigestPayload> {
  const date = targetDate || getTodayDateStr();
  const cfg = parseDigestConfig();
  const provider = providerOverride || getSelectedDigestProvider();
  if (providerOverride) {
    setSelectedDigestProvider(providerOverride);
  }

  // 1. Gather live finance (<=24h) + fresh local (<=48h) + external RSS/GitHub/YouTube/X in parallel
  const [liveFinanceLists, rssLists] = await Promise.all([
    Promise.all(cfg.liveFinanceSources.map((s) => fetchLiveFinanceCandidates(s))),
    Promise.all(cfg.rssSources.map((s) => fetchRssCandidates(s, cfg.rssMaxAgeDays))),
  ]);
  const localLists = cfg.localSources.map((s) =>
    collectLocalCandidates(s, cfg.localFreshnessHours)
  );

  // Interleave categories (round-robin) so the top 26 candidates represent all 4 pillars evenly
  const byCat = new Map<string, RawCandidate[]>();
  for (const c of [...liveFinanceLists.flat(), ...localLists.flat(), ...rssLists.flat()]) {
    if (isDigestUidProcessedBefore(c.uid, date)) continue;
    const list = byCat.get(c.category) ?? [];
    if (!list.some((x) => x.uid === c.uid)) list.push(c);
    byCat.set(c.category, list);
  }
  const candidates: RawCandidate[] = [];
  const catKeys = Array.from(byCat.keys());
  let round = 0;
  while (candidates.length < 32 && catKeys.length > 0) {
    let added = false;
    for (const k of catKeys) {
      const list = byCat.get(k)!;
      if (round < list.length) {
        candidates.push(list[round]);
        added = true;
      }
    }
    if (!added) break;
    round += 1;
  }

  // 2. Run selected provider strictly
  let mode: DigestRunMeta["mode"] = "rule_fallback";
  let picked: SynthesizedItem[] | null = null;

  if (provider === "deepseek") {
    picked = await synthesizeWithDeepSeek(candidates, cfg.maxItems, cfg.focusTopics);
    mode = "deepseek";
  } else if (provider === "agy") {
    picked = await synthesizeWithAgy(candidates, cfg.maxItems, cfg.focusTopics);
    if (picked) mode = "agy";
  } else {
    picked = await synthesizeWithCodex(candidates, cfg.maxItems, cfg.focusTopics);
    if (picked) mode = "codex";
  }

  if (!picked) {
    picked = buildBalancedRuleFallback(candidates, cfg.maxItems);
    mode = "rule_fallback";
  }

  const byUid = new Map(candidates.map((c) => [c.uid, c]));
  const finalItems: Omit<DigestItem, "status" | "routedPath" | "createdAt">[] = picked.map(
    (p) => {
      const orig = byUid.get(p.uid);
      return {
        uid: p.uid,
        date,
        category: p.category || orig?.category || "综合信号",
        title: cleanXmlText(p.title),
        sourceName: orig?.sourceName || "Signal Source",
        url: orig?.url || "",
        publishedAt: orig?.publishedAt || "",
        whatHappened: cleanXmlText(p.whatHappened),
        whyRelevant: cleanXmlText(p.whyRelevant),
        suggestedAction: cleanXmlText(p.suggestedAction),
      };
    }
  );

  const mdRelPath = writeDigestMarkdown(date, finalItems, mode);
  const liveCount = liveFinanceLists.flat().length;
  const localCount = localLists.flat().length;
  const rssCount = rssLists.flat().length;
  const engineName =
    mode === "codex"
      ? "Codex"
      : mode === "agy"
        ? "AGY"
        : mode === "deepseek"
          ? `DeepSeek (${loadEnvVars().DEEPSEEK_MODEL})`
          : "离线规则引擎";

  const notes = `${engineName} 已从 ${candidates.length} 条高时效候选（实时财经 ${liveCount} + 48h本地 ${localCount} + X/GitHub/YouTube ${rssCount}）深度去噪精选 ${finalItems.length} 条`;

  const runMeta: DigestRunMeta = {
    date,
    generatedAt: new Date().toISOString(),
    mode,
    fetchedCandidates: candidates.length,
    selectedCount: finalItems.length,
    markdownPath: mdRelPath,
    notes,
  };

  replaceUnreadDigestForDate(date, finalItems, runMeta);
  return buildDigestPayload(date);
}

function detectFocusProtection(): { protected: boolean; reason: string | null } {
  const active = getActiveFocusSession();
  if (active && active.roi === "S") {
    return {
      protected: true,
      reason: `正在专注执行 ROI:S 时间块「${active.blockTitle}」，信号简报已自动静音折叠`,
    };
  }

  const todayStr = getTodayDateStr();
  const log = parseDailyLog(todayStr);
  if (!log.exists) return { protected: false, reason: null };

  const nowHHMM = getNowTimeStr();
  for (const blk of log.blocks) {
    if (
      blk.roi === "S" &&
      blk.score === null &&
      blk.start &&
      blk.end &&
      nowHHMM >= blk.start &&
      nowHHMM <= blk.end
    ) {
      return {
        protected: true,
        reason: `当前处于今日 ROI:S 计划窗口（${blk.start}-${blk.end} ${blk.title}），简报默认折叠防分心`,
      };
    }
  }

  return { protected: false, reason: null };
}

export function actOnDigestItem(
  uid: string,
  action: "ignore" | "route_investing" | "route_learning" | "restore"
): DigestItem | null {
  if (action === "ignore") {
    return updateDigestItemStatus(uid, "ignored", null);
  }
  if (action === "restore") {
    return updateDigestItemStatus(uid, "unread", null);
  }

  const dates = listDigestDates();
  let target: DigestItem | undefined;
  for (const d of dates) {
    target = getDigestItemsByDate(d).find((i) => i.uid === uid);
    if (target) break;
  }
  if (!target) return null;

  const sourceDoc = `daily-life/digest/${target.date}.md`;

  if (action === "route_investing") {
    const collectorRel = path.join("investing", "收集箱.md");
    const collectorAbs = path.join(REPO_ROOT, collectorRel);
    const linkStr = target.url ? `（${target.url}）` : "";
    const entry = `\n- [${target.date}] **${target.title}**${linkStr}：${target.whatHappened} ｜ 建议：${target.suggestedAction}（source: ${sourceDoc}）`;
    fs.appendFileSync(collectorAbs, entry + "\n", "utf-8");
    return updateDigestItemStatus(uid, "routed_investing", collectorRel);
  }

  const inboxDir = path.join(REPO_ROOT, "learning", "inbox");
  fs.mkdirSync(inboxDir, { recursive: true });
  const fileName = `${target.date}-digest-${target.uid.slice(0, 6)}.md`;
  const relPath = path.join("learning", "inbox", fileName);
  const absPath = path.join(REPO_ROOT, relPath);

  const md = [
    `# ${target.title}`,
    "",
    `> 捕获日期：${target.date}`,
    `> 来源信源：${target.sourceName}${target.url ? ` (${target.url})` : ""}`,
    `> source: ${sourceDoc}`,
    "",
    "## 核心信号",
    `- **发生了什么**：${target.whatHappened}`,
    `- **与我相关**：${target.whyRelevant}`,
    `- **待验证/微单元行动**：${target.suggestedAction}`,
    "",
  ].join("\n");

  fs.writeFileSync(absPath, md, "utf-8");
  return updateDigestItemStatus(uid, "routed_learning", relPath);
}

export function buildDigestPayload(date?: string): DigestPayload {
  const cfg = parseDigestConfig();
  const env = loadEnvVars();
  const today = getTodayDateStr();
  const allDates = listDigestDates();
  const activeDate = date || allDates[0] || today;
  const focus = detectFocusProtection();

  const sources: DigestSourceSummary[] = [
    ...cfg.liveFinanceSources.map((s) => ({
      id: s.id,
      name: s.name,
      category: s.category,
      kind: "live_finance" as const,
      target: `24h 实时直连 (${s.kind})`,
      enabled: s.enabled,
    })),
    ...cfg.localSources.map((s) => ({
      id: s.id,
      name: s.name,
      category: s.category,
      kind: "local" as const,
      target: `${s.dir} (≤${cfg.localFreshnessHours}h)`,
      enabled: s.enabled,
    })),
    ...cfg.rssSources.map((s) => ({
      id: s.id,
      name: s.name,
      category: s.category,
      kind: "rss" as const,
      target: s.url,
      enabled: s.enabled,
    })),
  ];

  const key = env.DEEPSEEK_API_KEY;
  const maskedKey = key
    ? key.length > 8
      ? `${key.slice(0, 4)}****${key.slice(-4)}`
      : "****"
    : "";

  return {
    date: activeDate,
    availableDigestDates: allDates.includes(today) ? allDates : [today, ...allDates],
    maxItems: cfg.maxItems,
    selectedProvider: getSelectedDigestProvider(),
    providers: getProviderOptions(),
    deepseekConfig: {
      baseUrl: env.DEEPSEEK_BASE_URL,
      model: env.DEEPSEEK_MODEL,
      hasKey: Boolean(key),
      maskedKey,
    },
    isFocusProtected: focus.protected,
    focusProtectReason: focus.reason,
    lastRun: getDigestRunMeta(activeDate),
    items: getDigestItemsByDate(activeDate),
    sources,
  };
}
