import path from "node:path";
import { serve } from "@hono/node-server";
import { Hono } from "hono";
import { cors } from "hono/cors";
import { streamSSE } from "hono/streaming";
import chokidar from "chokidar";
import { DAILY_LOGS_DIR, REPO_ROOT } from "./paths.js";
import { buildReviewPayload } from "./review.js";
import { batchSkipStreamItems, buildTriagePayload } from "./triage.js";
import {
  buildInvestingPayload,
  initNewDisciplineAudit,
  runInvestingEngineCommand,
} from "./investing.js";
import {
  actOnDigestItem,
  buildDigestPayload,
  generateDailyDigest,
  saveDeepSeekConfig,
  setSelectedDigestProvider,
} from "./digest.js";
import {
  buildLearningPayload,
  countLearningAttentionBadge,
  dismissLearningInboxCard,
  scheduleInboxCardAs20mSpike,
} from "./learning.js";
import {
  appendStreamEntry,
  countPendingTriage,
  detectSTierSlipAlerts,
  ensureDailyLog,
  findPreviousTop1,
  getIsoWeek,
  getTodayDateStr,
  listAvailableDates,
  markStreamEntrySkipped,
  parseDailyLog,
  toggleFocusItem,
  updateBlockScoreAndActual,
} from "./markdown.js";
import {
  endFocusSession,
  getActiveFocusSession,
  getFitnessCheckin,
  getNutritionCheckin,
  getWeeklyFitnessSummary,
  incrementFocusInterruption,
  startFocusSession,
  upsertDailyIndex,
  upsertFitnessCheckin,
  upsertNutritionCheckin,
} from "./db.js";
import {
  MEAL_PRESETS,
  WORKOUT_PRESETS,
  type KnowledgeDomain,
  type MealPreset,
  type RoiLevel,
  type TodayDashboardPayload,
  type WorkoutType,
} from "../shared/types.js";
import {
  getKnowledgeIndexStats,
  getWatchedKnowledgeDirs,
  searchKnowledgeBase,
  syncKnowledgeIndex,
  syncSingleMarkdownPath,
} from "./search.js";

const app = new Hono();
app.use("/api/*", cors());

// ---- SSE file-change broadcast ----
type Listener = (event: { type: string; path?: string; ts: number }) => void;
const listeners = new Set<Listener>();

function broadcast(type: string, filePath?: string) {
  const payload = { type, path: filePath, ts: Date.now() };
  for (const fn of listeners) {
    fn(payload);
  }
}

function syncIndexForDate(date: string) {
  const log = parseDailyLog(date);
  if (!log.exists) return;
  const sPlannedMin = log.blocks
    .filter((b) => b.roi === "S")
    .reduce((sum, b) => sum + b.durationMinutes, 0);
  const sDoneMin = log.blocks
    .filter((b) => b.roi === "S" && b.score !== null && b.score > 0)
    .reduce((sum, b) => sum + b.durationMinutes, 0);
  const scored = log.blocks.filter((b) => b.score !== null);
  const avgScore =
    scored.length > 0
      ? Number((scored.reduce((sum, b) => sum + (b.score ?? 0), 0) / scored.length).toFixed(2))
      : null;
  const pendingStreamCount = log.stream.filter((s) => s.status === "pending").length;

  upsertDailyIndex({
    date: log.date,
    week: log.week,
    filePath: log.filePath,
    sPlannedMin,
    sDoneMin,
    avgScore,
    pendingStreamCount,
  });
}

// Initial index warm-up
for (const d of listAvailableDates().slice(0, 60)) {
  syncIndexForDate(d);
}
const initialKbSync = syncKnowledgeIndex();
console.log(
  `[life-os-kb] synced ${initialKbSync.scanned} files (${initialKbSync.updated} updated, ${initialKbSync.removed} removed) in ${initialKbSync.tookMs}ms`
);

// Watch all knowledge domains for external edits (Agent Skills, IDE, CLI, Python scripts)
const watcher = chokidar.watch(getWatchedKnowledgeDirs(), {
  ignoreInitial: true,
  awaitWriteFinish: { stabilityThreshold: 200, pollInterval: 50 },
});

