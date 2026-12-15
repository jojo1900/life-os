import fs from "node:fs";
import path from "node:path";
import { execSync } from "node:child_process";
import { DAILY_LOGS_DIR, DAILY_TEMPLATE_PATH, REPO_ROOT, getDailyLogPath } from "./paths.js";
import type {
  CoreBlock,
  DailyLog,
  EveningReview,
  FocusItem,
  RoiLevel,
  STierSlipAlert,
  StreamEntry,
} from "../shared/types.js";

const WEEKDAYS = ["周日", "周一", "周二", "周三", "周四", "周五", "周六"];

export function getTodayDateStr(): string {
  const now = new Date();
  const y = now.getFullYear();
  const m = String(now.getMonth() + 1).padStart(2, "0");
  const d = String(now.getDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

export function getNowTimeStr(): string {
  const now = new Date();
  return `${String(now.getHours()).padStart(2, "0")}:${String(now.getMinutes()).padStart(2, "0")}`;
}

export function getIsoWeek(dateStr: string): string {
  const [y, m, d] = dateStr.split("-").map(Number);
  const dt = new Date(Date.UTC(y, m - 1, d));
  const dayNum = dt.getUTCDay() || 7;
  dt.setUTCDate(dt.getUTCDate() + 4 - dayNum);
  const yearStart = new Date(Date.UTC(dt.getUTCFullYear(), 0, 1));
  const weekNo = Math.ceil(((dt.getTime() - yearStart.getTime()) / 86400000 + 1) / 7);
  return `${dt.getUTCFullYear()}-W${String(weekNo).padStart(2, "0")}`;
}

export function getWeekday(dateStr: string): string {
  const [y, m, d] = dateStr.split("-").map(Number);
  return WEEKDAYS[new Date(y, m - 1, d).getDay()] ?? "";
}

function parseTimeToMinutes(hhmm: string): number {
  const [h, m] = hhmm.split(":").map(Number);
  if (Number.isNaN(h) || Number.isNaN(m)) return 0;
  return h * 60 + m;
}

function parseSteps(raw: string): string[] {
  if (!raw.trim()) return [];
  const parts = raw
    .split(/\s*(?=\d+[)）.]\s*)/)
    .map((s) => s.replace(/^\d+[)）.]\s*/, "").trim())
    .filter(Boolean);
  return parts.length > 0 ? parts : [raw.trim()];
}

function isFileGitClean(relPath: string): boolean {
  try {
    const out = execSync(`git status --porcelain -- "${relPath}"`, {
      cwd: REPO_ROOT,
      encoding: "utf-8",
      stdio: ["ignore", "pipe", "ignore"],
    });
    return out.trim().length === 0;
  } catch {
    return false;
  }
}

export function listAvailableDates(): string[] {
  if (!fs.existsSync(DAILY_LOGS_DIR)) return [];
  const dates: string[] = [];

  function walk(dir: string) {
    for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
      const full = path.join(dir, entry.name);
      if (entry.isDirectory()) {
        walk(full);
      } else if (entry.isFile() && /^\d{4}-\d{2}-\d{2}\.md$/.test(entry.name)) {
        dates.push(entry.name.replace(/\.md$/, ""));
      }
    }
  }

  walk(DAILY_LOGS_DIR);
  return dates.sort((a, b) => b.localeCompare(a));
}

