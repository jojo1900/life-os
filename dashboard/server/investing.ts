import fs from "node:fs";
import path from "node:path";
import { execFile } from "node:child_process";
import { promisify } from "node:util";
import { REPO_ROOT } from "./paths.js";
import { getTodayDateStr } from "./markdown.js";
import type {
  DisciplineAuditFile,
  InvestingPayload,
  PlanDocDetail,
  PlanDocSummary,
  ShadowFill,
  ShadowPoolItem,
  ShadowPosition,
  StrategySwitchItem,
} from "../shared/types.js";

const execFileAsync = promisify(execFile);

const INVESTING_DIR = path.join(REPO_ROOT, "investing");
const REVIEW_DIR = path.join(INVESTING_DIR, "复盘");
const LEDGER_PATH = path.join(REVIEW_DIR, "影子盘", "账本.json");
const AUDIT_TEMPLATE_PATH = path.join(REVIEW_DIR, "模板-20笔交割单模式与情绪审计表.md");
const ENGINE_MAIN_PY = path.join(INVESTING_DIR, "实盘引擎", "主程序.py");

const DISCIPLINE_RULES = [
  { code: "合规", name: "完全合规交易", desc: "100% 源自盘前预案、主流核心、第一买点、低点偏离≤3%、严守止损" },
  { code: "违纪一", name: "非主流交易", desc: "放着大主线不做，在冷门支线、过气老股、边缘杂毛上折腾" },
  { code: "违纪二", name: "情绪化交易", desc: "盘中见直线拉升临时追后排；弱势盘强做突破；急杀最低点恐慌割肉" },
  { code: "违纪三", name: "模式外交易", desc: "买前答不出买前三问，凭图形顺眼/消息/赌运气随意出手" },
  { code: "违纪四", name: "非第一买点重仓", desc: "高位第二/第三买点或第3次爆量钝化未降仓硬接" },
  { code: "违纪五", name: "超日内低点 >3% 追高", desc: "违背三一成本红线半路追高，或接水下深拉摸板再炸板高浮盈股" },
  { code: "违纪六", name: "未按止损线出局 / 死扛", desc: "跌破成本由盈转亏、双破颈线+5日线、零溢价未按两步逃生砍仓" },
  { code: "违纪七", name: "触犯败家微操禁令", desc: "跌停补仓；走弱持仓水下盲目做T；盈利单乱加仓摊高成本" },
];

function computeMaxDrawdownPct(curve: { equity: number }[], initialCash: number): number {
  let peak = initialCash;
  let maxDd = 0;
  for (const pt of curve) {
    if (pt.equity > peak) peak = pt.equity;
    if (peak > 0) {
      const dd = ((peak - pt.equity) / peak) * 100;
      if (dd > maxDd) maxDd = dd;
    }
  }
  return Number(maxDd.toFixed(2));
}

function readShadowLedger(): InvestingPayload["ledger"] {
  if (!fs.existsSync(LEDGER_PATH)) {
    return {
      initialCash: 100000,
      cash: 100000,
      equity: 100000,
      exposure: 0,
      returnPct: 0,
      maxDrawdownPct: 0,
      positions: [],
      fills: [],
      pool: [],
      equityCurve: [],
    };
  }

  const raw = JSON.parse(fs.readFileSync(LEDGER_PATH, "utf-8")) as {
    initial_cash?: number;
    cash?: number;
    positions?: Record<string, ShadowPosition>;
    fills?: ShadowFill[];
    pool?: Record<string, Omit<ShadowPoolItem, "code">>;
    equity_curve?: { date: string; equity: number; cash: number }[];
  };

  const initialCash = raw.initial_cash ?? 100000;
  const cash = raw.cash ?? initialCash;
  const positions = Object.entries(raw.positions ?? {}).map(([code, pos]) => ({
    ...pos,
    code: pos.code || code,
  }));
  const exposure = positions.reduce(
    (sum, p) => sum + p.shares * (p.last_price ?? p.avg_cost),
    0
  );
  const equity = Number((cash + exposure).toFixed(2));
  const returnPct = initialCash > 0 ? Number((((equity - initialCash) / initialCash) * 100).toFixed(2)) : 0;
  const equityCurve = raw.equity_curve ?? [];
  const maxDrawdownPct = computeMaxDrawdownPct(equityCurve, initialCash);

  const pool: ShadowPoolItem[] = Object.entries(raw.pool ?? {})
    .map(([code, item]) => ({
      code,
      name: item.name,
      tag: item.tag,
      note: item.note,
      industry: item.industry || "",
      added_date: item.added_date || "",
    }))
    .sort((a, b) => b.added_date.localeCompare(a.added_date));

  const fills = [...(raw.fills ?? [])].reverse();

  return {
    initialCash,
    cash,
    equity,
    exposure: Number(exposure.toFixed(2)),
    returnPct,
    maxDrawdownPct,
    positions,
    fills,
    pool,
    equityCurve,
  };
}

