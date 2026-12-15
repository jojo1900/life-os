import fs from "node:fs";
import { DatabaseSync } from "node:sqlite";
import { DATA_DIR, SQLITE_PATH } from "./paths.js";
import {
  MEAL_PRESETS,
  type DigestItem,
  type DigestItemStatus,
  type DigestRunMeta,
  type FitnessCheckin,
  type FocusSession,
  type MealPreset,
  type NutritionCheckin,
  type RoiLevel,
  type WeeklyFitnessSummary,
  type WorkoutType,
} from "../shared/types.js";

fs.mkdirSync(DATA_DIR, { recursive: true });

export const db = new DatabaseSync(SQLITE_PATH);

db.exec(`
  PRAGMA journal_mode = WAL;

  CREATE TABLE IF NOT EXISTS nutrition_checkins (
    date TEXT PRIMARY KEY,
    meals_json TEXT NOT NULL DEFAULT '{}',
    extra_protein INTEGER NOT NULL DEFAULT 0,
    target_protein INTEGER NOT NULL DEFAULT 120,
    note TEXT NOT NULL DEFAULT '',
    synced_to_stream INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
  );

  CREATE TABLE IF NOT EXISTS fitness_checkins (
    date TEXT PRIMARY KEY,
    week TEXT NOT NULL,
    workouts_json TEXT NOT NULL DEFAULT '[]',
    weight_kg REAL,
    note TEXT NOT NULL DEFAULT '',
    synced_to_stream INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
  );

  CREATE TABLE IF NOT EXISTS focus_sessions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    date TEXT NOT NULL,
    block_index INTEGER NOT NULL,
    block_title TEXT NOT NULL,
    roi TEXT NOT NULL,
    started_at TEXT NOT NULL,
    ended_at TEXT,
    duration_seconds INTEGER NOT NULL DEFAULT 0,
    interruptions INTEGER NOT NULL DEFAULT 0
  );

  CREATE TABLE IF NOT EXISTS daily_index (
    date TEXT PRIMARY KEY,
    week TEXT NOT NULL,
    file_path TEXT NOT NULL,
    s_planned_min INTEGER NOT NULL DEFAULT 0,
    s_done_min INTEGER NOT NULL DEFAULT 0,
    avg_score REAL,
    pending_stream_count INTEGER NOT NULL DEFAULT 0,
    updated_at TEXT NOT NULL
  );

  CREATE TABLE IF NOT EXISTS digest_items (
    uid TEXT PRIMARY KEY,
    date TEXT NOT NULL,
    category TEXT NOT NULL,
    title TEXT NOT NULL,
    source_name TEXT NOT NULL,
    url TEXT NOT NULL DEFAULT '',
    what_happened TEXT NOT NULL,
    why_relevant TEXT NOT NULL,
    suggested_action TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'unread',
    routed_path TEXT,
    created_at TEXT NOT NULL
  );

  CREATE TABLE IF NOT EXISTS digest_runs (
    date TEXT PRIMARY KEY,
    generated_at TEXT NOT NULL,
    mode TEXT NOT NULL,
    fetched_candidates INTEGER NOT NULL DEFAULT 0,
    selected_count INTEGER NOT NULL DEFAULT 0,
    markdown_path TEXT NOT NULL,
    notes TEXT NOT NULL DEFAULT ''
  );

  CREATE TABLE IF NOT EXISTS app_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
  );
`);

// Smooth migration for published_at column on digest_items
const digestCols = db.prepare("PRAGMA table_info(digest_items)").all() as { name: string }[];
if (!digestCols.some((c) => c.name === "published_at")) {
  db.exec("ALTER TABLE digest_items ADD COLUMN published_at TEXT NOT NULL DEFAULT ''");
}

function emptyMeals(): Record<MealPreset["id"], boolean> {
  return {
    breakfast: false,
    lunch: false,
    snack: false,
    dinner: false,
  };
}