watcher.on("all", (_event, changedPath) => {
  const match = changedPath.match(/(\d{4}-\d{2}-\d{2})\.md$/);
  if (match) {
    syncIndexForDate(match[1]);
  }
  if (changedPath.endsWith(".md")) {
    try {
      syncSingleMarkdownPath(changedPath);
    } catch (err) {
      console.error("[life-os-kb] incremental sync failed:", err);
    }
  }
  broadcast("fs_change", changedPath.replace(REPO_ROOT + "/", ""));
});

function buildTodayPayload(date: string): TodayDashboardPayload {
  const today = parseDailyLog(date);
  const week = today.week || getIsoWeek(date);
  return {
    today,
    availableDates: listAvailableDates(),
    yesterdayTop1: findPreviousTop1(date),
    sTierAlerts: detectSTierSlipAlerts(date),
    nutrition: getNutritionCheckin(date),
    fitness: getFitnessCheckin(date),
    weeklyFitness: getWeeklyFitnessSummary(week),
    activeFocusSession: getActiveFocusSession(),
    pendingTriageCount: countPendingTriage(30),
    learningBadgeCount: countLearningAttentionBadge(),
  };
}

// ---- API Routes ----

app.get("/api/health", (c) => c.json({ ok: true, today: getTodayDateStr() }));

app.get("/api/events", (c) => {
  return streamSSE(c, async (stream) => {
    const listener: Listener = (evt) => {
      void stream.writeSSE({
        event: evt.type,
        data: JSON.stringify(evt),
      });
    };
    listeners.add(listener);
    await stream.writeSSE({ event: "connected", data: JSON.stringify({ ts: Date.now() }) });

    const keepAlive = setInterval(() => {
      void stream.writeSSE({ event: "ping", data: String(Date.now()) });
    }, 25000);

    stream.onAbort(() => {
      clearInterval(keepAlive);
      listeners.delete(listener);
    });

    // Keep open until client disconnects
    await new Promise(() => {});
  });
});

app.get("/api/today", (c) => {
  const date = c.req.query("date") || getTodayDateStr();
  return c.json(buildTodayPayload(date));
});

app.post("/api/today/init", async (c) => {
  const body = (await c.req.json().catch(() => ({}))) as { date?: string };
  const date = body.date || getTodayDateStr();
  ensureDailyLog(date);
  syncIndexForDate(date);
  broadcast("log_updated", date);
  return c.json(buildTodayPayload(date));
});

app.post("/api/today/focus/toggle", async (c) => {
  const body = (await c.req.json()) as { date: string; line: number };
  toggleFocusItem(body.date, body.line);
  syncIndexForDate(body.date);
  broadcast("log_updated", body.date);
  return c.json(buildTodayPayload(body.date));
});

app.post("/api/today/stream", async (c) => {
  const body = (await c.req.json()) as {
    date?: string;
    tag: string;
    content: string;
    time?: string;
  };
  const date = body.date || getTodayDateStr();
  if (!body.content?.trim()) {
    return c.json({ error: "content is required" }, 400);
  }
  appendStreamEntry(date, body.tag || "杂事", body.content, body.time);
  syncIndexForDate(date);
  broadcast("log_updated", date);
  return c.json(buildTodayPayload(date));
});

app.post("/api/today/stream/skip", async (c) => {
  const body = (await c.req.json()) as { date: string; line: number };
  markStreamEntrySkipped(body.date, body.line);
  syncIndexForDate(body.date);
  broadcast("log_updated", body.date);
  return c.json(buildTodayPayload(body.date));
});

app.post("/api/today/block/update", async (c) => {
  const body = (await c.req.json()) as {
    date: string;
    headerLine: number;
    score: number;
    actual?: string;
  };
  updateBlockScoreAndActual(body.date, body.headerLine, body.score, body.actual);
  syncIndexForDate(body.date);
  broadcast("log_updated", body.date);
  return c.json(buildTodayPayload(body.date));
});

// ---- Baseline Check-ins (Nutrition & Fitness) ----

