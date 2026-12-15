import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { DASHBOARD_ROOT, DAILY_LIFE_DIR, REPO_ROOT } from "./paths.js";
import { getNowTimeStr, getTodayDateStr, parseDailyLog } from "./markdown.js";
import {
  getActiveFocusSession,
  getDigestItemsByDate,
  getDigestRunMeta,
  isDigestUidProcessedBefore,
  listDigestDates,
  replaceUnreadDigestForDate,
  updateDigestItemStatus,
} from "./db.js";
import type {
  DigestItem,
  DigestPayload,
  DigestRunMeta,
  DigestSourceSummary,
} from "../shared/types.js";

const CONFIG_YAML_PATH = path.join(DASHBOARD_ROOT, "config", "digest-sources.yaml");
const DOTENV_PATH = path.join(DASHBOARD_ROOT, ".env");
const DIGEST_MD_DIR = path.join(DAILY_LIFE_DIR, "digest");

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
  focusTopics: string[];
  localSources: LocalSourceCfg[];
  rssSources: RssSourceCfg[];
}

interface RawCandidate {
  uid: string;
  category: string;
  title: string;
  sourceName: string;
  url: string;
  summary: string;
  weight: number;
}

function loadEnvVars(): Record<string, string> {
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
  return {
    LLM_BASE_URL: process.env.LLM_BASE_URL || out.LLM_BASE_URL || "https://api.openai.com/v1",
    LLM_API_KEY: process.env.LLM_API_KEY || out.LLM_API_KEY || "",
    LLM_MODEL: process.env.LLM_MODEL || out.LLM_MODEL || "gpt-4o-mini",
  };
}

