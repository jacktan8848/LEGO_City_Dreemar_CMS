# CMS ARI 未来接口占位说明（CMS-068 → CT22）

> 合同 CMS-068 仅要求"未来接口占位 + 文档"。本期**不实现 live ARI / LLM 自然语言 AI 管道**（属超合同范围，已排除）。本文件说明占位接入点契约，供未来平滑接入而不改动调用方。

## 1. 范围边界

- **本期交付**：显式的插件式接入点占位（`system_service.AriAdapterPlaceholder`）+ 本说明文档。
- **明确不做**：实时 LLM 推理、自然语言 AI 审批工作流、提示注入防护、第三方 AI 数据处理协议。这些在合同范围基线中列为超合同，本期排除。

## 2. 占位接入点

实现位置：`gateway/cms_v2/system_service.py` 的 `AriAdapterPlaceholder`。

- `MODE = "placeholder"`：显式标记当前为占位模式。
- `enabled = False`：默认未启用。
- `suggest(session_id, context)`：返回 `{"implemented": False, "mode": "placeholder", ...}`，**不执行任何 live ARI**。

HTTP 端点（供联调占位验证）：

- `GET /api/admin/ari/contract`（teacher/dreemar_admin）：返回未来接口契约描述。
- `POST /api/admin/ari/suggest`（dreemar_admin）：返回占位结果，证明调用路径已预留。

## 3. 未来 ARI 适配器契约（待实现时遵守）

| 契约项 | 说明 |
|---|---|
| `suggest(session_id, context)` | 返回供教职工审阅的指导建议（hint / 参数调整建议）。 |
| 运行模式 | **仅 advisory（建议）**：任何动作须经教职工确认，绝不自动执行。 |
| 数据来源 | 仅消费本地 canonical `incident_events`，**无外部 API 调用**。 |
| 交付状态 | 当前为 placeholder；live ARI 不在本期交付范围。 |

## 4. 与现有规则式 ARI 的区别

系统已内置一个**纯规则、完全离线**的 `build_ari_analysis` / `ari_ticker`（基于固定阈值生成复盘建议与提示），它**不是** LLM，也不属 CMS-068 的"未来 AI 接口"。CMS-068 占位是为将来可能的 AI 增强预留的、与规则式分析并存的扩展点。

## 5. 验证

- 自动化测试：`tests/50_ari_placeholder.py` 校验占位模式、契约内容、端点权限与占位返回。
