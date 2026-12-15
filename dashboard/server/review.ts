import { db, getFitnessCheckin, getNutritionCheckin } from "./db.js";
import { getTodayDateStr, listAvailableDates, parseDailyLog } from "./markdown.js";
import type {
  DailyScorePoint,
  HeatmapDayCell,
  PeriodSlotEfficiency,
  ReviewPayload,
  RoiBreakdownItem,
  RoiLevel,
} from "../shared/types.js";

function shiftDate(baseDateStr: string, offsetDays: number): string {
  const [y, m, d] = baseDateStr.split("-").map(Number);
  const dt = new Date(Date.UTC(y, m - 1, d + offsetDays));
  const yy = dt.getUTCFullYear();
  const mm = String(dt.getUTCMonth() + 1).padStart(2, "0");
  const dd = String(dt.getUTCDate()).padStart(2, "0");
  return `${yy}-${mm}-${dd}`;
}

function startHourOf(hhmm: string): number {
  const [h] = hhmm.split(":").map(Number);
  return Number.isNaN(h) ? 12 : h;
}

export function buildReviewPayload(rangeDays = 30): ReviewPayload {
  const todayStr = getTodayDateStr();
  const cutoffDate = shiftDate(todayStr, -(rangeDays - 1));
  const allDates = listAvailableDates();
  const inRangeDates = allDates.filter((d) => d >= cutoffDate && d <= todayStr).sort();

  const roiMap: Record<RoiLevel, RoiBreakdownItem> = {
    S: {
      roi: "S",
      plannedMinutes: 0,
      executedMinutes: 0,
      abortedMinutes: 0,
      plannedBlocks: 0,
      executedBlocks: 0,
      abortedBlocks: 0,
    },
    A: {
      roi: "A",
      plannedMinutes: 0,
      executedMinutes: 0,
      abortedMinutes: 0,
      plannedBlocks: 0,
      executedBlocks: 0,
      abortedBlocks: 0,
    },
    B: {
      roi: "B",
      plannedMinutes: 0,
      executedMinutes: 0,
      abortedMinutes: 0,
      plannedBlocks: 0,
      executedBlocks: 0,
      abortedBlocks: 0,
    },
    C: {
      roi: "C",
      plannedMinutes: 0,
      executedMinutes: 0,
      abortedMinutes: 0,
      plannedBlocks: 0,
      executedBlocks: 0,
      abortedBlocks: 0,
    },
  };

  const slotAcc: Record<
    "morning" | "afternoon" | "evening",
    { label: string; total: number; executed: number; aborted: number; scoreSum: number; scoredCount: number }
  > = {
    morning: { label: "上午 (<12:00)", total: 0, executed: 0, aborted: 0, scoreSum: 0, scoredCount: 0 },
    afternoon: {
      label: "下午 (12:00-18:00)",
      total: 0,
      executed: 0,
      aborted: 0,
      scoreSum: 0,
      scoredCount: 0,
    },
    evening: { label: "晚间 (≥18:00)", total: 0, executed: 0, aborted: 0, scoreSum: 0, scoredCount: 0 },
  };

  const dailyTrend: DailyScorePoint[] = [];
  let reviewedDays = 0;
  let allScoreSum = 0;
  let allScoreCount = 0;

  const logCache = new Map<string, ReturnType<typeof parseDailyLog>>();
  for (const d of allDates) {
    logCache.set(d, parseDailyLog(d));
  }

  for (const d of inRangeDates) {
    const log = logCache.get(d)!;
    if (log.ritualStatus.reviewed) reviewedDays += 1;

    let dayScoreSum = 0;
    let dayScoreCount = 0;
    let sPlanned = 0;
    let sExec = 0;

    for (const blk of log.blocks) {
      const bucket = roiMap[blk.roi];
      bucket.plannedMinutes += blk.durationMinutes;
      bucket.plannedBlocks += 1;
      if (blk.roi === "S") sPlanned += blk.durationMinutes;

      const isAborted =
        blk.score === 0 ||
        (d < todayStr && blk.score === null) ||
        /未执行|顺延|挂零/.test(blk.actual);

      const h = startHourOf(blk.start);
      const slotKey: "morning" | "afternoon" | "evening" =
        h < 12 ? "morning" : h < 18 ? "afternoon" : "evening";
      slotAcc[slotKey].total += 1;

      if (isAborted) {
        bucket.abortedMinutes += blk.durationMinutes;
        bucket.abortedBlocks += 1;
        slotAcc[slotKey].aborted += 1;
      } else if (blk.score !== null && blk.score > 0) {
        bucket.executedMinutes += blk.durationMinutes;
        bucket.executedBlocks += 1;
        if (blk.roi === "S") sExec += blk.durationMinutes;
        slotAcc[slotKey].executed += 1;
      }

      if (blk.score !== null) {
        dayScoreSum += blk.score;
        dayScoreCount += 1;
        allScoreSum += blk.score;
        allScoreCount += 1;
        slotAcc[slotKey].scoreSum += blk.score;
        slotAcc[slotKey].scoredCount += 1;
      }
    }

    dailyTrend.push({
      date: d,
      avgScore: dayScoreCount > 0 ? Number((dayScoreSum / dayScoreCount).toFixed(1)) : null,
      sPlannedMinutes: sPlanned,
      sExecutedMinutes: sExec,
      totalBlocks: log.blocks.length,
    });
  }

  // Build 16-week (112 days) heatmap ending today
  const heatmapDays = 112;
  const heatmap: HeatmapDayCell[] = [];

  const nutritionRows = new Map<string, number>();
  for (const r of db
    .prepare("SELECT date, meals_json, extra_protein FROM nutrition_checkins")
    .all() as { date: string; meals_json: string; extra_protein: number }[]) {
    const n = getNutritionCheckin(r.date);
    nutritionRows.set(r.date, n.totalProtein);
  }

  const fitnessDates = new Set<string>();
  for (const r of db
    .prepare("SELECT date, workouts_json FROM fitness_checkins")
    .all() as { date: string; workouts_json: string }[]) {
    const f = getFitnessCheckin(r.date);
    if (f.workouts.length > 0) fitnessDates.add(r.date);
  }

  let proteinReachedInRange = 0;
  let workoutDaysInRange = 0;

  for (let offset = -(heatmapDays - 1); offset <= 0; offset++) {
    const d = shiftDate(todayStr, offset);
    const log = logCache.get(d);
    const hasLog = Boolean(log && log.exists);
    const reviewed = Boolean(log?.ritualStatus.reviewed);

    const sBlocks = log?.blocks.filter((b) => b.roi === "S") ?? [];
    const sExecuted = sBlocks.some((b) => b.score !== null && b.score > 0);
    const sAborted = sBlocks.length > 0 && !sExecuted;

    const scored = log?.blocks.filter((b) => b.score !== null) ?? [];
    const avgScore =
      scored.length > 0
        ? Number((scored.reduce((sum, b) => sum + (b.score ?? 0), 0) / scored.length).toFixed(1))
        : null;

    // Combine SQLite check-in with Markdown stream fallback
    let proteinGrams = nutritionRows.get(d) ?? 0;
    if (proteinGrams === 0 && log) {
      const hasProteinNote = log.stream.some((s) =>
        /蛋白补给到位|120\s*g/.test(s.content)
      );
      if (hasProteinNote) proteinGrams = 120;
    }
    const proteinReached = proteinGrams >= 110;

    const workoutDone =
      fitnessDates.has(d) || Boolean(log?.stream.some((s) => s.tag === "健身"));

    if (d >= cutoffDate) {
      if (proteinReached) proteinReachedInRange += 1;
      if (workoutDone) workoutDaysInRange += 1;
    }

    heatmap.push({
      date: d,
      hasLog,
      reviewed,
      sExecuted,
      sAborted,
      proteinReached,
      proteinGrams,
      workoutDone,
      avgScore,
    });
  }

  const sPlannedTotal = roiMap.S.plannedMinutes;
  const sExecTotal = roiMap.S.executedMinutes;
  const sExecutionRatePct =
    sPlannedTotal > 0 ? Math.round((sExecTotal / sPlannedTotal) * 100) : 0;

  const slotEfficiency: PeriodSlotEfficiency[] = (
    ["morning", "afternoon", "evening"] as const
  ).map((key) => {
    const acc = slotAcc[key];
    return {
      slot: key,
      label: acc.label,
      totalBlocks: acc.total,
      executedBlocks: acc.executed,
      abortedBlocks: acc.aborted,
      avgScore:
        acc.scoredCount > 0 ? Number((acc.scoreSum / acc.scoredCount).toFixed(1)) : null,
      abortRatePct: acc.total > 0 ? Math.round((acc.aborted / acc.total) * 100) : 0,
    };
  });

  return {
    rangeDays,
    summary: {
      loggedDays: inRangeDates.length,
      reviewedDays,
      sPlannedMinutes: sPlannedTotal,
      sExecutedMinutes: sExecTotal,
      sExecutionRatePct,
      overallAvgScore:
        allScoreCount > 0 ? Number((allScoreSum / allScoreCount).toFixed(1)) : null,
      proteinReachedDays: proteinReachedInRange,
      workoutDays: workoutDaysInRange,
    },
    roiBreakdown: [roiMap.S, roiMap.A, roiMap.B, roiMap.C],
    dailyTrend,
    slotEfficiency,
    heatmap,
  };
}
