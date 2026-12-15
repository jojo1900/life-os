import crypto from "node:crypto";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { spawn } from "node:child_process";
import { DASHBOARD_ROOT, DAILY_LIFE_DIR, REPO_ROOT } from "./paths.js";
import { getNowTimeStr, getTodayDateStr, parseDailyLog } from "./markdown.js";
import {
  db,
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

interface SynthesizedItem {
  uid: string;
  category: string;
  title: string;
  whatHappened: string;
  whyRelevant: string;
  suggestedAction: string;
}

function findCodexBinary(): string | null {
  const candidates = [
    path.join(os.homedir(), ".local", "bin", "codex"),
    "/opt/homebrew/bin/codex",
    "/usr/local/bin/codex",
  ];
  for (const p of candidates) {
    if (fs.existsSync(p)) return p;
  }
  return null;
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

/**
 * Properly clean XML/Atom/RSS text:
 * 1. Unwrap CDATA
 * 2. Decode XML entities FIRST (so `&lt;p&gt;` becomes `<p>`)
 * 3. Strip all `<script>`, `<style>`, and `<...>` HTML tags (including trailing partial tags)
 * 4. Decode any second-layer HTML entities and normalize whitespace
 */
export function cleanXmlText(raw: string, titleToDedupe?: string): string {
  let s = raw.replace(/<!\[CDATA\[([\s\S]*?)\]\]>/g, "$1");
  s = decodeHtmlEntities(s);
  s = s.replace(/<script[\s\S]*?<\/script>/gi, " ");
  s = s.replace(/<style[\s\S]*?<\/style>/gi, " ");
  s = s.replace(/<[^>]+>/g, " ");
  // Remove any dangling partial tag at end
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

async function fetchRssCandidates(src: RssSourceCfg): Promise<RawCandidate[]> {
  if (!src.enabled || !src.url) return [];
  try {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 6000);
    const res = await fetch(src.url, {
      signal: controller.signal,
      headers: { "User-Agent": "life-os-cockpit/0.2" },
    });
    clearTimeout(timer);
    if (!res.ok) return [];
    const xml = await res.text();

    const items: RawCandidate[] = [];
    // RSS 2.0 <item> (cap 4 per source so no single blog dominates)
    const rssBlocks = xml.match(/<item[\s>][\s\S]*?<\/item>/gi) ?? [];
    for (const blk of rssBlocks.slice(0, 4)) {
      const title = extractXmlTag(blk, "title");
      const link = extractXmlTag(blk, "link") || extractXmlTag(blk, "guid");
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
        summary: desc.slice(0, 520),
        weight: src.weight,
      });
    }

    // Atom <entry>
    if (items.length === 0) {
      const atomBlocks = xml.match(/<entry[\s>][\s\S]*?<\/entry>/gi) ?? [];
      for (const blk of atomBlocks.slice(0, 4)) {
        const title = extractXmlTag(blk, "title");
        const hrefMatch = blk.match(/<link[^>]*href=["']([^"']+)["']/i);
        const link = hrefMatch ? decodeHtmlEntities(hrefMatch[1]) : extractXmlTag(blk, "id");
        const content = extractXmlTag(blk, "content", title);
        const summary = extractXmlTag(blk, "summary", title);
        const bestText = content.length > summary.length ? content : summary;
        if (!title) continue;
        items.push({
          uid: makeUid(link || `${src.id}:${title}`),
          category: src.category,
          title,
          sourceName: src.name,
          url: link,
          summary: bestText.slice(0, 520),
          weight: src.weight,
        });
      }
    }

    return items;
  } catch {
    return [];
  }
}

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
      // Skip table header rows
      if (cells[0] === "品种" || cells[0] === "级别" || cells[0] === "序号") continue;
      out.push(cells.join(" · "));
    } else {
      out.push(t.replace(/^[-*>]\s*/, "").replace(/\*\*/g, "").replace(/`/g, ""));
    }
    if (out.join("；").length > 500) break;
  }
  return out.join("；").slice(0, 520);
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
  for (const file of mdFiles.slice(0, 2)) {
    const raw = fs.readFileSync(file.abs, "utf-8");
    const lines = raw.split(/\r?\n/);
    const docTitle =
      lines.find((l) => l.trim().startsWith("# "))?.replace(/^#\s*/, "").trim() ||
      path.basename(file.rel, ".md");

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
          summary,
          weight: 9,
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
          summary,
          weight: 8,
        });
      }
    }
  }

  return candidates;
}

function buildSynthesisPrompt(
  candidates: RawCandidate[],
  maxItems: number,
  focusTopics: string[]
): string {
  return `你是个人操作系统 life-os 的高信噪比情报分析师。请从下方候选信息池中，严格筛选并深度提炼出最具价值的最多 ${maxItems} 条情报。

【用户核心关注领域】
${focusTopics.map((t, i) => `${i + 1}. ${t}`).join("\n")}

【严格筛选与总结纪律】
1. 宁缺毋滥与去水文：直接剔除与上述三大方向无关的琐碎日常水文（例如某开源小工具的圣诞日历琐碎小更新、社交登录插件、纯公关套话等）。
2. 跨领域均衡：如果候选池同时包含「AI & Agent」、「投资与催化」、「工程与思考」，必须均衡覆盖，禁止单一博客霸榜。
3. 全部输出地道简体中文（保留关键技术或模型专有名词如 GPT-6.3 Astra、MCP、DeepSeek 等）：
   - title：翻译或重写为一眼看懂重点的精炼中文标题（不超过 32 字）。
   - whatHappened：具体陈述发生了什么核心事实、关键技术机制或关键行情/公告数据（45~100 字，严禁复读标题，严禁包含任何 HTML 标签）。
   - whyRelevant：针对该条具体内容，一针见血指出它与用户的哪个项目/交易风控/工程能力有什么真实关联（严禁写“涉及前沿范式可反哺提效”这类万金油套话！每条必须不同且具体）。
   - suggestedAction：给出具体可执行的下一步建议（例如：“早盘竞价重点核查相关异动股封单与排雷”、“值得转入学习 Inbox，抽 20 分钟微单元实测其工作流设计”、“了解结论即可，可直接点已读忽略”）。

请仅输出合法的 JSON 对象（不要包含 Markdown 代码块围栏 \`\`\`json），格式如下：
{
  "items": [
    {
      "uid": "必须精确匹配原候选的 uid",
      "category": "AI & Agent | 投资与催化 | 工程与思考",
      "title": "精炼中文标题",
      "whatHappened": "...",
      "whyRelevant": "...",
      "suggestedAction": "..."
    }
  ]
}

【候选信息池】
${JSON.stringify(
  candidates.map((c) => ({
    uid: c.uid,
    category: c.category,
    source: c.sourceName,
    title: c.title,
    summary: c.summary,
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

  // Extract outermost {...}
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

async function synthesizeWithHttpLlm(
  candidates: RawCandidate[],
  maxItems: number,
  focusTopics: string[],
  env: Record<string, string>
): Promise<SynthesizedItem[] | null> {
  if (!env.LLM_API_KEY || candidates.length === 0) return null;
  const baseUrl = env.LLM_BASE_URL.replace(/\/+$/, "");
  const prompt = buildSynthesisPrompt(candidates, maxItems, focusTopics);

  try {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 35000);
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
    return content ? parseSynthesizedJson(content, maxItems) : null;
  } catch {
    return null;
  }
}

async function synthesizeWithCodexCli(
  candidates: RawCandidate[],
  maxItems: number,
  focusTopics: string[]
): Promise<SynthesizedItem[] | null> {
  const codexBin = findCodexBinary();
  if (!codexBin || candidates.length === 0) return null;

  const prompt = buildSynthesisPrompt(candidates, maxItems, focusTopics);
  const outFile = path.join(os.tmpdir(), `lifeos-digest-${Date.now()}.json`);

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
    }, 75000);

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

/**
 * Balanced round-robin fallback across categories when offline and no LLM/CLI is reachable.
 */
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

  return picked.map((c) => {
    const cleanFact = (c.summary || c.title).slice(0, 180);
    return {
      uid: c.uid,
      category: c.category,
      title: c.title,
      whatHappened: cleanFact,
      whyRelevant: `来自「${c.sourceName}」的最新原始信号（当前处于离线兜底模式，建议连接 LLM 获取深度关联解读）。`,
      suggestedAction:
        c.category.includes("投资")
          ? "对照当日盘前预案核查，必要时转入投资收集箱。"
          : "快速扫读摘要，高价值线索转入学习 Inbox，其余直接忽略。",
    };
  });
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
    mode === "llm"
      ? "OpenAI-Compatible LLM 深度去噪"
      : mode === "codex_cli"
        ? "Codex 大模型深度去噪"
        : "离线均衡规则回退";

  const lines: string[] = [
    `# ${date} 信号简报（Signal Digest）`,
    "",
    `> 生成时间：${date} ${getNowTimeStr()} ｜ 模式：${modeLabel} ｜ 精选条目：${items.length} 条`,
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

  // Interleave sources so candidate pool is well-balanced across categories
  const allRaw = [...localLists.flat(), ...rssLists.flat()];
  const dedupMap = new Map<string, RawCandidate>();
  for (const c of allRaw) {
    if (isDigestUidProcessedBefore(c.uid, date)) continue;
    if (!dedupMap.has(c.uid)) dedupMap.set(c.uid, c);
  }
  const candidates = Array.from(dedupMap.values());

  // 2. Three-tier synthesis: .env HTTP LLM -> Local Codex CLI LLM -> Balanced Rule Fallback
  let mode: DigestRunMeta["mode"] = "rule_fallback";
  let picked = await synthesizeWithHttpLlm(candidates, cfg.maxItems, cfg.focusTopics, env);
  if (picked) {
    mode = "llm";
  } else {
    picked = await synthesizeWithCodexCli(candidates, cfg.maxItems, cfg.focusTopics);
    if (picked) {
      mode = "codex_cli";
    } else {
      picked = buildBalancedRuleFallback(candidates, cfg.maxItems);
    }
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
        whatHappened: cleanXmlText(p.whatHappened),
        whyRelevant: cleanXmlText(p.whyRelevant),
        suggestedAction: cleanXmlText(p.suggestedAction),
      };
    }
  );

  const mdRelPath = writeDigestMarkdown(date, finalItems, mode);
  const rssCount = rssLists.flat().length;
  const localCount = localLists.flat().length;
  const notes =
    mode === "llm"
      ? `LLM (${env.LLM_MODEL}) 已从 ${candidates.length} 条候选（本地 ${localCount} + RSS ${rssCount}）深度去噪精选 ${finalItems.length} 条`
      : mode === "codex_cli"
        ? `Codex 大模型已从 ${candidates.length} 条候选（本地 ${localCount} + RSS ${rssCount}）深度去噪翻译并精选 ${finalItems.length} 条`
        : `离线回退模式：已从 ${candidates.length} 条候选（本地 ${localCount} + RSS ${rssCount}）均衡抽取 ${finalItems.length} 条`;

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
  const codexBin = findCodexBinary();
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

  // Unused import guard for db if needed later
  void db;

  return {
    date: activeDate,
    availableDigestDates: allDates.includes(today) ? allDates : [today, ...allDates],
    maxItems: cfg.maxItems,
    llmConfigured: Boolean(env.LLM_API_KEY || codexBin),
    llmModel: env.LLM_API_KEY ? env.LLM_MODEL : codexBin ? "Codex CLI" : "离线规则",
    isFocusProtected: focus.protected,
    focusProtectReason: focus.reason,
    lastRun: getDigestRunMeta(activeDate),
    items: getDigestItemsByDate(activeDate),
    sources,
  };
}
