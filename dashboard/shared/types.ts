export type RoiLevel = "S" | "A" | "B" | "C";

export interface FocusItem {
  index: number;
  text: string;
  done: boolean;
  line: number;
}

export interface CoreBlock {
  index: number;
  start: string;
  end: string;
  durationMinutes: number;
  title: string;
  roi: RoiLevel;
  score: number | null;
  expected: string;
  steps: string[];
  stepsRaw: string;
  actual: string;
  leverage: string;
  headerLine: number;
}

export interface StreamEntry {
  index: number;
  time: string;
  tag: string;
  content: string;
  status: "pending" | "archived" | "skipped";
  targetPath?: string;
  line: number;
}

export interface EveningReview {
  output: string;
  attribution: string;
  leverage: string;
  tomorrowTop1: string;
}

export interface RitualStatus {
  planned: boolean;
  blocksScored: boolean;
  reviewed: boolean;
  gitClean: boolean;
}

export interface DailyLog {
  date: string;
  weekday: string;
  week: string;
  filePath: string;
  exists: boolean;
  focusItems: FocusItem[];
  blocks: CoreBlock[];
  stream: StreamEntry[];
  review: EveningReview;
  ritualStatus: RitualStatus;
}

export interface STierSlipAlert {
  title: string;
  missedDates: string[];
  streak: number;
}

export interface MealPreset {
  id: "breakfast" | "lunch" | "snack" | "dinner";
  label: string;
  description: string;
  protein: number;
}

export const MEAL_PRESETS: MealPreset[] = [
  {
    id: "breakfast",
    label: "早餐",
    description: "3 个鸡蛋（2-3 个蛋黄）+ 250ml 牛奶或酸奶",
    protein: 27,
  },
  {
    id: "lunch",
    label: "午餐",
    description: "2 个小鸡腿 + 主食 + 蔬菜",
    protein: 41,
  },
  {
    id: "snack",
    label: "下午加餐",
    description: "水果 + 1 袋山姆即食鸡胸肉",
    protein: 24,
  },
  {
    id: "dinner",
    label: "晚餐",
    description: "健身餐，或家常菜 + 1 勺蛋白粉",
    protein: 30,
  },
];

export type WorkoutType = "back" | "chest" | "legs" | "arms_abs";

export const WORKOUT_PRESETS: {
  id: WorkoutType;
  label: string;
  category: "main" | "micro";
  hint: string;
}[] = [
  { id: "back", label: "练背（拉）", category: "main", hint: "高位下拉 / 划船 / 面拉" },
  { id: "chest", label: "练胸（推）", category: "main", hint: "卧推 / 推胸 / 飞鸟" },
  { id: "legs", label: "练腿（下肢）", category: "main", hint: "深蹲 / 倒蹬 / 罗马尼亚硬拉" },
  { id: "arms_abs", label: "手臂 + 腹肌", category: "micro", hint: "公司健身房 16-18 分钟快练" },
];

export const STREAM_TAGS = [
  "工作",
  "投资",
  "健身",
  "生活",
  "学习",
  "阅读",
  "思考",
  "杂事",
] as const;

export interface NutritionCheckin {
  date: string;
  meals: Record<MealPreset["id"], boolean>;
  extraProtein: number;
  totalProtein: number;
  targetProtein: number;
  note: string;
  syncedToStream: boolean;
}

export interface FitnessCheckin {
  date: string;
  workouts: WorkoutType[];
  weightKg: number | null;
  note: string;
  syncedToStream: boolean;
}

export interface WeeklyFitnessSummary {
  week: string;
  mainDone: {
    back: boolean;
    chest: boolean;
    legs: boolean;
  };
  microCount: number;
  totalSessions: number;
}

export interface FocusSession {
  id: number;
  date: string;
  blockIndex: number;
  blockTitle: string;
  roi: RoiLevel;
  startedAt: string;
  endedAt: string | null;
  durationSeconds: number;
  interruptions: number;
}

export interface TodayDashboardPayload {
  today: DailyLog;
  availableDates: string[];
  yesterdayTop1: { date: string; text: string } | null;
  sTierAlerts: STierSlipAlert[];
  nutrition: NutritionCheckin;
  fitness: FitnessCheckin;
  weeklyFitness: WeeklyFitnessSummary;
  activeFocusSession: FocusSession | null;
  pendingTriageCount: number;
  learningBadgeCount?: number;
}

