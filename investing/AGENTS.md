# investing 领域规范

本目录为投资研究与交易复盘专属精选领域（迁自独立仓库 `investment-notes`，保留完整提交历史），先遵守根目录 [`../AGENTS.md`](../AGENTS.md)。

## 领域结构与分工

- [`README.md`](README.md)：投资笔记原始组织规范（中文标题、`YYYY-MM-DD-主题.md`、区分事实/推测/判断、复盘不事后改写）。
- `研究/`：股票、期货、题材逻辑、策略蒸馏与教程研究。
- `复盘/`：盘前预案、盘后复盘、股池与交割单审计。
- `读书/`：投资类书籍摘记与思考。
- `inbox/` 与 [`收集箱.md`](收集箱.md)：承接从 `daily-life/` 通过 `triage-distill` 分流过来的待深挖投资线索或半成品想法（独立专题文件落 `inbox/`，短条线索也可记入 `收集箱.md`）。
- `.agents/skills/`：本领域专属的交易战法与策略蒸馏技能。
- [`实盘引擎/`](实盘引擎/README.md)：z00 + z06 的 P0 影子盘程序（只模拟不下单），日志与账本写入 `复盘/影子盘/`。

## 联动与溯源约定

- 从 `daily-life/` 归档的条目或笔记需注明来源路径，例如 `source: daily-life/daily/YYYY/YYYY-MM/YYYY-MM-DD.md`。
- 账号凭据、原始对账单等敏感私人资料放入 `private/`（已由 `investing/.gitignore` 忽略，不入 Git）。
