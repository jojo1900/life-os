---
status: accepted
---

# 全栈 TypeScript 与 Markdown + SQLite 混合存储架构

`life-os` 本地驾驶舱（`dashboard/`）采用全栈 TypeScript（Vite + React + Hono）构建，并以 **Markdown/Git 为领域真相源、本地 SQLite 为状态与索引引擎**。这样既保持现有 Agent Skills 对纯文本仓库 100% 透明读写，又能低摩擦支撑高频底盘打卡、专注计时、简报去重与跨周期聚合查询。

## Considered Options

- **纯文件系统解析（无数据库）**：跨月聚合、底盘打卡明细与信号简报 RSS 去重/已读状态难以优雅维护，频繁回写 Markdown 易污染 Git 历史。
- **独立关系型数据库为唯一真相源**：破坏 `life-os` 的纯文本开放性，导致现有 `daily-plan` / `evening-review` / `triage-distill` 等 Agent Skills 失效或必须重写。
- **Python (FastAPI) 后端 + React 前端**：虽可直接 import `investing/实盘引擎/`，但增加了前后端双语言维护成本；投资侧平时仅需读取影子盘 JSON 与复盘 Markdown，盘后脚本通过子进程按需触发即可。

## Consequences

- `dashboard/data/life-os.db` 属于本地派生索引与运行态数据，必须加入 `.gitignore`；即使删除重建，核心日志与资产仍完整保留在 Git 中。
- 面板对 Markdown 的回写严格限定为确定性的原子操作（勾选重点、追加间隙流、更新评分、标记 `[已跳过]`、同步每日打卡汇总），避免破坏人工与 Agent 的排版。
- 后端通过文件监听（`chokidar`）+ SSE 保持 SQLite 索引与前端视图和仓库文件实时一致。
