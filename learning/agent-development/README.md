# Agent 应用开发

外部教材均为英文，2026-12-15 核验。先做第一题，再对照 A1 阅读。A2、A3 可并行，完成后进入 A4 和 A5。练习用本地模拟数据，无需 API 密钥。

目标是独立交付一个可追溯的文档问答助手。它能调用只读工具，在证据不足时说明限制，并能用测试复现失败。先用本地模拟工具。

| 编号 | 能力 | 前置 | 教材章节 | 独立验收 |
|---|---|---|---|---|
| A1 | 区分模型输出、工具执行和外部状态 | 基本函数调用与 JSON | 外部 · OpenAI [Function calling](https://developers.openai.com/api/docs/guides/function-calling) 的 The tool calling flow（英文，2026-12-15 核验）。逐步标注模型和应用各做什么 | 画出一次查询的消息序列，指出谁能确认查询成功 |
| A2 | 控制执行循环 | A1 | Anthropic [Building effective agents](https://www.anthropic.com/engineering/building-effective-agents) 的 Agents 小节。画出循环和停止条件 | 实现模拟工具调用，覆盖成功、超时、重复请求和步数上限 |
| A3 | 检索与证据 | A1 | OpenAI [Retrieval](https://developers.openai.com/api/docs/guides/retrieval) 的 Semantic search。把搜索结果对应到原文 | 用三份文档测试引用正确、资料缺失和内容冲突 |
| A4 | 权限与失败恢复 | A2、A3 | OpenAI [Guardrails and human review](https://developers.openai.com/api/docs/guides/agents/guardrails-approvals)。标出不可信输入与工具授权边界 | 验证文档中的指令无法改变工具权限，工具失败时不编造结果 |
| A5 | 评估与交付 | A4 | OpenAI [Evaluation best practices](https://developers.openai.com/api/docs/guides/evaluation-best-practices) 的 Q&A over docs。设计留出题和评分标准 | 在未参与调试的样例上比较有无检索的正确率、耗时与失败原因 |

**第一题**　用户问“订单发货了吗？”模型输出了一个格式正确的查询请求，随后连接中断。此时助手能确定哪些事实？请画出你认为还缺少的步骤。
