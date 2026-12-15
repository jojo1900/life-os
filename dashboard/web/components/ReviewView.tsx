import { useCallback, useEffect, useState } from "react";
import {
  Activity,
  AlertCircle,
  CheckCircle2,
  Clock,
  Dumbbell,
  Flame,
  TrendingUp,
  Utensils,
} from "lucide-react";
import type { HeatmapDayCell, ReviewPayload } from "@shared/types";
import { api } from "../api";

interface Props {
  refreshTick: number;
  onJumpToDate: (date: string) => void;
}

type HeatmapMode = "ritual" | "stier" | "protein" | "fitness";

function formatHours(minutes: number): string {
  if (minutes === 0) return "0h";
  const h = (minutes / 60).toFixed(1);
  return `${h.endsWith(".0") ? h.slice(0, -2) : h}h`;
}

function heatmapCellColor(cell: HeatmapDayCell, mode: HeatmapMode): string {
  if (mode === "ritual") {
    if (cell.reviewed) return "bg-emerald-500";
    if (cell.hasLog) return "bg-emerald-500/40";
    return "bg-zinc-200/80 dark:bg-zinc-800/80";
  }
  if (mode === "stier") {
    if (cell.sExecuted) return "bg-amber-500";
    if (cell.sAborted) return "bg-rose-500/80";
    return "bg-zinc-200/80 dark:bg-zinc-800/80";
  }
  if (mode === "protein") {
    if (cell.proteinReached) return "bg-emerald-500";
    if (cell.proteinGrams > 0) return "bg-amber-500/50";
    return "bg-zinc-200/80 dark:bg-zinc-800/80";
  }
  if (cell.workoutDone) return "bg-sky-500";
  return "bg-zinc-200/80 dark:bg-zinc-800/80";
}