export function parseDigestConfig(): ParsedDigestConfig {
  const fallback: ParsedDigestConfig = {
    maxItems: 10,
    focusTopics: [],
    localSources: [],
    rssSources: [],
  };
  if (!fs.existsSync(CONFIG_YAML_PATH)) return fallback;

  const lines = fs.readFileSync(CONFIG_YAML_PATH, "utf-8").split(/\r?\n/);
  let section: "none" | "topics" | "local" | "rss" = "none";
  let currentObj: Record<string, string> | null = null;

  const flushObj = () => {
    if (!currentObj) return;
    if (section === "local" && currentObj.id) {
      fallback.localSources.push({
        id: currentObj.id,
        name: currentObj.name || currentObj.id,
        category: currentObj.category || "投资与催化",
        dir: currentObj.dir || "",
        enabled: currentObj.enabled !== "false",
      });
    } else if (section === "rss" && currentObj.id) {
      fallback.rssSources.push({
        id: currentObj.id,
        name: currentObj.name || currentObj.id,
        category: currentObj.category || "AI & Agent",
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
      fallback.maxItems = Math.max(1, Math.min(20, Number(maxMatch[1])));
      section = "none";
      continue;
    }

    if (trimmed === "focus_topics:") {
      flushObj();
      section = "topics";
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
      fallback.focusTopics.push(trimmed.slice(2).trim());
      continue;
    }

    if (section === "local" || section === "rss") {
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
  return fallback;
}

function makeUid(key: string): string {
  return crypto.createHash("sha1").update(key).digest("hex").slice(0, 16);
}

function stripHtml(html: string): string {
  return html
    .replace(/<!\[CDATA\[([\s\S]*?)\]\]>/g, "$1")
    .replace(/<[^>]+>/g, " ")
    .replace(/&amp;/g, "&")
    .replace(/&lt;/g, "<")
    .replace(/&gt;/g, ">")
    .replace(/&quot;/g, '"')
    .replace(/&#39;/g, "'")
    .replace(/\s+/g, " ")
    .trim();
}

function extractXmlTag(block: string, tag: string): string {
  const re = new RegExp(`<${tag}[^>]*>([\\s\\S]*?)<\\/${tag}>`, "i");
  const m = block.match(re);
  return m ? stripHtml(m[1]) : "";
}

async function fetchRssCandidates(src: RssSourceCfg): Promise<RawCandidate[]> {
  if (!src.enabled || !src.url) return [];
  try {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 5000);
    const res = await fetch(src.url, {
      signal: controller.signal,
      headers: { "User-Agent": "life-os-cockpit/0.1" },
    });
    clearTimeout(timer);
    if (!res.ok) return [];
    const xml = await res.text();

    const items: RawCandidate[] = [];
    // RSS <item>
    const rssBlocks = xml.match(/<item[\s>][\s\S]*?<\/item>/gi) ?? [];
    for (const blk of rssBlocks.slice(0, 6)) {
      const title = extractXmlTag(blk, "title");
      const link = extractXmlTag(blk, "link") || extractXmlTag(blk, "guid");
      const desc = extractXmlTag(blk, "description") || extractXmlTag(blk, "content:encoded");
      if (!title) continue;
      items.push({
        uid: makeUid(link || `${src.id}:${title}`),
        category: src.category,
        title,
        sourceName: src.name,
        url: link,
        summary: desc.slice(0, 320),
        weight: src.weight,
      });
    }

    // Atom <entry>
    if (items.length === 0) {
      const atomBlocks = xml.match(/<entry[\s>][\s\S]*?<\/entry>/gi) ?? [];
      for (const blk of atomBlocks.slice(0, 6)) {
        const title = extractXmlTag(blk, "title");
        const hrefMatch = blk.match(/<link[^>]*href=["']([^"']+)["']/i);
        const link = hrefMatch ? hrefMatch[1] : extractXmlTag(blk, "id");
        const summary = extractXmlTag(blk, "summary") || extractXmlTag(blk, "content");
        if (!title) continue;
        items.push({
          uid: makeUid(link || `${src.id}:${title}`),
          category: src.category,
          title,
          sourceName: src.name,
          url: link,
          summary: summary.slice(0, 320),
          weight: src.weight,
        });
      }
    }

    return items;
  } catch {
    return [];
  }
}

function collectLocalCandidates(src: LocalSourceCfg): RawCandidate[] {
  if (!src.enabled || !src.dir) return [];
  const baseDir = path.join(REPO_ROOT, src.dir);
  if (!fs.existsSync(baseDir)) return [];

  const mdFiles: { abs: string; rel: string; mtime: number }[] = [];
  function walk(dir: string) {
    for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
      const full = path.join(dir, entry.name);
      if (entry.isDirectory()) walk(full);
      else if (entry.isFile() && entry.name.endsWith(".md") && entry.name !== "README.md") {
        mdFiles.push({
          abs: full,
          rel: path.relative(REPO_ROOT, full),
          mtime: fs.statSync(full).mtimeMs,
        });
      }
    }
  }
  walk(baseDir);
  mdFiles.sort((a, b) => b.mtime - a.mtime);

  const candidates: RawCandidate[] = [];
  for (const file of mdFiles.slice(0, 3)) {
    const raw = fs.readFileSync(file.abs, "utf-8");
    const lines = raw.split(/\r?\n/);
    const docTitle =
      lines.find((l) => l.trim().startsWith("# "))?.replace(/^#\s*/, "").trim() ||
      path.basename(file.rel, ".md");

    // Split by ## headings so large overnight catalyst docs yield high-signal slices
    let secHeading = "";
    let secLines: string[] = [];
    const sections: { heading: string; text: string }[] = [];

    for (const l of lines) {
      if (l.trim().startsWith("## ")) {
        if (secHeading && secLines.length > 0) {
          sections.push({ heading: secHeading, text: secLines.join(" ").trim() });
        }
        secHeading = l.trim().replace(/^##\s*/, "");
        secLines = [];
      } else if (secHeading) {
        const clean = l.replace(/\|/g, " ").replace(/\*\*/g, "").trim();
        if (clean && !clean.startsWith(":---")) secLines.push(clean);
      }
    }
    if (secHeading && secLines.length > 0) {
      sections.push({ heading: secHeading, text: secLines.join(" ").trim() });
    }

    if (sections.length > 0) {
      for (const sec of sections.slice(0, 3)) {
        candidates.push({
          uid: makeUid(`${file.rel}#${sec.heading}`),
          category: src.category,
          title: `${docTitle.slice(0, 22)} · ${sec.heading}`,
          sourceName: src.name,
          url: file.rel,
          summary: sec.text.slice(0, 340),
          weight: 9,
        });
      }
    } else {
      const body = lines
        .filter((l) => l.trim() && !l.trim().startsWith("#"))
        .join(" ")
        .replace(/\*\*/g, "")
        .slice(0, 340);
      candidates.push({
        uid: makeUid(file.rel),
        category: src.category,
        title: docTitle,
        sourceName: src.name,
        url: file.rel,
        summary: body,
        weight: 8,
      });
    }
  }

  return candidates;
}

async function synthesizeWithLlm(
  candidates: RawCandidate[],
  maxItems: number,
  focusTopics: string[],
  env: Record<string, string>
): Promise<
  | {
      uid: string;
      category: string;
      title: string;
      whatHappened: string;
      whyRelevant: string;
      suggestedAction: string;
    }[]
  | null
> {
  if (!env.LLM_API_KEY || candidates.length === 0) return null;

  const baseUrl = env.LLM_BASE_URL.replace(/\/+$/, "");
  const prompt = `你是 life-os 的个人信号去噪代理。请从以下候选信息中挑选高信噪比、最具行动价值的最多 ${maxItems} 条情报。
用户的核心关注方向：
${focusTopics.map((t, i) => `${i + 1}. ${t}`).join("\n")}

严格输出 JSON 对象，格式为：
{
  "items": [
    {
      "uid": "原候选 uid",
      "category": "分类标签",
      "title": "精炼中文标题",
      "whatHappened": "一句话客观事实（发生了什么）",
      "whyRelevant": "一句话关联（为什么与我的投资/Agent开发/效率体系相关）",
      "suggestedAction": "明确建议（仅读即可 / 建议转入投资收集箱核查 / 建议转入学习Inbox实操）"
    }
  ]
}

候选池：
${JSON.stringify(
  candidates.map((c) => ({
    uid: c.uid,
    category: c.category,
    title: c.title,
    source: c.sourceName,
    summary: c.summary,
  })),
  null,
  2
)}`;

  try {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 25000);
    const res = await fetch(`${baseUrl}/chat/completions`, {
      method: "POST",
      signal: controller.signal,
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${env.LLM_API_KEY}`,
      },
      body: JSON.stringify({
        model: env.LLM_MODEL,
        temperature: 0.2,
        response_format: { type: "json_object" },
        messages: [{ role: "user", content: prompt }],
      }),
    });
    clearTimeout(timer);
    if (!res.ok) return null;
    const json = (await res.json()) as {
      choices?: { message?: { content?: string } }[];
    };
    const content = json.choices?.[0]?.message?.content;
    if (!content) return null;
    const parsed = JSON.parse(content) as {
      items?: {
        uid: string;
        category: string;
        title: string;
        whatHappened: string;
        whyRelevant: string;
        suggestedAction: string;
      }[];
    };
    if (!Array.isArray(parsed.items) || parsed.items.length === 0) return null;
    return parsed.items.slice(0, maxItems);
  } catch {
    return null;
  }
}

function buildRuleFallbackItems(
  candidates: RawCandidate[],
  maxItems: number
): {
  uid: string;
  category: string;
  title: string;
  whatHappened: string;
  whyRelevant: string;
  suggestedAction: string;
}[] {
  const sorted = [...candidates].sort((a, b) => b.weight - a.weight);
  return sorted.slice(0, maxItems).map((c) => {
    const isInv = c.category.includes("投资") || c.url.startsWith("investing/");
    const isAi = c.category.includes("AI") || /agent|llm|mcp|claude|gpt/i.test(c.title + c.summary);

    return {
      uid: c.uid,
      category: c.category,
      title: c.title,
      whatHappened: c.summary ? c.summary.slice(0, 160) : c.title,
      whyRelevant: isInv
        ? "直接关联盘前风控排雷、外围映射与主线题材持续性判断。"
        : isAi
          ? "涉及 Agent 工程架构与前沿自动化范式，可反哺工作流提效。"
          : "高热度技术/系统思考信号，有助于拓宽工程认知边界。",
      suggestedAction: isInv
        ? "盘前核对持仓与备选股池，高价值线索可一键转入「投资收集箱」。"
        : "若值得动手复现，一键转入「学习 Inbox」留待碎片微单元消化；否则阅后即焚。",
    };
  });
}

function writeDigestMarkdown(
  date: string,
  items: Omit<DigestItem, "status" | "routedPath" | "createdAt">[],
  mode: "llm" | "rule_fallback"
): string {
  fs.mkdirSync(DIGEST_MD_DIR, { recursive: true });
  const relPath = path.join("daily-life", "digest", `${date}.md`);
  const absPath = path.join(REPO_ROOT, relPath);

  const lines: string[] = [
    `# ${date} 信号简报（Signal Digest）`,
    "",
    `> 生成时间：${date} ${getNowTimeStr()} ｜ 模式：${
      mode === "llm" ? "LLM 深度去噪" : "本地高信噪比规则引擎"
    } ｜ 条目上限：${items.length} 条`,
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
      lines.push(`### ${idx + 1}. ${it.title}（${it.sourceName} · ${linkPart}）`);
      lines.push(`- **发生了什么**：${it.whatHappened}`);
      lines.push(`- **为什么与我相关**：${it.whyRelevant}`);
      lines.push(`- **建议行动**：${it.suggestedAction}`);
      lines.push("");
    });
  }

  fs.writeFileSync(absPath, lines.join("\n"), "utf-8");
  return relPath;
}

export async function generateDailyDigest(targetDate?: string): Promise<DigestPayload> {
  const date = targetDate || getTodayDateStr();
  const cfg = parseDigestConfig();
  const env = loadEnvVars();

  // 1. Gather local + RSS candidates in parallel
  const localLists = cfg.localSources.map((s) => collectLocalCandidates(s));
  const rssLists = await Promise.all(cfg.rssSources.map((s) => fetchRssCandidates(s)));

  const allRaw = [...localLists.flat(), ...rssLists.flat()];
  const dedupMap = new Map<string, RawCandidate>();
  for (const c of allRaw) {
    if (isDigestUidProcessedBefore(c.uid, date)) continue;
    if (!dedupMap.has(c.uid)) dedupMap.set(c.uid, c);
  }
  const candidates = Array.from(dedupMap.values());

  // 2. LLM denoise or graceful rule fallback
  const llmSelected = await synthesizeWithLlm(
    candidates,
    cfg.maxItems,
    cfg.focusTopics,
    env
  );
  const mode: "llm" | "rule_fallback" = llmSelected ? "llm" : "rule_fallback";
  const picked = llmSelected ?? buildRuleFallbackItems(candidates, cfg.maxItems);

  const byUid = new Map(candidates.map((c) => [c.uid, c]));
  const finalItems: Omit<DigestItem, "status" | "routedPath" | "createdAt">[] = picked.map(
    (p) => {
      const orig = byUid.get(p.uid);
      return {
        uid: p.uid,
        date,
        category: p.category || orig?.category || "综合信号",
        title: p.title,
        sourceName: orig?.sourceName || "Signal Source",
        url: orig?.url || "",
        whatHappened: p.whatHappened,
        whyRelevant: p.whyRelevant,
        suggestedAction: p.suggestedAction,
      };
    }
  );

  const mdRelPath = writeDigestMarkdown(date, finalItems, mode);
  const rssCount = rssLists.flat().length;
  const localCount = localLists.flat().length;
  const notes =
    mode === "llm"
      ? `LLM (${env.LLM_MODEL}) 已从 ${candidates.length} 条候选（本地 ${localCount} + RSS ${rssCount}）提炼 ${finalItems.length} 条`
      : env.LLM_API_KEY
        ? `LLM 接口暂不可达，已自动降级为规则引擎（本地 ${localCount} + RSS ${rssCount}）`
        : `未配置 LLM_API_KEY，使用本地规则引擎提炼（本地 ${localCount} + RSS ${rssCount}）`;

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

  // Locate item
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

  // route_learning -> learning/inbox/YYYY-MM-DD-<uid>.md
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
    ...cfg.localSources.map((s) => ({
      id: s.id,
      name: s.name,
      category: s.category,
      kind: "local" as const,
      target: s.dir,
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

  return {
    date: activeDate,
    availableDigestDates: allDates.includes(today) ? allDates : [today, ...allDates],
    maxItems: cfg.maxItems,
    llmConfigured: Boolean(env.LLM_API_KEY),
    llmModel: env.LLM_MODEL,
    isFocusProtected: focus.protected,
    focusProtectReason: focus.reason,
    lastRun: getDigestRunMeta(activeDate),
    items: getDigestItemsByDate(activeDate),
    sources,
  };
}
