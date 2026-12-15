import { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertCircle,
  ArrowUpRight,
  BookOpen,
  CheckCircle2,
  Clock,
  EyeOff,
  Flame,
  KeyRound,
  Newspaper,
  RefreshCw,
  RotateCcw,
  Rss,
  TrendingUp,
  X,
} from "lucide-react";
import type { DigestItem, DigestPayload, DigestProvider } from "@shared/types";
import { api } from "../api";

interface Props {
  refreshTick: number;
}

export function DigestView({ refreshTick }: Props) {
  const [selectedDate, setSelectedDate] = useState<string>("");
  const [data, setData] = useState<DigestPayload | null>(null);
  const [loading, setLoading] = useState(true);
  const [generating, setGenerating] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const [shieldBypassed, setShieldBypassed] = useState(false);
  const [viewFilter, setViewFilter] = useState<"unread" | "processed">("unread");
  const [categoryFilter, setCategoryFilter] = useState<string>("ALL");

  // DeepSeek Key Config Drawer/Popover
  const [dsModalOpen, setDsModalOpen] = useState(false);
  const [dsKeyInput, setDsKeyInput] = useState("");
  const [dsModelInput, setDsModelInput] = useState("deepseek-chat");
  const [dsBaseUrlInput, setDsBaseUrlInput] = useState("https://api.deepseek.com/v1");
  const [savingDs, setSavingDs] = useState(false);

  const load = useCallback(async (date?: string) => {
    setLoading(true);
    try {
      const res = await api.getDigest(date || undefined);
      setData(res);
      setDsModelInput(res.deepseekConfig.model || "deepseek-chat");
      setDsBaseUrlInput(res.deepseekConfig.baseUrl || "https://api.deepseek.com/v1");
      if (!date) setSelectedDate(res.date);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load(selectedDate || undefined);
  }, [selectedDate, load, refreshTick]);

  const categories = useMemo(() => {
    if (!data) return [];
    return Array.from(new Set(data.items.map((i) => i.category)));
  }, [data]);

  const unreadCount = useMemo(
    () => data?.items.filter((i) => i.status === "unread").length ?? 0,
    [data]
  );
  const processedCount = useMemo(
    () => data?.items.filter((i) => i.status !== "unread").length ?? 0,
    [data]
  );

  const visibleItems = useMemo(() => {
    if (!data) return [];
    return data.items.filter((item) => {
      if (viewFilter === "unread" && item.status !== "unread") return false;
      if (viewFilter === "processed" && item.status === "unread") return false;
      if (categoryFilter !== "ALL" && item.category !== categoryFilter) return false;
      return true;
    });
  }, [data, viewFilter, categoryFilter]);

  async function handleSwitchProvider(provider: DigestProvider) {
    setActionError(null);
    const next = await api.setDigestProvider(provider, selectedDate || data?.date);
    setData(next);
    if (provider === "deepseek" && !next.deepseekConfig.hasKey) {
      setDsModalOpen(true);
    }
  }

  async function handleSaveDeepSeek(e: React.FormEvent) {
    e.preventDefault();
    setSavingDs(true);
    setActionError(null);
    try {
      const next = await api.saveDeepSeekConfig({
        apiKey: dsKeyInput.trim() ? dsKeyInput.trim() : undefined,
        model: dsModelInput.trim() || "deepseek-chat",
        baseUrl: dsBaseUrlInput.trim() || "https://api.deepseek.com/v1",
        date: selectedDate || data?.date,
      });
      setData(next);
      setDsKeyInput("");
      setDsModalOpen(false);
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "保存失败");
    } finally {
      setSavingDs(false);
    }
  }

  async function handleGenerate() {
    if (generating || !data) return;
    if (data.selectedProvider === "deepseek" && !data.deepseekConfig.hasKey) {
      setDsModalOpen(true);
      setActionError("当前选中 DeepSeek，请先填入 DEEPSEEK_API_KEY 或切换至 Codex / AGY");
      return;
    }

    setGenerating(true);
    setActionError(null);
    try {
      const next = await api.generateDigest(
        selectedDate || undefined,
        data.selectedProvider
      );
      setData(next);
      setSelectedDate(next.date);
      setViewFilter("unread");
    } catch (err) {
      try {
        const parsed = JSON.parse(err instanceof Error ? err.message : "");
        setActionError(parsed.error || "生成失败");
      } catch {
        setActionError(err instanceof Error ? err.message : "生成简报失败");
      }
    } finally {
      setGenerating(false);
    }
  }

  async function handleAction(
    item: DigestItem,
    action: "ignore" | "route_investing" | "route_learning" | "restore"
  ) {
    const next = await api.actOnDigest(item.uid, action, data?.date);
    setData(next);
  }

  if (loading && !data) {
    return <div className="py-20 text-center text-sm text-zinc-500">正在加载信号简报...</div>;
  }
  if (!data) return null;

  if (data.isFocusProtected && !shieldBypassed) {
    return (
      <div className="mx-auto mt-16 max-w-lg rounded-2xl border border-amber-500/35 bg-amber-500/8 p-8 text-center">
        <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-full bg-amber-500/20 text-amber-500">
          <Flame className="h-6 w-6" />
        </div>
        <h2 className="mt-4 text-base font-semibold text-zinc-900 dark:text-zinc-100">
          高 ROI 专注静音护盾已开启
        </h2>
        <p className="mt-2 text-xs leading-relaxed text-zinc-600 dark:text-zinc-400">
          {data.focusProtectReason}
        </p>
        <p className="mt-1 text-[11px] text-zinc-500">
          契约原则：绝不让信息摄取反噬你的 S 级深度学习与核心产出。
        </p>
        <button
          type="button"
          onClick={() => setShieldBypassed(true)}
          className="mt-5 rounded-lg border border-zinc-300 px-3.5 py-1.5 text-xs text-zinc-600 hover:bg-zinc-200/60 dark:border-zinc-700 dark:text-zinc-400 dark:hover:bg-zinc-800"
        >
          临时解锁查看本期简报
        </button>
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-6xl space-y-5">
      {/* Header & Provider Switcher */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="flex flex-wrap items-center gap-2.5">
            <h1 className="text-base font-semibold">信号简报（Signal Digest）</h1>
            <span className="rounded-full bg-amber-500/15 px-2.5 py-0.5 font-mono text-[11px] font-medium text-amber-600 dark:text-amber-300">
              严控 ≤ {data.maxItems} 条/期
            </span>
          </div>
          <p className="mt-0.5 text-xs text-zinc-500">
            覆盖 X 热帖 · GitHub 飙星 · YouTube 深度频道 · 24h 实时财经与题材催化
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {/* 3-Engine Segmented Switcher: Codex | AGY | DeepSeek */}
          <div className="inline-flex items-center rounded-lg border border-zinc-200 bg-white p-0.5 dark:border-zinc-800 dark:bg-zinc-900">
            {data.providers.map((p) => {
              const active = data.selectedProvider === p.id;
              return (
                <button
                  key={p.id}
                  type="button"
                  onClick={() => void handleSwitchProvider(p.id)}
                  title={p.reason || `${p.label} (${p.modelHint}) 已就绪`}
                  className={`inline-flex items-center gap-1.5 rounded-md px-2.5 py-1 text-xs font-medium transition ${
                    active
                      ? "bg-zinc-900 text-zinc-50 dark:bg-zinc-800 dark:text-zinc-100"
                      : "text-zinc-500 hover:text-zinc-900 dark:hover:text-zinc-200"
                  }`}
                >
                  <span
                    className={`h-1.5 w-1.5 rounded-full ${
                      p.ready ? "bg-emerald-500" : "bg-zinc-400 dark:bg-zinc-600"
                    }`}
                  />
                  <span>{p.label}</span>
                </button>
              );
            })}
          </div>

          <button
            type="button"
            onClick={() => setDsModalOpen((v) => !v)}
            title="配置 DeepSeek API Key (写入本地 dashboard/.env)"
            className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1.5 text-xs font-medium transition ${
              data.deepseekConfig.hasKey
                ? "border-emerald-500/35 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300"
                : "border-zinc-200 bg-white text-zinc-600 hover:bg-zinc-100 dark:border-zinc-800 dark:bg-zinc-900 dark:text-zinc-300"
            }`}
          >
            <KeyRound className="h-3.5 w-3.5" />
            <span>{data.deepseekConfig.hasKey ? "DS Key 已配" : "配 DS Key"}</span>
          </button>

          <select
            value={selectedDate || data.date}
            onChange={(e) => setSelectedDate(e.target.value)}
            className="rounded-lg border border-zinc-200 bg-white px-2.5 py-1.5 font-mono text-xs text-zinc-800 focus:border-amber-500 focus:outline-none dark:border-zinc-800 dark:bg-zinc-900 dark:text-zinc-200"
          >
            {data.availableDigestDates.map((d) => (
              <option key={d} value={d}>
                {d}
              </option>
            ))}
          </select>

          <button
            type="button"
            disabled={generating}
            onClick={() => void handleGenerate()}
            className="inline-flex items-center gap-1.5 rounded-lg bg-amber-500 px-3.5 py-1.5 text-xs font-semibold text-zinc-950 hover:bg-amber-400 disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${generating ? "animate-spin" : ""}`} />
            {generating
              ? `正用 ${data.selectedProvider.toUpperCase()} 去噪...`
              : `用 ${data.selectedProvider.toUpperCase()} 拉取生成`}
          </button>
        </div>
      </div>

      {/* DeepSeek Key Configuration Panel */}
      {dsModalOpen && (
        <form
          onSubmit={handleSaveDeepSeek}
          className="rounded-xl border border-amber-500/35 bg-white p-4 space-y-3 dark:bg-zinc-900"
        >
          <div className="flex items-center justify-between">
            <div className="text-xs font-semibold">
              配置 DeepSeek API（仅保存在本地 <code className="font-mono">dashboard/.env</code>，已被{" "}
              <code className="font-mono">.gitignore</code> 忽略）
            </div>
            <button
              type="button"
              onClick={() => setDsModalOpen(false)}
              className="rounded p-1 text-zinc-400 hover:bg-zinc-100 dark:hover:bg-zinc-800"
            >
              <X className="h-4 w-4" />
            </button>
          </div>

          <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
            <div>
              <label className="mb-1 block text-[11px] text-zinc-500">
                DEEPSEEK_API_KEY{" "}
                {data.deepseekConfig.hasKey && `（当前：${data.deepseekConfig.maskedKey}）`}
              </label>
              <input
                type="password"
                value={dsKeyInput}
                onChange={(e) => setDsKeyInput(e.target.value)}
                placeholder={
                  data.deepseekConfig.hasKey ? "留空则保留现有 Key" : "sk-..."
                }
                className="w-full rounded-lg border border-zinc-200 bg-zinc-50 px-2.5 py-1.5 font-mono text-xs focus:border-amber-500 focus:outline-none dark:border-zinc-800 dark:bg-zinc-950"
              />
            </div>

            <div>
              <label className="mb-1 block text-[11px] text-zinc-500">DEEPSEEK_MODEL</label>
              <input
                type="text"
                value={dsModelInput}
                onChange={(e) => setDsModelInput(e.target.value)}
                placeholder="deepseek-chat 或 deepseek-reasoner"
                className="w-full rounded-lg border border-zinc-200 bg-zinc-50 px-2.5 py-1.5 font-mono text-xs focus:border-amber-500 focus:outline-none dark:border-zinc-800 dark:bg-zinc-950"
              />
            </div>

            <div>
              <label className="mb-1 block text-[11px] text-zinc-500">DEEPSEEK_BASE_URL</label>
              <input
                type="text"
                value={dsBaseUrlInput}
                onChange={(e) => setDsBaseUrlInput(e.target.value)}
                className="w-full rounded-lg border border-zinc-200 bg-zinc-50 px-2.5 py-1.5 font-mono text-xs focus:border-amber-500 focus:outline-none dark:border-zinc-800 dark:bg-zinc-950"
              />
            </div>
          </div>

          <div className="flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setDsModalOpen(false)}
              className="rounded-lg px-3 py-1.5 text-xs text-zinc-500 hover:bg-zinc-100 dark:hover:bg-zinc-800"
            >
              取消
            </button>
            <button
              type="submit"
              disabled={savingDs}
              className="rounded-lg bg-amber-500 px-3.5 py-1.5 text-xs font-semibold text-zinc-950 hover:bg-amber-400"
            >
              {savingDs ? "保存中..." : "保存到本地 .env"}
            </button>
          </div>
        </form>
      )}

      {/* Error Alert */}
      {actionError && (
        <div className="flex items-center gap-2 rounded-xl border border-rose-500/40 bg-rose-500/10 px-4 py-2.5 text-xs text-rose-600 dark:text-rose-300">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>{actionError}</span>
        </div>
      )}

      {/* Last Run Meta Banner */}
      {data.lastRun && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-zinc-200 bg-white px-4 py-2.5 text-xs text-zinc-500 dark:border-zinc-800/90 dark:bg-zinc-900/60">
          <span>{data.lastRun.notes}</span>
          <span className="font-mono text-[11px]">已落盘：{data.lastRun.markdownPath}</span>
        </div>
      )}

      {/* Main 12-Col Layout */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-12">
        {/* Left 8 Cols: Digest Cards */}
        <div className="space-y-4 lg:col-span-8">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="inline-flex rounded-lg border border-zinc-200 bg-white p-0.5 dark:border-zinc-800 dark:bg-zinc-900">
              <button
                type="button"
                onClick={() => setViewFilter("unread")}
                className={`rounded-md px-3 py-1 text-xs font-medium transition ${
                  viewFilter === "unread"
                    ? "bg-zinc-900 text-zinc-50 dark:bg-zinc-800 dark:text-zinc-100"
                    : "text-zinc-500 hover:text-zinc-900 dark:hover:text-zinc-200"
                }`}
              >
                待处理 ({unreadCount})
              </button>
              <button
                type="button"
                onClick={() => setViewFilter("processed")}
                className={`rounded-md px-3 py-1 text-xs font-medium transition ${
                  viewFilter === "processed"
                    ? "bg-zinc-900 text-zinc-50 dark:bg-zinc-800 dark:text-zinc-100"
                    : "text-zinc-500 hover:text-zinc-900 dark:hover:text-zinc-200"
                }`}
              >
                已处理 ({processedCount})
              </button>
            </div>

            {categories.length > 1 && (
              <div className="flex flex-wrap gap-1.5">
                <button
                  type="button"
                  onClick={() => setCategoryFilter("ALL")}
                  className={`rounded-md px-2.5 py-1 text-xs font-medium ${
                    categoryFilter === "ALL"
                      ? "bg-amber-500 text-zinc-950"
                      : "bg-zinc-100 text-zinc-600 dark:bg-zinc-900 dark:text-zinc-400"
                  }`}
                >
                  全部板块
                </button>
                {categories.map((cat) => (
                  <button
                    key={cat}
                    type="button"
                    onClick={() => setCategoryFilter(cat)}
                    className={`rounded-md px-2.5 py-1 text-xs font-medium ${
                      categoryFilter === cat
                        ? "bg-amber-500 text-zinc-950"
                        : "bg-zinc-100 text-zinc-600 dark:bg-zinc-900 dark:text-zinc-400"
                    }`}
                  >
                    {cat}
                  </button>
                ))}
              </div>
            )}
          </div>

          {data.items.length === 0 ? (
            <div className="rounded-xl border border-dashed border-zinc-300 bg-white p-10 text-center dark:border-zinc-800 dark:bg-zinc-900/50">
              <Newspaper className="mx-auto h-8 w-8 text-amber-500" />
              <div className="mt-3 text-sm font-semibold">{data.date} 尚未生成信号简报</div>
              <p className="mt-1 text-xs text-zinc-500">
                选择 Codex / AGY / DeepSeek 后点击右上角「拉取生成」。
              </p>
            </div>
          ) : visibleItems.length === 0 && viewFilter === "unread" ? (
            <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/8 p-10 text-center">
              <CheckCircle2 className="mx-auto h-9 w-9 text-emerald-500" />
              <div className="mt-3 text-sm font-semibold text-emerald-700 dark:text-emerald-300">
                本期 {data.items.length} 条信号已 100% 消化完毕
              </div>
              <p className="mt-1 text-xs text-zinc-600 dark:text-zinc-400">
                没有无限滚动瀑布流。关掉简报，把精力投入到今天的高 ROI 核心时间块吧！
              </p>
            </div>
          ) : (
            <div className="space-y-3">
              {visibleItems.map((item) => (
                <article
                  key={item.uid}
                  className="rounded-xl border border-zinc-200 bg-white p-4 transition dark:border-zinc-800/90 dark:bg-zinc-900/60"
                >
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="rounded bg-amber-500/15 px-2 py-0.5 text-[11px] font-semibold text-amber-600 dark:text-amber-300">
                        {item.category}
                      </span>
                      <span className="text-[11px] text-zinc-500">{item.sourceName}</span>
                      {item.publishedAt && (
                        <span className="inline-flex items-center gap-1 font-mono text-[11px] text-zinc-400">
                          <Clock className="h-3 w-3" />
                          {item.publishedAt}
                        </span>
                      )}
                    </div>

                    {item.url &&
                      (item.url.startsWith("http") ? (
                        <a
                          href={item.url}
                          target="_blank"
                          rel="noreferrer"
                          className="inline-flex items-center gap-1 text-[11px] text-zinc-500 hover:text-amber-500"
                        >
                          原文 <ArrowUpRight className="h-3 w-3" />
                        </a>
                      ) : (
                        <span className="font-mono text-[11px] text-zinc-500">{item.url}</span>
                      ))}
                  </div>

                  <h3 className="mt-2 text-sm font-semibold text-zinc-900 dark:text-zinc-100">
                    {item.title}
                  </h3>

                  <div className="mt-3 space-y-1.5 text-xs leading-relaxed text-zinc-600 dark:text-zinc-300">
                    <div>
                      <span className="font-semibold text-zinc-800 dark:text-zinc-200">
                        发生了什么：
                      </span>
                      {item.whatHappened}
                    </div>
                    <div>
                      <span className="font-semibold text-zinc-800 dark:text-zinc-200">
                        为什么相关：
                      </span>
                      {item.whyRelevant}
                    </div>
                    <div className="text-amber-700 dark:text-amber-300/90">
                      <span className="font-semibold">建议行动：</span>
                      {item.suggestedAction}
                    </div>
                  </div>

                  <div className="mt-4 flex flex-wrap items-center justify-between gap-2 border-t border-zinc-200/80 pt-3 dark:border-zinc-800">
                    {item.status === "unread" ? (
                      <>
                        <button
                          type="button"
                          onClick={() => void handleAction(item, "ignore")}
                          className="inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1.5 text-xs text-zinc-500 hover:bg-zinc-100 hover:text-zinc-800 dark:hover:bg-zinc-800 dark:hover:text-zinc-200"
                        >
                          <EyeOff className="h-3.5 w-3.5" />
                          已读忽略
                        </button>

                        <div className="flex items-center gap-2">
                          <button
                            type="button"
                            onClick={() => void handleAction(item, "route_learning")}
                            className="inline-flex items-center gap-1.5 rounded-lg border border-sky-500/35 bg-sky-500/10 px-3 py-1.5 text-xs font-medium text-sky-700 hover:bg-sky-500/20 dark:text-sky-300"
                          >
                            <BookOpen className="h-3.5 w-3.5" />
                            转入学习 Inbox
                          </button>

                          <button
                            type="button"
                            onClick={() => void handleAction(item, "route_investing")}
                            className="inline-flex items-center gap-1.5 rounded-lg border border-amber-500/40 bg-amber-500/12 px-3 py-1.5 text-xs font-medium text-amber-700 hover:bg-amber-500/20 dark:text-amber-300"
                          >
                            <TrendingUp className="h-3.5 w-3.5" />
                            转入投资收集箱
                          </button>
                        </div>
                      </>
                    ) : (
                      <div className="flex w-full items-center justify-between text-xs">
                        <span className="font-mono text-[11px] text-emerald-600 dark:text-emerald-400">
                          {item.status === "ignored"
                            ? "已忽略"
                            : `已分流 → ${item.routedPath}`}
                        </span>
                        <button
                          type="button"
                          onClick={() => void handleAction(item, "restore")}
                          className="inline-flex items-center gap-1 text-zinc-500 hover:text-zinc-900 dark:hover:text-zinc-200"
                        >
                          <RotateCcw className="h-3 w-3" /> 恢复未读
                        </button>
                      </div>
                    )}
                  </div>
                </article>
              ))}
            </div>
          )}
        </div>

        {/* Right 4 Cols: 20 High-Signal Sources & CLI Guide */}
        <div className="space-y-4 lg:col-span-4">
          <section className="rounded-xl border border-zinc-200 bg-white p-4 dark:border-zinc-800/90 dark:bg-zinc-900/60">
            <div className="mb-3 flex items-center justify-between">
              <div className="flex items-center gap-2">
                <Rss className="h-4 w-4 text-amber-500" />
                <h2 className="text-sm font-semibold">高时效信源矩阵 ({data.sources.length})</h2>
              </div>
              <span className="font-mono text-[10px] text-zinc-500">
                config/digest-sources.yaml
              </span>
            </div>

            <div className="max-h-[460px] space-y-2 overflow-y-auto pr-1">
              {data.sources.map((src) => (
                <div
                  key={src.id}
                  className="rounded-lg border border-zinc-200/80 bg-zinc-50/70 p-2.5 text-xs dark:border-zinc-800 dark:bg-zinc-950/50"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-medium truncate">{src.name}</span>
                    <span
                      className={`shrink-0 rounded px-1.5 py-0.5 font-mono text-[10px] ${
                        src.kind === "live_finance"
                          ? "bg-rose-500/15 text-rose-600 dark:text-rose-300"
                          : src.kind === "local"
                            ? "bg-indigo-500/15 text-indigo-600 dark:text-indigo-300"
                            : "bg-emerald-500/15 text-emerald-600 dark:text-emerald-300"
                      }`}
                    >
                      {src.kind === "live_finance"
                        ? "LIVE 24H"
                        : src.kind === "local"
                          ? "LOCAL ≤48H"
                          : "RSS"}
                    </span>
                  </div>
                  <div className="mt-1 flex items-center justify-between gap-2 text-[10px] text-zinc-500">
                    <span>{src.category}</span>
                    <span className="max-w-[170px] truncate font-mono">{src.target}</span>
                  </div>
                </div>
              ))}
            </div>
          </section>

          <section className="rounded-xl border border-zinc-200 bg-white p-4 text-xs space-y-2 dark:border-zinc-800/90 dark:bg-zinc-900/60">
            <div className="font-semibold">命令行按引擎触发 / 定时运行</div>
            <pre className="overflow-x-auto rounded-lg bg-zinc-950 p-2.5 font-mono text-[11px] text-zinc-200 leading-relaxed">
              {`npm --prefix dashboard run digest -- --provider agy
npm --prefix dashboard run digest -- --provider codex
npm --prefix dashboard run digest -- --provider deepseek`}
            </pre>
          </section>
        </div>
      </div>
    </div>
  );
}