// ======================== M2: Review, Triage & Investing ========================

export interface RoiBreakdownItem {
  roi: RoiLevel;
  plannedMinutes: number;
  executedMinutes: number;
  abortedMinutes: number;
  plannedBlocks: number;
  executedBlocks: number;
  abortedBlocks: number;
}

export interface DailyScorePoint {
  date: string;
  avgScore: number | null;
  sPlannedMinutes: number;
  sExecutedMinutes: number;
  totalBlocks: number;
}

export interface PeriodSlotEfficiency {
  slot: "morning" | "afternoon" | "evening";
  label: string;
  totalBlocks: number;
  executedBlocks: number;
  abortedBlocks: number;
  avgScore: number | null;
  abortRatePct: number;
}

export interface HeatmapDayCell {
  date: string;
  hasLog: boolean;
  reviewed: boolean;
  sExecuted: boolean;
  sAborted: boolean;
  proteinReached: boolean;
  proteinGrams: number;
  workoutDone: boolean;
  avgScore: number | null;
}

export interface ReviewPayload {
  rangeDays: number;
  summary: {
    loggedDays: number;
    reviewedDays: number;
    sPlannedMinutes: number;
    sExecutedMinutes: number;
    sExecutionRatePct: number;
    overallAvgScore: number | null;
    proteinReachedDays: number;
    workoutDays: number;
  };
  roiBreakdown: RoiBreakdownItem[];
  dailyTrend: DailyScorePoint[];
  slotEfficiency: PeriodSlotEfficiency[];
  heatmap: HeatmapDayCell[];
}

export interface PendingStreamTriageItem {
  date: string;
  weekday: string;
  filePath: string;
  line: number;
  time: string;
  tag: string;
  content: string;
  ageDays: number;
}

export interface DomainInboxFile {
  domain: string;
  fileName: string;
  relPath: string;
  updatedAt: string;
  ageDays: number;
  preview: string;
}

export interface TriagePayload {
  pendingStreamItems: PendingStreamTriageItem[];
  tagCounts: Record<string, number>;
  domainInboxes: {
    domain: string;
    label: string;
    files: DomainInboxFile[];
  }[];
  investingCollectorPreview: {
    relPath: string;
    exists: boolean;
    pendingLines: number;
  };
}

export interface ShadowPosition {
  code: string;
  name: string;
  shares: number;
  avg_cost: number;
  entry_date: string;
  stop_px: number;
  neckline: number | null;
  trimmed: boolean;
  second_trim: boolean;
  breakeven: number | null;
  last_price: number;
}

export interface ShadowFill {
  date: string;
  code: string;
  name: string;
  side: string;
  price: number;
  shares: number;
  amount: number;
  fee: number;
  reason: string;
}

export interface ShadowPoolItem {
  code: string;
  name: string;
  tag: string;
  note: string;
  industry: string;
  added_date: string;
}

export interface PlanDocSummary {
  fileName: string;
  relPath: string;
  date: string;
  title: string;
  updatedAt: string;
}

export interface StrategySwitchItem {
  code: string;
  name: string;
  status: "enabled" | "conditional" | "disabled";
  summary: string;
}

export interface PlanDocDetail {
  fileName: string;
  relPath: string;
  title: string;
  holdingsBanner: string[];
  marketFacts: string[];
  strategySwitches: StrategySwitchItem[];
  sections: { heading: string; body: string }[];
  rawMarkdown: string;
}

export interface DisciplineAuditFile {
  fileName: string;
  relPath: string;
  filledRows: number;
  compliantRows: number;
  violationCounts: Record<string, number>;
}

export interface InvestingPayload {
  ledger: {
    initialCash: number;
    cash: number;
    equity: number;
    exposure: number;
    returnPct: number;
    maxDrawdownPct: number;
    positions: ShadowPosition[];
    fills: ShadowFill[];
    pool: ShadowPoolItem[];
    equityCurve: { date: string; equity: number; cash: number }[];
  };
  plans: PlanDocSummary[];
  selectedPlan: PlanDocDetail | null;
  audits: {
    files: DisciplineAuditFile[];
    rules: { code: string; name: string; desc: string }[];
  };
}

// ======================== M3: Signal Digest Pipeline ========================

