import type {
  DigestPayload,
  DigestProvider,
  InvestingPayload,
  KnowledgeDomain,
  KnowledgeIndexStats,
  KnowledgeSearchPayload,
  LearningPayload,
  MealPreset,
  ReviewPayload,
  RoiLevel,
  TodayDashboardPayload,
  TriagePayload,
  WorkoutType,
} from "@shared/types";

export const API_BASE =
  typeof window !== "undefined" && window.location.port === "5173"
    ? "http://127.0.0.1:3456"
    : "";

async function jsonPost<T>(url: string, body: unknown): Promise<T> {
  const res = await fetch(`${API_BASE}${url}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) {
    const err = await res.text();
    throw new Error(err || `Request failed: ${res.status}`);
  }
  return res.json() as Promise<T>;
}

export const api = {
  async getToday(date?: string): Promise<TodayDashboardPayload> {
    const q = date ? `?date=${encodeURIComponent(date)}` : "";
    const res = await fetch(`${API_BASE}/api/today${q}`);
    if (!res.ok) throw new Error(`Failed to load today: ${res.status}`);
    return res.json() as Promise<TodayDashboardPayload>;
  },

  initDailyLog(date: string) {
    return jsonPost<TodayDashboardPayload>("/api/today/init", { date });
  },

  toggleFocus(date: string, line: number) {
    return jsonPost<TodayDashboardPayload>("/api/today/focus/toggle", { date, line });
  },

  appendStream(date: string, tag: string, content: string) {
    return jsonPost<TodayDashboardPayload>("/api/today/stream", { date, tag, content });
  },

  skipStream(date: string, line: number) {
    return jsonPost<TodayDashboardPayload>("/api/today/stream/skip", { date, line });
  },

  updateBlock(date: string, headerLine: number, score: number, actual?: string) {
    return jsonPost<TodayDashboardPayload>("/api/today/block/update", {
      date,
      headerLine,
      score,
      actual,
    });
  },

  updateNutrition(payload: {
    date: string;
    meals?: Partial<Record<MealPreset["id"], boolean>>;
    extraProtein?: number;
    note?: string;
    syncToStream?: boolean;
  }) {
    return jsonPost<TodayDashboardPayload>("/api/checkins/nutrition", payload);
  },

  updateFitness(payload: {
    date: string;
    workouts?: WorkoutType[];
    weightKg?: number | null;
    note?: string;
    syncToStream?: boolean;
  }) {
    return jsonPost<TodayDashboardPayload>("/api/checkins/fitness", payload);
  },

  startFocusSession(payload: {
    date: string;
    blockIndex: number;
    blockTitle: string;
    roi: RoiLevel;
  }) {
    return jsonPost<TodayDashboardPayload>("/api/focus-sessions/start", payload);
  },

  logFocusInterruption(payload: {
    sessionId: number;
    date: string;
    tag?: string;
    content: string;
  }) {
    return jsonPost<TodayDashboardPayload>("/api/focus-sessions/interrupt", payload);
  },

  endFocusSession(payload: {
    sessionId: number;
    date: string;
    headerLine?: number;
    score?: number;
    actual?: string;
  }) {
    return jsonPost<TodayDashboardPayload>("/api/focus-sessions/end", payload);
  },

  async getReview(days = 30): Promise<ReviewPayload> {
    const res = await fetch(`${API_BASE}/api/review?days=${days}`);
    if (!res.ok) throw new Error(`Failed to load review: ${res.status}`);
    return res.json() as Promise<ReviewPayload>;
  },

  async getTriage(): Promise<TriagePayload> {
    const res = await fetch(`${API_BASE}/api/triage`);
    if (!res.ok) throw new Error(`Failed to load triage: ${res.status}`);
    return res.json() as Promise<TriagePayload>;
  },

  skipTriageBatch(items: { date: string; line: number }[]) {
    return jsonPost<TriagePayload>("/api/triage/skip-batch", { items });
  },

  async getInvesting(plan?: string): Promise<InvestingPayload> {
    const q = plan ? `?plan=${encodeURIComponent(plan)}` : "";
    const res = await fetch(`${API_BASE}/api/investing${q}`);
    if (!res.ok) throw new Error(`Failed to load investing: ${res.status}`);
    return res.json() as Promise<InvestingPayload>;
  },

  initInvestingAudit() {
    return jsonPost<InvestingPayload>("/api/investing/audit/init", {});
  },

  runInvestingEngine(action: "预案" | "扫描" | "收盘") {
    return jsonPost<{ ok: boolean; action: string; output: string }>(
      "/api/investing/engine/run",
      { action }
    );
  },

  async getDigest(date?: string): Promise<DigestPayload> {
    const q = date ? `?date=${encodeURIComponent(date)}` : "";
    const res = await fetch(`${API_BASE}/api/digest${q}`);
    if (!res.ok) throw new Error(`Failed to load digest: ${res.status}`);
    return res.json() as Promise<DigestPayload>;
  },

  setDigestProvider(provider: DigestProvider, date?: string) {
    return jsonPost<DigestPayload>("/api/digest/provider", { provider, date });
  },

  saveDeepSeekConfig(payload: {
    apiKey?: string;
    baseUrl?: string;
    model?: string;
    date?: string;
  }) {
    return jsonPost<DigestPayload>("/api/digest/deepseek-config", payload);
  },

  generateDigest(date?: string, provider?: DigestProvider) {
    return jsonPost<DigestPayload>("/api/digest/generate", { date, provider });
  },

  actOnDigest(
    uid: string,
    action: "ignore" | "route_investing" | "route_learning" | "restore",
    date?: string
  ) {
    return jsonPost<DigestPayload>("/api/digest/action", { uid, action, date });
  },

  async getLearning(): Promise<LearningPayload> {
    const res = await fetch(`${API_BASE}/api/learning`);
    if (!res.ok) throw new Error(`Failed to load learning: ${res.status}`);
    return res.json() as Promise<LearningPayload>;
  },

  dismissLearningInbox(fileName: string) {
    return jsonPost<LearningPayload>("/api/learning/inbox/dismiss", { fileName });
  },

  scheduleLearningSpike(fileName: string, removeAfter = true) {
    return jsonPost<{ date: string; blockTitle: string; learning: LearningPayload }>(
      "/api/learning/inbox/schedule-spike",
      { fileName, removeAfter }
    );
  },

  async searchKnowledge(params: {
    q: string;
    domain?: KnowledgeDomain;
    limit?: number;
  }): Promise<KnowledgeSearchPayload> {
    const usp = new URLSearchParams();
    usp.set("q", params.q);
    if (params.domain) usp.set("domain", params.domain);
    if (params.limit) usp.set("limit", String(params.limit));
    const res = await fetch(`${API_BASE}/api/search?${usp.toString()}`);
    if (!res.ok) throw new Error(`Search failed: ${res.status}`);
    return res.json() as Promise<KnowledgeSearchPayload>;
  },

  async getKnowledgeStats(): Promise<KnowledgeIndexStats> {
    const res = await fetch(`${API_BASE}/api/search/stats`);
    if (!res.ok) throw new Error(`Failed to load index stats: ${res.status}`);
    return res.json() as Promise<KnowledgeIndexStats>;
  },
};
