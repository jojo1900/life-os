import { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  ArrowUpRight,
  BarChart3,
  BookOpen,
  Calendar,
  CheckCircle2,
  Circle,
  Clock,
  Command,
  FilePlus2,
  Flame,
  Inbox,
  Layers,
  Moon,
  Newspaper,
  Play,
  Radio,
  SkipForward,
  Sparkles,
  Sun,
  TrendingUp,
} from "lucide-react";
import {
  STREAM_TAGS,
  type CoreBlock,
  type RoiLevel,
  type TodayDashboardPayload,
} from "@shared/types";
import { API_BASE, api } from "./api";
import { BaselineCheckins } from "./components/BaselineCheckins";
import { CommandPalette } from "./components/CommandPalette";
import { DigestView } from "./components/DigestView";
import { FocusModeOverlay } from "./components/FocusModeOverlay";
import { InvestingView } from "./components/InvestingView";
import { ReviewView } from "./components/ReviewView";
import { TriageView } from "./components/TriageView";

type NavKey = "today" | "review" | "triage" | "investing" | "digest" | "learning";

function roiBadgeClass(roi: RoiLevel): string {
  switch (roi) {
    case "S":
      return "bg-amber-500/15 text-amber-600 ring-1 ring-amber-500/40 dark:text-amber-300";
    case "A":
      return "bg-indigo-500/15 text-indigo-600 ring-1 ring-indigo-500/35 dark:text-indigo-300";
    case "B":
      return "bg-zinc-500/15 text-zinc-600 ring-1 ring-zinc-500/30 dark:text-zinc-300";
    case "C":
      return "bg-zinc-500/10 text-zinc-500 ring-1 ring-zinc-500/20 dark:text-zinc-400";
  }
}

function scoreBadgeClass(score: number | null): string {
  if (score === null) return "bg-zinc-100 text-zinc-500 dark:bg-zinc-800 dark:text-zinc-400";
  if (score === 0) return "bg-rose-500/15 text-rose-600 ring-1 ring-rose-500/35 dark:text-rose-300";
  if (score >= 8)
    return "bg-emerald-500/15 text-emerald-600 ring-1 ring-emerald-500/35 dark:text-emerald-300";
  return "bg-sky-500/15 text-sky-600 ring-1 ring-sky-500/30 dark:text-sky-300";
}

