import fs from "node:fs";
import path from "node:path";
import { db } from "./db.js";
import { REPO_ROOT } from "./paths.js";
import type {
  KnowledgeDomain,
  KnowledgeIndexStats,
  KnowledgeSearchHit,
  KnowledgeSearchPayload,
} from "../shared/types.js";

type IndexedDomain = Exclude<KnowledgeDomain, "all">;

const DOMAIN_DIRS: IndexedDomain[] = [
  "investing",
  "daily-life",
  "learning",
  "reading",
  "work",
  "fitness",
  "life",
  "docs",
];

const IGNORED_DIR_NAMES = new Set([
  "node_modules",
  "dist",
  "__pycache__",
  "dashboard",
]);

const MAX_FILE_BYTES = 2 * 1024 * 1024;
const SOFT_SPLIT_CHARS = 1400;
const HARD_SPLIT_CHARS = 2600;

// Initialize derived FTS5 knowledge index tables in life-os.db
db.exec(`
  CREATE TABLE IF NOT EXISTS kb_files (
    rel_path TEXT PRIMARY KEY,
    domain TEXT NOT NULL,
    doc_title TEXT NOT NULL,
    mtime_ms INTEGER NOT NULL,
    size_bytes INTEGER NOT NULL,
    chunk_count INTEGER NOT NULL DEFAULT 0,
    indexed_at TEXT NOT NULL
  );

  CREATE TABLE IF NOT EXISTS kb_chunks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    rel_path TEXT NOT NULL,
    domain TEXT NOT NULL,
    chunk_index INTEGER NOT NULL,
    doc_title TEXT NOT NULL,
    heading_path TEXT NOT NULL,
    start_line INTEGER NOT NULL,
    end_line INTEGER NOT NULL,
    content TEXT NOT NULL
  );

  CREATE INDEX IF NOT EXISTS idx_kb_chunks_rel_path ON kb_chunks(rel_path);
  CREATE INDEX IF NOT EXISTS idx_kb_chunks_domain ON kb_chunks(domain);

  CREATE VIRTUAL TABLE IF NOT EXISTS kb_chunks_fts USING fts5(
    title_tokens,
    heading_tokens,
    path_tokens,
    body_tokens,
    tokenize = 'unicode61'
  );
`);

let lastSyncedAt: string | null = null;

/**
 * Hybrid CJK + ASCII tokenizer for SQLite FTS5 unicode61:
 * - ASCII alphanumeric words are preserved lowercase (e.g., "v4", "z06", "a3", "sqlite").
 * - CJK runs emit adjacent bigrams in exact positional order so 2-char words ("抱团", "低吸")
 *   and multi-char phrase queries ("高位 位抱 抱团") hit the inverted index with BM25 ranking.
 * - Distinct single CJK chars are appended at the end so 1-char queries ("冰") also match.
 */
export function tokenizeForIndex(text: string): string {
  if (!text) return "";
  const lower = text.toLowerCase();
  const primary: string[] = [];
  const singleCjk = new Set<string>();

  const matches = lower.matchAll(/[\p{Script=Han}]+|[a-z0-9]+/gu);
  for (const m of matches) {
    const seg = m[0];
    if (!seg) continue;
    if (/^[a-z0-9]+$/.test(seg)) {
      primary.push(seg);
    } else if (seg.length === 1) {
      primary.push(seg);
    } else {
      for (let i = 0; i < seg.length - 1; i++) {
        primary.push(seg.slice(i, i + 2));
      }
      for (const ch of seg) {
        singleCjk.add(ch);
      }
    }
  }

  if (singleCjk.size > 0) {
    return `${primary.join(" ")} ${Array.from(singleCjk).join(" ")}`.trim();
  }
  return primary.join(" ");
}

export interface CompiledFtsQuery {
  strictExpr: string;
  relaxedExpr: string | null;
  highlightTerms: string[];
}

