import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import {
  ArrowUpRight,
  Check,
  ChevronDown,
  ChevronRight,
  Command,
  Copy,
  CornerDownLeft,
  FileText,
  Loader2,
  Search,
  Sparkles,
  X,
} from "lucide-react";
import {
  STREAM_TAGS,
  type KnowledgeDomain,
  type KnowledgeIndexStats,
  type KnowledgeSearchHit,
  type KnowledgeSearchPayload,
} from "@shared/types";
import { api } from "../api";

type PaletteMode = "search" | "capture";
type NavTarget = "today" | "review" | "triage" | "investing" | "digest" | "learning";

interface Props {
  open: boolean;
  onClose: () => void;
  onCapture: (tag: string, content: string) => Promise<void>;
  onNavigateDate?: (date: string) => void;
  onNavigateTab?: (tab: NavTarget) => void;
}

const DOMAIN_OPTIONS: { id: KnowledgeDomain; label: string }[] = [
  { id: "all", label: "全部" },
  { id: "investing", label: "投资" },
  { id: "daily-life", label: "日志" },
  { id: "learning", label: "学习" },
  { id: "reading", label: "阅读" },
  { id: "fitness", label: "健身" },
  { id: "life", label: "生活" },
  { id: "work", label: "工作" },
  { id: "docs", label: "文档" },
];

const QUICK_SUGGESTIONS = [
  "高位抱团",
  "三冰反核",
  "选股 V4",
  "前排炸板低接",
  "蛋白",
  "SQLite",
];

function domainBadgeClass(domain: string): string {
  switch (domain) {
    case "investing":
      return "bg-amber-500/15 text-amber-600 ring-1 ring-amber-500/30 dark:text-amber-300";
    case "daily-life":
      return "bg-sky-500/15 text-sky-600 ring-1 ring-sky-500/30 dark:text-sky-300";
    case "learning":
      return "bg-indigo-500/15 text-indigo-600 ring-1 ring-indigo-500/30 dark:text-indigo-300";
    case "reading":
      return "bg-emerald-500/15 text-emerald-600 ring-1 ring-emerald-500/30 dark:text-emerald-300";
    case "fitness":
      return "bg-rose-500/15 text-rose-600 ring-1 ring-rose-500/30 dark:text-rose-300";
    case "life":
      return "bg-teal-500/15 text-teal-600 ring-1 ring-teal-500/30 dark:text-teal-300";
    default:
      return "bg-zinc-500/15 text-zinc-600 ring-1 ring-zinc-500/30 dark:text-zinc-300";
  }
}