app.post("/api/checkins/nutrition", async (c) => {
  const body = (await c.req.json()) as {
    date?: string;
    meals?: Partial<Record<MealPreset["id"], boolean>>;
    extraProtein?: number;
    note?: string;
    syncToStream?: boolean;
  };
  const date = body.date || getTodayDateStr();
  let updated = upsertNutritionCheckin(date, {
    meals: body.meals,
    extraProtein: body.extraProtein,
    note: body.note,
  });

  if (body.syncToStream) {
    const checkedLabels = MEAL_PRESETS.filter((p) => updated.meals[p.id]).map((p) => p.label);
    const extraStr = updated.extraProtein !== 0 ? `，微调 ${updated.extraProtein > 0 ? "+" : ""}${updated.extraProtein}g` : "";
    const noteStr = updated.note ? `（${updated.note}）` : "";
    const summary = `饮食底盘打卡：${checkedLabels.join(" + ") || "自定义"}${extraStr}，累计蛋白约 ${updated.totalProtein}g / ${updated.targetProtein}g${noteStr}`;
    appendStreamEntry(date, "生活", summary);
    updated = upsertNutritionCheckin(date, { syncedToStream: true });
    syncIndexForDate(date);
  }

  broadcast("checkin_updated", date);
  return c.json(buildTodayPayload(date));
});

app.post("/api/checkins/fitness", async (c) => {
  const body = (await c.req.json()) as {
    date?: string;
    workouts?: WorkoutType[];
    weightKg?: number | null;
    note?: string;
    syncToStream?: boolean;
  };
  const date = body.date || getTodayDateStr();
  const week = getIsoWeek(date);
  let updated = upsertFitnessCheckin(date, week, {
    workouts: body.workouts,
    weightKg: body.weightKg,
    note: body.note,
  });

  if (body.syncToStream) {
    const labels = WORKOUT_PRESETS.filter((w) => updated.workouts.includes(w.id)).map((w) => w.label);
    const weightStr = updated.weightKg ? `，体重 ${updated.weightKg}kg` : "";
    const noteStr = updated.note ? `（${updated.note}）` : "";
    const summary = `健身底盘打卡：${labels.join(" + ") || "状态记录"}${weightStr}${noteStr}`;
    appendStreamEntry(date, "健身", summary);
    updated = upsertFitnessCheckin(date, week, { syncedToStream: true });
    syncIndexForDate(date);
  }

  broadcast("checkin_updated", date);
  return c.json(buildTodayPayload(date));
});

// ---- Focus Mode Sessions ----

app.post("/api/focus-sessions/start", async (c) => {
  const body = (await c.req.json()) as {
    date: string;
    blockIndex: number;
    blockTitle: string;
    roi: RoiLevel;
  };
  startFocusSession(body);
  broadcast("focus_updated", body.date);
  return c.json(buildTodayPayload(body.date));
});

app.post("/api/focus-sessions/interrupt", async (c) => {
  const body = (await c.req.json()) as {
    sessionId: number;
    date: string;
    tag?: string;
    content: string;
  };
  incrementFocusInterruption(body.sessionId);
  if (body.content?.trim()) {
    appendStreamEntry(body.date, body.tag || "杂事", `[专注暂存] ${body.content.trim()}`);
    syncIndexForDate(body.date);
  }
  broadcast("focus_updated", body.date);
  return c.json(buildTodayPayload(body.date));
});

app.post("/api/focus-sessions/end", async (c) => {
  const body = (await c.req.json()) as {
    sessionId: number;
    date: string;
    headerLine?: number;
    score?: number;
    actual?: string;
  };
  endFocusSession(body.sessionId);
  if (body.headerLine !== undefined && body.score !== undefined) {
    updateBlockScoreAndActual(body.date, body.headerLine, body.score, body.actual);
    syncIndexForDate(body.date);
  }
  broadcast("focus_updated", body.date);
  return c.json(buildTodayPayload(body.date));
});

// ---- M2: Review, Triage & Investing ----

app.get("/api/review", (c) => {
  const days = Number(c.req.query("days") || 30);
  return c.json(buildReviewPayload(Number.isNaN(days) ? 30 : days));
});

app.get("/api/triage", (c) => {
  return c.json(buildTriagePayload());
});

app.post("/api/triage/skip-batch", async (c) => {
  const body = (await c.req.json()) as { items: { date: string; line: number }[] };
  batchSkipStreamItems(body.items ?? []);
  for (const d of new Set((body.items ?? []).map((i) => i.date))) {
    syncIndexForDate(d);
  }
  broadcast("triage_updated");
  return c.json(buildTriagePayload());
});