export function ReviewView({ refreshTick, onJumpToDate }: Props) {
  const [days, setDays] = useState<number>(30);
  const [data, setData] = useState<ReviewPayload | null>(null);
  const [loading, setLoading] = useState(true);
  const [heatmapMode, setHeatmapMode] = useState<HeatmapMode>("stier");

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = await api.getReview(days);
      setData(res);
    } finally {
      setLoading(false);
    }
  }, [days]);

  useEffect(() => {
    void load();
  }, [load, refreshTick]);

  if (loading && !data) {
    return <div className="py-20 text-center text-sm text-zinc-500">正在聚合复盘数据...</div>;
  }
  if (!data) return null;

  const maxRoiMin = Math.max(
    60,
    ...data.roiBreakdown.map((r) => r.plannedMinutes)
  );

  // Organize 112 days into 16 columns of 7 days
  const weeks: HeatmapDayCell[][] = [];
  for (let i = 0; i < data.heatmap.length; i += 7) {
    weeks.push(data.heatmap.slice(i, i + 7));
  }

  return (
    <div className="mx-auto max-w-6xl space-y-5">
      {/* Header & Range Selector */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-base font-semibold">复盘与校准（Review & Calibration）</h1>
          <p className="text-xs text-zinc-500">
            剥离 0/10 流产块，对比「计划投入」与「真实兑现」，定位高精力时段
          </p>
        </div>

        <div className="inline-flex rounded-lg border border-zinc-200 bg-white p-0.5 dark:border-zinc-800 dark:bg-zinc-900">
          {[7, 30, 90].map((d) => (
            <button
              key={d}
              type="button"
              onClick={() => setDays(d)}
              className={`rounded-md px-3 py-1 text-xs font-medium transition ${
                days === d
                  ? "bg-zinc-900 text-zinc-50 dark:bg-zinc-800 dark:text-zinc-100"
                  : "text-zinc-500 hover:text-zinc-900 dark:hover:text-zinc-200"
              }`}
            >
              近 {d} 天
            </button>
          ))}
        </div>
      </div>

      {/* 4 North-Star Metric Cards */}
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <div className="rounded-xl border border-zinc-200 bg-white p-4 dark:border-zinc-800/90 dark:bg-zinc-900/60">
          <div className="flex items-center justify-between text-xs text-zinc-500">
            <span>S 级高杠杆兑现率</span>
            <Flame className="h-4 w-4 text-amber-500" />
          </div>
          <div className="mt-2 flex items-baseline gap-2">
            <span className="font-mono text-2xl font-bold text-amber-500">
              {data.summary.sExecutionRatePct}%
            </span>
            <span className="font-mono text-xs text-zinc-500">
              {formatHours(data.summary.sExecutedMinutes)} /{" "}
              {formatHours(data.summary.sPlannedMinutes)}
            </span>
          </div>
        </div>

        <div className="rounded-xl border border-zinc-200 bg-white p-4 dark:border-zinc-800/90 dark:bg-zinc-900/60">
          <div className="flex items-center justify-between text-xs text-zinc-500">
            <span>平均时间块评分</span>
            <TrendingUp className="h-4 w-4 text-indigo-500" />
          </div>
          <div className="mt-2 flex items-baseline gap-2">
            <span className="font-mono text-2xl font-bold">
              {data.summary.overallAvgScore ?? "-"}
            </span>
            <span className="text-xs text-zinc-500">/ 10 分</span>
          </div>
        </div>

        <div className="rounded-xl border border-zinc-200 bg-white p-4 dark:border-zinc-800/90 dark:bg-zinc-900/60">
          <div className="flex items-center justify-between text-xs text-zinc-500">
            <span>日志与晚间复盘闭环</span>
            <CheckCircle2 className="h-4 w-4 text-emerald-500" />
          </div>
          <div className="mt-2 flex items-baseline gap-2">
            <span className="font-mono text-2xl font-bold">{data.summary.reviewedDays}</span>
            <span className="text-xs text-zinc-500">
              / {data.summary.loggedDays} 篇已复盘
            </span>
          </div>
        </div>

        <div className="rounded-xl border border-zinc-200 bg-white p-4 dark:border-zinc-800/90 dark:bg-zinc-900/60">
          <div className="flex items-center justify-between text-xs text-zinc-500">
            <span>身体底盘（蛋白 / 训练）</span>
            <Activity className="h-4 w-4 text-sky-500" />
          </div>
          <div className="mt-2 flex items-baseline gap-3 font-mono">
            <span className="text-lg font-bold text-emerald-500">
              {data.summary.proteinReachedDays}d 蛋白
            </span>
            <span className="text-lg font-bold text-sky-500">
              {data.summary.workoutDays}d 训练
            </span>
          </div>
        </div>
      </div>

      {/* Middle Row: ROI Planned vs Executed + Time-of-Day Slot Efficiency */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        {/* ROI Planned vs Executed */}
        <section className="rounded-xl border border-zinc-200 bg-white p-4 lg:col-span-7 dark:border-zinc-800/90 dark:bg-zinc-900/60">
          <div className="mb-3 flex items-center justify-between">
            <h2 className="text-sm font-semibold">ROI 时间结构：计划 vs 实际兑现 vs 被挤占</h2>
            <div className="flex items-center gap-3 text-[11px] text-zinc-500">
              <span className="flex items-center gap-1">
                <span className="h-2 w-2 rounded-xs bg-amber-500" /> 已兑现
              </span>
              <span className="flex items-center gap-1">
                <span className="h-2 w-2 rounded-xs bg-rose-500/75" /> 流产/被挤占(0分)
              </span>
            </div>
          </div>

          <div className="space-y-3.5">
            {data.roiBreakdown.map((item) => {
              const execWidth = Math.round((item.executedMinutes / maxRoiMin) * 100);
              const abortWidth = Math.round((item.abortedMinutes / maxRoiMin) * 100);
              return (
                <div key={item.roi} className="space-y-1.5">
                  <div className="flex items-center justify-between text-xs">
                    <span className="font-mono font-semibold">
                      ROI:{item.roi}{" "}
                      <span className="font-sans font-normal text-zinc-500">
                        （兑现 {item.executedBlocks}/{item.plannedBlocks} 块）
                      </span>
                    </span>
                    <span className="font-mono text-zinc-500">
                      兑现 {formatHours(item.executedMinutes)} / 计划{" "}
                      {formatHours(item.plannedMinutes)}
                      {item.abortedMinutes > 0 && (
                        <span className="ml-1.5 text-rose-500">
                          (流产 {formatHours(item.abortedMinutes)})
                        </span>
                      )}
                    </span>
                  </div>

                  <div className="flex h-2.5 w-full overflow-hidden rounded-full bg-zinc-100 dark:bg-zinc-800">
                    <div
                      className={
                        item.roi === "S"
                          ? "bg-amber-500 transition-all"
                          : item.roi === "A"
                            ? "bg-indigo-500 transition-all"
                            : "bg-zinc-500 transition-all"
                      }
                      style={{ width: `${execWidth}%` }}
                    />
                    <div
                      className="bg-rose-500/75 transition-all"
                      style={{ width: `${abortWidth}%` }}
                    />
                  </div>
                </div>
              );
            })}
          </div>
        </section>

        {/* Period Slot Efficiency */}
        <section className="rounded-xl border border-zinc-200 bg-white p-4 lg:col-span-5 dark:border-zinc-800/90 dark:bg-zinc-900/60">
          <div className="mb-3 flex items-center justify-between">
            <h2 className="text-sm font-semibold">分时段执行效率（排程校准）</h2>
            <Clock className="h-4 w-4 text-zinc-400" />
          </div>

          <div className="space-y-2.5">
            {data.slotEfficiency.map((slot) => {
              const highAbort = slot.abortRatePct >= 40;
              return (
                <div
                  key={slot.slot}
                  className="flex items-center justify-between rounded-lg border border-zinc-200/80 bg-zinc-50/70 px-3 py-2.5 dark:border-zinc-800 dark:bg-zinc-950/50"
                >
                  <div>
                    <div className="text-xs font-semibold">{slot.label}</div>
                    <div className="mt-0.5 text-[11px] text-zinc-500">
                      共排 {slot.totalBlocks} 块 · 兑现 {slot.executedBlocks} · 流产{" "}
                      {slot.abortedBlocks}
                    </div>
                  </div>
                  <div className="text-right font-mono">
                    <div className="text-sm font-bold">
                      均分 {slot.avgScore !== null ? slot.avgScore : "-"}
                    </div>
                    <div
                      className={`text-[11px] ${
                        highAbort ? "font-semibold text-rose-500" : "text-zinc-500"
                      }`}
                    >
                      流产率 {slot.abortRatePct}%
                    </div>
                  </div>
                </div>
              );
            })}
          </div>

          {data.slotEfficiency.find((s) => s.slot === "afternoon" && s.abortRatePct >= 40) && (
            <div className="mt-3 flex items-start gap-2 rounded-lg bg-amber-500/10 p-2.5 text-[11px] text-amber-700 dark:text-amber-300">
              <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
              <span>
                数据显示下午时段流产率偏高，建议把 `ROI:S` 深度学习或 AI 提效块前置到早间第一块。
              </span>
            </div>
          )}
        </section>
      </div>

      {/* Daily Trend Bar Strip */}
      {data.dailyTrend.length > 0 && (
        <section className="rounded-xl border border-zinc-200 bg-white p-4 dark:border-zinc-800/90 dark:bg-zinc-900/60">
          <div className="mb-3 flex items-center justify-between">
            <h2 className="text-sm font-semibold">每日执行分趋势（点击日期可跳转当日日志）</h2>
            <span className="text-xs text-zinc-500">已记录 {data.dailyTrend.length} 天</span>
          </div>
          <div className="flex items-end gap-2 overflow-x-auto pb-1 pt-4">
            {data.dailyTrend.map((pt) => {
              const score = pt.avgScore ?? 0;
              const heightPct = Math.max(8, Math.round((score / 10) * 100));
              return (
                <button
                  key={pt.date}
                  type="button"
                  onClick={() => onJumpToDate(pt.date)}
                  className="group flex min-w-[44px] flex-col items-center gap-1.5"
                  title={`${pt.date} · 均分 ${pt.avgScore ?? "-"} · S级兑现 ${pt.sExecutedMinutes}/${pt.sPlannedMinutes}m`}
                >
                  <span className="font-mono text-[10px] text-zinc-500 group-hover:text-amber-500">
                    {pt.avgScore ?? "-"}
                  </span>
                  <div className="flex h-20 w-5 items-end rounded bg-zinc-100 p-0.5 dark:bg-zinc-800/80">
                    <div
                      className={`w-full rounded-xs transition-all ${
                        score >= 7
                          ? "bg-emerald-500"
                          : score > 0
                            ? "bg-amber-500"
                            : "bg-rose-500/70"
                      }`}
                      style={{ height: `${heightPct}%` }}
                    />
                  </div>
                  <span className="font-mono text-[10px] text-zinc-500">
                    {pt.date.slice(5)}
                  </span>
                </button>
              );
            })}
          </div>
        </section>
      )}

      {/* 16-Week Multi-Dimension Heatmap */}
      <section className="rounded-xl border border-zinc-200 bg-white p-4 dark:border-zinc-800/90 dark:bg-zinc-900/60">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-sm font-semibold">近 16 周节律热力图</h2>
            <p className="text-[11px] text-zinc-500">点击任意方格直接回溯当天驾驶舱</p>
          </div>

          <div className="flex flex-wrap gap-1.5">
            {(
              [
                ["stier", "S 级兑现 (金=兑现 / 红=跳票)", Flame],
                ["ritual", "日志与复盘", CheckCircle2],
                ["protein", "120g 蛋白达标", Utensils],
                ["fitness", "健身打卡", Dumbbell],
              ] as const
            ).map(([key, label, Icon]) => (
              <button
                key={key}
                type="button"
                onClick={() => setHeatmapMode(key)}
                className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 text-xs font-medium transition ${
                  heatmapMode === key
                    ? "bg-zinc-900 text-zinc-50 dark:bg-zinc-800 dark:text-zinc-100"
                    : "bg-zinc-100 text-zinc-600 hover:bg-zinc-200 dark:bg-zinc-900 dark:text-zinc-400 dark:hover:bg-zinc-800"
                }`}
              >
                <Icon className="h-3 w-3" />
                {label}
              </button>
            ))}
          </div>
        </div>

        <div className="flex gap-1.5 overflow-x-auto py-2">
          {weeks.map((week, wIdx) => (
            <div key={wIdx} className="flex flex-col gap-1.5">
              {week.map((cell) => (
                <button
                  key={cell.date}
                  type="button"
                  onClick={() => onJumpToDate(cell.date)}
                  title={`${cell.date} | 日志:${cell.hasLog ? "有" : "无"} | 均分:${cell.avgScore ?? "-"} | 蛋白:${cell.proteinGrams}g | 训练:${cell.workoutDone ? "✓" : "-"}`}
                  className={`h-3.5 w-3.5 rounded-xs transition hover:ring-2 hover:ring-amber-400 ${heatmapCellColor(
                    cell,
                    heatmapMode
                  )}`}
                />
              ))}
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}
