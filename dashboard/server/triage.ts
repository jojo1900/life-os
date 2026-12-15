import fs from "node:fs";
import path from "node:path";
import { REPO_ROOT } from "./paths.js";
import {
  getTodayDateStr,
  listAvailableDates,
  markStreamEntrySkipped,
  parseDailyLog,
} from "./markdown.js";
import type {
  DomainInboxFile,
  PendingStreamTriageItem,
  TriagePayload,
} from "../shared/types.js";

const DOMAINS: { domain: string; label: string }[] = [
  { domain: "investing", label: "投资 (investing/)" },
  { domain: "fitness", label: "健身 (fitness/)" },
  { domain: "work", label: "工作 (work/)" },
  { domain: "learning", label: "学习 (learning/)" },
  { domain: "reading", label: "阅读 (reading/)" },
  { domain: "life", label: "生活 (life/)" },
];

function diffDays(fromDateStr: string, toDateStr: string): number {
  const [y1, m1, d1] = fromDateStr.split("-").map(Number);
  const [y2, m2, d2] = toDateStr.split("-").map(Number);
  const t1 = Date.UTC(y1, m1 - 1, d1);
  const t2 = Date.UTC(y2, m2 - 1, d2);
  return Math.max(0, Math.round((t2 - t1) / 86400000));
}

export function buildTriagePayload(): TriagePayload {
  const todayStr = getTodayDateStr();
  const dates = listAvailableDates();
  const pendingStreamItems: PendingStreamTriageItem[] = [];
  const tagCounts: Record<string, number> = {};

  for (const d of dates) {
    const log = parseDailyLog(d);
    const ageDays = diffDays(d, todayStr);
    for (const s of log.stream) {
      if (s.status !== "pending") continue;
      pendingStreamItems.push({
        date: d,
        weekday: log.weekday,
        filePath: log.filePath,
        line: s.line,
        time: s.time,
        tag: s.tag,
        content: s.content,
        ageDays,
      });
      tagCounts[s.tag] = (tagCounts[s.tag] ?? 0) + 1;
    }
  }

  const domainInboxes = DOMAINS.map(({ domain, label }) => {
    const inboxDir = path.join(REPO_ROOT, domain, "inbox");
    const files: DomainInboxFile[] = [];
    if (fs.existsSync(inboxDir)) {
      for (const entry of fs.readdirSync(inboxDir, { withFileTypes: true })) {
        if (!entry.isFile() || entry.name.startsWith(".")) continue;
        const abs = path.join(inboxDir, entry.name);
        const stat = fs.statSync(abs);
        const updatedDate = stat.mtime.toISOString().slice(0, 10);
        let preview = "";
        if (entry.name.endsWith(".md") || entry.name.endsWith(".txt")) {
          preview = fs
            .readFileSync(abs, "utf-8")
            .split(/\r?\n/)
            .map((l) => l.trim())
            .filter((l) => l && !l.startsWith("#"))
            .slice(0, 2)
            .join(" ")
            .slice(0, 140);
        }
        files.push({
          domain,
          fileName: entry.name,
          relPath: path.join(domain, "inbox", entry.name),
          updatedAt: updatedDate,
          ageDays: diffDays(updatedDate, todayStr),
          preview,
        });
      }
    }
    return { domain, label, files };
  });

  const collectorRel = path.join("investing", "收集箱.md");
  const collectorAbs = path.join(REPO_ROOT, collectorRel);
  let pendingLines = 0;
  const collectorExists = fs.existsSync(collectorAbs);
  if (collectorExists) {
    const raw = fs.readFileSync(collectorAbs, "utf-8");
    pendingLines = raw
      .split(/\r?\n/)
      .filter((l) => /^\s*-\s*(\[ \]|[^#])/.test(l) && !/\[已跳过\]|\[→/.test(l)).length;
  }

  return {
    pendingStreamItems,
    tagCounts,
    domainInboxes,
    investingCollectorPreview: {
      relPath: collectorRel,
      exists: collectorExists,
      pendingLines,
    },
  };
}

export function batchSkipStreamItems(items: { date: string; line: number }[]) {
  // Group by date and process lines descending so line indices never shift
  const byDate = new Map<string, number[]>();
  for (const item of items) {
    const arr = byDate.get(item.date) ?? [];
    arr.push(item.line);
    byDate.set(item.date, arr);
  }
  for (const [date, lines] of byDate) {
    const uniqueDesc = Array.from(new Set(lines)).sort((a, b) => b - a);
    for (const ln of uniqueDesc) {
      markStreamEntrySkipped(date, ln);
    }
  }
}