export function parseDailyLog(date: string): DailyLog {
  const { abs, rel } = getDailyLogPath(date);
  const weekday = getWeekday(date);
  const week = getIsoWeek(date);

  const emptyReview: EveningReview = {
    output: "",
    attribution: "",
    leverage: "",
    tomorrowTop1: "",
  };

  if (!fs.existsSync(abs)) {
    return {
      date,
      weekday,
      week,
      filePath: rel,
      exists: false,
      focusItems: [],
      blocks: [],
      stream: [],
      review: emptyReview,
      ritualStatus: {
        planned: false,
        blocksScored: false,
        reviewed: false,
        gitClean: false,
      },
    };
  }

  const raw = fs.readFileSync(abs, "utf-8");
  const lines = raw.split(/\r?\n/);

  let section: "none" | "focus" | "blocks" | "stream" | "review" = "none";
  const focusItems: FocusItem[] = [];
  const blocks: CoreBlock[] = [];
  const stream: StreamEntry[] = [];
  const review: EveningReview = { ...emptyReview };

  let currentBlock: CoreBlock | null = null;
  let parsedWeekday = weekday;
  let parsedWeek = week;

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    const trimmed = line.trim();

    if (i === 0 && trimmed.startsWith("# ")) {
      const hm = trimmed.match(/\((周[一二三四五六日])\s*\|\s*(\d{4}-W\d{2})\)/);
      if (hm) {
        parsedWeekday = hm[1];
        parsedWeek = hm[2];
      }
      continue;
    }

    if (trimmed.startsWith("## ")) {
      if (currentBlock) {
        blocks.push(currentBlock);
        currentBlock = null;
      }
      if (trimmed.includes("今日重点")) section = "focus";
      else if (trimmed.includes("今日核心时间块")) section = "blocks";
      else if (trimmed.includes("间隙时间流")) section = "stream";
      else if (trimmed.includes("晚间复盘")) section = "review";
      else section = "none";
      continue;
    }

    if (section === "focus") {
      const m = line.match(/^\s*-\s*\[( |x|X)\]\s*(.*)$/);
      if (m) {
        const text = m[2].trim();
        if (text && !/^\d+\.\s*$/.test(text)) {
          focusItems.push({
            index: focusItems.length,
            text,
            done: m[1].toLowerCase() === "x",
            line: i,
          });
        }
      }
    } else if (section === "blocks") {
      if (trimmed.startsWith("### ")) {
        if (currentBlock) blocks.push(currentBlock);
        const header = trimmed.slice(4).trim();
        const timeMatch = header.match(/^(\d{2}:\d{2})-(\d{2}:\d{2})\s*\|\s*(.*)$/);
        const start = timeMatch ? timeMatch[1] : "";
        const end = timeMatch ? timeMatch[2] : "";
        let rest = timeMatch ? timeMatch[3] : header;

        const roiMatch = rest.match(/`ROI:([SABC])`/i);
        const roi = (roiMatch ? roiMatch[1].toUpperCase() : "B") as RoiLevel;

        const scoreMatch = rest.match(/`评分:(\d+|-)\/10`/);
        let score: number | null = null;
        if (scoreMatch && scoreMatch[1] !== "-") {
          score = Number(scoreMatch[1]);
        }

        const title = rest
          .replace(/`ROI:[SABC]`/gi, "")
          .replace(/`评分:(?:\d+|-)\/10`/g, "")
          .trim();

        const durationMinutes =
          start && end ? Math.max(0, parseTimeToMinutes(end) - parseTimeToMinutes(start)) : 0;

        currentBlock = {
          index: blocks.length,
          start,
          end,
          durationMinutes,
          title,
          roi,
          score,
          expected: "",
          steps: [],
          stepsRaw: "",
          actual: "",
          leverage: "",
          headerLine: i,
        };
      } else if (currentBlock) {
        const fieldMatch = line.match(/^\s*-\s*\*\*(预期|拆解|实际|提效)\*\*[：:]\s*(.*)$/);
        if (fieldMatch) {
          const [, key, val] = fieldMatch;
          const v = val.trim();
          if (key === "预期") currentBlock.expected = v;
          else if (key === "拆解") {
            currentBlock.stepsRaw = v;
            currentBlock.steps = parseSteps(v);
          } else if (key === "实际") currentBlock.actual = v;
          else if (key === "提效") currentBlock.leverage = v;
        }
      }
    } else if (section === "stream") {
      const m = line.match(/^\s*-\s*(\d{2}:\d{2})\s*\[([^\]]+)\]\s*(.*)$/);
      if (m) {
        const time = m[1];
        const tag = m[2].trim();
        let content = m[3].trim();
        let status: StreamEntry["status"] = "pending";
        let targetPath: string | undefined;

        const archiveMatch = content.match(/\s*\[→\s*([^\]]+)\]\s*$/);
        const skipMatch = content.match(/\s*\[已跳过\]\s*$/);
        if (archiveMatch) {
          status = "archived";
          targetPath = archiveMatch[1].trim();
          content = content.replace(/\s*\[→\s*[^\]]+\]\s*$/, "").trim();
        } else if (skipMatch) {
          status = "skipped";
          content = content.replace(/\s*\[已跳过\]\s*$/, "").trim();
        }

        if (content) {
          stream.push({
            index: stream.length,
            time,
            tag,
            content,
            status,
            targetPath,
            line: i,
          });
        }
      }
    } else if (section === "review") {
      const m = line.match(
        /^\s*-\s*\*\*(核心产出|偏差与归因|提效沉淀|明日最重要\s*1\s*件事)\*\*[：:]\s*(.*)$/
      );
      if (m) {
        const key = m[1].replace(/\s+/g, "");
        const val = m[2].trim();
        if (key === "核心产出") review.output = val;
        else if (key === "偏差与归因") review.attribution = val;
        else if (key === "提效沉淀") review.leverage = val;
        else if (key === "明日最重要1件事") review.tomorrowTop1 = val;
      }
    }
  }

  if (currentBlock) {
    blocks.push(currentBlock);
  }

  const planned = focusItems.length > 0 || blocks.length > 0;
  const blocksScored = blocks.length > 0 && blocks.every((b) => b.score !== null);
  const reviewed = Boolean(review.output || review.attribution || review.tomorrowTop1);
  const gitClean = isFileGitClean(rel);

  return {
    date,
    weekday: parsedWeekday,
    week: parsedWeek,
    filePath: rel,
    exists: true,
    focusItems,
    blocks,
    stream,
    review,
    ritualStatus: {
      planned,
      blocksScored,
      reviewed,
      gitClean,
    },
  };
}