export function App() {
  const [nav, setNav] = useState<NavKey>("today");
  const [selectedDate, setSelectedDate] = useState<string>("");
  const [data, setData] = useState<TodayDashboardPayload | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [sseConnected, setSseConnected] = useState(false);
  const [refreshTick, setRefreshTick] = useState(0);

  const [dark, setDark] = useState<boolean>(() => {
    const saved = localStorage.getItem("life-os-theme");
    return saved ? saved === "dark" : true;
  });

  const [cmdOpen, setCmdOpen] = useState(false);
  const [focusOverlayMinimized, setFocusOverlayMinimized] = useState(false);

  // Quick inline stream capture
  const [streamTag, setStreamTag] = useState<string>("工作");
  const [streamInput, setStreamInput] = useState("");
  const [submittingStream, setSubmittingStream] = useState(false);

  // Inline block scoring editor
  const [editingBlockLine, setEditingBlockLine] = useState<number | null>(null);
  const [editScore, setEditScore] = useState<number>(7);
  const [editActual, setEditActual] = useState<string>("");

  useEffect(() => {
    document.documentElement.classList.toggle("dark", dark);
    localStorage.setItem("life-os-theme", dark ? "dark" : "light");
  }, [dark]);

  const loadToday = useCallback(async (date?: string) => {
    try {
      setError(null);
      const payload = await api.getToday(date || undefined);
      setData(payload);
      if (!date) {
        setSelectedDate(payload.today.date);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "加载失败");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadToday(selectedDate || undefined);
  }, [selectedDate, loadToday]);

  // SSE live sync
  useEffect(() => {
    const es = new EventSource(`${API_BASE}/api/events`);
    es.addEventListener("connected", () => setSseConnected(true));
    const onServerEvent = () => {
      setRefreshTick((t) => t + 1);
      void loadToday(selectedDate || undefined);
    };
    es.addEventListener("fs_change", onServerEvent);
    es.addEventListener("triage_updated", onServerEvent);
    es.addEventListener("investing_updated", onServerEvent);
    es.addEventListener("digest_updated", onServerEvent);
    es.onerror = () => setSseConnected(false);
    return () => es.close();
  }, [selectedDate, loadToday]);

  // Cmd+K global shortcut
  useEffect(() => {
    function onKeyDown(e: KeyboardEvent) {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setCmdOpen((v) => !v);
      } else if (e.key === "Escape") {
        setCmdOpen(false);
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  const activeFocusBlock: CoreBlock | null = useMemo(() => {
    if (!data?.activeFocusSession) return null;
    return data.today.blocks[data.activeFocusSession.blockIndex] ?? null;
  }, [data]);

  async function handleQuickStreamSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!data || !streamInput.trim() || submittingStream) return;
    setSubmittingStream(true);
    try {
      const next = await api.appendStream(data.today.date, streamTag, streamInput.trim());
      setData(next);
      setStreamInput("");
    } finally {
      setSubmittingStream(false);
    }
  }

  function openBlockEditor(block: CoreBlock) {
    setEditingBlockLine(block.headerLine);
    setEditScore(block.score ?? 8);
    setEditActual(block.actual);
  }

  async function saveBlockEditor(block: CoreBlock) {
    if (!data) return;
    const next = await api.updateBlock(data.today.date, block.headerLine, editScore, editActual);
    setData(next);
    setEditingBlockLine(null);
  }

  const navItems: {
    key: NavKey;
    label: string;
    icon: typeof Flame;
    badge?: string | number;
    milestone?: string;
  }[] = [
    { key: "today", label: "Today", icon: Flame },
    { key: "review", label: "Review", icon: BarChart3 },
    {
      key: "triage",
      label: "Triage",
      icon: Inbox,
      badge: data?.pendingTriageCount || undefined,
    },
    { key: "investing", label: "Investing", icon: TrendingUp },
    { key: "digest", label: "Digest", icon: Newspaper },
    { key: "learning", label: "Learning", icon: BookOpen, milestone: "Slot" },
  ];

  return (
    <div className="flex h-screen overflow-hidden bg-zinc-50 text-zinc-900 dark:bg-zinc-950 dark:text-zinc-100">
      {/* Sidebar */}
      <aside className="flex w-52 shrink-0 flex-col border-r border-zinc-200 bg-white dark:border-zinc-800/80 dark:bg-zinc-950">
        <div className="flex items-center gap-2.5 border-b border-zinc-200 px-4 py-3.5 dark:border-zinc-800/80">
          <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-amber-500 font-mono text-xs font-bold text-zinc-950">
            OS
          </div>
          <div>
            <div className="text-sm font-semibold tracking-tight">life-os</div>
            <div className="text-[11px] text-zinc-500">Cockpit + Agent</div>
          </div>
        </div>

        <nav className="flex-1 space-y-1 p-2.5">
          {navItems.map((item) => {
            const Icon = item.icon;
            const active = nav === item.key;
            return (
              <button
                key={item.key}
                type="button"
                onClick={() => setNav(item.key)}
                className={`flex w-full items-center justify-between rounded-lg px-3 py-2 text-xs font-medium transition ${
                  active
                    ? "bg-zinc-900 text-zinc-50 dark:bg-zinc-800/90 dark:text-zinc-50"
                    : "text-zinc-600 hover:bg-zinc-100 hover:text-zinc-900 dark:text-zinc-400 dark:hover:bg-zinc-900 dark:hover:text-zinc-200"
                }`}
              >
                <span className="flex items-center gap-2.5">
                  <Icon className="h-4 w-4" />
                  <span>{item.label}</span>
                </span>
                <span className="flex items-center gap-1">
                  {item.badge !== undefined && (
                    <span className="rounded-full bg-amber-500/15 px-1.5 py-0.5 font-mono text-[10px] text-amber-600 dark:text-amber-300">
                      {item.badge}
                    </span>
                  )}
                  {item.milestone && (
                    <span className="rounded bg-zinc-200/80 px-1 py-0.5 font-mono text-[9px] text-zinc-500 dark:bg-zinc-800 dark:text-zinc-500">
                      {item.milestone}
                    </span>
                  )}
                </span>
              </button>
            );
          })}
        </nav>

        {/* Bottom Status & Theme */}
        <div className="border-t border-zinc-200 p-3 space-y-2 dark:border-zinc-800/80">
          <div className="flex items-center justify-between text-[11px] text-zinc-500">
            <span className="flex items-center gap-1.5">
              <Radio
                className={`h-3 w-3 ${sseConnected ? "text-emerald-500" : "text-zinc-500"}`}
              />
              {sseConnected ? "仓库实时同步中" : "同步重连中..."}
            </span>
            <button
              type="button"
              onClick={() => setDark((d) => !d)}
              className="rounded-md p-1 text-zinc-500 hover:bg-zinc-100 hover:text-zinc-900 dark:hover:bg-zinc-800 dark:hover:text-zinc-100"
              title="切换深/浅主题"
            >
              {dark ? <Sun className="h-3.5 w-3.5" /> : <Moon className="h-3.5 w-3.5" />}
            </button>
          </div>
          <button
            type="button"
            onClick={() => setCmdOpen(true)}
            className="flex w-full items-center justify-between rounded-lg border border-zinc-200 bg-zinc-50 px-2.5 py-1.5 text-[11px] text-zinc-500 hover:border-zinc-300 dark:border-zinc-800 dark:bg-zinc-900 dark:hover:border-zinc-700"
          >
            <span className="flex items-center gap-1.5">
              <Command className="h-3 w-3" /> 极速捕获
            </span>
            <kbd className="font-mono text-[10px]">⌘K</kbd>
          </button>
        </div>
      </aside>

      {/* Main Content */}
      <main className="flex flex-1 flex-col overflow-hidden">
        {/* Top Header */}
        <header className="flex shrink-0 items-center justify-between border-b border-zinc-200 bg-white/80 px-6 py-3 backdrop-blur-sm dark:border-zinc-800/80 dark:bg-zinc-950/80">
          <div className="flex items-center gap-3">
            <Calendar className="h-4 w-4 text-amber-500" />
            <div className="flex items-center gap-2">
              <select
                value={selectedDate || data?.today.date || ""}
                onChange={(e) => setSelectedDate(e.target.value)}
                className="rounded-md border border-zinc-200 bg-zinc-50 px-2.5 py-1 font-mono text-sm font-semibold text-zinc-900 focus:border-amber-500 focus:outline-none dark:border-zinc-800 dark:bg-zinc-900 dark:text-zinc-100"
              >
                {data && !data.availableDates.includes(data.today.date) && (
                  <option value={data.today.date}>{data.today.date} (今日·未建档)</option>
                )}
                {data?.availableDates.map((d) => (
                  <option key={d} value={d}>
                    {d}
                  </option>
                ))}
              </select>
              {data && (
                <span className="text-xs text-zinc-500">
                  {data.today.weekday} · {data.today.week}
                </span>
              )}
            </div>
          </div>

          {/* 4 Ritual Status Lights */}
          {data && (
            <div className="flex items-center gap-2">
              {(
                [
                  ["planned", "晨间规划"],
                  ["blocksScored", "时间块评分"],
                  ["reviewed", "晚间复盘"],
                  ["gitClean", "Git 干净"],
                ] as const
              ).map(([key, label]) => {
                const ok = data.today.ritualStatus[key];
                return (
                  <span
                    key={key}
                    className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-1 text-[11px] font-medium ${
                      ok
                        ? "bg-emerald-500/12 text-emerald-600 dark:text-emerald-400"
                        : "bg-zinc-100 text-zinc-500 dark:bg-zinc-900 dark:text-zinc-500"
                    }`}
                  >
                    <span
                      className={`h-1.5 w-1.5 rounded-full ${
                        ok ? "bg-emerald-500" : "bg-zinc-400 dark:bg-zinc-600"
                      }`}
                    />
                    {label}
                  </span>
                );
              })}

              {data.activeFocusSession && focusOverlayMinimized && (
                <button
                  type="button"
                  onClick={() => setFocusOverlayMinimized(false)}
                  className="ml-2 inline-flex items-center gap-1.5 rounded-full bg-amber-500 px-3 py-1 text-xs font-semibold text-zinc-950 animate-pulse"
                >
                  <Flame className="h-3.5 w-3.5" />
                  专注中 · 展开
                </button>
              )}
            </div>
          )}
        </header>

        {/* Body */}
        <div className="flex-1 overflow-y-auto px-6 py-5">
          {nav === "review" ? (
            <ReviewView
              refreshTick={refreshTick}
              onJumpToDate={(d) => {
                setSelectedDate(d);
                setNav("today");
              }}
            />
          ) : nav === "triage" ? (
            <TriageView
              refreshTick={refreshTick}
              onJumpToDate={(d) => {
                setSelectedDate(d);
                setNav("today");
              }}
              onTriageChanged={() => void loadToday(selectedDate || undefined)}
            />
          ) : nav === "investing" ? (
            <InvestingView refreshTick={refreshTick} />
          ) : nav === "digest" ? (
            <DigestView refreshTick={refreshTick} />
          ) : nav !== "today" ? (
            <div className="mx-auto mt-16 max-w-md rounded-xl border border-zinc-200 bg-white p-6 text-center dark:border-zinc-800 dark:bg-zinc-900/60">
              <Layers className="mx-auto h-8 w-8 text-amber-500" />
              <h2 className="mt-3 text-base font-semibold capitalize">{nav} 模块已预留插槽</h2>
              <p className="mt-1.5 text-xs text-zinc-500">
                {nav === "learning"
                  ? "等你的学习 Skill 流程定型后，将通过共享 Track Markdown 无缝接入。"
                  : "当前处于 M2，信号简报（Digest）将在 M3 接入。"}
              </p>
              <button
                type="button"
                onClick={() => setNav("today")}
                className="mt-4 rounded-lg bg-zinc-900 px-4 py-2 text-xs font-medium text-zinc-50 dark:bg-zinc-100 dark:text-zinc-950"
              >
                返回 Today 驾驶舱
              </button>
            </div>
          ) : loading ? (
            <div className="py-20 text-center text-sm text-zinc-500">正在解析仓库数据...</div>
          ) : error || !data ? (
            <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 p-4 text-sm text-rose-500">
              {error || "无法加载数据"}
            </div>
          ) : (
            <div className="mx-auto max-w-6xl space-y-5">
              {/* Alert 1: S-Tier Consecutive Slippage */}
              {data.sTierAlerts.length > 0 && (
                <div className="rounded-xl border border-rose-500/40 bg-rose-500/10 p-3.5">
                  <div className="flex flex-wrap items-center justify-between gap-3">
                    <div className="flex items-start gap-2.5">
                      <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-rose-500" />
                      <div>
                        <div className="text-xs font-semibold text-rose-600 dark:text-rose-300">
                          S 级高 ROI 连续跳票预警（防挤占红灯）
                        </div>
                        <div className="mt-1 space-y-0.5 text-xs text-rose-700/90 dark:text-rose-200/80">
                          {data.sTierAlerts.map((alert, i) => (
                            <div key={i}>
                              • 「{alert.title}」已连续 {alert.streak} 日挂零（最近：
                              {alert.missedDates.join(", ")}）—— 建议立刻切 15 分钟最小起步块打穿
                            </div>
                          ))}
                        </div>
                      </div>
                    </div>
                    <button
                      type="button"
                      onClick={async () => {
                        const top = data.sTierAlerts[0];
                        const next = await api.startFocusSession({
                          date: data.today.date,
                          blockIndex: -1,
                          blockTitle: `[15m起步块] ${top.title}`,
                          roi: "S",
                        });
                        setData(next);
                        setFocusOverlayMinimized(false);
                      }}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-rose-500 px-3 py-1.5 text-xs font-semibold text-white hover:bg-rose-400"
                    >
                      <Play className="h-3.5 w-3.5 fill-current" />
                      立即启动 15m 起步块
                    </button>
                  </div>
                </div>
              )}

              {/* Anchor: Yesterday's Tomorrow Top 1 */}
              {data.yesterdayTop1 && (
                <div className="flex items-start gap-2.5 rounded-xl border border-amber-500/30 bg-amber-500/8 px-4 py-3">
                  <Sparkles className="mt-0.5 h-4 w-4 shrink-0 text-amber-500" />
                  <div className="text-xs">
                    <span className="font-semibold text-amber-600 dark:text-amber-300">
                      承接 {data.yesterdayTop1.date} 明日最重要 1 件事：
                    </span>
                    <span className="text-zinc-800 dark:text-zinc-200">
                      {data.yesterdayTop1.text}
                    </span>
                  </div>
                </div>
              )}

              {/* Missing Today Log Banner */}
              {!data.today.exists && (
                <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-dashed border-zinc-300 bg-white p-5 dark:border-zinc-700 dark:bg-zinc-900/50">
                  <div>
                    <div className="text-sm font-semibold">
                      {data.today.date} 日志尚未创建
                    </div>
                    <div className="mt-1 text-xs text-zinc-500">
                      将依据模板自动生成 <code className="font-mono">{data.today.filePath}</code>
                      ，并自动把昨日 Top 1 写入今日重点第一项。
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    {data.availableDates[0] && (
                      <button
                        type="button"
                        onClick={() => setSelectedDate(data.availableDates[0])}
                        className="rounded-lg border border-zinc-200 px-3 py-2 text-xs font-medium text-zinc-700 hover:bg-zinc-100 dark:border-zinc-700 dark:text-zinc-300 dark:hover:bg-zinc-800"
                      >
                        查看最近日志 ({data.availableDates[0]})
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={async () => {
                        const next = await api.initDailyLog(data.today.date);
                        setData(next);
                      }}
                      className="inline-flex items-center gap-1.5 rounded-lg bg-amber-500 px-4 py-2 text-xs font-semibold text-zinc-950 hover:bg-amber-400"
                    >
                      <FilePlus2 className="h-4 w-4" />
                      初始化今日日志
                    </button>
                  </div>
                </div>
              )}

              {/* Main 12-Col Cockpit Grid */}
              <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
                {/* Left 8 Columns: Focus Items + Core Blocks + Review */}
                <div className="space-y-5 lg:col-span-8">
                  {/* Today's Focus Items */}
                  <section className="rounded-xl border border-zinc-200 bg-white p-4 dark:border-zinc-800/90 dark:bg-zinc-900/60">
                    <div className="mb-3 flex items-center justify-between">
                      <h2 className="text-sm font-semibold">今日重点</h2>
                      <span className="font-mono text-xs text-zinc-500">
                        {data.today.focusItems.filter((f) => f.done).length} /{" "}
                        {data.today.focusItems.length}
                      </span>
                    </div>
                    {data.today.focusItems.length === 0 ? (
                      <div className="text-xs text-zinc-500">
                        暂无重点条目，可在 IDE 中运行 <code className="font-mono">daily-plan</code>{" "}
                        规划今日 1~3 项重点。
                      </div>
                    ) : (
                      <div className="space-y-1.5">
                        {data.today.focusItems.map((item) => (
                          <button
                            key={item.line}
                            type="button"
                            onClick={async () => {
                              const next = await api.toggleFocus(data.today.date, item.line);
                              setData(next);
                            }}
                            className="flex w-full items-start gap-2.5 rounded-lg px-2 py-1.5 text-left text-sm transition hover:bg-zinc-100 dark:hover:bg-zinc-800/60"
                          >
                            {item.done ? (
                              <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-500" />
                            ) : (
                              <Circle className="mt-0.5 h-4 w-4 shrink-0 text-zinc-400 dark:text-zinc-600" />
                            )}
                            <span
                              className={
                                item.done
                                  ? "text-zinc-400 line-through dark:text-zinc-500"
                                  : "text-zinc-800 dark:text-zinc-100"
                              }
                            >
                              {item.text}
                            </span>
                          </button>
                        ))}
                      </div>
                    )}
                  </section>

                  {/* Core Time Blocks */}
                  <section className="space-y-3">
                    <div className="flex items-center justify-between px-1">
                      <h2 className="text-sm font-semibold">今日核心时间块</h2>
                      <span className="text-xs text-zinc-500">
                        点击“进入专注”开启沉浸计时与打断暂存
                      </span>
                    </div>

                    {data.today.blocks.length === 0 ? (
                      <div className="rounded-xl border border-zinc-200 bg-white p-5 text-xs text-zinc-500 dark:border-zinc-800/90 dark:bg-zinc-900/60">
                        今日尚未安排核心时间块。
                      </div>
                    ) : (
                      data.today.blocks.map((block) => {
                        const isEditing = editingBlockLine === block.headerLine;
                        return (
                          <div
                            key={block.headerLine}
                            className={`rounded-xl border bg-white p-4 transition dark:bg-zinc-900/60 ${
                              block.roi === "S"
                                ? "border-amber-500/30 dark:border-amber-500/25"
                                : "border-zinc-200 dark:border-zinc-800/90"
                            }`}
                          >
                            <div className="flex flex-wrap items-start justify-between gap-2">
                              <div className="space-y-1">
                                <div className="flex flex-wrap items-center gap-2">
                                  <span className="inline-flex items-center gap-1 font-mono text-xs text-zinc-500">
                                    <Clock className="h-3 w-3" />
                                    {block.start}-{block.end}
                                  </span>
                                  <span
                                    className={`rounded px-1.5 py-0.5 font-mono text-[11px] font-semibold ${roiBadgeClass(
                                      block.roi
                                    )}`}
                                  >
                                    ROI:{block.roi}
                                  </span>
                                  <button
                                    type="button"
                                    onClick={() =>
                                      isEditing
                                        ? setEditingBlockLine(null)
                                        : openBlockEditor(block)
                                    }
                                    className={`rounded px-1.5 py-0.5 font-mono text-[11px] font-medium transition hover:opacity-80 ${scoreBadgeClass(
                                      block.score
                                    )}`}
                                    title="点击更新评分与实际产出"
                                  >
                                    评分:{block.score === null ? "-" : block.score}/10
                                  </button>
                                </div>
                                <h3 className="text-sm font-semibold text-zinc-900 dark:text-zinc-100">
                                  {block.title}
                                </h3>
                              </div>

                              <button
                                type="button"
                                onClick={async () => {
                                  const next = await api.startFocusSession({
                                    date: data.today.date,
                                    blockIndex: block.index,
                                    blockTitle: block.title,
                                    roi: block.roi,
                                  });
                                  setData(next);
                                  setFocusOverlayMinimized(false);
                                }}
                                className="inline-flex items-center gap-1 rounded-lg bg-zinc-900 px-3 py-1.5 text-xs font-medium text-zinc-50 hover:bg-amber-500 hover:text-zinc-950 dark:bg-zinc-800 dark:text-zinc-100 dark:hover:bg-amber-500 dark:hover:text-zinc-950"
                              >
                                <Play className="h-3 w-3 fill-current" />
                                进入专注
                              </button>
                            </div>

                            <div className="mt-3 space-y-1.5 text-xs text-zinc-600 dark:text-zinc-400">
                              {block.expected && (
                                <div>
                                  <span className="font-medium text-zinc-800 dark:text-zinc-300">
                                    预期：
                                  </span>
                                  {block.expected}
                                </div>
                              )}
                              {block.steps.length > 0 && (
                                <div className="flex flex-wrap items-center gap-1.5 pt-0.5">
                                  <span className="font-medium text-zinc-800 dark:text-zinc-300">
                                    拆解：
                                  </span>
                                  {block.steps.map((s, idx) => (
                                    <span
                                      key={idx}
                                      className="rounded bg-zinc-100 px-2 py-0.5 text-[11px] text-zinc-700 dark:bg-zinc-800/80 dark:text-zinc-300"
                                    >
                                      {idx + 1}. {s}
                                    </span>
                                  ))}
                                </div>
                              )}
                              {block.actual && (
                                <div>
                                  <span className="font-medium text-zinc-800 dark:text-zinc-300">
                                    实际：
                                  </span>
                                  {block.actual}
                                </div>
                              )}
                              {block.leverage && (
                                <div className="text-amber-700/90 dark:text-amber-300/80">
                                  <span className="font-medium">提效：</span>
                                  {block.leverage}
                                </div>
                              )}
                            </div>

                            {/* Inline Quick Score Editor */}
                            {isEditing && (
                              <div className="mt-3 rounded-lg border border-zinc-200 bg-zinc-50 p-3 space-y-2.5 dark:border-zinc-700 dark:bg-zinc-950">
                                <div className="flex items-center justify-between text-xs">
                                  <span className="font-medium">快速回写评分与实际</span>
                                  <span className="font-mono font-semibold text-amber-500">
                                    {editScore} / 10
                                  </span>
                                </div>
                                <input
                                  type="range"
                                  min={0}
                                  max={10}
                                  value={editScore}
                                  onChange={(e) => setEditScore(Number(e.target.value))}
                                  className="w-full accent-amber-500"
                                />
                                <input
                                  type="text"
                                  value={editActual}
                                  onChange={(e) => setEditActual(e.target.value)}
                                  placeholder="填写实际推进结果或偏差原因..."
                                  className="w-full rounded border border-zinc-200 bg-white px-2.5 py-1.5 text-xs focus:border-amber-500 focus:outline-none dark:border-zinc-800 dark:bg-zinc-900"
                                />
                                <div className="flex justify-end gap-2">
                                  <button
                                    type="button"
                                    onClick={() => setEditingBlockLine(null)}
                                    className="rounded px-2.5 py-1 text-xs text-zinc-500 hover:bg-zinc-200 dark:hover:bg-zinc-800"
                                  >
                                    取消
                                  </button>
                                  <button
                                    type="button"
                                    onClick={() => void saveBlockEditor(block)}
                                    className="rounded bg-amber-500 px-3 py-1 text-xs font-semibold text-zinc-950 hover:bg-amber-400"
                                  >
                                    保存到 Markdown
                                  </button>
                                </div>
                              </div>
                            )}
                          </div>
                        );
                      })
                    )}
                  </section>

                  {/* Evening Review Summary */}
                  {(data.today.review.output ||
                    data.today.review.attribution ||
                    data.today.review.leverage ||
                    data.today.review.tomorrowTop1) && (
                    <section className="rounded-xl border border-zinc-200 bg-white p-4 space-y-2 text-xs dark:border-zinc-800/90 dark:bg-zinc-900/60">
                      <h2 className="text-sm font-semibold text-zinc-900 dark:text-zinc-100">
                        晚间复盘摘要
                      </h2>
                      {data.today.review.output && (
                        <p className="text-zinc-600 dark:text-zinc-400">
                          <span className="font-medium text-zinc-900 dark:text-zinc-200">
                            核心产出：
                          </span>
                          {data.today.review.output}
                        </p>
                      )}
                      {data.today.review.attribution && (
                        <p className="text-zinc-600 dark:text-zinc-400">
                          <span className="font-medium text-zinc-900 dark:text-zinc-200">
                            偏差与归因：
                          </span>
                          {data.today.review.attribution}
                        </p>
                      )}
                      {data.today.review.leverage && (
                        <p className="text-zinc-600 dark:text-zinc-400">
                          <span className="font-medium text-zinc-900 dark:text-zinc-200">
                            提效沉淀：
                          </span>
                          {data.today.review.leverage}
                        </p>
                      )}
                      {data.today.review.tomorrowTop1 && (
                        <p className="text-amber-600 dark:text-amber-300">
                          <span className="font-semibold">明日最重要 1 件事：</span>
                          {data.today.review.tomorrowTop1}
                        </p>
                      )}
                    </section>
                  )}
                </div>

                {/* Right 4 Columns: Baseline Check-ins + Interstitial Stream */}
                <div className="space-y-5 lg:col-span-4">
                  <BaselineCheckins
                    date={data.today.date}
                    nutrition={data.nutrition}
                    fitness={data.fitness}
                    weeklyFitness={data.weeklyFitness}
                    onUpdateNutrition={async (p) => {
                      const next = await api.updateNutrition({ date: data.today.date, ...p });
                      setData(next);
                    }}
                    onUpdateFitness={async (p) => {
                      const next = await api.updateFitness({ date: data.today.date, ...p });
                      setData(next);
                    }}
                  />

                  {/* Interstitial Stream + Quick Capture */}
                  <section className="rounded-xl border border-zinc-200 bg-white p-4 dark:border-zinc-800/90 dark:bg-zinc-900/60">
                    <div className="mb-3 flex items-center justify-between">
                      <h3 className="text-sm font-semibold">间隙时间流</h3>
                      <span className="font-mono text-[11px] text-zinc-500">
                        待分流 {data.today.stream.filter((s) => s.status === "pending").length}
                      </span>
                    </div>

                    <form onSubmit={handleQuickStreamSubmit} className="mb-3 space-y-2">
                      <div className="flex gap-1.5">
                        <select
                          value={streamTag}
                          onChange={(e) => setStreamTag(e.target.value)}
                          className="rounded-lg border border-zinc-200 bg-zinc-50 px-2 py-1.5 text-xs font-medium text-zinc-800 focus:border-amber-500 focus:outline-none dark:border-zinc-800 dark:bg-zinc-950 dark:text-zinc-200"
                        >
                          {STREAM_TAGS.map((t) => (
                            <option key={t} value={t}>
                              [{t}]
                            </option>
                          ))}
                        </select>
                        <input
                          type="text"
                          value={streamInput}
                          onChange={(e) => setStreamInput(e.target.value)}
                          placeholder="随手记一条，回车写入..."
                          className="min-w-0 flex-1 rounded-lg border border-zinc-200 bg-zinc-50 px-2.5 py-1.5 text-xs text-zinc-900 placeholder-zinc-400 focus:border-amber-500 focus:outline-none dark:border-zinc-800 dark:bg-zinc-950 dark:text-zinc-100"
                        />
                      </div>
                    </form>

                    <div className="max-h-[420px] space-y-2 overflow-y-auto pr-1">
                      {data.today.stream.length === 0 ? (
                        <div className="py-4 text-center text-xs text-zinc-500">
                          暂无间隙流水，按 ⌘K 或在上方快速追加
                        </div>
                      ) : (
                        data.today.stream.map((entry) => (
                          <div
                            key={entry.line}
                            className={`group rounded-lg border p-2.5 text-xs transition ${
                              entry.status === "skipped"
                                ? "border-zinc-200/60 bg-zinc-50/50 text-zinc-400 dark:border-zinc-800/50 dark:bg-zinc-950/30 dark:text-zinc-500"
                                : "border-zinc-200/80 bg-zinc-50/70 dark:border-zinc-800/80 dark:bg-zinc-950/50"
                            }`}
                          >
                            <div className="flex items-center justify-between gap-2">
                              <div className="flex items-center gap-1.5">
                                <span className="font-mono text-[11px] text-zinc-500">
                                  {entry.time}
                                </span>
                                <span className="rounded bg-zinc-200/80 px-1.5 py-0.5 text-[10px] font-medium text-zinc-700 dark:bg-zinc-800 dark:text-zinc-300">
                                  {entry.tag}
                                </span>
                              </div>

                              {entry.status === "pending" && (
                                <button
                                  type="button"
                                  onClick={async () => {
                                    const next = await api.skipStream(
                                      data.today.date,
                                      entry.line
                                    );
                                    setData(next);
                                  }}
                                  className="inline-flex items-center gap-0.5 rounded px-1.5 py-0.5 text-[10px] text-zinc-400 opacity-0 transition hover:bg-zinc-200 hover:text-zinc-700 group-hover:opacity-100 dark:hover:bg-zinc-800 dark:hover:text-zinc-200"
                                  title="标记为 [已跳过]"
                                >
                                  <SkipForward className="h-3 w-3" /> 跳过
                                </button>
                              )}
                              {entry.status === "skipped" && (
                                <span className="text-[10px] text-zinc-400">已跳过</span>
                              )}
                            </div>

                            <p className="mt-1 leading-relaxed text-zinc-700 dark:text-zinc-300">
                              {entry.content}
                            </p>

                            {entry.status === "archived" && entry.targetPath && (
                              <div className="mt-1.5 inline-flex items-center gap-1 rounded bg-emerald-500/10 px-1.5 py-0.5 font-mono text-[10px] text-emerald-600 dark:text-emerald-400">
                                <ArrowUpRight className="h-3 w-3" />
                                {entry.targetPath}
                              </div>
                            )}
                          </div>
                        ))
                      )}
                    </div>
                  </section>
                </div>
              </div>
            </div>
          )}
        </div>
      </main>

      {/* Global Cmd+K Capture Palette */}
      <CommandPalette
        open={cmdOpen}
        onClose={() => setCmdOpen(false)}
        onCapture={async (tag, content) => {
          if (!data) return;
          const next = await api.appendStream(data.today.date, tag, content);
          setData(next);
        }}
      />

      {/* Active Focus Mode Fullscreen Overlay */}
      {data?.activeFocusSession && !focusOverlayMinimized && (
        <FocusModeOverlay
          session={data.activeFocusSession}
          block={activeFocusBlock}
          onInterrupt={async (content) => {
            const next = await api.logFocusInterruption({
              sessionId: data.activeFocusSession!.id,
              date: data.today.date,
              content,
            });
            setData(next);
          }}
          onEnd={async (score, actual) => {
            const next = await api.endFocusSession({
              sessionId: data.activeFocusSession!.id,
              date: data.today.date,
              headerLine: activeFocusBlock?.headerLine,
              score,
              actual,
            });
            setData(next);
            setFocusOverlayMinimized(false);
          }}
          onMinimize={() => setFocusOverlayMinimized(true)}
        />
      )}
    </div>
  );
}
