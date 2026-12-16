import fs from "node:fs";
import path from "node:path";
import { REPO_ROOT, getDailyLogPath } from "./paths.js";
import { ensureDailyLog, getTodayDateStr } from "./markdown.js";
import type {
  CourseCapabilityNode,
  DueReviewItem,
  LearningCourse,
  LearningInboxCard,
  LearningPayload,
} from "../shared/types.js";

const GAPS = [1, 3, 7, 14, 30] as const;

function addDays(dateStr: string, days: number): string {
  const [y, m, d] = dateStr.split("-").map(Number);
  const dt = new Date(Date.UTC(y, m - 1, d + days));
  const yy = dt.getUTCFullYear();
  const mm = String(dt.getUTCMonth() + 1).padStart(2, "0");
  const dd = String(dt.getUTCDate()).padStart(2, "0");
  return `${yy}-${mm}-${dd}`;
}

function getNext20MinWindow(): { start: string; end: string } {
  const now = new Date();
  const roundedMin = Math.ceil(now.getMinutes() / 5) * 5;
  const startDt = new Date(now);
  startDt.setMinutes(roundedMin, 0, 0);
  const endDt = new Date(startDt.getTime() + 20 * 60 * 1000);

  const fmt = (d: Date) =>
    `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
  return { start: fmt(startDt), end: fmt(endDt) };
}

interface StudyNodeState {
  dueDate: string;
  stage: number;
  level: number;
  lastResult: "pass" | "retry";
  lastHint: number;
  lastEvidence: string;
  lastDate: string;
  attempts: number;
}

/**
 * Exact TypeScript mirror of `.agents/skills/learn/scripts/due.py`
 */
function parseStudyJsonl(jsonlAbsPath: string, todayStr: string): Map<string, StudyNodeState> {
  const states = new Map<string, StudyNodeState>();
  if (!fs.existsSync(jsonlAbsPath)) return states;

  const lines = fs.readFileSync(jsonlAbsPath, "utf-8").split(/\r?\n/);
  for (const line of lines) {
    if (!line.trim()) continue;
    try {
      const row = JSON.parse(line) as {
        date: string;
        id: string;
        level: number;
        hint: number;
        result: "pass" | "retry";
        evidence: string;
      };
      if (!row.id || !row.date || row.date > todayStr) continue;

      const prev = states.get(row.id);
      let due = prev ? prev.dueDate : row.date;
      let stage = prev ? prev.stage : -1;

      if (row.result === "retry") {
        due = addDays(row.date, 1);
        stage = -1;
      } else if (row.result === "pass" && row.date >= due) {
        stage = Math.min(stage + 1, GAPS.length - 1);
        due = addDays(row.date, GAPS[stage]);
      }

      states.set(row.id, {
        dueDate: due,
        stage,
        level: row.level,
        lastResult: row.result,
        lastHint: row.hint,
        lastEvidence: row.evidence || "",
        lastDate: row.date,
        attempts: (prev?.attempts ?? 0) + 1,
      });
    } catch {
      // Skip malformed line gracefully
    }
  }

  return states;
}

function discoverCourseReadmeFiles(): string[] {
  const roots = [
    path.join(REPO_ROOT, "learning"),
    path.join(REPO_ROOT, "investing", "研究"),
  ];
  const found: string[] = [];

  function walk(dir: string, depth: number) {
    if (depth > 3 || !fs.existsSync(dir)) return;
    for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
      const full = path.join(dir, entry.name);
      if (entry.isDirectory()) {
        if (["inbox", "assets", ".git", "node_modules"].includes(entry.name)) continue;
        walk(full, depth + 1);
      } else if (entry.isFile() && entry.name === "README.md" && depth >= 1) {
        const content = fs.readFileSync(full, "utf-8");
        if (/\|\s*编号\s*\|\s*能力\s*\|/.test(content)) {
          found.push(full);
        }
      }
    }
  }

  for (const r of roots) walk(r, 0);
  return found.sort((a, b) => {
    const aInLearning = a.includes(`${path.sep}learning${path.sep}`) ? 0 : 1;
    const bInLearning = b.includes(`${path.sep}learning${path.sep}`) ? 0 : 1;
    if (aInLearning !== bInLearning) return aInLearning - bInLearning;
    return a.localeCompare(b);
  });
}

function extractMarkdownLinks(md: string): { label: string; url: string }[] {
  const out: { label: string; url: string }[] = [];
  const re = /\[([^\]]+)\]\((https?:\/\/[^)]+)\)/g;
  let m: RegExpExecArray | null;
  while ((m = re.exec(md)) !== null) {
    out.push({ label: m[1].trim(), url: m[2].trim() });
  }
  return out;
}

function parseCourse(readmeAbs: string, todayStr: string): LearningCourse {
  const courseDirAbs = path.dirname(readmeAbs);
  const dirRelPath = path.relative(REPO_ROOT, courseDirAbs);
  const readmeRelPath = path.relative(REPO_ROOT, readmeAbs);
  const studyJsonlAbs = path.join(courseDirAbs, "study.jsonl");
  const studyJsonlRelPath = path.relative(REPO_ROOT, studyJsonlAbs);
  const slug = path.basename(courseDirAbs);

  const raw = fs.readFileSync(readmeAbs, "utf-8");
  const lines = raw.split(/\r?\n/);

  let title = slug;
  const preTableParas: string[] = [];
  let diagnosticQuestion = "";
  const rawRows: {
    id: string;
    capability: string;
    prereqRaw: string;
    materialRaw: string;
    acceptance: string;
  }[] = [];

  let seenTable = false;
  for (const line of lines) {
    const t = line.trim();
    if (!t) continue;
    if (t.startsWith("# ") && title === slug) {
      title = t.slice(2).trim();
      continue;
    }

    if (t.startsWith("|") && t.endsWith("|")) {
      seenTable = true;
      const cells = t
        .slice(1, -1)
        .split("|")
        .map((c) => c.trim());
      if (cells.length < 5) continue;
      if (cells[0] === "编号" || /^[-:]+$/.test(cells[0])) continue;
      rawRows.push({
        id: cells[0],
        capability: cells[1],
        prereqRaw: cells[2],
        materialRaw: cells[3],
        acceptance: cells[4],
      });
      continue;
    }

    if (!seenTable) {
      preTableParas.push(t.replace(/\*\*/g, ""));
    } else if (t.includes("第一题")) {
      diagnosticQuestion = t.replace(/^\*\*第一题\*\*\s*/, "").trim();
    }
  }

  const goal =
    preTableParas.find((p) => p.startsWith("目标")) ?? preTableParas[preTableParas.length - 1] ?? "";
  const introNote = preTableParas.find((p) => p !== goal) ?? "";

  const studyStates = parseStudyJsonl(studyJsonlAbs, todayStr);
  const allNodeIds = new Set(rawRows.map((r) => r.id));

  // First pass to know levels for prerequisite unlocking
  const levelById = new Map<string, number>();
  for (const r of rawRows) {
    const st = studyStates.get(r.id);
    if (st) levelById.set(r.id, st.level);
  }

  const nodes: CourseCapabilityNode[] = rawRows.map((r) => {
    const internalPrereqs = r.prereqRaw
      .split(/[、,，/\s]+/)
      .map((s) => s.trim())
      .filter((s) => allNodeIds.has(s));

    const unlocked = internalPrereqs.every((pid) => (levelById.get(pid) ?? 0) >= 2);
    const st = studyStates.get(r.id);
    const isDue = st ? st.dueDate <= todayStr : false;

    return {
      id: r.id,
      capability: r.capability,
      prerequisites: internalPrereqs,
      prerequisitesRaw: r.prereqRaw,
      materialRaw: r.materialRaw.replace(/\[([^\]]+)\]\((https?:\/\/[^)]+)\)/g, "$1"),
      materialLinks: extractMarkdownLinks(r.materialRaw),
      acceptance: r.acceptance,
      level: st ? st.level : null,
      lastResult: st ? st.lastResult : null,
      lastHint: st ? st.lastHint : null,
      lastEvidence: st ? st.lastEvidence : null,
      lastDate: st ? st.lastDate : null,
      dueDate: st ? st.dueDate : null,
      isDue,
      attempts: st ? st.attempts : 0,
      unlocked,
    };
  });

  const masteredCount = nodes.filter((n) => (n.level ?? 0) >= 3).length;
  const dueCount = nodes.filter((n) => n.isDue).length;
  const nextCandidate =
    nodes.find((n) => n.isDue) ??
    nodes.find((n) => n.unlocked && (n.level ?? 0) < 3) ??
    nodes[0];

  return {
    slug,
    title,
    dirRelPath,
    readmeRelPath,
    studyJsonlRelPath,
    introNote,
    goal,
    diagnosticQuestion,
    nodes,
    masteredCount,
    dueCount,
    recommendedNextId: nextCandidate ? nextCandidate.id : null,
  };
}

function scanLearningInbox(): LearningInboxCard[] {
  const inboxDir = path.join(REPO_ROOT, "learning", "inbox");
  if (!fs.existsSync(inboxDir)) return [];

  const cards: LearningInboxCard[] = [];
  for (const entry of fs.readdirSync(inboxDir, { withFileTypes: true })) {
    if (!entry.isFile() || entry.name.startsWith(".") || !entry.name.endsWith(".md")) continue;
    const abs = path.join(inboxDir, entry.name);
    const relPath = path.join("learning", "inbox", entry.name);
    const raw = fs.readFileSync(abs, "utf-8");
    const lines = raw.split(/\r?\n/);

    let title = entry.name.replace(/\.md$/, "");
    let capturedDate = "";
    let sourceInfo = "";
    let sourceUrl = "";
    let whatHappened = "";
    let whyRelevant = "";
    let suggestedAction = "";

    for (const line of lines) {
      const t = line.trim();
      if (t.startsWith("# ")) {
        title = t.slice(2).trim();
      } else if (t.startsWith("> 捕获日期：")) {
        capturedDate = t.replace(/^>\s*捕获日期：/, "").trim();
      } else if (t.startsWith("> 来源信源：")) {
        sourceInfo = t.replace(/^>\s*来源信源：/, "").trim();
        const urlMatch = sourceInfo.match(/\((https?:\/\/[^)]+)\)/);
        if (urlMatch) {
          sourceUrl = urlMatch[1];
          sourceInfo = sourceInfo.replace(/\s*\(https?:\/\/[^)]+\)/, "").trim();
        }
      } else if (t.startsWith("- **发生了什么**：")) {
        whatHappened = t.replace(/^-\s*\*\*发生了什么\*\*：/, "").trim();
      } else if (t.startsWith("- **与我相关**：")) {
        whyRelevant = t.replace(/^-\s*\*\*与我相关\*\*：/, "").trim();
      } else if (t.startsWith("- **待验证/微单元行动**：")) {
        suggestedAction = t.replace(/^-\s*\*\*待验证\/微单元行动\*\*：/, "").trim();
      }
    }

    const rawPreview = lines
      .filter((l) => l.trim() && !l.trim().startsWith("#") && !l.trim().startsWith(">"))
      .join(" ")
      .slice(0, 220);

    cards.push({
      fileName: entry.name,
      relPath,
      title,
      capturedDate: capturedDate || entry.name.slice(0, 10),
      sourceInfo,
      sourceUrl,
      whatHappened,
      whyRelevant,
      suggestedAction,
      rawPreview,
    });
  }

  return cards.sort((a, b) => b.fileName.localeCompare(a.fileName));
}

export function buildLearningPayload(): LearningPayload {
  const today = getTodayDateStr();
  const courses = discoverCourseReadmeFiles().map((f) => parseCourse(f, today));
  const dueQueue: DueReviewItem[] = [];
  const upcomingQueue: DueReviewItem[] = [];

  for (const c of courses) {
    for (const n of c.nodes) {
      if (!n.dueDate || n.level === null || !n.lastResult) continue;
      const item: DueReviewItem = {
        courseSlug: c.slug,
        courseTitle: c.title,
        courseDir: c.dirRelPath,
        nodeId: n.id,
        capability: n.capability,
        level: n.level,
        dueDate: n.dueDate,
        isOverdueOrToday: n.isDue,
        lastResult: n.lastResult,
        lastEvidence: n.lastEvidence || "",
      };
      if (n.isDue) {
        dueQueue.push(item);
      } else {
        upcomingQueue.push(item);
      }
    }
  }

  // Sort due queue: earliest dueDate first, retry mistakes first on ties (per review/SKILL.md)
  const sortFn = (a: DueReviewItem, b: DueReviewItem) => {
    if (a.dueDate !== b.dueDate) return a.dueDate.localeCompare(b.dueDate);
    if (a.lastResult !== b.lastResult) return a.lastResult === "retry" ? -1 : 1;
    return a.nodeId.localeCompare(b.nodeId);
  };
  dueQueue.sort(sortFn);
  upcomingQueue.sort(sortFn);

  const inboxCards = scanLearningInbox();

  return {
    today,
    courses,
    dueQueue,
    upcomingQueue,
    inboxCards,
  };
}

export function countLearningAttentionBadge(): number {
  const payload = buildLearningPayload();
  return payload.dueQueue.length + payload.inboxCards.length;
}

export function dismissLearningInboxCard(fileName: string): void {
  const safeName = path.basename(fileName);
  const abs = path.join(REPO_ROOT, "learning", "inbox", safeName);
  if (fs.existsSync(abs)) {
    fs.unlinkSync(abs);
  }
}

export function scheduleInboxCardAs20mSpike(
  fileName: string,
  removeAfter = true
): { date: string; blockTitle: string } {
  const safeName = path.basename(fileName);
  const cards = scanLearningInbox();
  const card = cards.find((c) => c.fileName === safeName);
  if (!card) {
    throw new Error(`Inbox 卡片不存在: ${safeName}`);
  }

  const today = getTodayDateStr();
  ensureDailyLog(today);
  const { abs } = getDailyLogPath(today);
  const lines = fs.readFileSync(abs, "utf-8").split(/\r?\n/);

  const { start, end } = getNext20MinWindow();
  const shortTitle = card.title.split(/[：:—-]/)[0].trim().slice(0, 28);
  const blockTitle = `[20m工具实测] ${shortTitle}`;
  const linkNote = card.sourceUrl ? `（${card.sourceUrl}）` : "";

  const newBlockLines = [
    `### ${start}-${end} | ${blockTitle} \`ROI:A\` \`评分:-/10\``,
    `- **预期**：工具类不深究底层，20 分钟内跑通最小验证并决定去留${linkNote}`,
    `- **拆解**：1) 速览 README 核心用法 2) 本地跑通一次最小实验 3) 好用则沉淀几行 SOP 至 work/，不合预期直接清箱`,
    `- **实际**：`,
    `- **提效**：`,
  ];

  // Check if template placeholder block `### HH:MM-HH:MM | <核心任务标题>` exists
  const placeholderIdx = lines.findIndex((l) =>
    l.includes("HH:MM-HH:MM | <核心任务标题>")
  );
  if (placeholderIdx !== -1) {
    let endIdx = placeholderIdx + 1;
    while (
      endIdx < lines.length &&
      !lines[endIdx].trim().startsWith("### ") &&
      !lines[endIdx].trim().startsWith("## ")
    ) {
      endIdx += 1;
    }
    lines.splice(placeholderIdx, endIdx - placeholderIdx, ...newBlockLines, "");
  } else {
    const blocksSecIdx = lines.findIndex(
      (l) => l.trim().startsWith("## ") && l.includes("今日核心时间块")
    );
    if (blocksSecIdx === -1) {
      lines.push("", "## 今日核心时间块", "", ...newBlockLines);
    } else {
      let insertIdx = lines.length;
      for (let i = blocksSecIdx + 1; i < lines.length; i++) {
        if (lines[i].trim().startsWith("## ")) {
          insertIdx = i;
          break;
        }
      }
      while (insertIdx > blocksSecIdx + 1 && lines[insertIdx - 1].trim() === "") {
        insertIdx -= 1;
      }
      lines.splice(insertIdx, 0, "", ...newBlockLines);
    }
  }

  fs.writeFileSync(abs, lines.join("\n"), "utf-8");

  if (removeAfter) {
    dismissLearningInboxCard(safeName);
  }

  return { date: today, blockTitle };
}
