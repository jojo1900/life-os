import { useState } from "react";
import { Check, Dumbbell, Minus, Plus, Send, Utensils } from "lucide-react";
import {
  MEAL_PRESETS,
  WORKOUT_PRESETS,
  type FitnessCheckin,
  type MealPreset,
  type NutritionCheckin,
  type WeeklyFitnessSummary,
  type WorkoutType,
} from "@shared/types";

interface Props {
  date: string;
  nutrition: NutritionCheckin;
  fitness: FitnessCheckin;
  weeklyFitness: WeeklyFitnessSummary;
  onUpdateNutrition: (payload: {
    meals?: Partial<Record<MealPreset["id"], boolean>>;
    extraProtein?: number;
    note?: string;
    syncToStream?: boolean;
  }) => Promise<void>;
  onUpdateFitness: (payload: {
    workouts?: WorkoutType[];
    weightKg?: number | null;
    note?: string;
    syncToStream?: boolean;
  }) => Promise<void>;
}

export function BaselineCheckins({
  nutrition,
  fitness,
  weeklyFitness,
  onUpdateNutrition,
  onUpdateFitness,
}: Props) {
  const [weightInput, setWeightInput] = useState(
    fitness.weightKg !== null ? String(fitness.weightKg) : ""
  );
  const [syncingNutrition, setSyncingNutrition] = useState(false);
  const [syncingFitness, setSyncingFitness] = useState(false);

  const proteinPct = Math.min(100, Math.round((nutrition.totalProtein / nutrition.targetProtein) * 100));
  const proteinReached = nutrition.totalProtein >= 110;

  function toggleWorkout(id: WorkoutType) {
    const exists = fitness.workouts.includes(id);
    const next = exists
      ? fitness.workouts.filter((w) => w !== id)
      : [...fitness.workouts, id];
    void onUpdateFitness({ workouts: next });
  }

  return (
    <div className="space-y-4">
      {/* Nutrition Card */}
      <section className="rounded-xl border border-zinc-200 bg-white p-4 dark:border-zinc-800/90 dark:bg-zinc-900/60">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Utensils className="h-4 w-4 text-emerald-500" />
            <h3 className="text-sm font-semibold text-zinc-900 dark:text-zinc-100">
              饮食底盘打卡
            </h3>
          </div>
          <div className="flex items-baseline gap-1 font-mono text-xs">
            <span
              className={
                proteinReached
                  ? "text-base font-bold text-emerald-500"
                  : "text-base font-bold text-zinc-900 dark:text-zinc-100"
              }
            >
              {nutrition.totalProtein}g
            </span>
            <span className="text-zinc-500">/ {nutrition.targetProtein}g</span>
          </div>
        </div>

        {/* Progress Bar */}
        <div className="mt-2.5 h-1.5 w-full overflow-hidden rounded-full bg-zinc-200 dark:bg-zinc-800">
          <div
            className={`h-full rounded-full transition-all duration-300 ${
              proteinReached ? "bg-emerald-500" : "bg-amber-500"
            }`}
            style={{ width: `${proteinPct}%` }}
          />
        </div>

        {/* 4-meal Baseline Toggles */}
        <div className="mt-3 grid grid-cols-2 gap-2">
          {MEAL_PRESETS.map((meal) => {
            const active = nutrition.meals[meal.id];
            return (
              <button
                key={meal.id}
                type="button"
                onClick={() => void onUpdateNutrition({ meals: { [meal.id]: !active } })}
                title={meal.description}
                className={`flex items-center justify-between rounded-lg border px-2.5 py-2 text-left text-xs transition ${
                  active
                    ? "border-emerald-500/40 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300"
                    : "border-zinc-200 bg-zinc-50 text-zinc-700 hover:border-zinc-300 dark:border-zinc-800 dark:bg-zinc-950/60 dark:text-zinc-300 dark:hover:border-zinc-700"
                }`}
              >
                <div className="min-w-0">
                  <div className="font-medium truncate">{meal.label}</div>
                  <div className="text-[11px] text-zinc-500">+{meal.protein}g</div>
                </div>
                {active && <Check className="h-3.5 w-3.5 shrink-0 text-emerald-500" />}
              </button>
            );
          })}
        </div>

        {/* Quick Protein Adjust + Sync */}
        <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-zinc-200/80 pt-2.5 dark:border-zinc-800/80">
          <div className="flex items-center gap-1">
            <button
              type="button"
              onClick={() =>
                void onUpdateNutrition({ extraProtein: nutrition.extraProtein + 25 })
              }
              className="inline-flex items-center gap-0.5 rounded bg-zinc-100 px-2 py-1 text-[11px] font-medium text-zinc-700 hover:bg-zinc-200 dark:bg-zinc-800 dark:text-zinc-300 dark:hover:bg-zinc-700"
            >
              <Plus className="h-3 w-3" /> 25g 蛋白粉
            </button>
            <button
              type="button"
              onClick={() =>
                void onUpdateNutrition({ extraProtein: nutrition.extraProtein + 12 })
              }
              className="inline-flex items-center gap-0.5 rounded bg-zinc-100 px-2 py-1 text-[11px] font-medium text-zinc-700 hover:bg-zinc-200 dark:bg-zinc-800 dark:text-zinc-300 dark:hover:bg-zinc-700"
            >
              <Plus className="h-3 w-3" /> 12g
            </button>
            {nutrition.extraProtein !== 0 && (
              <button
                type="button"
                onClick={() =>
                  void onUpdateNutrition({ extraProtein: Math.max(0, nutrition.extraProtein - 10) })
                }
                className="inline-flex items-center rounded bg-zinc-100 px-1.5 py-1 text-[11px] text-zinc-500 hover:bg-zinc-200 dark:bg-zinc-800 dark:hover:bg-zinc-700"
                title="减 10g"
              >
                <Minus className="h-3 w-3" />
              </button>
            )}
          </div>

          <button
            type="button"
            disabled={syncingNutrition || nutrition.totalProtein === 0}
            onClick={async () => {
              setSyncingNutrition(true);
              try {
                await onUpdateNutrition({ syncToStream: true });
              } finally {
                setSyncingNutrition(false);
              }
            }}
            className="inline-flex items-center gap-1 rounded px-2 py-1 text-[11px] font-medium text-emerald-600 hover:bg-emerald-500/10 disabled:opacity-40 dark:text-emerald-400"
          >
            <Send className="h-3 w-3" />
            {nutrition.syncedToStream ? "已同步流水" : "写回流水"}
          </button>
        </div>
      </section>

      {/* Fitness Card */}
      <section className="rounded-xl border border-zinc-200 bg-white p-4 dark:border-zinc-800/90 dark:bg-zinc-900/60">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Dumbbell className="h-4 w-4 text-sky-500" />
            <h3 className="text-sm font-semibold text-zinc-900 dark:text-zinc-100">
              健身周分化打卡
            </h3>
          </div>
          <span className="font-mono text-[11px] text-zinc-500">{weeklyFitness.week}</span>
        </div>

        {/* Weekly Split Status Pills */}
        <div className="mt-2.5 flex items-center gap-1.5 text-[11px]">
          {(
            [
              ["back", "背"],
              ["chest", "胸"],
              ["legs", "腿"],
            ] as const
          ).map(([key, label]) => {
            const done = weeklyFitness.mainDone[key];
            return (
              <span
                key={key}
                className={`rounded-md px-2 py-0.5 font-medium ${
                  done
                    ? "bg-sky-500/15 text-sky-600 ring-1 ring-sky-500/30 dark:text-sky-300"
                    : "bg-zinc-100 text-zinc-500 dark:bg-zinc-800/80 dark:text-zinc-500"
                }`}
              >
                {label} {done ? "✓" : "·"}
              </span>
            );
          })}
          <span
            className={`ml-auto rounded-md px-2 py-0.5 font-medium ${
              weeklyFitness.microCount >= 1
                ? "bg-emerald-500/15 text-emerald-600 dark:text-emerald-300"
                : "bg-zinc-100 text-zinc-500 dark:bg-zinc-800/80"
            }`}
          >
            臂腹微训 {weeklyFitness.microCount}/2
          </span>
        </div>

        {/* Today Workout Toggles */}
        <div className="mt-3 grid grid-cols-2 gap-2">
          {WORKOUT_PRESETS.map((w) => {
            const active = fitness.workouts.includes(w.id);
            return (
              <button
                key={w.id}
                type="button"
                onClick={() => toggleWorkout(w.id)}
                title={w.hint}
                className={`flex items-center justify-between rounded-lg border px-2.5 py-2 text-left text-xs transition ${
                  active
                    ? "border-sky-500/40 bg-sky-500/10 text-sky-700 dark:text-sky-300"
                    : "border-zinc-200 bg-zinc-50 text-zinc-700 hover:border-zinc-300 dark:border-zinc-800 dark:bg-zinc-950/60 dark:text-zinc-300 dark:hover:border-zinc-700"
                }`}
              >
                <span className="font-medium truncate">{w.label}</span>
                {active && <Check className="h-3.5 w-3.5 shrink-0 text-sky-500" />}
              </button>
            );
          })}
        </div>

        {/* Weight + Sync */}
        <div className="mt-3 flex items-center justify-between gap-2 border-t border-zinc-200/80 pt-2.5 dark:border-zinc-800/80">
          <div className="flex items-center gap-1.5">
            <span className="text-[11px] text-zinc-500">体重(kg)</span>
            <input
              type="number"
              step="0.1"
              value={weightInput}
              onChange={(e) => setWeightInput(e.target.value)}
              onBlur={() => {
                const parsed = weightInput.trim() ? Number(weightInput) : null;
                if (parsed !== fitness.weightKg && (parsed === null || !Number.isNaN(parsed))) {
                  void onUpdateFitness({ weightKg: parsed });
                }
              }}
              placeholder="68.5"
              className="w-16 rounded border border-zinc-200 bg-zinc-50 px-1.5 py-0.5 font-mono text-xs text-zinc-900 focus:border-sky-500 focus:outline-none dark:border-zinc-800 dark:bg-zinc-950 dark:text-zinc-100"
            />
          </div>

          <button
            type="button"
            disabled={syncingFitness || (fitness.workouts.length === 0 && !fitness.weightKg)}
            onClick={async () => {
              setSyncingFitness(true);
              try {
                await onUpdateFitness({ syncToStream: true });
              } finally {
                setSyncingFitness(false);
              }
            }}
            className="inline-flex items-center gap-1 rounded px-2 py-1 text-[11px] font-medium text-sky-600 hover:bg-sky-500/10 disabled:opacity-40 dark:text-sky-400"
          >
            <Send className="h-3 w-3" />
            {fitness.syncedToStream ? "已同步流水" : "写回流水"}
          </button>
        </div>
      </section>
    </div>
  );
}
