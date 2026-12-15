import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));

// dashboard/server -> dashboard -> life-os repo root
export const DASHBOARD_ROOT = path.resolve(__dirname, "..");
export const REPO_ROOT = path.resolve(DASHBOARD_ROOT, "..");
export const DAILY_LIFE_DIR = path.join(REPO_ROOT, "daily-life");
export const DAILY_LOGS_DIR = path.join(DAILY_LIFE_DIR, "daily");
export const DAILY_TEMPLATE_PATH = path.join(DAILY_LIFE_DIR, "templates", "daily.md");
export const DATA_DIR = path.join(DASHBOARD_ROOT, "data");
export const SQLITE_PATH = path.join(DATA_DIR, "life-os.db");

export function getDailyLogPath(date: string): { abs: string; rel: string } {
  const [year, month] = date.split("-");
  const rel = path.join("daily-life", "daily", year, `${year}-${month}`, `${date}.md`);
  return {
    abs: path.join(REPO_ROOT, rel),
    rel,
  };
}