export function buildFtsMatchQuery(rawQuery: string): CompiledFtsQuery | null {
  const cleaned = rawQuery.trim();
  if (!cleaned) return null;

  const groups = cleaned.toLowerCase().split(/\s+/).filter(Boolean);
  const clauses: string[] = [];
  const highlightSet = new Set<string>();

  for (const group of groups) {
    highlightSet.add(group);
    const matches = group.matchAll(/[\p{Script=Han}]+|[a-z0-9]+/gu);
    for (const m of matches) {
      const seg = m[0];
      if (!seg) continue;
      highlightSet.add(seg);

      if (/^[a-z0-9]+$/.test(seg)) {
        // Prefix match for >=2 char ASCII terms, exact for 1-char
        clauses.push(seg.length >= 2 ? `${seg}*` : `"${seg}"`);
      } else if (seg.length === 1) {
        clauses.push(`"${seg}"`);
      } else if (seg.length === 2) {
        clauses.push(`"${seg}"`);
      } else {
        const bigrams: string[] = [];
        for (let i = 0; i < seg.length - 1; i++) {
          const bg = seg.slice(i, i + 2);
          bigrams.push(bg);
        }
        clauses.push(`"${bigrams.join(" ")}"`);
      }
    }
  }

  if (clauses.length === 0) return null;

  const strictExpr = clauses.join(" AND ");
  const relaxedExpr = clauses.length >= 2 ? clauses.join(" OR ") : null;
  const highlightTerms = Array.from(highlightSet).sort((a, b) => b.length - a.length);

  return { strictExpr, relaxedExpr, highlightTerms };
}

export interface MarkdownChunkDraft {
  headingPath: string;
  startLine: number;
  endLine: number;
  content: string;
}

