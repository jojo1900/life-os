# life-os

个人统一私人仓库（Monorepo）：将高噪音的日常时间流记录与低噪音的精选领域研究放在同一套 Git 仓库下，既方便任意 AI Agent 无缝接手协作，也支持低摩擦地把日常精华分流沉淀到对应领域。

## 目录结构

```text
life-os/
├── AGENTS.md                 # 全局协作规范、领域路由表与 Git 约定
├── CLAUDE.md                 # Claude Code 入口（指向 AGENTS.md）
├── .agents/skills/           # 跨 Agent 通用的 4 个核心工作流技能
│   ├── daily-plan/           # 晨间规划
│   ├── log-block/            # 时间块与间隙流水记录
│   ├── evening-review/       # 晚间复盘与推送
│   └── triage-distill/       # 批量提炼分流与 Issue 同步
├── daily-life/               # 高噪音时间流与周期规划
│   ├── daily/YYYY/YYYY-MM/   # 每日日志 YYYY-MM-DD.md
│   ├── plans/                # 周/月规划
│   └── templates/            # 日志与规划模板
├── investing/                # 投资研究与复盘（迁自 investment-notes，保留完整历史）
├── fitness/                  # 健身训练与体能
├── work/                     # 工作方法论与提效沉淀
├── learning/                 # 技术与知识体系学习
├── reading/                  # 读书笔记与高质量输入
└── life/                     # 健康、饮食、生活系统与个人预算
```

## 日常四步工作流

1. **晨间规划（`daily-plan`）**：新建今日日志，承接昨日未完成项与本周规划，定下 2~4 个核心时间块（含预期、ROI 等级 `S/A/B/C` 与任务拆解）。
2. **过程记录（`log-block`）**：重点块做完整闭环（实际结果、提效点、1-10 评分）；碎片想法与杂事随时单行记入「间隙时间流」（`- HH:MM [标签] 内容`）。明确高价值信息可直接按需即时归档。
3. **晚间复盘（`evening-review`）**：核对预期与实际偏差，提炼可复用方法，定下明日最重要 1 件事，并统一 `git push`。
4. **定期分流（`triage-distill`）**：每晚或每周扫描未标记条目，Agent 输出提炼提案表，经你确认后写入对应领域（正式区或 `inbox/`），原文追加 `[→ 路径]` 留痕防重。

## 手机端随手记方式

- **主力方式**：外出时在手机备忘录/顺手 App 记录，回电脑后直接贴给 Agent（自动触发 `log-block` 拆条落盘）。
- **备用通道**：通过手机 GitHub App 在本仓库提一条 Issue，回电脑让 Agent 执行「拉取手机 Issue」自动归入当天时间流并关闭 Issue。

## 后续迁入其他现有仓库参考

```bash
# 查看目标仓库默认分支（例如 main 或 master）
git ls-remote --symref git@github.com:jojo1900/<repo>.git HEAD

# 保留完整历史迁入指定同级子目录（不要提前建目标目录，不要加 --squash）
git subtree add --prefix=<domain> git@github.com:jojo1900/<repo>.git <branch>
```