export function calcTotalProtein(
  meals: Record<MealPreset["id"], boolean>,
  extraProtein: number
): number {
  const base = MEAL_PRESETS.reduce((sum, preset) => {
    return sum + (meals[preset.id] ? preset.protein : 0);
  }, 0);
  return Math.max(0, base + extraProtein);
}

export function getNutritionCheckin(date: string): NutritionCheckin {
  const row = db
    .prepare(
      "SELECT date, meals_json, extra_protein, target_protein, note, synced_to_stream FROM nutrition_checkins WHERE date = ?"
    )
    .get(date) as
    | {
        date: string;
        meals_json: string;
        extra_protein: number;
        target_protein: number;
        note: string;
        synced_to_stream: number;
      }
    | undefined;

  if (!row) {
    const meals = emptyMeals();
    return {
      date,
      meals,
      extraProtein: 0,
      totalProtein: 0,
      targetProtein: 120,
      note: "",
      syncedToStream: false,
    };
  }

  const meals = { ...emptyMeals(), ...JSON.parse(row.meals_json) } as Record<
    MealPreset["id"],
    boolean
  >;
  return {
    date: row.date,
    meals,
    extraProtein: row.extra_protein,
    totalProtein: calcTotalProtein(meals, row.extra_protein),
    targetProtein: row.target_protein,
    note: row.note,
    syncedToStream: Boolean(row.synced_to_stream),
  };
}

export function upsertNutritionCheckin(
  date: string,
  input: {
    meals?: Partial<Record<MealPreset["id"], boolean>>;
    extraProtein?: number;
    targetProtein?: number;
    note?: string;
    syncedToStream?: boolean;
  }
): NutritionCheckin {
  const current = getNutritionCheckin(date);
  const meals = { ...current.meals, ...(input.meals ?? {}) };
  const extraProtein = input.extraProtein ?? current.extraProtein;
  const targetProtein = input.targetProtein ?? current.targetProtein;
  const note = input.note ?? current.note;
  const syncedToStream = input.syncedToStream ?? current.syncedToStream;

  db.prepare(
    `INSERT INTO nutrition_checkins (date, meals_json, extra_protein, target_protein, note, synced_to_stream, updated_at)
     VALUES (?, ?, ?, ?, ?, ?, ?)
     ON CONFLICT(date) DO UPDATE SET
       meals_json = excluded.meals_json,
       extra_protein = excluded.extra_protein,
       target_protein = excluded.target_protein,
       note = excluded.note,
       synced_to_stream = excluded.synced_to_stream,
       updated_at = excluded.updated_at`
  ).run(
    date,
    JSON.stringify(meals),
    extraProtein,
    targetProtein,
    note,
    syncedToStream ? 1 : 0,
    new Date().toISOString()
  );

  return getNutritionCheckin(date);
}

export function getFitnessCheckin(date: string): FitnessCheckin {
  const row = db
    .prepare(
      "SELECT date, workouts_json, weight_kg, note, synced_to_stream FROM fitness_checkins WHERE date = ?"
    )
    .get(date) as
    | {
        date: string;
        workouts_json: string;
        weight_kg: number | null;
        note: string;
        synced_to_stream: number;
      }
    | undefined;

  if (!row) {
    return {
      date,
      workouts: [],
      weightKg: null,
      note: "",
      syncedToStream: false,
    };
  }

  return {
    date: row.date,
    workouts: JSON.parse(row.workouts_json) as WorkoutType[],
    weightKg: row.weight_kg,
    note: row.note,
    syncedToStream: Boolean(row.synced_to_stream),
  };
}

