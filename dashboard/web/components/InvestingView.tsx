import { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  ChevronDown,
  ChevronRight,
  FilePlus2,
  Layers,
  Play,
  Search,
  ShieldAlert,
  ShieldCheck,
  Terminal,
  TrendingUp,
  Wallet,
} from "lucide-react";
import type { InvestingPayload, StrategySwitchItem } from "@shared/types";
import { api } from "../api";

interface Props {
  refreshTick: number;
}

type SubTab = "plan" | "shadow" | "audit";

function switchBadge(status: StrategySwitchItem["status"]) {
  if (status === "enabled") {
    return "border-emerald-500/40 bg-emerald-500/10 text-emerald-700 dark:text-emerald-300";
  }
  if (status === "conditional") {
    return "border-amber-500/40 bg-amber-500/10 text-amber-700 dark:text-amber-300";
  }
  return "border-rose-500/35 bg-rose-500/10 text-rose-700 dark:text-rose-300";
}

function formatMoney(n: number): string {
  return n.toLocaleString("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

export function InvestingView({ refreshTick }: Props) {
  const [tab, setTab] = useState<SubTab>("plan");
  const [selectedPlanFile, setSelectedPlanFile] = useState<string>("");
  const [data, setData] = useState<InvestingPayload | null>(null);
  const [loading, setLoading] = useState(true);

  // Plan section accordion state
  const [openSections, setOpenSections] = useState<Record<number, boolean>>({
    0: true,
    1: true,
    2: true,
  });

  // Pool filter
  const [poolTagFilter, setPoolTagFilter] = useState<string>("ALL");
  const [poolQuery, setPoolQuery] = useState<string>("");

  // Engine runner
  const [runningAction, setRunningAction] = useState<string | null>(null);
  const [engineOutput, setEngineOutput] = useState<string | null>(null);

  const load = useCallback(async (planFile?: string) => {
    setLoading(true);
    try {
      const res = await api.getInvesting(planFile || undefined);
      setData(res);
      if (!planFile && res.selectedPlan) {
        setSelectedPlanFile(res.selectedPlan.fileName);
      }
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load(selectedPlanFile || undefined);
  }, [selectedPlanFile, load, refreshTick]);

  const poolTags = useMemo(() => {
    if (!data) return [];
    return Array.from(new Set(data.ledger.pool.map((p) => p.tag)));
  }, [data]);

  const filteredPool = useMemo(() => {
    if (!data) return [];
    return data.ledger.pool.filter((item) => {
      if (poolTagFilter !== "ALL" && item.tag !== poolTagFilter) return false;
      if (poolQuery.trim()) {
        const q = poolQuery.trim().toLowerCase();
        return (
          item.code.toLowerCase().includes(q) ||
          item.name.toLowerCase().includes(q) ||
          item.note.toLowerCase().includes(q) ||
          item.industry.toLowerCase().includes(q)
        );
      }
      return true;
    });
  }, [data, poolTagFilter, poolQuery]);

  async function handleRunEngine(action: "预案" | "扫描" | "收盘") {
    setRunningAction(action);
    try {
      const res = await api.runInvestingEngine(action);
      setEngineOutput(`[${res.ok ? "OK" : "WARN"} · 主程序.py ${res.action}]\n${res.output}`);
      await load(selectedPlanFile || undefined);
    } finally {
      setRunningAction(null);
    }
  }

  if (loading && !data) {
    return <div className="py-20 text-center text-sm text-zinc-500">正在加载投资工作台...</div>;
  }
  if (!data) return null;

  const { ledger, selectedPlan, audits } = data;

  return (
    <div className="mx-auto max-w-6xl space-y-5">
      {/* Top 4 Ledger Summary Cards */}
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <div className="rounded-xl border border-zinc-200 bg-white p-4 dark:border-zinc-800/90 dark:bg-zinc-900/60">
          <div className="flex items-center justify-between text-xs text-zinc-500">
            <span>影子盘总权益</span>
            <Wallet className="h-4 w-4 text-amber-500" />
          </div>
          <div className="mt-2 flex items-baseline gap-2 font-mono">
            <span className="text-xl font-bold">¥{formatMoney(ledger.equity)}</span>
            <span
              className={`text-xs font-semibold ${
                ledger.returnPct >= 0 ? "text-emerald-500" : "text-rose-500"
              }`}
            >
              {ledger.returnPct >= 0 ? "+" : ""}
              {ledger.returnPct}%
            </span>
          </div>
        </div>

        <div className="rounded-xl border border-zinc-200 bg-white p-4 dark:border-zinc-800/90 dark:bg-zinc-900/60">
          <div className="flex items-center justify-between text-xs text-zinc-500">
            <span>影子盘仓位暴露 / 现金</span>
            <TrendingUp className="h-4 w-4 text-indigo-500" />
          </div>
          <div className="mt-2 font-mono">
            <div className="text-xl font-bold">
              {ledger.equity > 0 ? Math.round((ledger.exposure / ledger.equity) * 100) : 0}%
              <span className="ml-1.5 text-xs font-normal text-zinc-500">
                ({ledger.positions.length} 只持仓)
              </span>
            </div>
            <div className="text-[11px] text-zinc-500">现金 ¥{formatMoney(ledger.cash)}</div>
          </div>
        </div>

        <div className="rounded-xl border border-zinc-200 bg-white p-4 dark:border-zinc-800/90 dark:bg-zinc-900/60">
          <div className="flex items-center justify-between text-xs text-zinc-500">
            <span>z06 三日观察池</span>
            <Layers className="h-4 w-4 text-sky-500" />
          </div>
          <div className="mt-2 flex items-baseline gap-2 font-mono">
            <span className="text-xl font-bold text-sky-500">{ledger.pool.length}</span>
            <span className="text-xs text-zinc-500">只定量入池标的</span>
          </div>
        </div>

        <div className="rounded-xl border border-zinc-200 bg-white p-4 dark:border-zinc-800/90 dark:bg-zinc-900/60">
          <div className="flex items-center justify-between text-xs text-zinc-500">
            <span>历史最大回撤 / 审计轮次</span>
            <ShieldCheck className="h-4 w-4 text-emerald-500" />
          </div>
          <div className="mt-2 flex items-baseline gap-3 font-mono">
            <span className="text-xl font-bold">-{ledger.maxDrawdownPct}%</span>
            <span className="text-xs text-zinc-500">审计 {audits.files.length} 轮</span>
          </div>
        </div>
      </div>

      {/* Sub-navigation Tabs */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-zinc-200 pb-3 dark:border-zinc-800">
        <div className="flex gap-1.5">
          {(
            [
              ["plan", "盘前预案与战法开关"],
              ["shadow", `影子盘与 z06 三日池 (${ledger.pool.length})`],
              ["audit", "20 笔交割单纪律审计"],
            ] as const
          ).map(([key, label]) => (
            <button
              key={key}
              type="button"
              onClick={() => setTab(key)}
              className={`rounded-lg px-3.5 py-1.5 text-xs font-semibold transition ${
                tab === key
                  ? "bg-zinc-900 text-zinc-50 dark:bg-zinc-800 dark:text-zinc-50"
                  : "text-zinc-500 hover:bg-zinc-100 hover:text-zinc-900 dark:hover:bg-zinc-900 dark:hover:text-zinc-200"
              }`}
            >
              {label}
            </button>
          ))}
        </div>

        {tab === "plan" && data.plans.length > 0 && (
          <select
            value={selectedPlanFile}
            onChange={(e) => setSelectedPlanFile(e.target.value)}
            className="rounded-lg border border-zinc-200 bg-white px-2.5 py-1.5 font-mono text-xs text-zinc-800 focus:border-amber-500 focus:outline-none dark:border-zinc-800 dark:bg-zinc-900 dark:text-zinc-200"
          >
            {data.plans.map((p) => (
              <option key={p.fileName} value={p.fileName}>
                {p.fileName}
              </option>
            ))}
          </select>
        )}
      </div>

      {/* TAB 1: Pre-market Plan & Strategy Switches */}
      {tab === "plan" && (
        <div className="space-y-4">
          {!selectedPlan ? (
            <div className="rounded-xl border border-zinc-200 bg-white p-8 text-center text-xs text-zinc-500 dark:border-zinc-800 dark:bg-zinc-900/60">
              未找到盘前预案文档
            </div>
          ) : (
            <>
              {/* Holdings & Top Warning Banner */}
              {selectedPlan.holdingsBanner.length > 0 && (
                <div className="rounded-xl border border-amber-500/35 bg-amber-500/8 p-4">
                  <div className="mb-1.5 flex items-center gap-2 text-xs font-semibold text-amber-600 dark:text-amber-300">
                    <AlertTriangle className="h-4 w-4" />
                    <span>{selectedPlan.title} · 账户持仓与顶层约束</span>
                  </div>
                  <ul className="space-y-1 text-xs leading-relaxed text-zinc-700 dark:text-zinc-200">
                    {selectedPlan.holdingsBanner.map((line, idx) => (
                      <li key={idx}>• {line}</li>
                    ))}
                  </ul>
                </div>
              )}

              {/* z01 ~ z06 Strategy Switches Matrix */}
              {selectedPlan.strategySwitches.length > 0 && (
                <section className="rounded-xl border border-zinc-200 bg-white p-4 dark:border-zinc-800/90 dark:bg-zinc-900/60">
                  <h2 className="mb-3 text-sm font-semibold">
                    下游六大战法动态开关（`z01 ~ z06`）
                  </h2>
                  <div className="grid grid-cols-1 gap-2.5 md:grid-cols-2">
                    {selectedPlan.strategySwitches.map((sw, idx) => (
                      <div
                        key={idx}
                        className={`rounded-lg border p-3 text-xs ${switchBadge(sw.status)}`}
                      >
                        <div className="font-semibold">{sw.name}</div>
                        {sw.summary && (
                          <p className="mt-1 leading-relaxed opacity-90">{sw.summary}</p>
                        )}
                      </div>
                    ))}
                  </div>
                </section>
              )}

              {/* Collapsible Plan Sections */}
              <section className="space-y-2.5">
                {selectedPlan.sections.map((sec, idx) => {
                  const open = Boolean(openSections[idx]);
                  return (
                    <div
                      key={idx}
                      className="rounded-xl border border-zinc-200 bg-white dark:border-zinc-800/90 dark:bg-zinc-900/60"
                    >
                      <button
                        type="button"
                        onClick={() =>
                          setOpenSections((prev) => ({ ...prev, [idx]: !prev[idx] }))
                        }
                        className="flex w-full items-center justify-between px-4 py-3 text-left text-xs font-semibold hover:bg-zinc-50 dark:hover:bg-zinc-800/50"
                      >
                        <span>{sec.heading}</span>
                        {open ? (
                          <ChevronDown className="h-4 w-4 text-zinc-400" />
                        ) : (
                          <ChevronRight className="h-4 w-4 text-zinc-400" />
                        )}
                      </button>
                      {open && (
                        <pre className="overflow-x-auto border-t border-zinc-200/80 px-4 py-3 font-sans text-xs leading-relaxed whitespace-pre-wrap text-zinc-700 dark:border-zinc-800 dark:text-zinc-300">
                          {sec.body}
                        </pre>
                      )}
                    </div>
                  );
                })}
              </section>
            </>
          )}
        </div>
      )}

      {/* TAB 2: Shadow Ledger, z06 Pool & Engine Console */}
      {tab === "shadow" && (
        <div className="space-y-5">
          {/* Engine Action Bar */}
          <section className="rounded-xl border border-zinc-200 bg-white p-4 dark:border-zinc-800/90 dark:bg-zinc-900/60">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-2">
                <Terminal className="h-4 w-4 text-amber-500" />
                <div>
                  <div className="text-sm font-semibold">实盘引擎盘前/盘后控制台</div>
                  <div className="text-[11px] text-zinc-500">
                    按需触发 <code className="font-mono">investing/实盘引擎/主程序.py</code>
                  </div>
                </div>
              </div>

              <div className="flex items-center gap-2">
                {(["预案", "扫描", "收盘"] as const).map((act) => (
                  <button
                    key={act}
                    type="button"
                    disabled={runningAction !== null}
                    onClick={() => void handleRunEngine(act)}
                    className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-200 bg-zinc-50 px-3 py-1.5 text-xs font-medium text-zinc-800 hover:bg-amber-500 hover:text-zinc-950 disabled:opacity-40 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-200 dark:hover:bg-amber-500 dark:hover:text-zinc-950"
                  >
                    <Play className="h-3 w-3 fill-current" />
                    {runningAction === act ? `运行 ${act} 中...` : `运行「${act}」`}
                  </button>
                ))}
              </div>
            </div>

            {engineOutput && (
              <pre className="mt-3 max-h-48 overflow-y-auto rounded-lg bg-zinc-950 p-3 font-mono text-[11px] text-zinc-200 whitespace-pre-wrap">
                {engineOutput}
              </pre>
            )}
          </section>

          {/* Positions Table */}
          <section className="rounded-xl border border-zinc-200 bg-white p-4 dark:border-zinc-800/90 dark:bg-zinc-900/60">
            <h2 className="mb-3 text-sm font-semibold">影子盘当前持仓与风控位</h2>
            {ledger.positions.length === 0 ? (
              <div className="py-4 text-xs text-zinc-500">当前影子盘空仓（100% 现金待命）</div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-zinc-200 text-zinc-500 dark:border-zinc-800">
                    <tr>
                      <th className="py-2">标的</th>
                      <th className="py-2">股数</th>
                      <th className="py-2">成本价</th>
                      <th className="py-2">最新价</th>
                      <th className="py-2">硬止损线</th>
                      <th className="py-2">颈线 / 保本位</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-zinc-200/70 font-mono dark:divide-zinc-800">
                    {ledger.positions.map((p) => (
                      <tr key={p.code}>
                        <td className="py-2 font-sans font-semibold">
                          {p.name} <span className="font-mono text-zinc-500">{p.code}</span>
                        </td>
                        <td className="py-2">{p.shares}</td>
                        <td className="py-2">{p.avg_cost}</td>
                        <td className="py-2">{p.last_price}</td>
                        <td className="py-2 text-rose-500">{p.stop_px}</td>
                        <td className="py-2 text-zinc-500">
                          {p.neckline ?? "-"} / {p.breakeven ?? "-"}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          {/* z06 3-Day Candidate Pool */}
          <section className="rounded-xl border border-zinc-200 bg-white p-4 dark:border-zinc-800/90 dark:bg-zinc-900/60">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-sm font-semibold">
                z06 三日观察池（共 {filteredPool.length} 只）
              </h2>

              <div className="flex flex-wrap items-center gap-2">
                <div className="relative">
                  <Search className="pointer-events-none absolute top-2 left-2.5 h-3.5 w-3.5 text-zinc-400" />
                  <input
                    type="text"
                    value={poolQuery}
                    onChange={(e) => setPoolQuery(e.target.value)}
                    placeholder="搜代码/名称/关键位..."
                    className="rounded-lg border border-zinc-200 bg-zinc-50 py-1 pr-2.5 pl-8 text-xs focus:border-amber-500 focus:outline-none dark:border-zinc-800 dark:bg-zinc-950"
                  />
                </div>
                <select
                  value={poolTagFilter}
                  onChange={(e) => setPoolTagFilter(e.target.value)}
                  className="rounded-lg border border-zinc-200 bg-zinc-50 px-2.5 py-1 text-xs dark:border-zinc-800 dark:bg-zinc-950"
                >
                  <option value="ALL">全部形态 ({ledger.pool.length})</option>
                  {poolTags.map((t) => (
                    <option key={t} value={t}>
                      {t}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <div className="grid grid-cols-1 gap-2.5 md:grid-cols-2">
              {filteredPool.map((item) => (
                <div
                  key={item.code}
                  className="rounded-lg border border-zinc-200/80 bg-zinc-50/70 p-3 text-xs dark:border-zinc-800 dark:bg-zinc-950/50"
                >
                  <div className="flex items-center justify-between">
                    <div>
                      <span className="font-semibold text-zinc-900 dark:text-zinc-100">
                        {item.name}
                      </span>
                      <span className="ml-1.5 font-mono text-zinc-500">{item.code}</span>
                      {item.industry && (
                        <span className="ml-1.5 rounded bg-zinc-200/80 px-1.5 py-0.5 text-[10px] text-zinc-600 dark:bg-zinc-800 dark:text-zinc-400">
                          {item.industry}
                        </span>
                      )}
                    </div>
                    <span className="font-mono text-[11px] text-zinc-500">{item.added_date}</span>
                  </div>
                  <div className="mt-1 inline-block rounded bg-sky-500/12 px-1.5 py-0.5 text-[10px] font-medium text-sky-600 dark:text-sky-300">
                    {item.tag}
                  </div>
                  <p className="mt-1.5 font-mono text-[11px] text-zinc-600 dark:text-zinc-400">
                    {item.note}
                  </p>
                </div>
              ))}
            </div>
          </section>
        </div>
      )}

      {/* TAB 3: 20-Trade Discipline & Emotion Audit */}
      {tab === "audit" && (
        <div className="space-y-5">
          <section className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-zinc-200 bg-white p-4 dark:border-zinc-800/90 dark:bg-zinc-900/60">
            <div>
              <h2 className="text-sm font-semibold">20 笔交割单模式与情绪审计</h2>
              <p className="mt-0.5 text-xs text-zinc-500">
                二战战机弹孔法则：先一刀砍掉占总亏损 90% 的违纪自杀单，再验证主修战法胜率
              </p>
            </div>
            <button
              type="button"
              onClick={async () => {
                const next = await api.initInvestingAudit();
                setData(next);
              }}
              className="inline-flex items-center gap-1.5 rounded-lg bg-amber-500 px-3.5 py-2 text-xs font-semibold text-zinc-950 hover:bg-amber-400"
            >
              <FilePlus2 className="h-4 w-4" />
              新建新一轮 20 笔审计表
            </button>
          </section>

          {audits.files.length > 0 && (
            <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
              {audits.files.map((f) => {
                const rate =
                  f.filledRows > 0 ? Math.round((f.compliantRows / f.filledRows) * 100) : 0;
                return (
                  <div
                    key={f.fileName}
                    className="rounded-xl border border-zinc-200 bg-white p-4 text-xs dark:border-zinc-800/90 dark:bg-zinc-900/60"
                  >
                    <div className="flex items-center justify-between">
                      <span className="font-semibold">{f.fileName}</span>
                      <span className="font-mono text-amber-500">
                        已填 {f.filledRows} / 20 笔
                      </span>
                    </div>
                    <div className="mt-2 flex items-center justify-between text-zinc-500">
                      <span>合规笔数：{f.compliantRows}</span>
                      <span className="font-mono font-semibold text-emerald-500">
                        合规率 {rate}%
                      </span>
                    </div>
                    <div className="mt-2 font-mono text-[11px] text-zinc-500">{f.relPath}</div>
                  </div>
                );
              })}
            </div>
          )}

          {/* 7 Discipline Redlines Dictionary */}
          <section className="rounded-xl border border-zinc-200 bg-white p-4 dark:border-zinc-800/90 dark:bg-zinc-900/60">
            <div className="mb-3 flex items-center gap-2">
              <ShieldAlert className="h-4 w-4 text-rose-500" />
              <h3 className="text-sm font-semibold">下单前冷静镜 · 违纪病灶七大红线</h3>
            </div>
            <div className="grid grid-cols-1 gap-2.5 md:grid-cols-2">
              {audits.rules.map((r) => {
                const isOk = r.code === "合规";
                return (
                  <div
                    key={r.code}
                    className={`rounded-lg border p-3 text-xs ${
                      isOk
                        ? "border-emerald-500/30 bg-emerald-500/8"
                        : "border-zinc-200/80 bg-zinc-50/70 dark:border-zinc-800 dark:bg-zinc-950/50"
                    }`}
                  >
                    <div className="font-semibold">
                      <span
                        className={`mr-1.5 rounded px-1.5 py-0.5 font-mono text-[11px] ${
                          isOk
                            ? "bg-emerald-500/20 text-emerald-600 dark:text-emerald-300"
                            : "bg-rose-500/15 text-rose-600 dark:text-rose-300"
                        }`}
                      >
                        {r.code}
                      </span>
                      {r.name}
                    </div>
                    <p className="mt-1.5 leading-relaxed text-zinc-600 dark:text-zinc-400">
                      {r.desc}
                    </p>
                  </div>
                );
              })}
            </div>
          </section>
        </div>
      )}
    </div>
  );
}
