# life-os 全局协作规范

本仓库是个人统一私人 Monorepo（`life-os`）：`daily-life/` 负责高噪音时间流记录与规划，其余同级目录各自承接沉淀后的精选领域知识。

## 顶层领域路由表

| 目录 | 定位与职责边界 |
| :--- | :--- |
| `daily-life/` | 高噪音时间流入口：每日时间块、工作过程、日常思考、闪念与周/月规划 |
| `investing/` | 投资研究、财报与公司分析、宏观策略思考、交易与持仓复盘 |
| `fitness/` | 力量与有氧训练记录、动作技术要点、训练计划、体能数据（与 `life/` 的饮食睡眠区分） |
| `work/` | 通用工作方法论、提效脚本/SOP/工具沉淀、跨项目职业复盘（不存公司敏感或涉密数据） |
| `learning/` | 技术学习、编程、AI、系统设计知识体系 |
| `reading/` | 读书笔记、长文章/播客精炼卡片与跨领域高质量输入 |
| `life/` | 体检健康、睡眠作息、营养饮食、习惯设计、生活事务与个人财务预算 |

## 核心协作原则

1. **高噪音入口统一**：未加工的日常流水、灵感碎片与待整理工作过程，统一先写入 `daily-life/` 当日日志。
2. **双通道分发**：
   - **即时通道**：用户明确要求当场归档，或出现高确定性的独立领域记录时，轻量提示并经用户确认后写入目标领域。
   - **批量通道**：运行 `triage-distill` 扫描未归档条目，先输出提案表给用户确认，再执行写入。
   - **落盘区分**：明确事实、训练记录或已定型结论直接写入目标领域正式目录；深度研究线索、待验证假设先落入目标领域的 `inbox/`。
3. **留痕与防重不变量**：
   - 保留 `daily-life/` 原文完整，不删除已归档条目。
   - 已归档条目在行末追加 `[→ <相对路径>]`；确认无需归档的条目在行末追加 `[已跳过]`。
   - 目标领域笔记中记录 `source: daily-life/daily/YYYY/YYYY-MM/YYYY-MM-DD.md` 实现双向追溯。
   - 批量扫描自动跳过已带 `[→ ...]` 或 `[已跳过]` 标记的条目。
4. **子领域隔离**：进入任意专业领域目录工作时，先读取并遵守该目录下的 `AGENTS.md`（若存在）。

## 工作流指针

- 晨间规划、新建今日日志、承接昨日遗留与周规划 → [`.agents/skills/daily-plan/SKILL.md`](.agents/skills/daily-plan/SKILL.md)
- 记录核心时间块、追加间隙流水、导入手机备忘录 → [`.agents/skills/log-block/SKILL.md`](.agents/skills/log-block/SKILL.md)
- 晚间复盘、汇总 ROI 与评分、归因并推送远端 → [`.agents/skills/evening-review/SKILL.md`](.agents/skills/evening-review/SKILL.md)
- 批量提炼分流、拉取手机 GitHub Issue → [`.agents/skills/triage-distill/SKILL.md`](.agents/skills/triage-distill/SKILL.md)
- 检索历史日志、投资笔记与各领域知识片段（定位标题路径与起止行号） → `./dashboard/node_modules/.bin/tsx dashboard/scripts/search.ts "<关键词>"`（支持 `--domain <目录>`、`--full`、`--stats`）

## Git 持久化约定

- **本地小步提交**：每次独立规划、记录或整理完成后执行一次语义化本地 `commit`（前缀示例：`plan(daily):`、`log(daily):`、`review(daily):`、`triage:`、`chore(investing):`）。
- **节点统一推送**：在晚间复盘、批量跨领域分流或重要规划完成后执行 `git push`。

## 课程学习入口

- 用 [`$learn-init`](.agents/skills/learn-init/SKILL.md) 导入教材、自动查找缺失资料或校准路径，用 [`$learn`](.agents/skills/learn/SKILL.md) 继续单个知识点。
- 用 [`$practice`](.agents/skills/practice/SKILL.md) 独立练习、[`$exam`](.agents/skills/exam/SKILL.md) 闭卷测评、[`$review`](.agents/skills/review/SKILL.md) 复习到期内容。学习流程遵循[课程与会话约定](.agents/skills/learn/session.md)。
- 起步课程有 [Agent 应用开发](learning/agent-development/README.md) 和 [量化交易研究](investing/研究/量化交易/README.md)。在仓库根目录运行 `python3 .agents/skills/learn/scripts/due.py --all` 查看全部已归档能力的复习日期。