export function upsertFitnessCheckin(
  date: string,
  week: string,
  input: {
    workouts?: WorkoutType[];
    weightKg?: number | null;
    note?: string;
    syncedToStream?: boolean;
  }
): FitnessCheckin {
  const current = getFitnessCheckin(date);
  const workouts = input.workouts ?? current.workouts;
  const weightKg = input.weightKg !== undefined ? input.weightKg : current.weightKg;
  const note = input.note ?? current.note;
  const syncedToStream = input.syncedToStream ?? current.syncedToStream;

  db.prepare(
    `INSERT INTO fitness_checkins (date, week, workouts_json, weight_kg, note, synced_to_stream, updated_at)
     VALUES (?, ?, ?, ?, ?, ?, ?)
     ON CONFLICT(date) DO UPDATE SET
       week = excluded.week,
       workouts_json = excluded.workouts_json,
       weight_kg = excluded.weight_kg,
       note = excluded.note,
       synced_to_stream = excluded.synced_to_stream,
       updated_at = excluded.updated_at`
  ).run(
    date,
    week,
    JSON.stringify(workouts),
    weightKg,
    note,
    syncedToStream ? 1 : 0,
    new Date().toISOString()
  );

  return getFitnessCheckin(date);
}

export function getWeeklyFitnessSummary(week: string): WeeklyFitnessSummary {
  const rows = db
    .prepare("SELECT workouts_json FROM fitness_checkins WHERE week = ?")
    .all(week) as { workouts_json: string }[];

  const mainDone = { back: false, chest: false, legs: false };
  let microCount = 0;
  let totalSessions = 0;

  for (const row of rows) {
    const workouts = JSON.parse(row.workouts_json) as WorkoutType[];
    if (workouts.length > 0) totalSessions += 1;
    for (const w of workouts) {
      if (w === "back") mainDone.back = true;
      if (w === "chest") mainDone.chest = true;
      if (w === "legs") mainDone.legs = true;
      if (w === "arms_abs") microCount += 1;
    }
  }

  return {
    week,
    mainDone,
    microCount,
    totalSessions,
  };
}

export function getActiveFocusSession(): FocusSession | null {
  const row = db
    .prepare(
      "SELECT id, date, block_index, block_title, roi, started_at, ended_at, duration_seconds, interruptions FROM focus_sessions WHERE ended_at IS NULL ORDER BY id DESC LIMIT 1"
    )
    .get() as
    | {
        id: number;
        date: string;
        block_index: number;
        block_title: string;
        roi: RoiLevel;
        started_at: string;
        ended_at: string | null;
        duration_seconds: number;
        interruptions: number;
      }
    | undefined;

  if (!row) return null;
  return {
    id: row.id,
    date: row.date,
    blockIndex: row.block_index,
    blockTitle: row.block_title,
    roi: row.roi,
    startedAt: row.started_at,
    endedAt: row.ended_at,
    durationSeconds: row.duration_seconds,
    interruptions: row.interruptions,
  };
}

export function startFocusSession(input: {
  date: string;
  blockIndex: number;
  blockTitle: string;
  roi: RoiLevel;
}): FocusSession {
  // End any existing active session first
  const existing = getActiveFocusSession();
  if (existing) {
    endFocusSession(existing.id);
  }

  const startedAt = new Date().toISOString();
  const result = db
    .prepare(
      `INSERT INTO focus_sessions (date, block_index, block_title, roi, started_at)
       VALUES (?, ?, ?, ?, ?)`
    )
    .run(input.date, input.blockIndex, input.blockTitle, input.roi, startedAt);

  return {
    id: Number(result.lastInsertRowid),
    date: input.date,
    blockIndex: input.blockIndex,
    blockTitle: input.blockTitle,
    roi: input.roi,
    startedAt,
    endedAt: null,
    durationSeconds: 0,
    interruptions: 0,
  };
}

export function incrementFocusInterruption(sessionId: number): FocusSession | null {
  db.prepare("UPDATE focus_sessions SET interruptions = interruptions + 1 WHERE id = ?").run(
    sessionId
  );
  return getActiveFocusSession();
}

