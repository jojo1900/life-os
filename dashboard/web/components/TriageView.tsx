import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Check,
  CheckSquare,
  Copy,
  FolderOpen,
  Inbox,
  SkipForward,
  Square,
} from "lucide-react";
import type { PendingStreamTriageItem, TriagePayload } from "@shared/types";
import { api } from "../api";

interface Props {
  refreshTick: number;
  onJumpToDate: (date: string) => void;
  onTriageChanged: () => void;
}

export function TriageView({ refreshTick, onJumpToDate, onTriageChanged }: Props) {
  const [data, setData] = useState<TriagePayload | null>(null);
  const [loading, setLoading] = useState(true);
  const [activeTag, setActiveTag] = useState<string>("ALL");
  const [selectedKeys, setSelectedKeys] = useState<Record<string, boolean>>({});
  const [copied, setCopied] = useState(false);
  const [submitting, setSubmitting] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const res = await api.getTriage();
      setData(res);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load, refreshTick]);

  const filteredItems = useMemo(() => {
    if (!data) return [];
    if (activeTag === "ALL") return data.pendingStreamItems;
    return data.pendingStreamItems.filter((i) => i.tag === activeTag);
  }, [data, activeTag]);

  function keyOf(item: PendingStreamTriageItem): string {
    return `${item.date}:${item.line}`;
  }

  const selectedItems = useMemo(
    () => filteredItems.filter((i) => selectedKeys[keyOf(i)]),
    [filteredItems, selectedKeys]
  );

  function toggleAllFiltered() {
    if (selectedItems.length === filteredItems.length) {
      setSelectedKeys({});
    } else {
      const next: Record<string, boolean> = {};
      for (const item of filteredItems) next[keyOf(item)] = true;
      setSelectedKeys(next);
    }
  }

  async function handleSkipBatch(items: PendingStreamTriageItem[]) {
    if (items.length === 0 || submitting) return;
    setSubmitting(true);
    try {
      const next = await api.skipTriageBatch(
        items.map((i) => ({ date: i.date, line: i.line }))
      );
      setData(next);
      setSelectedKeys({});
      onTriageChanged();
    } finally {
      setSubmitting(false);
    }
  }

  async function handleCopyDistillPrompt() {
    const targets = selectedItems.length > 0 ? selectedItems : filteredItems;
    if (targets.length === 0) return;

    const lines = [
      "请执行 `$triage-distill`，帮我将以下未归档的间隙时间流条目提炼分流到对应领域目录（保留原文并在行末追加 `[→ 相对路径]` 或 `[已跳过]`）：",
      "",
      ...targets.map(
        (t) => `- ${t.filePath}#L${t.line + 1} | ${t.time} [${t.tag}] ${t.content}`
      ),
    ];

    await navigator.clipboard.writeText(lines.join("\n"));
    setCopied(true);
    setTimeout(() => setCopied(false), 2000);
  }

  if (loading && !data) {
    return <div className="py-20 text-center text-sm text-zinc-500">正在扫描未归档条目...</div>;
  }
  if (!data) return null;

  const totalInboxFiles = data.domainInboxes.reduce((s, d) => s + d.files.length, 0);

  return (
    <div className="mx-auto max-w-6xl space-y-5">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-base font-semibold">系统熵减队列（Triage & Inbox Radar）</h1>
          <p className="text-xs text-zinc-500">
            清理无需沉淀的日常噪音（标 `[已跳过]`），把高价值碎片批量送入 `triage-distill`
          </p>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            disabled={selectedItems.length === 0 || submitting}
            onClick={() => void handleSkipBatch(selectedItems)}
            className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-200 bg-white px-3 py-1.5 text-xs font-medium text-zinc-700 hover:bg-zinc-100 disabled:opacity-40 dark:border-zinc-800 dark:bg-zinc-900 dark:text-zinc-200 dark:hover:bg-zinc-800"
          >
            <SkipForward className="h-3.5 w-3.5" />
            批量标已跳过 ({selectedItems.length})
          </button>

          <button
            type="button"
            disabled={filteredItems.length === 0}
            onClick={() => void handleCopyDistillPrompt()}
            className="inline-flex items-center gap-1.5 rounded-lg bg-amber-500 px-3.5 py-1.5 text-xs font-semibold text-zinc-950 hover:bg-amber-400 disabled:opacity-40"
          >
            {copied ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
            {copied
              ? "已复制分流指令"
              : `复制 triage-distill 指令 (${selectedItems.length || filteredItems.length}条)`}
          </button>
        </div>
      </div>

      {/* Main Grid */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        {/* Left 8 Cols: Pending Interstitial Stream */}
        <section className="rounded-xl border border-zinc-200 bg-white p-4 lg:col-span-8 dark:border-zinc-800/90 dark:bg-zinc-900/60">
          {/* Tag Filter Bar */}
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2 border-b border-zinc-200 pb-3 dark:border-zinc-800">
            <div className="flex flex-wrap items-center gap-1.5">
              <button
                type="button"
                onClick={() => setActiveTag("ALL")}
                className={`rounded-md px-2.5 py-1 text-xs font-medium ${
                  activeTag === "ALL"
                    ? "bg-zinc-900 text-zinc-50 dark:bg-zinc-800 dark:text-zinc-100"
                    : "bg-zinc-100 text-zinc-600 hover:bg-zinc-200 dark:bg-zinc-900 dark:text-zinc-400"
                }`}
              >
                全部 ({data.pendingStreamItems.length})
              </button>
              {Object.entries(data.tagCounts).map(([tag, count]) => (
                <button
                  key={tag}
                  type="button"
                  onClick={() => setActiveTag(tag)}
                  className={`rounded-md px-2.5 py-1 text-xs font-medium ${
                    activeTag === tag
                      ? "bg-amber-500 text-zinc-950"
                      : "bg-zinc-100 text-zinc-600 hover:bg-zinc-200 dark:bg-zinc-900 dark:text-zinc-400"
                  }`}
                >
                  [{tag}] {count}
                </button>
              ))}
            </div>

            {filteredItems.length > 0 && (
              <button
                type="button"
                onClick={toggleAllFiltered}
                className="text-xs text-zinc-500 hover:text-zinc-900 dark:hover:text-zinc-200"
              >
                {selectedItems.length === filteredItems.length ? "取消全选" : "全选当前"}
              </button>
            )}
          </div>

          {filteredItems.length === 0 ? (
            <div className="py-16 text-center">
              <Inbox className="mx-auto h-8 w-8 text-emerald-500" />
              <div className="mt-2 text-sm font-medium">间隙流已全部清空闭环</div>
              <div className="mt-1 text-xs text-zinc-500">所有历史条目均已归档或标记跳过</div>
            </div>
          ) : (
            <div className="space-y-2">
              {filteredItems.map((item) => {
                const k = keyOf(item);
                const checked = Boolean(selectedKeys[k]);
                return (
                  <div
                    key={k}
                    className={`flex items-start gap-3 rounded-lg border p-3 text-xs transition ${
                      checked
                        ? "border-amber-500/40 bg-amber-500/5"
                        : "border-zinc-200/80 bg-zinc-50/60 dark:border-zinc-800/80 dark:bg-zinc-950/50"
                    }`}
                  >
                    <button
                      type="button"
                      onClick={() =>
                        setSelectedKeys((prev) => ({ ...prev, [k]: !prev[k] }))
                      }
                      className="mt-0.5 text-zinc-400 hover:text-amber-500"
                    >
                      {checked ? (
                        <CheckSquare className="h-4 w-4 text-amber-500" />
                      ) : (
                        <Square className="h-4 w-4" />
                      )}
                    </button>

                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-2">
                        <button
                          type="button"
                          onClick={() => onJumpToDate(item.date)}
                          className="font-mono text-[11px] font-semibold text-zinc-700 hover:text-amber-500 dark:text-zinc-300"
                        >
                          {item.date} ({item.weekday}) {item.time}
                        </button>
                        <span className="rounded bg-zinc-200/80 px-1.5 py-0.5 text-[10px] font-medium text-zinc-700 dark:bg-zinc-800 dark:text-zinc-300">
                          [{item.tag}]
                        </span>
                        {item.ageDays >= 3 && (
                          <span className="rounded bg-amber-500/15 px-1.5 py-0.5 font-mono text-[10px] text-amber-600 dark:text-amber-300">
                            滞留 {item.ageDays}d
                          </span>
                        )}
                      </div>
                      <p className="mt-1.5 leading-relaxed text-zinc-700 dark:text-zinc-300">
                        {item.content}
                      </p>
                    </div>

                    <button
                      type="button"
                      disabled={submitting}
                      onClick={() => void handleSkipBatch([item])}
                      className="inline-flex shrink-0 items-center gap-1 rounded-md px-2 py-1 text-[11px] text-zinc-500 hover:bg-zinc-200 hover:text-zinc-800 dark:hover:bg-zinc-800 dark:hover:text-zinc-200"
                    >
                      <SkipForward className="h-3 w-3" />
                      跳过
                    </button>
                  </div>
                );
              })}
            </div>
          )}
        </section>

        {/* Right 4 Cols: 6 Domain Inboxes & Investing Collector */}
        <div className="space-y-4 lg:col-span-4">
          <section className="rounded-xl border border-zinc-200 bg-white p-4 dark:border-zinc-800/90 dark:bg-zinc-900/60">
            <div className="mb-3 flex items-center justify-between">
              <div className="flex items-center gap-2">
                <FolderOpen className="h-4 w-4 text-amber-500" />
                <h2 className="text-sm font-semibold">六大领域 Inbox 雷达</h2>
              </div>
              <span className="font-mono text-xs text-zinc-500">{totalInboxFiles} 文件</span>
            </div>

            <div className="space-y-2">
              {data.domainInboxes.map((d) => (
                <div
                  key={d.domain}
                  className="rounded-lg border border-zinc-200/80 bg-zinc-50/70 p-2.5 text-xs dark:border-zinc-800 dark:bg-zinc-950/50"
                >
                  <div className="flex items-center justify-between">
                    <span className="font-medium">{d.label}</span>
                    <span
                      className={`rounded-full px-2 py-0.5 font-mono text-[10px] ${
                        d.files.length > 0
                          ? "bg-amber-500/15 text-amber-600 dark:text-amber-300"
                          : "bg-zinc-200/70 text-zinc-500 dark:bg-zinc-800"
                      }`}
                    >
                      {d.files.length}
                    </span>
                  </div>
                  {d.files.length > 0 && (
                    <div className="mt-2 space-y-1.5 border-t border-zinc-200/70 pt-2 dark:border-zinc-800">
                      {d.files.map((f) => (
                        <div key={f.relPath} className="text-[11px]">
                          <div className="flex items-center justify-between font-mono text-zinc-700 dark:text-zinc-300">
                            <span className="truncate">{f.fileName}</span>
                            <span className="shrink-0 text-zinc-500">{f.ageDays}d</span>
                          </div>
                          {f.preview && (
                            <p className="mt-0.5 line-clamp-2 text-zinc-500">{f.preview}</p>
                          )}
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              ))}
            </div>
          </section>

          {data.investingCollectorPreview.exists && (
            <section className="rounded-xl border border-zinc-200 bg-white p-4 text-xs dark:border-zinc-800/90 dark:bg-zinc-900/60">
              <div className="flex items-center justify-between">
                <span className="font-semibold">投资收集箱</span>
                <span className="font-mono text-amber-500">
                  {data.investingCollectorPreview.pendingLines} 条记录
                </span>
              </div>
              <p className="mt-1 font-mono text-[11px] text-zinc-500">
                {data.investingCollectorPreview.relPath}
              </p>
            </section>
          )}
        </div>
      </div>
    </div>
  );
}
