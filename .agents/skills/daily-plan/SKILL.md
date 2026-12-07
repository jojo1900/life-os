---
name: daily-plan
description: 用于早间规划、开始今天、新建今日日志或安排今天任务。创建当天双层时间流日志并承接昨日未完成项与周月规划。
---

# 晨间规划（daily-plan）

按以下步骤完成当天计划落盘：

1. **确认并创建今日日志**
   - 读取 [`daily-life/AGENTS.md`](../../../daily-life/AGENTS.md) 了解字段约定。
   - 检查 `daily-life/daily/YYYY/YYYY-MM/YYYY-MM-DD.md` 是否已存在；若不存在，依据 [`daily-life/templates/daily.md`](../../../daily-life/templates/daily.md) 创建并填入当日日期与周次。
2. **拉取上下文承接**
   - 读取最近一篇历史日志，提取底部「明日最重要 1 件事」与未完成项。
   - 检查 `daily-life/plans/` 中对应本周（`YYYY-Www.md`）和本月（`YYYY-MM.md`）规划文件（若存在），提取当前周期重点。
3. **对齐今日重点与核心时间块**
   - 与用户确认今日 1~3 项「今日重点」。
   - 协助用户规划 2~4 个「核心时间块」，每块包含：`时间段`、`任务标题`、`ROI 等级（S/A/B/C）`、`预期`、`拆解`（主动给出可执行的 2~4 步拆解草稿供确认）。
4. **落盘与本地提交**
   - 将确认后的内容写入今日日志文件，执行本地提交：`git add daily-life/ && git commit -m "plan(daily): YYYY-MM-DD 晨间规划"`。

**完成标准**：当日日志存在、已承接昨日与周期重点、核心时间块已写入、本地已完成 commit。