export function endFocusSession(sessionId: number): FocusSession | null {
  const row = db
    .prepare(
      "SELECT id, date, block_index, block_title, roi, started_at, ended_at, duration_seconds, interruptions FROM focus_sessions WHERE id = ?"
    )
    .get(sessionId) as
    | {
        id: number;
        date: string;
        block_index: number;
        block_title: string;
        roi: RoiLevel;
        started_at: string;
        ended_at: string | null;
        duration_seconds: number;
        interruptions: number;
      }
    | undefined;

  if (!row) return null;
  const endedAt = new Date().toISOString();
  const elapsed = Math.max(
    0,
    Math.floor((new Date(endedAt).getTime() - new Date(row.started_at).getTime()) / 1000)
  );

  db.prepare("UPDATE focus_sessions SET ended_at = ?, duration_seconds = ? WHERE id = ?").run(
    endedAt,
    elapsed,
    sessionId
  );

  return {
    id: row.id,
    date: row.date,
    blockIndex: row.block_index,
    blockTitle: row.block_title,
    roi: row.roi,
    startedAt: row.started_at,
    endedAt,
    durationSeconds: elapsed,
    interruptions: row.interruptions,
  };
}

export function upsertDailyIndex(entry: {
  date: string;
  week: string;
  filePath: string;
  sPlannedMin: number;
  sDoneMin: number;
  avgScore: number | null;
  pendingStreamCount: number;
}) {
  db.prepare(
    `INSERT INTO daily_index (date, week, file_path, s_planned_min, s_done_min, avg_score, pending_stream_count, updated_at)
     VALUES (?, ?, ?, ?, ?, ?, ?, ?)
     ON CONFLICT(date) DO UPDATE SET
       week = excluded.week,
       file_path = excluded.file_path,
       s_planned_min = excluded.s_planned_min,
       s_done_min = excluded.s_done_min,
       avg_score = excluded.avg_score,
       pending_stream_count = excluded.pending_stream_count,
       updated_at = excluded.updated_at`
  ).run(
    entry.date,
    entry.week,
    entry.filePath,
    entry.sPlannedMin,
    entry.sDoneMin,
    entry.avgScore,
    entry.pendingStreamCount,
    new Date().toISOString()
  );
}

// ---- M3: Signal Digest Storage ----

export function listDigestDates(): string[] {
  const rows = db
    .prepare("SELECT DISTINCT date FROM digest_items ORDER BY date DESC")
    .all() as { date: string }[];
  return rows.map((r) => r.date);
}

export function getDigestItemsByDate(date: string): DigestItem[] {
  const rows = db
    .prepare(
      `SELECT uid, date, category, title, source_name, url, published_at, what_happened, why_relevant,
              suggested_action, status, routed_path, created_at
       FROM digest_items WHERE date = ? ORDER BY created_at ASC`
    )
    .all(date) as {
    uid: string;
    date: string;
    category: string;
    title: string;
    source_name: string;
    url: string;
    published_at: string;
    what_happened: string;
    why_relevant: string;
    suggested_action: string;
    status: DigestItemStatus;
    routed_path: string | null;
    created_at: string;
  }[];

  return rows.map((r) => ({
    uid: r.uid,
    date: r.date,
    category: r.category,
    title: r.title,
    sourceName: r.source_name,
    url: r.url,
    publishedAt: r.published_at || "",
    whatHappened: r.what_happened,
    whyRelevant: r.why_relevant,
    suggestedAction: r.suggested_action,
    status: r.status,
    routedPath: r.routed_path,
    createdAt: r.created_at,
  }));
}

export function isDigestUidProcessedBefore(uid: string, currentDate: string): boolean {
  const row = db
    .prepare("SELECT uid, date, status FROM digest_items WHERE uid = ?")
    .get(uid) as { uid: string; date: string; status: string } | undefined;
  if (!row) return false;
  if (row.date !== currentDate) return true;
  return row.status !== "unread";
}

