import { useEffect, useState } from "react";
import { CheckCircle2, Circle, Flame, Inbox, ShieldAlert, Square, X } from "lucide-react";
import type { CoreBlock, FocusSession } from "@shared/types";

interface Props {
  session: FocusSession;
  block: CoreBlock | null;
  onInterrupt: (content: string) => Promise<void>;
  onEnd: (score?: number, actual?: string) => Promise<void>;
  onMinimize: () => void;
}

function formatSeconds(total: number): string {
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  if (h > 0) {
    return `${String(h).padStart(2, "0")}:${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
  }
  return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}

export function FocusModeOverlay({ session, block, onInterrupt, onEnd, onMinimize }: Props) {
  const [elapsed, setElapsed] = useState(() =>
    Math.max(0, Math.floor((Date.now() - new Date(session.startedAt).getTime()) / 1000))
  );
  const [checkedSteps, setCheckedSteps] = useState<Record<number, boolean>>({});
  const [interruptText, setInterruptText] = useState("");
  const [submittingInterrupt, setSubmittingInterrupt] = useState(false);

  const [finishing, setFinishing] = useState(false);
  const [score, setScore] = useState<number>(block?.score ?? 8);
  const [actual, setActual] = useState<string>(block?.actual ?? "");

  useEffect(() => {
    const timer = setInterval(() => {
      setElapsed(
        Math.max(0, Math.floor((Date.now() - new Date(session.startedAt).getTime()) / 1000))
      );
    }, 1000);
    return () => clearInterval(timer);
  }, [session.startedAt]);

  async function handleInterruptSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!interruptText.trim() || submittingInterrupt) return;
    setSubmittingInterrupt(true);
    try {
      await onInterrupt(interruptText.trim());
      setInterruptText("");
    } finally {
      setSubmittingInterrupt(false);
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex flex-col bg-zinc-950/95 text-zinc-100 backdrop-blur-md">
      {/* Top Bar */}
      <div className="flex items-center justify-between border-b border-zinc-800/80 px-6 py-4">
        <div className="flex items-center gap-3">
          <span className="inline-flex items-center gap-1.5 rounded-full bg-amber-500/15 px-3 py-1 text-xs font-medium text-amber-400 ring-1 ring-amber-500/30">
            <Flame className="h-3.5 w-3.5" />
            FOCUS MODE · ROI:{session.roi}
          </span>
          <span className="text-xs text-zinc-400">
            信号简报与低优杂项已静音 · 已暂存打断 {session.interruptions} 次
          </span>
        </div>
        <button
          onClick={onMinimize}
          className="inline-flex items-center gap-1.5 rounded-md px-2.5 py-1.5 text-xs text-zinc-400 hover:bg-zinc-800 hover:text-zinc-200"
        >
          <X className="h-4 w-4" />
          最小化
        </button>
      </div>

      {/* Main Content */}
      <div className="mx-auto flex w-full max-w-2xl flex-1 flex-col justify-center gap-8 px-6 py-8">
        <div className="text-center">
          <div className="font-mono text-6xl font-semibold tracking-tight text-zinc-50 tabular-nums">
            {formatSeconds(elapsed)}
          </div>
          <h2 className="mt-4 text-xl font-semibold text-zinc-100">{session.blockTitle}</h2>
          {block?.expected && (
            <p className="mt-2 text-sm text-zinc-400">预期：{block.expected}</p>
          )}
        </div>

        {/* Steps Checklist */}
        {block && block.steps.length > 0 && (
          <div className="rounded-xl border border-zinc-800 bg-zinc-900/70 p-4">
            <div className="mb-2.5 text-xs font-medium uppercase tracking-wider text-zinc-400">
              拆解执行步骤
            </div>
            <div className="space-y-2">
              {block.steps.map((step, idx) => {
                const done = Boolean(checkedSteps[idx]);
                return (
                  <button
                    key={idx}
                    type="button"
                    onClick={() =>
                      setCheckedSteps((prev) => ({ ...prev, [idx]: !prev[idx] }))
                    }
                    className="flex w-full items-start gap-2.5 rounded-lg px-2 py-1.5 text-left text-sm transition hover:bg-zinc-800/70"
                  >
                    {done ? (
                      <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-400" />
                    ) : (
                      <Circle className="mt-0.5 h-4 w-4 shrink-0 text-zinc-600" />
                    )}
                    <span className={done ? "text-zinc-500 line-through" : "text-zinc-200"}>
                      {step}
                    </span>
                  </button>
                );
              })}
            </div>
          </div>
        )}

        {/* Interruption Stash Box */}
        <form
          onSubmit={handleInterruptSubmit}
          className="rounded-xl border border-zinc-800 bg-zinc-900/60 p-4"
        >
          <div className="mb-2 flex items-center gap-2 text-xs font-medium text-zinc-400">
            <Inbox className="h-3.5 w-3.5 text-amber-400" />
            <span>临时打断暂存框（突发杂事/闪念丢进来直接写入间隙流，别切走窗口）</span>
          </div>
          <div className="flex gap-2">
            <input
              type="text"
              value={interruptText}
              onChange={(e) => setInterruptText(e.target.value)}
              placeholder="例如：产品经理刚提的小改动，稍后 17:00 统一处理..."
              className="flex-1 rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 text-sm text-zinc-100 placeholder-zinc-500 focus:border-amber-500/60 focus:outline-none"
            />
            <button
              type="submit"
              disabled={!interruptText.trim() || submittingInterrupt}
              className="rounded-lg bg-zinc-800 px-4 py-2 text-xs font-medium text-zinc-200 hover:bg-zinc-700 disabled:opacity-40"
            >
              暂存
            </button>
          </div>
        </form>

        {/* Finish / Score Panel */}
        {!finishing ? (
          <div className="flex justify-center">
            <button
              type="button"
              onClick={() => setFinishing(true)}
              className="inline-flex items-center gap-2 rounded-lg bg-amber-500 px-5 py-2.5 text-sm font-medium text-zinc-950 transition hover:bg-amber-400"
            >
              <Square className="h-4 w-4 fill-current" />
              结束专注并打分回写
            </button>
          </div>
        ) : (
          <div className="rounded-xl border border-amber-500/30 bg-zinc-900 p-4 space-y-3">
            <div className="flex items-center justify-between">
              <span className="flex items-center gap-1.5 text-xs font-medium text-amber-400">
                <ShieldAlert className="h-3.5 w-3.5" />
                收口评分（将直接回写至当日 Markdown）
              </span>
              <span className="font-mono text-sm font-semibold text-amber-300">{score} / 10</span>
            </div>
            <input
              type="range"
              min={0}
              max={10}
              value={score}
              onChange={(e) => setScore(Number(e.target.value))}
              className="w-full accent-amber-500"
            />
            <input
              type="text"
              value={actual}
              onChange={(e) => setActual(e.target.value)}
              placeholder="一句话记录实际产出或偏差..."
              className="w-full rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 text-sm text-zinc-100 placeholder-zinc-500 focus:border-amber-500/60 focus:outline-none"
            />
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setFinishing(false)}
                className="rounded-lg px-3 py-1.5 text-xs text-zinc-400 hover:bg-zinc-800"
              >
                继续专注
              </button>
              <button
                type="button"
                onClick={() => void onEnd(score, actual)}
                className="rounded-lg bg-emerald-500 px-4 py-1.5 text-xs font-medium text-zinc-950 hover:bg-emerald-400"
              >
                确认结束并写入
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