app.get("/api/investing", (c) => {
  const plan = c.req.query("plan") || undefined;
  return c.json(buildInvestingPayload(plan));
});

app.post("/api/investing/audit/init", (c) => {
  initNewDisciplineAudit();
  broadcast("investing_updated");
  return c.json(buildInvestingPayload());
});

app.post("/api/investing/engine/run", async (c) => {
  const body = (await c.req.json()) as { action: "预案" | "扫描" | "收盘" };
  const result = await runInvestingEngineCommand(body.action);
  broadcast("investing_updated");
  return c.json(result);
});

// ---- M3: Signal Digest ----

app.get("/api/digest", (c) => {
  const date = c.req.query("date") || undefined;
  return c.json(buildDigestPayload(date));
});

app.post("/api/digest/provider", async (c) => {
  const body = (await c.req.json()) as {
    provider: "codex" | "agy" | "deepseek";
    date?: string;
  };
  setSelectedDigestProvider(body.provider);
  broadcast("digest_updated", body.date);
  return c.json(buildDigestPayload(body.date));
});

app.post("/api/digest/deepseek-config", async (c) => {
  const body = (await c.req.json()) as {
    apiKey?: string;
    baseUrl?: string;
    model?: string;
    date?: string;
  };
  saveDeepSeekConfig(body);
  broadcast("digest_updated", body.date);
  return c.json(buildDigestPayload(body.date));
});

app.post("/api/digest/generate", async (c) => {
  const body = (await c.req.json().catch(() => ({}))) as {
    date?: string;
    provider?: "codex" | "agy" | "deepseek";
  };
  try {
    const payload = await generateDailyDigest(body.date, body.provider);
    broadcast("digest_updated", payload.date);
    return c.json(payload);
  } catch (err) {
    return c.json(
      { error: err instanceof Error ? err.message : "生成简报失败" },
      400
    );
  }
});

app.post("/api/digest/action", async (c) => {
  const body = (await c.req.json()) as {
    uid: string;
    date?: string;
    action: "ignore" | "route_investing" | "route_learning" | "restore";
  };
  actOnDigestItem(body.uid, body.action);
  broadcast("digest_updated", body.date);
  return c.json(buildDigestPayload(body.date));
});

// ---- Learning Module (Courses, Due Queue & Inbox) ----

app.get("/api/learning", (c) => {
  return c.json(buildLearningPayload());
});

app.post("/api/learning/inbox/dismiss", async (c) => {
  const body = (await c.req.json()) as { fileName: string };
  dismissLearningInboxCard(body.fileName);
  broadcast("learning_updated");
  return c.json(buildLearningPayload());
});

app.post("/api/learning/inbox/schedule-spike", async (c) => {
  const body = (await c.req.json()) as { fileName: string; removeAfter?: boolean };
  const result = scheduleInboxCardAs20mSpike(
    body.fileName,
    body.removeAfter ?? true
  );
  syncIndexForDate(result.date);
  broadcast("learning_updated");
  broadcast("log_updated", result.date);
  return c.json({ ...result, learning: buildLearningPayload() });
});

// ---- Knowledge Base Full-Text Search (FTS5) ----

app.get("/api/search/stats", (c) => {
  return c.json(getKnowledgeIndexStats());
});

app.get("/api/search", (c) => {
  const query = c.req.query("q") || "";
  const domain = (c.req.query("domain") || "all") as KnowledgeDomain;
  const limitRaw = Number(c.req.query("limit") || 15);
  const limit = Number.isNaN(limitRaw) ? 15 : limitRaw;
  return c.json(searchKnowledgeBase({ query, domain, limit }));
});

app.post("/api/search/reindex", async (c) => {
  const body = (await c.req.json().catch(() => ({}))) as { force?: boolean };
  const syncResult = syncKnowledgeIndex({ forceRebuild: Boolean(body.force) });
  return c.json({
    ...syncResult,
    stats: getKnowledgeIndexStats(),
  });
});

const PORT = Number(process.env.PORT || 3456);
serve({ fetch: app.fetch, port: PORT, hostname: "127.0.0.1" }, () => {
  console.log(`[life-os-api] listening on http://127.0.0.1:${PORT}`);
});