export function findPreviousTop1(currentDate: string): { date: string; text: string } | null {
  const dates = listAvailableDates().filter((d) => d < currentDate);
  for (const d of dates.slice(0, 7)) {
    const log = parseDailyLog(d);
    if (log.review.tomorrowTop1) {
      return { date: d, text: log.review.tomorrowTop1 };
    }
  }
  return null;
}

export function detectSTierSlipAlerts(referenceDate: string): STierSlipAlert[] {
  const dates = listAvailableDates()
    .filter((d) => d <= referenceDate)
    .slice(0, 10);

  // Track missed S-tier blocks across recent logs
  const buckets = new Map<string, { title: string; missedDates: Set<string> }>();

  for (const d of dates) {
    const log = parseDailyLog(d);
    for (const block of log.blocks) {
      if (block.roi !== "S") continue;
      const missed =
        block.score === 0 ||
        (d < referenceDate && block.score === null) ||
        /未执行|顺延|挂零/.test(block.actual);
      if (!missed) continue;

      const norm = block.title
        .replace(/[「」【】（）()\s]/g, "")
        .slice(0, 10)
        .toLowerCase();

      const existing = buckets.get(norm);
      if (existing) {
        existing.missedDates.add(d);
      } else {
        buckets.set(norm, {
          title: block.title,
          missedDates: new Set([d]),
        });
      }
    }
  }

  // Also flag single-day S-tier 0/10 on the most recent log if actual mentions 连续
  const alerts: STierSlipAlert[] = [];
  for (const [, bucket] of buckets) {
    const sortedDates = Array.from(bucket.missedDates).sort((a, b) => b.localeCompare(a));
    if (sortedDates.length >= 2) {
      alerts.push({
        title: bucket.title,
        missedDates: sortedDates,
        streak: sortedDates.length,
      });
    } else if (sortedDates.length === 1) {
      const log = parseDailyLog(sortedDates[0]);
      const blk = log.blocks.find((b) => b.title === bucket.title);
      if (blk && /连续两日|连续两天|连续第三天|顺延/.test(blk.actual + log.review.tomorrowTop1)) {
        alerts.push({
          title: bucket.title,
          missedDates: sortedDates,
          streak: 2,
        });
      }
    }
  }

  return alerts.sort((a, b) => b.streak - a.streak);
}

export function countPendingTriage(limitDays = 30): number {
  const dates = listAvailableDates().slice(0, limitDays);
  let count = 0;
  for (const d of dates) {
    const log = parseDailyLog(d);
    count += log.stream.filter((s) => s.status === "pending").length;
  }
  return count;
}

export function ensureDailyLog(date: string): DailyLog {
  const { abs } = getDailyLogPath(date);
  if (fs.existsSync(abs)) return parseDailyLog(date);

  fs.mkdirSync(path.dirname(abs), { recursive: true });
  const weekday = getWeekday(date);
  const week = getIsoWeek(date);
  const prevTop1 = findPreviousTop1(date);

  let content: string;
  if (fs.existsSync(DAILY_TEMPLATE_PATH)) {
    content = fs
      .readFileSync(DAILY_TEMPLATE_PATH, "utf-8")
      .replace(/YYYY-MM-DD/g, date)
      .replace(/周X/g, weekday)
      .replace(/YYYY-Www/g, week);
  } else {
    content = `# ${date} (${weekday} | ${week})\n\n## 今日重点\n\n- [ ] 1. \n\n## 今日核心时间块\n\n## 间隙时间流\n\n## 晚间复盘\n\n- **核心产出**：\n- **偏差与归因**：\n- **提效沉淀**：\n- **明日最重要 1 件事**：\n`;
  }

  if (prevTop1) {
    content = content.replace("- [ ] 1. ", `- [ ] 1. ${prevTop1.text}`);
  }

  fs.writeFileSync(abs, content, "utf-8");
  return parseDailyLog(date);
}