function escapeRegExp(str: string): string {
  return str.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function highlightText(text: string, rawQuery: string): ReactNode {
  const terms = Array.from(
    new Set(
      rawQuery
        .trim()
        .split(/\s+/)
        .flatMap((part) => {
          const subs = Array.from(
            part.matchAll(/[\p{Script=Han}]+|[a-z0-9]+/giu),
            (m) => m[0]
          );
          return [part, ...subs];
        })
        .filter((t) => t.length >= 1)
    )
  ).sort((a, b) => b.length - a.length);

  if (terms.length === 0) return text;
  const pattern = new RegExp(`(${terms.map(escapeRegExp).join("|")})`, "gi");
  const segments = text.split(pattern);

  return segments.map((seg, i) =>
    i % 2 === 1 ? (
      <mark
        key={i}
        className="rounded-xs bg-amber-500/25 px-0.5 font-medium text-amber-800 dark:bg-amber-400/25 dark:text-amber-200"
      >
        {seg}
      </mark>
    ) : (
      seg
    )
  );
}

export function CommandPalette({
  open,
  onClose,
  onCapture,
  onNavigateDate,
  onNavigateTab,
}: Props) {
  const [mode, setMode] = useState<PaletteMode>("search");

  // Search state
  const [query, setQuery] = useState("");
  const [domain, setDomain] = useState<KnowledgeDomain>("all");
  const [result, setResult] = useState<KnowledgeSearchPayload | null>(null);
  const [stats, setStats] = useState<KnowledgeIndexStats | null>(null);
  const [searching, setSearching] = useState(false);
  const [activeIndex, setActiveIndex] = useState(0);
  const [expandedChunkId, setExpandedChunkId] = useState<number | null>(null);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);

  // Capture state
  const [tag, setTag] = useState<string>("思考");
  const [content, setContent] = useState("");
  const [submitting, setSubmitting] = useState(false);

  const searchInputRef = useRef<HTMLInputElement>(null);
  const captureInputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!open) return;
    const timer = setTimeout(() => {
      if (mode === "search") {
        searchInputRef.current?.focus();
      } else {
        captureInputRef.current?.focus();
      }
    }, 20);
    return () => clearTimeout(timer);
  }, [open, mode]);

  useEffect(() => {
    if (!open) return;
    api
      .getKnowledgeStats()
      .then((s) => setStats(s))
      .catch(() => {});
  }, [open]);

  // Debounced FTS5 search
  useEffect(() => {
    if (!open || mode !== "search") return;
    const trimmed = query.trim();
    if (!trimmed) {
      setResult(null);
      setSearching(false);
      setExpandedChunkId(null);
      return;
    }

    let cancelled = false;
    setSearching(true);
    const timer = setTimeout(() => {
      api
        .searchKnowledge({ q: trimmed, domain, limit: 20 })
        .then((res) => {
          if (cancelled) return;
          setResult(res);
          setStats(res.stats);
          setActiveIndex(0);
          setExpandedChunkId(res.hits[0]?.chunkId ?? null);
        })
        .catch(() => {
          if (!cancelled) setResult(null);
        })
        .finally(() => {
          if (!cancelled) setSearching(false);
        });
    }, 110);

    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [open, mode, query, domain]);

  const hits = useMemo(() => result?.hits ?? [], [result]);

  if (!open) return null;

  async function handleCaptureSubmit(e: React.FormEvent) {
    e.preventDefault();
    if (!content.trim() || submitting) return;
    setSubmitting(true);
    try {
      await onCapture(tag, content.trim());
      setContent("");
      onClose();
    } finally {
      setSubmitting(false);
    }
  }

  function handleSearchKeyDown(e: React.KeyboardEvent) {
    if (e.key === "Tab" && !e.shiftKey && !query.trim()) {
      e.preventDefault();
      setMode("capture");
      return;
    }
    if (hits.length === 0) return;
    if (e.key === "ArrowDown") {
      e.preventDefault();
      const next = (activeIndex + 1) % hits.length;
      setActiveIndex(next);
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      const prev = (activeIndex - 1 + hits.length) % hits.length;
      setActiveIndex(prev);
    } else if (e.key === "Enter") {
      e.preventDefault();
      const target = hits[activeIndex];
      if (target) {
        setExpandedChunkId((cur) => (cur === target.chunkId ? null : target.chunkId));
      }
    }
  }

  async function copyToClipboard(key: string, text: string) {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedKey(key);
      setTimeout(() => setCopiedKey((cur) => (cur === key ? null : cur)), 1600);
    } catch {
      // Ignore clipboard errors in restricted webviews
    }
  }

  function resolveJumpAction(hit: KnowledgeSearchHit): {
    label: string;
    run: () => void;
  } | null {
    const dailyMatch = hit.relPath.match(
      /^daily-life\/daily\/\d{4}\/\d{4}-\d{2}\/(\d{4}-\d{2}-\d{2})\.md$/
    );
    if (dailyMatch && onNavigateDate) {
      return {
        label: `查看 ${dailyMatch[1]} 日志`,
        run: () => {
          onNavigateTab?.("today");
          onNavigateDate(dailyMatch[1]);
          onClose();
        },
      };
    }
    if (hit.domain === "investing" && onNavigateTab) {
      return {
        label: "打开「投资」页",
        run: () => {
          onNavigateTab("investing");
          onClose();
        },
      };
    }
    if (hit.domain === "learning" && onNavigateTab) {
      return {
        label: "打开「学习」页",
        run: () => {
          onNavigateTab("learning");
          onClose();
        },
      };
    }
    return null;
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-start justify-center bg-black/65 pt-16 backdrop-blur-xs"
      onClick={onClose}
    >
      <div
        className="flex max-h-[80vh] w-full max-w-3xl flex-col overflow-hidden rounded-xl border border-zinc-200 bg-white shadow-2xl dark:border-zinc-800 dark:bg-zinc-900"
        onClick={(e) => e.stopPropagation()}
      >
        {/* Top Mode Switcher Header */}
        <div className="flex shrink-0 items-center justify-between border-b border-zinc-200 px-4 py-2.5 dark:border-zinc-800">
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={() => setMode("search")}
              className={`inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-medium transition ${
                mode === "search"
                  ? "bg-zinc-900 text-zinc-50 dark:bg-amber-500 dark:text-zinc-950"
                  : "text-zinc-500 hover:bg-zinc-100 dark:text-zinc-400 dark:hover:bg-zinc-800"
              }`}
            >
              <Search className="h-3.5 w-3.5" />
              <span>全库搜索</span>
            </button>
            <button
              type="button"
              onClick={() => setMode("capture")}
              className={`inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs font-medium transition ${
                mode === "capture"
                  ? "bg-zinc-900 text-zinc-50 dark:bg-amber-500 dark:text-zinc-950"
                  : "text-zinc-500 hover:bg-zinc-100 dark:text-zinc-400 dark:hover:bg-zinc-800"
              }`}
            >
              <Command className="h-3.5 w-3.5" />
              <span>随手记</span>
            </button>
          </div>

          <div className="flex items-center gap-2.5">
            {stats && mode === "search" && (
              <span className="hidden font-mono text-[11px] text-zinc-400 sm:inline">
                共 {stats.totalFiles} 篇文档 · {stats.totalChunks} 个段落
              </span>
            )}
            <button
              type="button"
              onClick={onClose}
              className="rounded p-1 text-zinc-400 hover:bg-zinc-100 dark:hover:bg-zinc-800"
              title="关闭 (Esc)"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        {mode === "search" ? (
          <div className="flex min-h-0 flex-1 flex-col">
            {/* Search Input & Domain Pills */}
            <div className="shrink-0 space-y-2.5 border-b border-zinc-200 p-3.5 dark:border-zinc-800">
              <div className="relative flex items-center">
                <Search className="pointer-events-none absolute left-3 h-4 w-4 text-zinc-400" />
                <input
                  ref={searchInputRef}
                  type="text"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  onKeyDown={handleSearchKeyDown}
                  placeholder="搜战法、复盘、日志或课程笔记（例如：高位抱团、选股 V4）..."
                  className="w-full rounded-lg border border-zinc-200 bg-zinc-50 py-2.5 pr-20 pl-9 text-sm text-zinc-900 placeholder-zinc-400 focus:border-amber-500 focus:outline-none dark:border-zinc-800 dark:bg-zinc-950 dark:text-zinc-100 dark:placeholder-zinc-500"
                />
                <div className="absolute right-2.5 flex items-center gap-1.5">
                  {searching && <Loader2 className="h-3.5 w-3.5 animate-spin text-amber-500" />}
                  {query && (
                    <button
                      type="button"
                      onClick={() => setQuery("")}
                      className="rounded px-1.5 py-0.5 text-[11px] text-zinc-400 hover:bg-zinc-200 hover:text-zinc-700 dark:hover:bg-zinc-800 dark:hover:text-zinc-200"
                    >
                      清空
                    </button>
                  )}
                </div>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap gap-1">
                  {DOMAIN_OPTIONS.map((opt) => (
                    <button
                      key={opt.id}
                      type="button"
                      onClick={() => setDomain(opt.id)}
                      className={`rounded-md px-2 py-0.5 text-[11px] font-medium transition ${
                        domain === opt.id
                          ? "bg-amber-500/20 text-amber-700 ring-1 ring-amber-500/40 dark:text-amber-300"
                          : "bg-zinc-100 text-zinc-500 hover:bg-zinc-200 dark:bg-zinc-800/80 dark:text-zinc-400 dark:hover:bg-zinc-800"
                      }`}
                    >
                      {opt.label}
                    </button>
                  ))}
                </div>

                {result && (
                  <span className="font-mono text-[11px] text-zinc-400">
                    找到 {result.totalHits} 处 · {result.tookMs}ms
                  </span>
                )}
              </div>
            </div>

            {/* Search Body */}
            <div className="min-h-0 flex-1 overflow-y-auto p-3">
              {!query.trim() ? (
                <div className="space-y-3 px-2 py-4">
                  <div className="flex items-center gap-1.5 text-xs font-medium text-zinc-500">
                    <Sparkles className="h-3.5 w-3.5 text-amber-500" />
                    <span>试试搜这些词（直接定位到段落与行号）</span>
                  </div>
                  <div className="flex flex-wrap gap-1.5">
                    {QUICK_SUGGESTIONS.map((s) => (
                      <button
                        key={s}
                        type="button"
                        onClick={() => setQuery(s)}
                        className="rounded-lg border border-zinc-200 bg-zinc-50 px-2.5 py-1 text-xs text-zinc-700 transition hover:border-amber-500/50 hover:text-amber-600 dark:border-zinc-800 dark:bg-zinc-950 dark:text-zinc-300 dark:hover:text-amber-300"
                      >
                        {s}
                      </button>
                    ))}
                  </div>
                  <p className="text-[11px] leading-relaxed text-zinc-400">
                    小贴士：在终端运行{" "}
                    <code className="rounded bg-zinc-100 px-1.5 py-0.5 font-mono text-zinc-700 dark:bg-zinc-800 dark:text-zinc-300">
                      pnpm --dir dashboard kb &quot;关键词&quot;
                    </code>{" "}
                    也能直接按段落查找，不用翻整篇长文。
                  </p>
                </div>
              ) : hits.length === 0 && !searching ? (
                <div className="flex flex-col items-center justify-center gap-2 py-10 text-center">
                  <p className="text-xs text-zinc-500">
                    没找到包含「{query.trim()}」的内容
                  </p>
                  <button
                    type="button"
                    onClick={() => {
                      setContent(query.trim());
                      setMode("capture");
                    }}
                    className="inline-flex items-center gap-1 rounded-lg bg-zinc-100 px-3 py-1.5 text-xs font-medium text-zinc-700 hover:bg-zinc-200 dark:bg-zinc-800 dark:text-zinc-300 dark:hover:bg-zinc-700"
                  >
                    <Command className="h-3 w-3" />
                    <span>把「{query.trim()}」记入今日流水</span>
                  </button>
                </div>
              ) : (
                <div className="space-y-2">
                  {hits.map((hit, idx) => {
                    const isSelected = idx === activeIndex;
                    const isExpanded = expandedChunkId === hit.chunkId;
                    const locRef = `${hit.relPath}:${hit.startLine}-${hit.endLine}`;
                    const jump = resolveJumpAction(hit);

                    return (
                      <div
                        key={hit.chunkId}
                        onMouseEnter={() => setActiveIndex(idx)}
                        className={`rounded-lg border transition ${
                          isSelected
                            ? "border-amber-500/50 bg-amber-500/[0.04] dark:border-amber-500/40 dark:bg-amber-500/[0.05]"
                            : "border-zinc-200/80 bg-zinc-50/50 dark:border-zinc-800/80 dark:bg-zinc-950/40"
                        }`}
                      >
                        <button
                          type="button"
                          onClick={() =>
                            setExpandedChunkId(isExpanded ? null : hit.chunkId)
                          }
                          className="w-full px-3 py-2.5 text-left"
                        >
                          <div className="flex items-center justify-between gap-2">
                            <div className="flex min-w-0 items-center gap-2">
                              {isExpanded ? (
                                <ChevronDown className="h-3.5 w-3.5 shrink-0 text-amber-500" />
                              ) : (
                                <ChevronRight className="h-3.5 w-3.5 shrink-0 text-zinc-400" />
                              )}
                              <span
                                className={`shrink-0 rounded px-1.5 py-0.5 font-mono text-[10px] font-medium ${domainBadgeClass(
                                  hit.domain
                                )}`}
                              >
                                {hit.domain}
                              </span>
                              <span className="truncate text-xs font-semibold text-zinc-900 dark:text-zinc-100">
                                {highlightText(hit.docTitle, query)}
                              </span>
                            </div>

                            <span className="shrink-0 font-mono text-[10px] text-zinc-400">
                              L{hit.startLine}-{hit.endLine}
                            </span>
                          </div>

                          <div className="mt-1 flex items-center gap-1.5 pl-5 text-[11px] text-zinc-500 dark:text-zinc-400">
                            <FileText className="h-3 w-3 shrink-0 text-zinc-400" />
                            <span className="truncate">{hit.headingPath}</span>
                          </div>

                          {!isExpanded && (
                            <p className="mt-1.5 line-clamp-2 pl-5 text-xs leading-relaxed text-zinc-600 dark:text-zinc-300">
                              {highlightText(hit.snippet, query)}
                            </p>
                          )}
                        </button>

                        {isExpanded && (
                          <div className="border-t border-zinc-200/70 px-3 pt-2 pb-2.5 dark:border-zinc-800/80">
                            <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                              <code className="truncate font-mono text-[11px] text-zinc-500 dark:text-zinc-400">
                                {locRef}
                              </code>
                              <div className="flex items-center gap-1.5">
                                <button
                                  type="button"
                                  onClick={() =>
                                    void copyToClipboard(`ref-${hit.chunkId}`, locRef)
                                  }
                                  className="inline-flex items-center gap-1 rounded bg-zinc-200/70 px-2 py-0.5 text-[11px] text-zinc-700 hover:bg-zinc-200 dark:bg-zinc-800 dark:text-zinc-300 dark:hover:bg-zinc-700"
                                >
                                  {copiedKey === `ref-${hit.chunkId}` ? (
                                    <>
                                      <Check className="h-3 w-3 text-emerald-500" />
                                      <span>已复制路径</span>
                                    </>
                                  ) : (
                                    <>
                                      <Copy className="h-3 w-3" />
                                      <span>复制路径与行号</span>
                                    </>
                                  )}
                                </button>

                                <button
                                  type="button"
                                  onClick={() =>
                                    void copyToClipboard(
                                      `body-${hit.chunkId}`,
                                      `# ${hit.headingPath} (${locRef})\n\n${hit.content}`
                                    )
                                  }
                                  className="inline-flex items-center gap-1 rounded bg-zinc-200/70 px-2 py-0.5 text-[11px] text-zinc-700 hover:bg-zinc-200 dark:bg-zinc-800 dark:text-zinc-300 dark:hover:bg-zinc-700"
                                >
                                  {copiedKey === `body-${hit.chunkId}` ? (
                                    <>
                                      <Check className="h-3 w-3 text-emerald-500" />
                                      <span>已复制段落</span>
                                    </>
                                  ) : (
                                    <>
                                      <Copy className="h-3 w-3" />
                                      <span>复制段落</span>
                                    </>
                                  )}
                                </button>

                                {jump && (
                                  <button
                                    type="button"
                                    onClick={jump.run}
                                    className="inline-flex items-center gap-1 rounded bg-amber-500/20 px-2 py-0.5 text-[11px] font-medium text-amber-700 hover:bg-amber-500/30 dark:text-amber-300"
                                  >
                                    <span>{jump.label}</span>
                                    <ArrowUpRight className="h-3 w-3" />
                                  </button>
                                )}
                              </div>
                            </div>

                            <pre className="max-h-60 overflow-y-auto rounded-md border border-zinc-200/80 bg-white p-2.5 font-mono text-xs leading-relaxed whitespace-pre-wrap text-zinc-800 dark:border-zinc-800 dark:bg-zinc-950 dark:text-zinc-200">
                              {highlightText(hit.content, query)}
                            </pre>
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </div>
          </div>
        ) : (
          <form onSubmit={handleCaptureSubmit} className="space-y-3 p-4">
            <div className="flex flex-wrap gap-1.5">
              {STREAM_TAGS.map((t) => (
                <button
                  key={t}
                  type="button"
                  onClick={() => setTag(t)}
                  className={`rounded-md px-2.5 py-1 text-xs font-medium transition ${
                    tag === t
                      ? "bg-amber-500 text-zinc-950"
                      : "bg-zinc-100 text-zinc-600 hover:bg-zinc-200 dark:bg-zinc-800 dark:text-zinc-300 dark:hover:bg-zinc-700"
                  }`}
                >
                  [{t}]
                </button>
              ))}
            </div>

            <div className="flex items-center gap-2">
              <input
                ref={captureInputRef}
                type="text"
                value={content}
                onChange={(e) => setContent(e.target.value)}
                placeholder="输入想法、进展或杂事，按回车写入今日日志..."
                className="flex-1 rounded-lg border border-zinc-200 bg-zinc-50 px-3 py-2.5 text-sm text-zinc-900 placeholder-zinc-400 focus:border-amber-500 focus:outline-none dark:border-zinc-800 dark:bg-zinc-950 dark:text-zinc-100 dark:placeholder-zinc-500"
              />
              <button
                type="submit"
                disabled={!content.trim() || submitting}
                className="inline-flex items-center gap-1 rounded-lg bg-amber-500 px-3.5 py-2.5 text-xs font-semibold text-zinc-950 hover:bg-amber-400 disabled:opacity-40"
              >
                <span>保存</span>
                <CornerDownLeft className="h-3.5 w-3.5" />
              </button>
            </div>
          </form>
        )}
      </div>
    </div>
  );
}
