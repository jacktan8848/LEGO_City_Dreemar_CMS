# 交接说明：补齐 B 类功能的网页界面入口

> **后续状态（2026-11-29）**：B 类入口已补齐。A 类 UI 本轮也已接通：教师场景参数/难度应用、十点位权威状态、网关警示、蓝队基础设施/防守反馈、管理员保留删除、Rogue TV1、角色通信历史及 CSV；Unity 补入屏幕 TV1、课堂偏好、持续状态条及受保护诊断。CMS 隔离回归 `SUITE_FAILURES=0`（按约定排除需真实网关的 06、Chrome/axe 的 55）；Unity CMS 专项 3/3，通过全量 70/74，旧编辑/触控/特效测试仍有 4 项失败。实现清单、证据路径及现场 Blocked 边界见 `docs/交接_A类功能开发现状与实施计划.md` 第 11.5 节。新会话的真实 Editor ↔ CMS HTTP 可视化联调入口、参数与当前 Editor 状态见 **11.6**。以下早期盘点保留作历史记录，不代表仍需重新开发 UI。

## 一、现状（上一个会话已完成的事）

- B 类 54 项功能**后端全部完成**，39 个离线测试脚本 `gateway/cms_v2/tests/11–50` 全绿。
- 服务模块：`scoring_service.py`、`reporting.py`、`five_stage.py`、`system_service.py`。
- 可追溯登记已写入 `docs/CMS_B类功能开发计划.md` 第九节。
- 管理员默认账号：`admin` / `dreemar2026`。

## 二、问题：后端有、界面上点不到

导航（`templates/base.html`）目前只有：Live Dashboard / Sessions / Users / AR Placements / Administration / 各角色面板。
管理员 `admin/dashboard.html` 只有建账号、删账号、重置密码、看会话。

**以下后端已就绪但缺 UI 入口（这就是用户"感觉不到功能"的原因）：**

| 功能 | 后端接口（已测） | 缺的 UI |
|---|---|---|
| 备份/恢复 | `POST /api/admin/backup`、`GET /api/admin/backups`、`POST /api/admin/restore` | 管理员页备份/恢复面板+按钮 |
| 系统诊断 | `GET /api/admin/diagnostics` | 管理员诊断页 |
| 统一配置 | `GET/POST /api/admin/config`（密项脱敏） | 管理员配置页 |
| 审计校验/导出 | `GET /api/admin/audit/verify`、`GET /api/admin/audit/export` | 管理员审计面板+导出按钮 |
| ARI 占位 | `GET /api/admin/ari/contract`、`POST /api/admin/ari/suggest` | 管理员 ARI 说明页 |
| 计分规则编辑 | `GET /api/score_rules`、`POST /api/score_rules/<id>` | 计分规则管理页 |
| 确定性复算 | `GET /api/sessions/<id>/recompute_scores` | 报告页"复算分数"按钮 |
| 报告导出 | `GET /report/<id>/export.csv`、`GET /report/<id>/export.html` | 报告页导出按钮 |
| 报告数据 | `GET /api/sessions/<id>/report_data` | 报告页数据展示 |
| 五段计时 | `GET/POST /api/sessions/<id>/five_stage` | 会话页开关 |
| 教师监督 | `GET /api/sessions/<id>/oversight` | 教师监督面板 |
| 战斗总览 | `GET /api/sessions/<id>/battle_overview` | 教师总览面板 |
| 公告字段 | `GET/POST /api/bulletin_fields`、`DELETE /api/bulletin_fields/<key>` | 公告管理页 |
| 事故批注 | `POST /api/events/<id>/annotation`、`GET /api/sessions/<id>/annotations` | 报告页批注入口 |
| 个人私聊 | `POST /api/sessions/<id>/direct_message`、`GET .../direct_messages/<peer>` | 私聊窗口（`_chat.html` 部分已接） |
| 会话模板 | `/api/templates` 系列 | 会话创建页模板下拉 |
| 任务简报 | `/briefing` 系列 | 红队简报面板 |
| 并发症 | `/api/complication` | Rogue 面板（部分已接） |
| 定时指令 | `/api/instructions` | Rogue 面板（部分已接） |

## 三、要做的事（用户已选择"全部补齐"）

把上表所有功能接上能点得到的网页入口，按角色组织：

1. **管理员后台**（`admin/dashboard.html` 或新增子页）：备份/恢复、诊断、配置、审计校验+导出、ARI 占位说明。
2. **教师页面**：监督面板、战斗总览、公告管理、报告页导出/复算/批注按钮、私聊入口、会话模板下拉。
3. **学生/Rogue 面板**：确认简报、并发症、定时指令等已做能力在对应面板可见可用。

## 四、关键文件位置

- 后端：`gateway/cms_v2/app.py`（路由）、`database.py`、`system_service.py`、`reporting.py`、`scoring_service.py`、`five_stage.py`
- 模板：`gateway/cms_v2/templates/`（`base.html` 导航、`admin/dashboard.html`、`teacher/*`、`red_team/*`、`blue_team/*`、`rogue_admin/*`、`_chat.html`、`_ari.html`）
- 前端工具函数：`gateway/cms_v2/static/app.js`（`apiPost`、`toast` 等，页面内联 `<script>` 已在用）
- 测试：`gateway/cms_v2/tests/`（编号 01–50，离线可跑：`py -3.11 tests/<name>.py`）

## 五、约束（务必遵守）

- 气隙：无 CDN、无云、无外部 API；前端只用本地 `socketio.min.js`/`app.js`/`style.css`。
- `gateway/cms/` 与 `gateway/tlr_gateway.py` 只读；所有改动只在 `gateway/cms_v2/`。
- 复用现有模板风格（panel/table/btn 类、`apiPost`/`toast`），保持视觉一致。
- 每接一批 UI，建议补一个渲染/交互测试（参考 `22b_session_ui_render.py`）。
- 开发库账号可能被测试改过密码，跑在线测试前先重置（见上个会话的 seed 逻辑）。