function listPlanDocs(): PlanDocSummary[] {
  if (!fs.existsSync(REVIEW_DIR)) return [];
  const items: PlanDocSummary[] = [];

  for (const entry of fs.readdirSync(REVIEW_DIR, { withFileTypes: true })) {
    if (!entry.isFile() || !entry.name.endsWith(".md")) continue;
    if (entry.name.startsWith("模板-") || entry.name === "README.md") continue;
    if (!entry.name.includes("预案")) continue;

    const abs = path.join(REVIEW_DIR, entry.name);
    const stat = fs.statSync(abs);
    const firstLine =
      fs
        .readFileSync(abs, "utf-8")
        .split(/\r?\n/)
        .find((l) => l.trim().startsWith("# ")) ?? entry.name;
    const dateMatch = entry.name.match(/^(\d{4}-\d{2}-\d{2})/);

    items.push({
      fileName: entry.name,
      relPath: path.join("investing", "复盘", entry.name),
      date: dateMatch ? dateMatch[1] : stat.mtime.toISOString().slice(0, 10),
      title: firstLine.replace(/^#\s*/, "").trim(),
      updatedAt: stat.mtime.toISOString().slice(0, 16).replace("T", " "),
    });
  }

  return items.sort((a, b) => b.fileName.localeCompare(a.fileName));
}

function parsePlanDoc(fileName: string): PlanDocDetail | null {
  const safeName = path.basename(fileName);
  const abs = path.join(REVIEW_DIR, safeName);
  if (!fs.existsSync(abs)) return null;

  const raw = fs.readFileSync(abs, "utf-8");
  const lines = raw.split(/\r?\n/);

  let title = safeName;
  const holdingsBanner: string[] = [];
  const marketFacts: string[] = [];
  const strategySwitches: StrategySwitchItem[] = [];
  const sections: { heading: string; body: string }[] = [];

  let currentHeading = "";
  let currentBody: string[] = [];
  let inTopMeta = true;

  for (const line of lines) {
    const trimmed = line.trim();
    if (trimmed.startsWith("# ") && title === safeName) {
      title = trimmed.slice(2).trim();
      continue;
    }

    if (trimmed.startsWith("## ") || trimmed.startsWith("### ")) {
      inTopMeta = false;
      if (currentHeading) {
        sections.push({
          heading: currentHeading,
          body: currentBody.join("\n").trim(),
        });
      }
      currentHeading = trimmed.replace(/^#{2,3}\s*/, "").trim();
      currentBody = [];
      continue;
    }

    if (inTopMeta) {
      if (trimmed.startsWith("- ") || trimmed.startsWith("* ")) {
        holdingsBanner.push(trimmed.replace(/^[-*]\s*/, "").replace(/\*\*/g, ""));
      }
    } else {
      currentBody.push(line);

      if (currentHeading.includes("客观事实") && trimmed.startsWith("- **")) {
        marketFacts.push(trimmed.replace(/^-\s*/, "").replace(/\*\*/g, ""));
      }

      // Extract z01 ~ z06 strategy switches
      const zMatch = trimmed.match(/(🟢|🟡|🔴)\s*\*\*([^*]+)\*\*[：:]?\s*(.*)$/);
      if (zMatch && /z0[1-6]/i.test(zMatch[2])) {
        const icon = zMatch[1];
        const label = zMatch[2].trim();
        const codeMatch = label.match(/(z0[1-6][a-z0-9-]*)/i);
        strategySwitches.push({
          code: codeMatch ? codeMatch[1] : label.slice(0, 6),
          name: label,
          status: icon === "🟢" ? "enabled" : icon === "🟡" ? "conditional" : "disabled",
          summary: zMatch[3].replace(/\*\*/g, "").trim(),
        });
      }
    }
  }

  if (currentHeading) {
    sections.push({
      heading: currentHeading,
      body: currentBody.join("\n").trim(),
    });
  }

  return {
    fileName: safeName,
    relPath: path.join("investing", "复盘", safeName),
    title,
    holdingsBanner,
    marketFacts,
    strategySwitches,
    sections,
    rawMarkdown: raw,
  };
}

function scanDisciplineAudits(): DisciplineAuditFile[] {
  if (!fs.existsSync(REVIEW_DIR)) return [];
  const results: DisciplineAuditFile[] = [];

  for (const entry of fs.readdirSync(REVIEW_DIR, { withFileTypes: true })) {
    if (!entry.isFile() || !entry.name.endsWith(".md")) continue;
    if (entry.name.startsWith("模板-")) continue;
    if (!entry.name.includes("20笔") && !entry.name.includes("交割单")) continue;

    const abs = path.join(REVIEW_DIR, entry.name);
    const lines = fs.readFileSync(abs, "utf-8").split(/\r?\n/);
    let filledRows = 0;
    let compliantRows = 0;
    const violationCounts: Record<string, number> = {};

    for (const line of lines) {
      const m = line.match(/^\|\s*\*\*(\d{2})\*\*\s*\|(.*)$/);
      if (!m) continue;
      const cells = m[2].split("|").map((c) => c.trim());
      const dateCell = cells[0] ?? "";
      const symbolCell = cells[1] ?? "";
      if (!dateCell && !symbolCell) continue;

      filledRows += 1;
      const tagCell = cells[11] ?? "";
      if (tagCell.includes("合规")) {
        compliantRows += 1;
      }
      const vMatches = tagCell.match(/违纪[一二三四五六七]/g);
      if (vMatches) {
        for (const v of vMatches) {
          violationCounts[v] = (violationCounts[v] ?? 0) + 1;
        }
      }
    }

    results.push({
      fileName: entry.name,
      relPath: path.join("investing", "复盘", entry.name),
      filledRows,
      compliantRows,
      violationCounts,
    });
  }

  return results.sort((a, b) => b.fileName.localeCompare(a.fileName));
}

export function initNewDisciplineAudit(): DisciplineAuditFile {
  const today = getTodayDateStr();
  const existing = scanDisciplineAudits();
  const round = existing.length + 1;
  const fileName = `${today}-第${round}轮20笔交割单审计.md`;
  const abs = path.join(REVIEW_DIR, fileName);

  if (!fs.existsSync(abs)) {
    let content = fs.existsSync(AUDIT_TEMPLATE_PATH)
      ? fs.readFileSync(AUDIT_TEMPLATE_PATH, "utf-8")
      : "# 20笔交割单模式与情绪化交易审计表\n";
    content = content.replace("第 `____` 轮", `第 \`${round}\` 轮`);
    fs.writeFileSync(abs, content, "utf-8");
  }

  return (
    scanDisciplineAudits().find((f) => f.fileName === fileName) ?? {
      fileName,
      relPath: path.join("investing", "复盘", fileName),
      filledRows: 0,
      compliantRows: 0,
      violationCounts: {},
    }
  );
}

export function buildInvestingPayload(planFileName?: string): InvestingPayload {
  const ledger = readShadowLedger();
  const plans = listPlanDocs();
  const today = getTodayDateStr();

  let targetFile = planFileName;
  if (!targetFile && plans.length > 0) {
    const todayMatch = plans.find((p) => p.date === today);
    targetFile = todayMatch ? todayMatch.fileName : plans[0].fileName;
  }

  return {
    ledger,
    plans,
    selectedPlan: targetFile ? parsePlanDoc(targetFile) : null,
    audits: {
      files: scanDisciplineAudits(),
      rules: DISCIPLINE_RULES,
    },
  };
}

export async function runInvestingEngineCommand(
  action: "预案" | "扫描" | "收盘"
): Promise<{ ok: boolean; action: string; output: string }> {
  const allowed = new Set(["预案", "扫描", "收盘"]);
  if (!allowed.has(action)) {
    throw new Error(`Unsupported engine action: ${action}`);
  }
  if (!fs.existsSync(ENGINE_MAIN_PY)) {
    throw new Error(`实盘引擎脚本不存在: ${ENGINE_MAIN_PY}`);
  }

  try {
    const { stdout, stderr } = await execFileAsync("python3", [ENGINE_MAIN_PY, action], {
      cwd: path.dirname(ENGINE_MAIN_PY),
      timeout: 20000,
    });
    return {
      ok: true,
      action,
      output: [stdout.trim(), stderr.trim()].filter(Boolean).join("\n") || "执行完成（无输出）",
    };
  } catch (err) {
    const e = err as { stdout?: string; stderr?: string; message?: string };
    return {
      ok: false,
      action,
      output:
        [e.stdout?.trim(), e.stderr?.trim(), e.message].filter(Boolean).join("\n") ||
        "脚本运行失败",
    };
  }
}