export function toggleFocusItem(date: string, lineIndex: number): DailyLog {
  const { abs } = getDailyLogPath(date);
  if (!fs.existsSync(abs)) throw new Error(`Daily log not found: ${date}`);
  const lines = fs.readFileSync(abs, "utf-8").split(/\r?\n/);
  const target = lines[lineIndex];
  if (target === undefined) throw new Error(`Line ${lineIndex} out of range`);

  if (/^\s*-\s*\[ \]/.test(target)) {
    lines[lineIndex] = target.replace(/^(\s*-\s*)\[ \]/, "$1[x]");
  } else if (/^\s*-\s*\[[xX]\]/.test(target)) {
    lines[lineIndex] = target.replace(/^(\s*-\s*)\[[xX]\]/, "$1[ ]");
  } else {
    throw new Error(`Line ${lineIndex} is not a checkbox item`);
  }

  fs.writeFileSync(abs, lines.join("\n"), "utf-8");
  return parseDailyLog(date);
}

export function appendStreamEntry(
  date: string,
  tag: string,
  content: string,
  time?: string
): DailyLog {
  ensureDailyLog(date);
  const { abs } = getDailyLogPath(date);
  const lines = fs.readFileSync(abs, "utf-8").split(/\r?\n/);
  const entryLine = `- ${time || getNowTimeStr()} [${tag}] ${content.trim()}`;

  const streamHeaderIdx = lines.findIndex((l) => l.trim().startsWith("## ") && l.includes("间隙时间流"));
  if (streamHeaderIdx === -1) {
    lines.push("", "## 间隙时间流", "", entryLine);
  } else {
    let insertIdx = lines.length;
    for (let i = streamHeaderIdx + 1; i < lines.length; i++) {
      if (lines[i].trim().startsWith("## ")) {
        insertIdx = i;
        break;
      }
    }
    // Remove placeholder line `- HH:MM [杂事]` if present
    for (let i = streamHeaderIdx + 1; i < insertIdx; i++) {
      if (/^\s*-\s*HH:MM\s*\[杂事\]\s*$/.test(lines[i])) {
        lines.splice(i, 1);
        insertIdx -= 1;
        break;
      }
    }
    // Trim trailing blank lines right before next section
    while (insertIdx > streamHeaderIdx + 1 && lines[insertIdx - 1].trim() === "") {
      insertIdx -= 1;
    }
    lines.splice(insertIdx, 0, entryLine);
  }

  fs.writeFileSync(abs, lines.join("\n"), "utf-8");
  return parseDailyLog(date);
}

export function updateBlockScoreAndActual(
  date: string,
  headerLine: number,
  score: number,
  actual?: string
): DailyLog {
  const { abs } = getDailyLogPath(date);
  if (!fs.existsSync(abs)) throw new Error(`Daily log not found: ${date}`);
  const lines = fs.readFileSync(abs, "utf-8").split(/\r?\n/);
  const header = lines[headerLine];
  if (!header || !header.trim().startsWith("### ")) {
    throw new Error(`Line ${headerLine} is not a core block header`);
  }

  const clampedScore = Math.max(0, Math.min(10, Math.round(score)));
  if (/`评分:(?:\d+|-)\/10`/.test(header)) {
    lines[headerLine] = header.replace(/`评分:(?:\d+|-)\/10`/, `\`评分:${clampedScore}/10\``);
  } else {
    lines[headerLine] = `${header.trimEnd()} \`评分:${clampedScore}/10\``;
  }

  if (actual !== undefined) {
    let actualLineIdx = -1;
    let blockEndIdx = lines.length;
    for (let i = headerLine + 1; i < lines.length; i++) {
      const t = lines[i].trim();
      if (t.startsWith("### ") || t.startsWith("## ")) {
        blockEndIdx = i;
        break;
      }
      if (/^\s*-\s*\*\*实际\*\*[：:]/.test(lines[i])) {
        actualLineIdx = i;
        break;
      }
    }
    if (actualLineIdx !== -1) {
      lines[actualLineIdx] = `- **实际**：${actual.trim()}`;
    } else {
      lines.splice(blockEndIdx, 0, `- **实际**：${actual.trim()}`);
    }
  }

  fs.writeFileSync(abs, lines.join("\n"), "utf-8");
  return parseDailyLog(date);
}

export function markStreamEntrySkipped(date: string, lineIndex: number): DailyLog {
  const { abs } = getDailyLogPath(date);
  if (!fs.existsSync(abs)) throw new Error(`Daily log not found: ${date}`);
  const lines = fs.readFileSync(abs, "utf-8").split(/\r?\n/);
  const line = lines[lineIndex];
  if (!line) throw new Error(`Line ${lineIndex} not found`);
  if (!/\[已跳过\]\s*$/.test(line) && !/\[→\s*[^\]]+\]\s*$/.test(line)) {
    lines[lineIndex] = `${line.trimEnd()} [已跳过]`;
    fs.writeFileSync(abs, lines.join("\n"), "utf-8");
  }
  return parseDailyLog(date);
}
