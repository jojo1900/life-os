import { useCallback, useEffect, useState } from "react";
import {
  ArrowUpRight,
  BookOpen,
  CalendarPlus,
  Check,
  CheckCircle2,
  Copy,
  Flame,
  GraduationCap,
  Inbox,
  Lock,
  RotateCcw,
  Sparkles,
  Trash2,
  Wrench,
} from "lucide-react";
import type {
  CourseCapabilityNode,
  LearningCourse,
  LearningInboxCard,
  LearningPayload,
} from "@shared/types";
import { api } from "../api";

interface Props {
  refreshTick: number;
  onJumpToToday: (date: string) => void;
  onBadgeChanged: () => void;
}

const LEVEL_LABELS: Record<number, string> = {
  0: "L0 未接触",
  1: "L1 识别概念",
  2: "L2 解释原理",
  3: "L3 独立完成典型任务",
  4: "L4 陌生情境迁移",
  5: "L5 比较边界并指导他人",
};

export function LearningView({ refreshTick, onJumpToToday, onBadgeChanged }: Props) {
  const [data, setData] = useState<LearningPayload | null>(null);
  const [loading, setLoading] = useState(true);
  const [tab, setTab] = useState<"courses" | "inbox">("courses");
  const [selectedSlug, setSelectedSlug] = useState<string>("");
  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const [mergeTargetCourse, setMergeTargetCourse] = useState<Record<string, string>>({});
  const [toastMsg, setToastMsg] = useState<string | null>(null);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = await api.getLearning();
      setData(res);
      if (!selectedSlug && res.courses.length > 0) {
        setSelectedSlug(res.courses[0].slug);
      }
    } finally {
      setLoading(false);
    }
  }, [selectedSlug]);

  useEffect(() => {
    void load();
  }, [load, refreshTick]);

  async function copyPrompt(key: string, text: string) {
    await navigator.clipboard.writeText(text);
    setCopiedKey(key);
    setTimeout(() => {
      setCopiedKey((curr) => (curr === key ? null : curr));
    }, 2000);
  }

  async function handleScheduleSpike(card: LearningInboxCard) {
    const res = await api.scheduleLearningSpike(card.fileName, true);
    setData(res.learning);
    onBadgeChanged();
    setToastMsg(`已写入今日时间块「${res.blockTitle}」并清理 Inbox 卡片`);
    setTimeout(() => setToastMsg(null), 4000);
  }

  async function handleDismissCard(card: LearningInboxCard) {
    const next = await api.dismissLearningInbox(card.fileName);
    setData(next);
    onBadgeChanged();
  }

  if (loading && !data) {
    return <div className="py-20 text-center text-sm text-zinc-500">正在加载学习引擎...</div>;
  }
  if (!data) return null;

  const activeCourse: LearningCourse | undefined =
    data.courses.find((c) => c.slug === selectedSlug) ?? data.courses[0];

  const totalMastered = data.courses.reduce((s, c) => s + c.masteredCount, 0);
  const totalNodes = data.courses.reduce((s, c) => s + c.nodes.length, 0);

  return (
    <div className="mx-auto max-w-6xl space-y-5">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-base font-semibold">结构化学习引擎（Learning & Spaced Mastery）</h1>
          <p className="text-xs text-zinc-500">
            底层能力走主线课闭卷验收（1-3-7-14-30 天防遗忘）；应用工具走 20 分钟实测落地即止
          </p>
        </div>

        <button
          type="button"
          onClick={() =>
            void copyPrompt(
              "init",
              "$learn-init 我想建立一门新课程：<填写主题与最终想独立交付的目标>，请帮我倒推前置能力并核验公开教材"
            )
          }
          className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-200 bg-white px-3 py-1.5 text-xs font-medium text-zinc-700 hover:bg-zinc-100 dark:border-zinc-800 dark:bg-zinc-900 dark:text-zinc-200 dark:hover:bg-zinc-800"
        >
          {copiedKey === "init" ? (
            <Check className="h-3.5 w-3.5 text-emerald-500" />
          ) : (
            <Copy className="h-3.5 w-3.5" />
          )}
          {copiedKey === "init" ? "已复制建课指令" : "复制 $learn-init 建课模板"}
        </button>
      </div>

      {/* Toast Feedback */}
      {toastMsg && (
        <div className="flex items-center justify-between rounded-xl border border-emerald-500/40 bg-emerald-500/10 px-4 py-2.5 text-xs text-emerald-700 dark:text-emerald-300">
          <span>{toastMsg}</span>
          <button
            type="button"
            onClick={() => onJumpToToday(data.today)}
            className="font-semibold underline hover:opacity-80"
          >
            前往 Today 开启专注 →
          </button>
        </div>
      )}

      {/* Top 3 Metric Cards */}
      <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
        <div className="rounded-xl border border-zinc-200 bg-white p-4 dark:border-zinc-800/90 dark:bg-zinc-900/60">
          <div className="flex items-center justify-between text-xs text-zinc-500">
            <span>今日到期闭卷复习 (`due.py`)</span>
            <RotateCcw className="h-4 w-4 text-amber-500" />
          </div>
          <div className="mt-2 flex items-baseline justify-between">
            <div className="flex items-baseline gap-2 font-mono">
              <span
                className={`text-2xl font-bold ${
                  data.dueQueue.length > 0 ? "text-amber-500" : "text-emerald-500"
                }`}
              >
                {data.dueQueue.length}
              </span>
              <span className="text-xs text-zinc-500">
                项到期 · {data.upcomingQueue.length} 项排队中
              </span>
            </div>
            {data.dueQueue.length > 0 && (
              <button
                type="button"
                onClick={() => void copyPrompt("due-all", "$review 请按到期队列开始今天的闭卷复习重测")}
                className="rounded bg-amber-500 px-2.5 py-1 text-[11px] font-semibold text-zinc-950 hover:bg-amber-400"
              >
                {copiedKey === "due-all" ? "已复制" : "复制 $review"}
              </button>
            )}
          </div>
        </div>

        <div className="rounded-xl border border-zinc-200 bg-white p-4 dark:border-zinc-800/90 dark:bg-zinc-900/60">
          <div className="flex items-center justify-between text-xs text-zinc-500">
            <span>在修主线课掌握度 (`L3+` 独立交付)</span>
            <GraduationCap className="h-4 w-4 text-indigo-500" />
          </div>
          <div className="mt-2 flex items-baseline gap-2 font-mono">
            <span className="text-2xl font-bold">{totalMastered}</span>
            <span className="text-xs text-zinc-500">
              / {totalNodes} 个能力节点（{data.courses.length} 门主线课）
            </span>
          </div>
        </div>

        <button
          type="button"
          onClick={() => setTab("inbox")}
          className="rounded-xl border border-zinc-200 bg-white p-4 text-left transition hover:border-amber-500/40 dark:border-zinc-800/90 dark:bg-zinc-900/60"
        >
          <div className="flex items-center justify-between text-xs text-zinc-500">
            <span>学习 Inbox 待分拣候诊室</span>
            <Inbox className="h-4 w-4 text-sky-500" />
          </div>
          <div className="mt-2 flex items-baseline gap-2 font-mono">
            <span className="text-2xl font-bold text-sky-500">{data.inboxCards.length}</span>
            <span className="font-sans text-xs text-zinc-500">
              张待分流卡片（点击进入分拣 →）
            </span>
          </div>
        </button>
      </div>

      {/* Due Review Queue Alert Banner */}
      {data.dueQueue.length > 0 && (
        <section className="rounded-xl border border-amber-500/40 bg-amber-500/10 p-4 space-y-2.5">
          <div className="flex items-center justify-between">
            <div className="flex items-center gap-2 text-xs font-semibold text-amber-700 dark:text-amber-300">
              <Flame className="h-4 w-4" />
              <span>到期复习队列（按到期日与错题优先排序）</span>
            </div>
          </div>
          <div className="space-y-2">
            {data.dueQueue.map((item) => {
              const pKey = `due-${item.courseSlug}-${item.nodeId}`;
              return (
                <div
                  key={pKey}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-white/80 px-3 py-2 text-xs dark:bg-zinc-950/60"
                >
                  <div>
                    <span className="font-semibold">{item.courseTitle}</span>
                    <span className="mx-1.5 font-mono font-bold text-amber-600 dark:text-amber-400">
                      {item.nodeId}
                    </span>
                    <span>{item.capability}</span>
                    <span className="ml-2 font-mono text-[11px] text-zinc-500">
                      (当前 L{item.level} · {item.lastResult === "retry" ? "上次未独立达标" : `到期 ${item.dueDate}`})
                    </span>
                    {item.lastEvidence && (
                      <p className="mt-0.5 text-[11px] text-zinc-500">
                        上次记录：{item.lastEvidence}
                      </p>
                    )}
                  </div>
                  <button
                    type="button"
                    onClick={() =>
                      void copyPrompt(
                        pKey,
                        `$review ${item.courseTitle}，重点重测到期能力 ${item.nodeId}（${item.capability}）`
                      )
                    }
                    className="rounded-md bg-amber-500 px-2.5 py-1 text-[11px] font-semibold text-zinc-950 hover:bg-amber-400"
                  >
                    {copiedKey === pKey ? "已复制" : "复制复习指令"}
                  </button>
                </div>
              );
            })}
          </div>
        </section>
      )}

      {/* Mode Switch Tabs */}
      <div className="flex items-center justify-between border-b border-zinc-200 pb-3 dark:border-zinc-800">
        <div className="flex gap-1.5">
          <button
            type="button"
            onClick={() => setTab("courses")}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-semibold transition ${
              tab === "courses"
                ? "bg-zinc-900 text-zinc-50 dark:bg-zinc-800 dark:text-zinc-50"
                : "text-zinc-500 hover:bg-zinc-100 hover:text-zinc-900 dark:hover:bg-zinc-900 dark:hover:text-zinc-200"
            }`}
          >
            <BookOpen className="h-3.5 w-3.5" />
            主线课程能力树 ({data.courses.length})
          </button>

          <button
            type="button"
            onClick={() => setTab("inbox")}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3.5 py-1.5 text-xs font-semibold transition ${
              tab === "inbox"
                ? "bg-zinc-900 text-zinc-50 dark:bg-zinc-800 dark:text-zinc-50"
                : "text-zinc-500 hover:bg-zinc-100 hover:text-zinc-900 dark:hover:bg-zinc-900 dark:hover:text-zinc-200"
            }`}
          >
            <Inbox className="h-3.5 w-3.5" />
            Inbox 候诊分拣台 ({data.inboxCards.length})
          </button>
        </div>

        {tab === "courses" && data.courses.length > 0 && (
          <div className="flex flex-wrap gap-1.5">
            {data.courses.map((c) => (
              <button
                key={c.slug}
                type="button"
                onClick={() => setSelectedSlug(c.slug)}
                className={`rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                  activeCourse?.slug === c.slug
                    ? "bg-amber-500 text-zinc-950 font-semibold"
                    : "bg-zinc-100 text-zinc-600 hover:bg-zinc-200 dark:bg-zinc-900 dark:text-zinc-400"
                }`}
              >
                {c.title} ({c.masteredCount}/{c.nodes.length})
              </button>
            ))}
          </div>
        )}
      </div>

      {/* TAB A: Active Course Capability Tree */}
      {tab === "courses" && activeCourse && (
        <div className="space-y-4">
          {/* Course Goal & Diagnostic Starter */}
          <section className="rounded-xl border border-zinc-200 bg-white p-4 space-y-3 dark:border-zinc-800/90 dark:bg-zinc-900/60">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div className="space-y-1">
                <div className="flex items-center gap-2">
                  <h2 className="text-base font-semibold">{activeCourse.title}</h2>
                  <span className="font-mono text-[11px] text-zinc-500">
                    {activeCourse.readmeRelPath}
                  </span>
                </div>
                {activeCourse.goal && (
                  <p className="text-xs leading-relaxed text-zinc-700 dark:text-zinc-300">
                    {activeCourse.goal}
                  </p>
                )}
                {activeCourse.introNote && (
                  <p className="text-[11px] text-zinc-500">{activeCourse.introNote}</p>
                )}
              </div>

              {activeCourse.recommendedNextId && (
                <button
                  type="button"
                  onClick={() =>
                    void copyPrompt(
                      `start-${activeCourse.slug}`,
                      `$learn ${activeCourse.title}，从 ${activeCourse.recommendedNextId} 开始`
                    )
                  }
                  className="inline-flex shrink-0 items-center gap-1.5 rounded-lg bg-amber-500 px-3.5 py-2 text-xs font-semibold text-zinc-950 hover:bg-amber-400"
                >
                  {copiedKey === `start-${activeCourse.slug}` ? (
                    <Check className="h-3.5 w-3.5" />
                  ) : (
                    <Sparkles className="h-3.5 w-3.5" />
                  )}
                  {copiedKey === `start-${activeCourse.slug}`
                    ? "已复制启动指令"
                    : `复制 $learn 从 ${activeCourse.recommendedNextId} 推进`}
                </button>
              )}
            </div>

            {activeCourse.diagnosticQuestion && activeCourse.masteredCount === 0 && (
              <div className="rounded-lg border border-amber-500/30 bg-amber-500/8 p-3 text-xs">
                <span className="font-semibold text-amber-700 dark:text-amber-300">
                  起点诊断题：
                </span>
                <span className="text-zinc-700 dark:text-zinc-200">
                  {activeCourse.diagnosticQuestion}
                </span>
              </div>
            )}
          </section>

          {/* Capability Nodes List */}
          <div className="space-y-3">
            {activeCourse.nodes.map((node: CourseCapabilityNode) => {
              const isNext = activeCourse.recommendedNextId === node.id;
              const lvl = node.level ?? 0;
              return (
                <div
                  key={node.id}
                  className={`rounded-xl border bg-white p-4 transition dark:bg-zinc-900/60 ${
                    isNext
                      ? "border-amber-500/45 ring-1 ring-amber-500/20"
                      : "border-zinc-200 dark:border-zinc-800/90"
                  }`}
                >
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div className="space-y-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="rounded-md bg-zinc-900 px-2 py-0.5 font-mono text-xs font-bold text-zinc-50 dark:bg-zinc-800">
                          {node.id}
                        </span>
                        <h3 className="text-sm font-semibold">{node.capability}</h3>
                        {isNext && (
                          <span className="rounded-full bg-amber-500/15 px-2 py-0.5 text-[10px] font-semibold text-amber-600 dark:text-amber-300">
                            推荐当前推进
                          </span>
                        )}
                        {!node.unlocked && (
                          <span className="inline-flex items-center gap-1 rounded bg-zinc-100 px-2 py-0.5 text-[10px] text-zinc-500 dark:bg-zinc-800">
                            <Lock className="h-2.5 w-2.5" /> 需先完成 {node.prerequisitesRaw}
                          </span>
                        )}
                      </div>

                      <div className="text-[11px] text-zinc-500">
                        前置要求：{node.prerequisitesRaw}
                      </div>
                    </div>

                    {/* 0~5 Mastery Dots + Quick Skill Prompts */}
                    <div className="flex flex-wrap items-center gap-3">
                      <div
                        className="flex items-center gap-1"
                        title={
                          node.level !== null
                            ? `${LEVEL_LABELS[node.level]}（测试 ${node.attempts} 次）`
                            : "尚未测评定级"
                        }
                      >
                        {[1, 2, 3, 4, 5].map((step) => (
                          <span
                            key={step}
                            className={`h-2 w-3.5 rounded-xs ${
                              lvl >= step
                                ? step >= 3
                                  ? "bg-emerald-500"
                                  : "bg-amber-500"
                                : "bg-zinc-200 dark:bg-zinc-800"
                            }`}
                          />
                        ))}
                        <span className="ml-1 font-mono text-[11px] text-zinc-500">
                          {node.level !== null ? `L${node.level}` : "未测"}
                        </span>
                      </div>

                      <div className="flex items-center gap-1">
                        {(
                          [
                            ["learn", "$learn", `$learn ${activeCourse.title}，学习能力 ${node.id}（${node.capability}）`],
                            ["practice", "$practice", `$practice ${activeCourse.title}，针对 ${node.id}（${node.capability}）出一道独立实践练习`],
                            ["exam", "$exam", `$exam ${activeCourse.title}，对 ${node.id}（${node.capability}）进行闭卷测评`],
                          ] as const
                        ).map(([kind, btnLabel, promptStr]) => {
                          const k = `${activeCourse.slug}-${node.id}-${kind}`;
                          return (
                            <button
                              key={kind}
                              type="button"
                              onClick={() => void copyPrompt(k, promptStr)}
                              className="rounded-md border border-zinc-200 bg-zinc-50 px-2 py-1 font-mono text-[11px] text-zinc-700 hover:border-amber-500/50 hover:bg-amber-500/10 dark:border-zinc-800 dark:bg-zinc-950 dark:text-zinc-300"
                            >
                              {copiedKey === k ? "已复制" : btnLabel}
                            </button>
                          );
                        })}
                      </div>
                    </div>
                  </div>

                  {/* Material & Acceptance Criteria */}
                  <div className="mt-3 space-y-1.5 border-t border-zinc-200/70 pt-2.5 text-xs text-zinc-600 dark:border-zinc-800/80 dark:text-zinc-300">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-semibold text-zinc-800 dark:text-zinc-200">
                        教材章节：
                      </span>
                      <span>{node.materialRaw}</span>
                      {node.materialLinks.map((lnk, idx) => (
                        <a
                          key={idx}
                          href={lnk.url}
                          target="_blank"
                          rel="noreferrer"
                          className="inline-flex items-center gap-0.5 rounded bg-indigo-500/10 px-1.5 py-0.5 text-[11px] font-medium text-indigo-600 hover:bg-indigo-500/20 dark:text-indigo-300"
                        >
                          {lnk.label} <ArrowUpRight className="h-3 w-3" />
                        </a>
                      ))}
                    </div>

                    <div>
                      <span className="font-semibold text-zinc-800 dark:text-zinc-200">
                        独立验收标准：
                      </span>
                      {node.acceptance}
                    </div>

                    {node.lastEvidence && (
                      <div className="flex flex-wrap items-center justify-between gap-2 pt-1 text-[11px] text-zinc-500">
                        <span>最近证据（{node.lastDate}）：{node.lastEvidence}</span>
                        {node.dueDate && (
                          <span className="font-mono">下次复习：{node.dueDate}</span>
                        )}
                      </div>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* TAB B: learning/inbox/ Triage Workbench */}
      {tab === "inbox" && (
        <div className="space-y-4">
          {data.inboxCards.length === 0 ? (
            <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/8 p-12 text-center">
              <CheckCircle2 className="mx-auto h-9 w-9 text-emerald-500" />
              <div className="mt-3 text-sm font-semibold text-emerald-700 dark:text-emerald-300">
                learning/inbox/ 已清零
              </div>
              <p className="mt-1 text-xs text-zinc-600 dark:text-zinc-400">
                没有积灰的收藏夹。去推进主线课程能力节点，或从 Digest 按需捕获高价值信号。
              </p>
            </div>
          ) : (
            data.inboxCards.map((card) => {
              const targetCourse =
                mergeTargetCourse[card.fileName] ||
                data.courses[0]?.title ||
                "Agent 应用开发";
              const mergeKey = `merge-${card.fileName}`;

              return (
                <article
                  key={card.fileName}
                  className="rounded-xl border border-zinc-200 bg-white p-4 space-y-3 dark:border-zinc-800/90 dark:bg-zinc-900/60"
                >
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div>
                      <div className="flex flex-wrap items-center gap-2 text-[11px] text-zinc-500">
                        <span className="font-mono">{card.capturedDate}</span>
                        {card.sourceInfo && <span>· {card.sourceInfo}</span>}
                        <span className="font-mono text-zinc-400">{card.relPath}</span>
                      </div>
                      <h3 className="mt-1 text-sm font-semibold text-zinc-900 dark:text-zinc-100">
                        {card.title}
                      </h3>
                    </div>

                    {card.sourceUrl && (
                      <a
                        href={card.sourceUrl}
                        target="_blank"
                        rel="noreferrer"
                        className="inline-flex items-center gap-1 text-xs text-zinc-500 hover:text-amber-500"
                      >
                        打开原仓库/链接 <ArrowUpRight className="h-3.5 w-3.5" />
                      </a>
                    )}
                  </div>

                  <div className="space-y-1.5 text-xs leading-relaxed text-zinc-600 dark:text-zinc-300">
                    {card.whatHappened && (
                      <div>
                        <span className="font-semibold text-zinc-800 dark:text-zinc-200">
                          核心事实：
                        </span>
                        {card.whatHappened}
                      </div>
                    )}
                    {card.whyRelevant && (
                      <div>
                        <span className="font-semibold text-zinc-800 dark:text-zinc-200">
                          关联价值：
                        </span>
                        {card.whyRelevant}
                      </div>
                    )}
                    {card.suggestedAction && (
                      <div className="text-amber-700 dark:text-amber-300/90">
                        <span className="font-semibold">微单元建议：</span>
                        {card.suggestedAction}
                      </div>
                    )}
                    {!card.whatHappened && card.rawPreview && <p>{card.rawPreview}</p>}
                  </div>

                  {/* 3 Actionable Exits: Tool 20m Spike | Merge into Course | Dismiss */}
                  <div className="flex flex-wrap items-center justify-between gap-2 border-t border-zinc-200/80 pt-3 dark:border-zinc-800">
                    <button
                      type="button"
                      onClick={() => void handleDismissCard(card)}
                      className="inline-flex items-center gap-1 rounded-lg px-2.5 py-1.5 text-xs text-zinc-500 hover:bg-zinc-100 hover:text-rose-600 dark:hover:bg-zinc-800 dark:hover:text-rose-400"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                      已处理 / 直接清箱
                    </button>

                    <div className="flex flex-wrap items-center gap-2">
                      {/* Exit 1: Merge into Mainline Course */}
                      <div className="inline-flex items-center rounded-lg border border-indigo-500/35 bg-indigo-500/8 p-0.5">
                        <select
                          value={targetCourse}
                          onChange={(e) =>
                            setMergeTargetCourse((prev) => ({
                              ...prev,
                              [card.fileName]: e.target.value,
                            }))
                          }
                          className="bg-transparent px-2 py-1 text-xs text-indigo-700 focus:outline-none dark:text-indigo-300"
                        >
                          {data.courses.map((c) => (
                            <option key={c.slug} value={c.title}>
                              并入：{c.title}
                            </option>
                          ))}
                        </select>
                        <button
                          type="button"
                          onClick={() =>
                            void copyPrompt(
                              mergeKey,
                              `请读取 \`${card.relPath}\`，按选材规范核验其原始资料，评估将其作为补充实战案例或扩展能力节点挂入课程「${targetCourse}」的 README.md，完成后清理该 inbox 卡片。`
                            )
                          }
                          className="inline-flex items-center gap-1 rounded-md bg-indigo-500/20 px-2.5 py-1 text-xs font-medium text-indigo-700 hover:bg-indigo-500/30 dark:text-indigo-200"
                        >
                          {copiedKey === mergeKey ? (
                            <Check className="h-3 w-3" />
                          ) : (
                            <Copy className="h-3 w-3" />
                          )}
                          {copiedKey === mergeKey ? "已复制指令" : "复制并课指令"}
                        </button>
                      </div>

                      {/* Exit 2: Tool Class -> 20m Practical Spike in Today's Blocks */}
                      <button
                        type="button"
                        onClick={() => void handleScheduleSpike(card)}
                        className="inline-flex items-center gap-1.5 rounded-lg bg-amber-500 px-3 py-1.5 text-xs font-semibold text-zinc-950 hover:bg-amber-400"
                        title="工具类不深究理论：直接往今日 daily.md 插入一个 20 分钟实测时间块并清箱"
                      >
                        <Wrench className="h-3.5 w-3.5" />
                        <CalendarPlus className="h-3.5 w-3.5" />
                        排入今日 20m 工具落地块
                      </button>
                    </div>
                  </div>
                </article>
              );
            })
          )}
        </div>
      )}
    </div>
  );
}