function cleanMarkdownHeading(raw: string): string {
  return raw
    .replace(/\s+#+\s*$/, "")
    .replace(/\[([^\]]+)\]\([^)]+\)/g, "$1")
    .replace(/[*_`~]/g, "")
    .trim();
}

export function parseAndChunkMarkdown(
  rawContent: string,
  fallbackTitle: string
): { docTitle: string; chunks: MarkdownChunkDraft[] } {
  const normalized = rawContent.replace(/\r\n/g, "\n");
  const lines = normalized.split("\n");

  let lineCursor = 0;
  let frontmatterTitle = "";

  // Skip YAML frontmatter if present at line 1
  if (lines[0]?.trim() === "---") {
    for (let i = 1; i < Math.min(lines.length, 60); i++) {
      const trimmed = lines[i].trim();
      if (trimmed === "---" || trimmed === "...") {
        lineCursor = i + 1;
        break;
      }
      const titleMatch = trimmed.match(/^title\s*:\s*["']?(.+?)["']?$/i);
      if (titleMatch) {
        frontmatterTitle = titleMatch[1].trim();
      }
    }
  }

  // First pass for document title (first H1 outside code fence)
  let docTitle = frontmatterTitle || fallbackTitle;
  {
    let fenceChar = "";
    let fenceLen = 0;
    for (let i = lineCursor; i < lines.length; i++) {
      const line = lines[i];
      const fenceMatch = line.match(/^\s*(`{3,}|~{3,})/);
      if (fenceMatch) {
        const ch = fenceMatch[1][0];
        const len = fenceMatch[1].length;
        if (!fenceChar) {
          fenceChar = ch;
          fenceLen = len;
        } else if (ch === fenceChar && len >= fenceLen) {
          fenceChar = "";
          fenceLen = 0;
        }
        continue;
      }
      if (!fenceChar) {
        const h1 = line.match(/^#\s+(.+?)\s*$/);
        if (h1) {
          const cleaned = cleanMarkdownHeading(h1[1]);
          if (cleaned) {
            docTitle = cleaned;
            break;
          }
        }
      }
    }
  }

  const chunks: MarkdownChunkDraft[] = [];
  const headings: (string | null)[] = [null, null, null, null, null, null];

  let fenceChar = "";
  let fenceLen = 0;

  let currentLines: string[] = [];
  let currentStartLine = lineCursor + 1;
  let currentChars = 0;
  let currentHeadingLevel = 0;
  let currentHeadingPath = docTitle;

  function currentBreadcrumb(): string {
    const active = headings.filter((h): h is string => Boolean(h));
    return active.length > 0 ? active.join(" > ") : docTitle;
  }

  function flushChunk(endLine: number, nextHeadingLevel?: number) {
    if (currentLines.length === 0) return;

    // Trim leading/trailing blank lines while adjusting exact line numbers
    let firstIdx = 0;
    while (firstIdx < currentLines.length && currentLines[firstIdx].trim() === "") {
      firstIdx++;
    }
    let lastIdx = currentLines.length - 1;
    while (lastIdx >= firstIdx && currentLines[lastIdx].trim() === "") {
      lastIdx--;
    }

    if (firstIdx > lastIdx) {
      currentLines = [];
      currentChars = 0;
      return;
    }

    const slice = currentLines.slice(firstIdx, lastIdx + 1);
    const isSingleHeadingOnly =
      slice.length === 1 && /^#{1,6}\s+/.test(slice[0].trim());

    // Skip pure container parent heading when immediately followed by a deeper subheading
    if (
      isSingleHeadingOnly &&
      nextHeadingLevel !== undefined &&
      currentHeadingLevel > 0 &&
      nextHeadingLevel > currentHeadingLevel
    ) {
      currentLines = [];
      currentChars = 0;
      return;
    }

    const adjStart = currentStartLine + firstIdx;
    const adjEnd = Math.max(adjStart, endLine - (currentLines.length - 1 - lastIdx));
    const content = slice.join("\n").trim();

    if (content) {
      chunks.push({
        headingPath: currentHeadingPath,
        startLine: adjStart,
        endLine: adjEnd,
        content,
      });
    }

    currentLines = [];
    currentChars = 0;
  }

  for (let i = lineCursor; i < lines.length; i++) {
    const line = lines[i];
    const lineNo = i + 1;

    const fenceMatch = line.match(/^\s*(`{3,}|~{3,})/);
    if (fenceMatch) {
      const ch = fenceMatch[1][0];
      const len = fenceMatch[1].length;
      if (!fenceChar) {
        fenceChar = ch;
        fenceLen = len;
      } else if (ch === fenceChar && len >= fenceLen) {
        fenceChar = "";
        fenceLen = 0;
      }
      currentLines.push(line);
      currentChars += line.length + 1;
      continue;
    }

    if (!fenceChar) {
      const headingMatch = line.match(/^(#{1,6})\s+(.+?)\s*$/);
      if (headingMatch) {
        const level = headingMatch[1].length;
        const text = cleanMarkdownHeading(headingMatch[2]);
        flushChunk(lineNo - 1, level);

        headings[level - 1] = text || null;
        for (let k = level; k < 6; k++) {
          headings[k] = null;
        }
        currentHeadingLevel = level;
        currentHeadingPath = currentBreadcrumb();
        currentStartLine = lineNo;
        currentLines = [line];
        currentChars = line.length + 1;
        continue;
      }

      // Soft split long sections on paragraph boundaries outside code fences
      if (
        (currentChars >= SOFT_SPLIT_CHARS && line.trim() === "") ||
        currentChars >= HARD_SPLIT_CHARS
      ) {
        if (line.trim() === "") {
          flushChunk(lineNo - 1);
          currentStartLine = lineNo + 1;
          continue;
        } else {
          flushChunk(lineNo - 1);
          currentStartLine = lineNo;
        }
      }
    }

    if (currentLines.length === 0) {
      currentStartLine = lineNo;
    }
    currentLines.push(line);
    currentChars += line.length + 1;
  }

  flushChunk(lines.length);

  return { docTitle, chunks };
}

function resolveDomainFromRelPath(relPath: string): IndexedDomain | null {
  const parts = relPath.split("/");
  if (parts.length === 1) {
    return relPath.endsWith(".md") ? "root" : null;
  }
  const top = parts[0] as IndexedDomain;
  if (DOMAIN_DIRS.includes(top)) {
    return top;
  }
  return null;
}

function collectRepoMarkdownFiles(): { absPath: string; relPath: string; domain: IndexedDomain }[] {
  const results: { absPath: string; relPath: string; domain: IndexedDomain }[] = [];

  // Root-level Markdown files
  const rootEntries = fs.readdirSync(REPO_ROOT, { withFileTypes: true });
  for (const entry of rootEntries) {
    if (entry.isFile() && !entry.name.startsWith(".") && entry.name.endsWith(".md")) {
      results.push({
        absPath: path.join(REPO_ROOT, entry.name),
        relPath: entry.name,
        domain: "root",
      });
    }
  }

  function walkDir(dirAbs: string, domain: IndexedDomain) {
    let entries: fs.Dirent[];
    try {
      entries = fs.readdirSync(dirAbs, { withFileTypes: true });
    } catch {
      return;
    }
    for (const entry of entries) {
      if (entry.name.startsWith(".")) continue;
      if (IGNORED_DIR_NAMES.has(entry.name)) continue;
      const fullPath = path.join(dirAbs, entry.name);
      if (entry.isDirectory()) {
        walkDir(fullPath, domain);
      } else if (entry.isFile() && entry.name.endsWith(".md")) {
        const relPath = path.relative(REPO_ROOT, fullPath).split(path.sep).join("/");
        results.push({ absPath: fullPath, relPath, domain });
      }
    }
  }

  for (const domain of DOMAIN_DIRS) {
    const domainAbs = path.join(REPO_ROOT, domain);
    if (fs.existsSync(domainAbs)) {
      walkDir(domainAbs, domain);
    }
  }

  return results;
}

function removeFileFromIndex(relPath: string) {
  const chunkIds = db
    .prepare("SELECT id FROM kb_chunks WHERE rel_path = ?")
    .all(relPath) as { id: number }[];

  if (chunkIds.length > 0) {
    const delFtsStmt = db.prepare("DELETE FROM kb_chunks_fts WHERE rowid = ?");
    for (const row of chunkIds) {
      delFtsStmt.run(row.id);
    }
    db.prepare("DELETE FROM kb_chunks WHERE rel_path = ?").run(relPath);
  }
  db.prepare("DELETE FROM kb_files WHERE rel_path = ?").run(relPath);
}

function indexSingleMarkdownFile(
  absPath: string,
  relPath: string,
  domain: IndexedDomain,
  stat?: fs.Stats
): boolean {
  let fileStat = stat;
  if (!fileStat) {
    try {
      fileStat = fs.statSync(absPath);
    } catch {
      removeFileFromIndex(relPath);
      return true;
    }
  }

  if (!fileStat.isFile() || fileStat.size > MAX_FILE_BYTES) {
    return false;
  }

  const mtimeMs = Math.trunc(fileStat.mtimeMs);
  const existing = db
    .prepare("SELECT mtime_ms, size_bytes FROM kb_files WHERE rel_path = ?")
    .get(relPath) as { mtime_ms: number; size_bytes: number } | undefined;

  if (existing && existing.mtime_ms === mtimeMs && existing.size_bytes === fileStat.size) {
    return false;
  }

  const raw = fs.readFileSync(absPath, "utf-8");
  const fallbackTitle = path.basename(relPath, ".md");
  const { docTitle, chunks } = parseAndChunkMarkdown(raw, fallbackTitle);

  removeFileFromIndex(relPath);

  const insertChunkStmt = db.prepare(
    `INSERT INTO kb_chunks
      (rel_path, domain, chunk_index, doc_title, heading_path, start_line, end_line, content)
     VALUES (?, ?, ?, ?, ?, ?, ?, ?)`
  );
  const insertFtsStmt = db.prepare(
    `INSERT INTO kb_chunks_fts
      (rowid, title_tokens, heading_tokens, path_tokens, body_tokens)
     VALUES (?, ?, ?, ?, ?)`
  );

  const titleTokens = tokenizeForIndex(docTitle);
  const pathTokens = tokenizeForIndex(relPath);

  for (let idx = 0; idx < chunks.length; idx++) {
    const chunk = chunks[idx];
    const info = insertChunkStmt.run(
      relPath,
      domain,
      idx,
      docTitle,
      chunk.headingPath,
      chunk.startLine,
      chunk.endLine,
      chunk.content
    );
    const rowId = Number(info.lastInsertRowid);
    insertFtsStmt.run(
      rowId,
      titleTokens,
      tokenizeForIndex(chunk.headingPath),
      pathTokens,
      tokenizeForIndex(chunk.content)
    );
  }

  db.prepare(
    `INSERT INTO kb_files (rel_path, domain, doc_title, mtime_ms, size_bytes, chunk_count, indexed_at)
     VALUES (?, ?, ?, ?, ?, ?, ?)`
  ).run(relPath, domain, docTitle, mtimeMs, fileStat.size, chunks.length, new Date().toISOString());

  return true;
}

/**
 * Incrementally syncs all Markdown files across life-os domains into SQLite FTS5.
 * Uses mtime + byte size caching so warm startups take only a few milliseconds.
 */
export function syncKnowledgeIndex(options?: { forceRebuild?: boolean }): {
  scanned: number;
  updated: number;
  removed: number;
  tookMs: number;
} {
  const t0 = performance.now();

  if (options?.forceRebuild) {
    db.exec(`
      DELETE FROM kb_chunks_fts;
      DELETE FROM kb_chunks;
      DELETE FROM kb_files;
    `);
  }

  const diskFiles = collectRepoMarkdownFiles();
  const seenPaths = new Set<string>();
  let updated = 0;

  db.exec("BEGIN");
  try {
    for (const f of diskFiles) {
      seenPaths.add(f.relPath);
      let st: fs.Stats;
      try {
        st = fs.statSync(f.absPath);
      } catch {
        continue;
      }
      if (indexSingleMarkdownFile(f.absPath, f.relPath, f.domain, st)) {
        updated++;
      }
    }

    const indexedRows = db
      .prepare("SELECT rel_path FROM kb_files")
      .all() as { rel_path: string }[];

    let removed = 0;
    for (const row of indexedRows) {
      if (!seenPaths.has(row.rel_path)) {
        removeFileFromIndex(row.rel_path);
        removed++;
      }
    }

    db.exec("COMMIT");
    lastSyncedAt = new Date().toISOString();

    return {
      scanned: diskFiles.length,
      updated,
      removed,
      tookMs: Number((performance.now() - t0).toFixed(1)),
    };
  } catch (err) {
    db.exec("ROLLBACK");
    throw err;
  }
}

/**
 * Syncs a single changed or deleted Markdown path reported by chokidar.
 */
export function syncSingleMarkdownPath(absOrRelPath: string): boolean {
  const absPath = path.isAbsolute(absOrRelPath)
    ? absOrRelPath
    : path.join(REPO_ROOT, absOrRelPath);
  const relPath = path.relative(REPO_ROOT, absPath).split(path.sep).join("/");
  if (!relPath.endsWith(".md") || relPath.startsWith("..")) return false;

  const domain = resolveDomainFromRelPath(relPath);
  if (!domain) return false;

  db.exec("BEGIN");
  try {
    const changed = indexSingleMarkdownFile(absPath, relPath, domain);
    db.exec("COMMIT");
    if (changed) {
      lastSyncedAt = new Date().toISOString();
    }
    return changed;
  } catch (err) {
    db.exec("ROLLBACK");
    throw err;
  }
}

export function getKnowledgeIndexStats(): KnowledgeIndexStats {
  const totals = db
    .prepare(
      `SELECT
         COUNT(*) AS total_files,
         COALESCE(SUM(chunk_count), 0) AS total_chunks,
         MAX(indexed_at) AS latest_indexed_at
       FROM kb_files`
    )
    .get() as {
    total_files: number;
    total_chunks: number;
    latest_indexed_at: string | null;
  };

  const byDomainRows = db
    .prepare(
      `SELECT domain, COUNT(*) AS files, COALESCE(SUM(chunk_count), 0) AS chunks
       FROM kb_files
       GROUP BY domain
       ORDER BY chunks DESC`
    )
    .all() as { domain: string; files: number; chunks: number }[];

  return {
    totalFiles: totals.total_files,
    totalChunks: totals.total_chunks,
    byDomain: byDomainRows,
    lastSyncedAt: lastSyncedAt || totals.latest_indexed_at,
  };
}

function extractSnippet(content: string, terms: string[], maxLen = 190): string {
  const flat = content
    .replace(/^#{1,6}\s+[^\n]+\n?/, "")
    .replace(/\s+/g, " ")
    .trim();
  const source = flat || content.replace(/\s+/g, " ").trim();
  if (source.length <= maxLen) return source;

  const lower = source.toLowerCase();
  let bestIdx = -1;
  for (const term of terms) {
    if (!term) continue;
    const idx = lower.indexOf(term.toLowerCase());
    if (idx !== -1) {
      bestIdx = idx;
      break;
    }
  }

  if (bestIdx === -1) {
    return `${source.slice(0, maxLen)}…`;
  }

  const lead = Math.floor(maxLen * 0.32);
  const start = Math.max(0, bestIdx - lead);
  const end = Math.min(source.length, start + maxLen);
  const prefix = start > 0 ? "…" : "";
  const suffix = end < source.length ? "…" : "";
  return `${prefix}${source.slice(start, end).trim()}${suffix}`;
}

interface RawSearchRow {
  id: number;
  rel_path: string;
  domain: IndexedDomain;
  doc_title: string;
  heading_path: string;
  start_line: number;
  end_line: number;
  content: string;
  raw_rank: number;
}

function executeFtsQuery(
  matchExpr: string,
  domain: KnowledgeDomain,
  limit: number
): { rows: RawSearchRow[]; total: number } {
  const hasDomain = domain !== "all";

  const countSql = hasDomain
    ? `SELECT COUNT(*) AS cnt
       FROM kb_chunks_fts
       JOIN kb_chunks c ON c.id = kb_chunks_fts.rowid
       WHERE kb_chunks_fts MATCH ? AND c.domain = ?`
    : `SELECT COUNT(*) AS cnt
       FROM kb_chunks_fts
       WHERE kb_chunks_fts MATCH ?`;

  const countRow = (
    hasDomain
      ? db.prepare(countSql).get(matchExpr, domain)
      : db.prepare(countSql).get(matchExpr)
  ) as { cnt: number };

  const querySql = hasDomain
    ? `SELECT
         c.id,
         c.rel_path,
         c.domain,
         c.doc_title,
         c.heading_path,
         c.start_line,
         c.end_line,
         c.content,
         bm25(kb_chunks_fts, 1.5, 3.5, 1.5, 6.0) AS raw_rank
       FROM kb_chunks_fts
       JOIN kb_chunks c ON c.id = kb_chunks_fts.rowid
       WHERE kb_chunks_fts MATCH ? AND c.domain = ?
       ORDER BY raw_rank ASC
       LIMIT ?`
    : `SELECT
         c.id,
         c.rel_path,
         c.domain,
         c.doc_title,
         c.heading_path,
         c.start_line,
         c.end_line,
         c.content,
         bm25(kb_chunks_fts, 1.5, 3.5, 1.5, 6.0) AS raw_rank
       FROM kb_chunks_fts
       JOIN kb_chunks c ON c.id = kb_chunks_fts.rowid
       WHERE kb_chunks_fts MATCH ?
       ORDER BY raw_rank ASC
       LIMIT ?`;

  const rows = (
    hasDomain
      ? db.prepare(querySql).all(matchExpr, domain, limit)
      : db.prepare(querySql).all(matchExpr, limit)
  ) as unknown as RawSearchRow[];

  return { rows, total: countRow.cnt };
}

export function searchKnowledgeBase(params: {
  query: string;
  domain?: KnowledgeDomain;
  limit?: number;
}): KnowledgeSearchPayload {
  const t0 = performance.now();
  const domain: KnowledgeDomain = params.domain || "all";
  const limit = Math.min(Math.max(params.limit ?? 15, 1), 50);

  // Lazy bootstrap if db has never been populated yet
  const statsBefore = getKnowledgeIndexStats();
  if (statsBefore.totalFiles === 0) {
    syncKnowledgeIndex();
  }

  const compiled = buildFtsMatchQuery(params.query);
  if (!compiled) {
    return {
      query: params.query,
      domain,
      tookMs: Number((performance.now() - t0).toFixed(1)),
      totalHits: 0,
      hits: [],
      stats: getKnowledgeIndexStats(),
    };
  }

  let { rows, total } = executeFtsQuery(compiled.strictExpr, domain, limit);

  // Fallback to OR query when multi-term strict AND returns 0 results
  if (rows.length === 0 && compiled.relaxedExpr) {
    const fallback = executeFtsQuery(compiled.relaxedExpr, domain, limit);
    rows = fallback.rows;
    total = fallback.total;
  }

  const hits: KnowledgeSearchHit[] = rows.map((r) => ({
    chunkId: r.id,
    relPath: r.rel_path,
    domain: r.domain,
    docTitle: r.doc_title,
    headingPath: r.heading_path,
    startLine: r.start_line,
    endLine: r.end_line,
    snippet: extractSnippet(r.content, compiled.highlightTerms),
    content: r.content,
    score: Number(Math.max(0.001, -r.raw_rank).toFixed(3)),
  }));

  return {
    query: params.query,
    domain,
    tookMs: Number((performance.now() - t0).toFixed(1)),
    totalHits: total,
    hits,
    stats: getKnowledgeIndexStats(),
  };
}

export function getWatchedKnowledgeDirs(): string[] {
  const dirs: string[] = [];
  for (const d of DOMAIN_DIRS) {
    const abs = path.join(REPO_ROOT, d);
    if (fs.existsSync(abs)) {
      dirs.push(abs);
    }
  }
  return dirs;
}
