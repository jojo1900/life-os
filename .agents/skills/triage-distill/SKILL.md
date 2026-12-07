---
name: triage-distill
description: 用于整理记录、跨领域分流、归档本周日志、提炼精华或拉取手机 GitHub Issue。扫描未标记条目并经用户确认后分发到对应领域目录。
---

# 精华提炼与跨领域分流（triage-distill）

按以下步骤将高噪音日常流加工分发到精选领域：

1. **拉取手机 GitHub Issue（按需）**
   - 当用户要求同步手机 Issue 或明确检查备用收件箱时，运行 `gh issue list --state open`。
   - 将开放 Issue 内容按 `- HH:MM [标签] <Issue 标题与要点>` 追加到当天日志的「间隙时间流」，写入后运行 `gh issue close <number> --comment "已归入 daily-life/daily/YYYY/YYYY-MM/YYYY-MM-DD.md"`。
2. **扫描未处理条目**
   - 扫描目标日期范围（默认最近 7 天）的 `daily-life/daily/` 日志中的「间隙时间流」与核心时间块「提效」栏。
   - 自动跳过末尾已含 `[→ ...]` 或 `[已跳过]` 的条目。
3. **生成提炼与分发提案表**
   - 对照根目录 [`AGENTS.md`](../../../AGENTS.md) 路由表及目标子目录 `AGENTS.md`，将待处理条目分类并输出提案表给用户确认：
     - **来源日期与原文摘要**
     - **动作类型**：`直接入正文`（明确事实/训练记录/定型方法论）、`投递至 <domain>/inbox/`（深度研究线索/待验证假设）或 `跳过`
     - **目标路径与提炼草稿**
   - 等待用户确认或调整提案，确认前先不动目标领域文件。
4. **落盘与双向留痕**
   - 按用户确认结果写入目标领域文件，在文件或条目内注明 `source: daily-life/daily/YYYY/YYYY-MM/YYYY-MM-DD.md`。
   - 回到对应的 `daily-life` 原文行末追加 `[→ <目标相对路径>]` 或 `[已跳过]`，保持原文内容完整不删除。
5. **持久化并推送**
   - 执行：`git add -A && git commit -m "triage: distill daily logs to domain repos" && git push`。

**完成标准**：用户确认的每项均完成目标落盘与原文行内留痕，本地已 commit 且已成功 push。