export function replaceUnreadDigestForDate(
  date: string,
  items: Omit<DigestItem, "status" | "routedPath" | "createdAt">[],
  runMeta: DigestRunMeta
) {
  // Keep items already acted upon today (ignored / routed_*), replace unread ones
  db.prepare("DELETE FROM digest_items WHERE date = ? AND status = 'unread'").run(date);

  const insertStmt = db.prepare(
    `INSERT INTO digest_items
      (uid, date, category, title, source_name, url, published_at, what_happened, why_relevant, suggested_action, status, routed_path, created_at)
     VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'unread', NULL, ?)
     ON CONFLICT(uid) DO UPDATE SET
       category = excluded.category,
       title = excluded.title,
       published_at = excluded.published_at,
       what_happened = excluded.what_happened,
       why_relevant = excluded.why_relevant,
       suggested_action = excluded.suggested_action`
  );

  const now = new Date().toISOString();
  for (const item of items) {
    // Skip if already acted on today
    const existing = db
      .prepare("SELECT status FROM digest_items WHERE uid = ?")
      .get(item.uid) as { status: string } | undefined;
    if (existing && existing.status !== "unread") continue;

    insertStmt.run(
      item.uid,
      item.date,
      item.category,
      item.title,
      item.sourceName,
      item.url,
      item.publishedAt || "",
      item.whatHappened,
      item.whyRelevant,
      item.suggestedAction,
      now
    );
  }

  db.prepare(
    `INSERT INTO digest_runs (date, generated_at, mode, fetched_candidates, selected_count, markdown_path, notes)
     VALUES (?, ?, ?, ?, ?, ?, ?)
     ON CONFLICT(date) DO UPDATE SET
       generated_at = excluded.generated_at,
       mode = excluded.mode,
       fetched_candidates = excluded.fetched_candidates,
       selected_count = excluded.selected_count,
       markdown_path = excluded.markdown_path,
       notes = excluded.notes`
  ).run(
    runMeta.date,
    runMeta.generatedAt,
    runMeta.mode,
    runMeta.fetchedCandidates,
    runMeta.selectedCount,
    runMeta.markdownPath,
    runMeta.notes
  );
}

export function getDigestRunMeta(date: string): DigestRunMeta | null {
  const row = db
    .prepare(
      "SELECT date, generated_at, mode, fetched_candidates, selected_count, markdown_path, notes FROM digest_runs WHERE date = ?"
    )
    .get(date) as
    | {
        date: string;
        generated_at: string;
        mode: string;
        fetched_candidates: number;
        selected_count: number;
        markdown_path: string;
        notes: string;
      }
    | undefined;
  if (!row) return null;
  const normMode: DigestRunMeta["mode"] =
    row.mode === "agy"
      ? "agy"
      : row.mode === "deepseek" || row.mode === "llm"
        ? "deepseek"
        : row.mode === "codex" || row.mode === "codex_cli"
          ? "codex"
          : "rule_fallback";
  return {
    date: row.date,
    generatedAt: row.generated_at,
    mode: normMode,
    fetchedCandidates: row.fetched_candidates,
    selectedCount: row.selected_count,
    markdownPath: row.markdown_path,
    notes: row.notes,
  };
}

export function getAppSetting(key: string, defaultVal = ""): string {
  const row = db
    .prepare("SELECT value FROM app_settings WHERE key = ?")
    .get(key) as { value: string } | undefined;
  return row ? row.value : defaultVal;
}

export function setAppSetting(key: string, value: string): void {
  db.prepare(
    `INSERT INTO app_settings (key, value, updated_at)
     VALUES (?, ?, ?)
     ON CONFLICT(key) DO UPDATE SET value = excluded.value, updated_at = excluded.updated_at`
  ).run(key, value, new Date().toISOString());
}

export function updateDigestItemStatus(
  uid: string,
  status: DigestItemStatus,
  routedPath: string | null = null
): DigestItem | null {
  db.prepare("UPDATE digest_items SET status = ?, routed_path = ? WHERE uid = ?").run(
    status,
    routedPath,
    uid
  );
  const row = db
    .prepare("SELECT date FROM digest_items WHERE uid = ?")
    .get(uid) as { date: string } | undefined;
  if (!row) return null;
  return getDigestItemsByDate(row.date).find((i) => i.uid === uid) ?? null;
}