export type DigestProvider = "codex" | "agy" | "deepseek";

export interface DigestProviderOption {
  id: DigestProvider;
  label: string;
  modelHint: string;
  ready: boolean;
  reason?: string;
}

export type DigestItemStatus =
  | "unread"
  | "ignored"
  | "routed_investing"
  | "routed_learning";

export interface DigestItem {
  uid: string;
  date: string;
  category: string;
  title: string;
  sourceName: string;
  url: string;
  publishedAt: string;
  whatHappened: string;
  whyRelevant: string;
  suggestedAction: string;
  status: DigestItemStatus;
  routedPath: string | null;
  createdAt: string;
}

export interface DigestSourceSummary {
  id: string;
  name: string;
  category: string;
  kind: "live_finance" | "local" | "rss";
  target: string;
  enabled: boolean;
}

export interface DigestRunMeta {
  date: string;
  generatedAt: string;
  mode: "codex" | "agy" | "deepseek" | "rule_fallback";
  fetchedCandidates: number;
  selectedCount: number;
  markdownPath: string;
  notes: string;
}

export interface DigestPayload {
  date: string;
  availableDigestDates: string[];
  maxItems: number;
  selectedProvider: DigestProvider;
  providers: DigestProviderOption[];
  deepseekConfig: {
    baseUrl: string;
    model: string;
    hasKey: boolean;
    maskedKey: string;
  };
  isFocusProtected: boolean;
  focusProtectReason: string | null;
  lastRun: DigestRunMeta | null;
  items: DigestItem[];
  sources: DigestSourceSummary[];
}

// ======================== Learning Module (Courses, Due Queue & Inbox) ========================

export interface CourseCapabilityNode {
  id: string;
  capability: string;
  prerequisites: string[];
  prerequisitesRaw: string;
  materialRaw: string;
  materialLinks: { label: string; url: string }[];
  acceptance: string;
  // Derived from study.jsonl
  level: number | null;
  lastResult: "pass" | "retry" | null;
  lastHint: number | null;
  lastEvidence: string | null;
  lastDate: string | null;
  dueDate: string | null;
  isDue: boolean;
  attempts: number;
  unlocked: boolean;
}

export interface LearningCourse {
  slug: string;
  title: string;
  dirRelPath: string;
  readmeRelPath: string;
  studyJsonlRelPath: string;
  introNote: string;
  goal: string;
  diagnosticQuestion: string;
  nodes: CourseCapabilityNode[];
  masteredCount: number;
  dueCount: number;
  recommendedNextId: string | null;
}

export interface DueReviewItem {
  courseSlug: string;
  courseTitle: string;
  courseDir: string;
  nodeId: string;
  capability: string;
  level: number;
  dueDate: string;
  isOverdueOrToday: boolean;
  lastResult: "pass" | "retry";
  lastEvidence: string;
}

export interface LearningInboxCard {
  fileName: string;
  relPath: string;
  title: string;
  capturedDate: string;
  sourceInfo: string;
  sourceUrl: string;
  whatHappened: string;
  whyRelevant: string;
  suggestedAction: string;
  rawPreview: string;
}

export interface LearningPayload {
  today: string;
  courses: LearningCourse[];
  dueQueue: DueReviewItem[];
  upcomingQueue: DueReviewItem[];
  inboxCards: LearningInboxCard[];
}

// ======================== Knowledge Base FTS5 Search ========================

export type KnowledgeDomain =
  | "all"
  | "investing"
  | "daily-life"
  | "learning"
  | "reading"
  | "work"
  | "fitness"
  | "life"
  | "docs"
  | "root";

export interface KnowledgeSearchHit {
  chunkId: number;
  relPath: string;
  domain: Exclude<KnowledgeDomain, "all">;
  docTitle: string;
  headingPath: string;
  startLine: number;
  endLine: number;
  snippet: string;
  content: string;
  score: number;
}

export interface KnowledgeIndexStats {
  totalFiles: number;
  totalChunks: number;
  byDomain: { domain: string; files: number; chunks: number }[];
  lastSyncedAt: string | null;
}

export interface KnowledgeSearchPayload {
  query: string;
  domain: KnowledgeDomain;
  tookMs: number;
  totalHits: number;
  hits: KnowledgeSearchHit[];
  stats: KnowledgeIndexStats;
}
