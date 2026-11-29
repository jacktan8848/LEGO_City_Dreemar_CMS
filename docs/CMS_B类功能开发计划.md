# CMS B 类（纯 CMS 自身，无需 Unity 联动）54 项功能开发计划

- **唯一范围标准**：`docs/确认合同.pdf`（Rev.4）附件 1C（CMS-001~071）、附件 1D（运行规则 1D.1~1D.6）、附件 3A（CT01~CT24）。
- **辅助资料**：本目录 RTM《CMS_合同范围基线与需求跟踪矩阵.md》、《CMS_外部输入资料清单.md》、差距表 `CMS合同功能差距与开发交接.xlsx`，以及 `gateway/cms_v2/` 实际源码。
- **本计划范围**：经判定为 **B 类**的 54 项——仅在浏览器 + Flask + SQLite + Socket.IO（浏览器间推送）内闭环，不依赖网关 `:8080` 与 iPad/Unity 运行时即可开发和离线自测。
- **不在本计划**：A 类 17 项（CMS-017/018/019/025/029/036/042/043/044/045/051/052/053/054/069/070/071），另立计划。
- **强制边界**：所有新工作只在 `gateway/cms_v2/` 内；`gateway/cms/`、`gateway/tlr_gateway.py` 只读零改动；气隙约束（无 CDN/公有云/外部 API，SQLite+Flask+本地 Socket.IO，PDF/CSV 本地渲染）；游戏既有精确分值规则未被合同要求修改前 1:1 保留。
- **状态图例**：❌缺失新建 ｜ 🟡部分需扩展 ｜ ✅已有待验收 ｜ 强度 🟢强（可直接开发）/ 🟡中（数据结构需自设计，1D.5 赋予技术自由）。

---

## 一、实施基座盘点（2026-11-28 核查 `cms_v2/`）

| 维度 | 现状 | 对本计划的影响 |
|---|---|---|
| 数据库 | 8 张表：`users / sessions / session_participants / events / chat_messages / scenario_state / placement_files / audit_log` | 新增表走正式迁移，不直接改既有表语义 |
| 迁移机制 | 仅 `database.py` 的 `_ensure_column()` 零散加列，无版本化迁移 | **批次 0 补轻量迁移框架**（CMS-061） |
| 审计 | 已有 `audit_log` 表 + `write_audit()`，但覆盖面不全、不可导出、无防篡改 | **批次 0 增强**（CMS-062） |
| 鉴权 | `login_required` / `role_required(*roles)` 装饰器、五角色常量 `ROLES`、`STAFF_ROLES` | 直接复用；补会话过期与越权审计 |
| 实时推送 | Socket.IO 房间 `session_{id}` / `_red` / `_blue` / `_staff`，`emit_event/feed/presence/stats/scores` | B 类网页实时能力已具备（CMS-050） |
| 服务层 | `perform_attack / perform_defence / end_session / adjust_scores` 等 | 玩法扩展在此层做，路由保持薄 |
| 测试 | `tests/01_`~`10_` 独立编号脚本，分离线 service 与在线 5001 端口 HTTP 两类；无 pytest/conftest/runner | **新测试从 `11_` 起编号**，沿用同风格 |
| 依赖 | venv（Python 3.11）含 flask/flask_socketio/flask_bcrypt/requests/pypdf(只读)；**无 reportlab/fpdf** | PDF 导出需离线预装 reportlab，否则先交付 CSV + 打印版 HTML（CMS-058） |
| 配置 | 散落于 `preflight.py` 与常量，无统一配置表/文件 | **批次 0 建 `app_config` 表**（CMS-063） |

---

## 二、批次 0：共享地基（B/A 共用，必须先行）

> 目标：按合同 1D.5 的 canonical 事件字段一次性把地基建对，B 类用手动/模拟事件驱动开发，A 类日后直接接线，避免返工。

| 编号 | 工作项 | 落地位置 | 支撑的 CMS-ID |
|---|---|---|---|
| F0-1 | 版本化迁移框架：`schema_migrations(version, applied_at)` 表 + 顺序迁移脚本，取代零散 `_ensure_column` | 新增 `migrations.py`，`init_db()` 改为执行迁移 | 061、全部建表项 |
| F0-2 | 审计增强：`audit_log` 增加 `ip`、`session_id`、`result`、`hash_chain` 字段；新增 `db.export_audit()`；提供哈希链校验接口；应用层不提供 UPDATE/DELETE 入口 | `database.py` + 迁移 | 062、002、031、035 |
| F0-3 | 统一配置表 `app_config(key, value, value_type, updated_by, updated_at, is_secret)`，非密项明文、密项仅存密文引用 | 迁移 + 新 `config_service.py` | 005、024、046、063 |
| F0-4 | 计分规则表 `score_rules(id, event_kind, team, delta, cooldown_sec, enabled)`，把 `app.py` 硬编码分值迁出，保留现默认值 | 迁移 + `scoring_service.py` | 046、047、048 |
| F0-5 | canonical 事件表 `incident_events`（1D.5 字段：eventId/sessionId/scenario/action/level/eventTime/source/actorId/metadata 幂等唯一键），B 类先写手动/模拟来源 | 迁移 + `event_service.py` | 057、025/053/054（A 类接线） |
| F0-6 | 会话过期策略配置项（`session_lifetime_minutes`、`idle_timeout_minutes`）与服务端校验 | `app_config` + 登录装饰器 | 001 |

---

## 三、B 类 54 项分批次任务矩阵

> 列含义：**现状/强度** 取 RTM；**数据/路由/模板** 为具体落地；**测试** 为新增的 `tests/NN_*` 离线或 HTTP 脚本；**CT** 为合同验收用例。

### 批次 1：账号、角色与安全（CMS-001~006，→ CT01）

| ID | 差距要点 | 数据层 | 路由 / 服务 | 模板 / 前端 | 测试脚本 | CT |
|---|---|---|---|---|---|---|
| 001 | 缺显式会话到期/失效策略 🟡🟢 | `app_config` 存会话/空闲超时；Flask session 记登录时间 | `login_required` 增加过期校验，过期清会话跳登录并留审计 | `login.html` 提示过期原因 | `11_session_expiry_http.py` | CT01 |
| 002 | 缺越权拦截审计 🟡🟢 | 复用 `audit_log` | `role_required` 拦截时 `write_audit(result=denied)`；新增会话成员资格检查 | 无（403/重定向页） | `12_cross_role_denied_audit.py` | CT01 |
| 003 | 缺停用/编辑/权限变更 🟡🟢 | `users` 增 `is_disabled`、`editable fields`；停用即拒登录 | 新增 `/api/users/<id>/disable`、`/edit`、`/role`；登录校验停用 | `teacher/users.html` 增按钮 | `13_user_admin_lifecycle.py` | CT01 |
| 004 | 自助改密、旧凭证失效 ✅🟢 | 已有 `/api/me/password`；补改密后作废旧 session、写审计 | 增强现有路由 | `account.html` | 并入 13 | CT01 |
| 005 | 缺可配置保留/删除流程 ❌🟡 | `app_config.retention_days`；新增 `data_retention_log` | 新增管理员 `/admin/data/retention`（手动清理 + 保留期策略），删除训练记录留痕 | `admin/` 新增保留策略页 | `14_retention_privacy.py` | CT01 |
| 006 | 五角色差异化仪表盘 ✅🟢 | 无新增 | 仅做角色动作-权限核对与越权回归 | 五套既有模板 | 并入 12、`02_render_all_roles` | CT01 |

### 批次 2：班级与会话生命周期（CMS-007~015，→ CT02、CT03）

| ID | 差距要点 | 数据层 | 路由 / 服务 | 模板 / 前端 | 测试脚本 | CT |
|---|---|---|---|---|---|---|
| 007 | 缺班级标识/场景类型/计划人数 🟡🟢 | `sessions` 增 `class_identifier`、`scenario_type`、`planned_red`、`planned_blue` | 扩展 `/api/sessions` 入参与校验；两会话隔离回归 | `teacher/session.html` 表单 | `15_session_creation_fields.py` | CT02 |
| 008 | 缺 restart/reset 与非法转换拒绝 🟡🟢 | 复用 `status` 约束；新增合法迁移表 `WAITING→ACTIVE→PAUSED→ENDED` | `/api/sessions/<id>/status` 增迁移白名单校验，非法返回 409；显式 restart/reset | 会话控制按钮 | `16_state_machine_transitions.py` | CT03 |
| 009 | 正式等候室、开始前禁玩法 🟡🟢 | 复用 `session_participants`；玩法路由校验 `status=active` | waiting 轮询接口；attack/defence 在非 active 拒绝 | 学生等候室视图 | `17_waiting_lobby_guard.py` | CT02 |
| 010 | 会中改派后旧房间/聊天范围刷新 🟡🟢 | 复用分配表 | `/assign` 后通过 Socket.IO 强制房间重订阅、推送权限刷新 | `app.js` 处理 reassign 事件 | `18_team_reallocation_sync.py` | CT02 |
| 011 | 三档难度独立可编辑参数、切换留痕 🟡🟢 | 新增 `difficulty_profiles(level, params_json)` | 难度切换读对应 profile 并写审计 | 难度配置页 | `19_difficulty_profiles.py` | CT03 |
| 012 | 到期按教师规则结束 🟡🟢 | `sessions` 增 `expiry_rule`（end/freeze/continue） | 计时线程按规则处理到期 | 会话表单规则选项 | 并入 16 | CT03 |
| 013 | 清活动事件但保历史报告 🟡🟢 | reset 只清运行态（state/活动事件），保留报告/审计 | 新增 `/api/sessions/<id>/reset`，软清运行数据 | 复位按钮 + 二次确认 | `20_reset_keep_audit.py` | CT03 |
| 014 | 频率/强度/突发条件/五 AR 点位约束 🟡🟢 | `sessions` 增 `attack_frequency`、`attack_strength`、`complication_trigger`；5 站点为约束常量（不随靶标上限变） | 扩展参数白名单 `SESSION_PARAM_FIELDS` | 参数表单 | `21_scenario_parameters.py` | CT03 |
| 015 | 会话模板保存/复用（不含学生身份）❌🟡 | 新增 `session_templates` 表（配置快照，无 participant） | `/api/templates` CRUD；从模板建会话生成新身份 | 模板管理页 | `22_session_templates.py` | CT03 |

### 批次 3：红队、蓝队、Rogue（CMS-016、020、021、022、023、024、026、033、034、035）

> 说明：本批为 CMS 侧目录、视图、控制台与审计；真正的 10 点位累积特效（017/018/025）属 A 类，本批用模拟事件占位并标注 mock。

| ID | 差距要点 | 数据层 | 路由 / 服务 | 模板 / 前端 | 测试脚本 | CT |
|---|---|---|---|---|---|---|
| 016 | 任务简报结构不全（目标/扇区/阶段/约束/工具/进度）🟡🟡 | 新增 `mission_briefings(session_id, team, payload_json)` | 红队仪表盘读取结构化简报 | `red_team/dashboard.html` 简报卡 | `23_red_briefing.py` | CT04/05 |
| 020 | 模拟攻击目录缺 overload/traffic/extraction/privilege 🟡🟢 | 攻击动作目录常量扩充；全部限定沙箱、无外部目标 | `perform_attack` 增动作分支（纯模拟结果+计分+记录） | 红队动作目录 | `24_simulated_attack_catalogue.py` | CT04/05 |
| 021 | 缺完整尝试结果与任务进度 🟡🟢 | `events` 记录成功/失败、目标、尝试序号 | 攻击反馈接口返回 outcome/progress | 红队进度面板 | 并入 24 | CT04/05 |
| 022 | 蓝队双场景 10 点位基础设施视图 🟡🟢 | 复用 `incident_events`/状态；网页只读视图（与 A 类 044 共享状态） | 蓝队仪表盘按 10 点位渲染健康/损害/防护 | `blue_team/dashboard.html` | `25_blue_infra_view.py` | CT07 |
| 023 | 防守目录补足十项（缺流量监测/关键资产保护等）🟡🟢 | 防守动作常量补至 10 项；逐项有模拟结果/历史 | `perform_defence` 补分支与记录 | 蓝队动作目录 | `26_defence_catalogue.py` | CT07 |
| 024 | 补丁时长硬编码 30s → 可配置 🟡🟢 | `app_config.patch_duration_seconds`（可被会话覆盖） | 防守补丁读配置；到期通知 | 蓝队/教师配置项 | 并入 26 | CT07 |
| 026 | 成败反馈/安防强度/剩余威胁/进度 🟡🟢 | 复用 state 与 events | 防守反馈接口补全字段 | 蓝队反馈面板 | 并入 26 | CT07 |
| 033 | Rogue 独立授权、防提权、教师监督 ✅🟢 | 无新增 | 提权尝试拦截+审计回归；教师可查看 Rogue 动作 | `rogue_admin/dashboard.html` | `27_rogue_governance.py` | CT10 |
| 034 | 目标可用性 + 至少 4 种并发症的模拟状态 🟡🟢 | 并发症目录（风暴/断网/交通/紧急）；`target_availability` 状态 | `/api/complication` 扩状态变化（不只是公告） | Rogue 控制台 | `28_rogue_complications.py` | CT10 |
| 035 | 定时指令 + 审计字段补全 🟡🟢 | 新增 `scheduled_instructions(id, session_id, team, text, run_at, done)`；审计补 actor/时间 | Rogue 定时指令接口 + 后台调度 | Rogue 控制台 | `29_rogue_scheduled_audit.py` | CT10 |

---

### 批次 4：教师仪表盘与四通道通信（CMS-027、028、030、031、032、037~041，→ CT08、CT11）

| ID | 差距要点 | 数据层 | 路由 / 服务 | 模板 / 前端 | 测试脚本 | CT |
|---|---|---|---|---|---|---|
| 027 | 缺逐人最近活动、10 人压测 🟡🟢 | 复用 presence + events 聚合 `last_activity` | 教师监督接口返回名单/队伍/状态/最近动作/掉线 | `teacher/dashboard.html` | `30_oversight_presence.py` | CT08 |
| 028 | 缺双场景 10 点位健康总览 🟡🟢 | 复用 `incident_events`/state 聚合 | 战斗仪表盘聚合接口（阶段/攻防/健康/威胁/防护/倒计时/提示/公告/分数） | 教师仪表盘 | 并入 30 | CT08 |
| 030 | 私聊提示/预算/计数 ✅🟢 | 已有 hint+budget；补计数回显与越权回归 | 增强 `/api/hint` | 教师提示控件 | 并入 30 | CT08 |
| 031 | 缺逐事故批注、审计关联 🟡🟢 | `events` 增 `annotation`；审计关联 actor+时间戳 | 事故批注接口 | 报告/仪表盘批注入口 | `31_annotation_audit.py` | CT08 |
| 032 | 缺约定新闻标题字段管理 🟡🟡 | 新增 `bulletin_fields(key, headline, updated_by)`；即时推送 | 公告字段 CRUD，不改源码即可编辑并 Socket 推送 | 公告编辑页 | `32_bulletin_editing.py` | CT08 |
| 037 | 红队私有频道隔离、换队撤订阅 🟡🟢 | 复用 `chat_messages` 服务端强制频道 | `on_join`/reassign 撤销旧房间；越权读频道拒绝 | `_chat.html` | `33_chat_channel_isolation.py` | CT11 |
| 038 | 蓝队私有频道隔离 🟡🟢 | 同上 | 同上 | `_chat.html` | 并入 33 | CT11 |
| 039 | 个人级私聊（现仅队伍级）🟡🟢 | `chat_messages` 增 `recipient_id`；频道增 `direct` | 教师/Rogue 定向私聊接口 + 收件校验 | 私聊选人控件 | `34_direct_message.py` | CT11 |
| 040 | 全局公告补倒计时预警/新闻自动广播 🟡🟢 | 复用公告通道；倒计时规则入配置 | 倒计时预警触发 + 新闻标题自动广播 | 公告区 | `35_global_notices.py` | CT11 |
| 041 | 投递状态、授权导出、保留删除 🟡🟡 | `chat_messages` 增 `delivery_status`；按保留策略隐藏/导出 | 通信历史查询/导出（权限控制） | 教师通信历史页 | `36_message_history_retention.py` | CT11 |

### 批次 5：计分、Web 实时与报告导出（CMS-046~050、055~059，→ CT14、CT15、CT18）

| ID | 差距要点 | 数据层 | 路由 / 服务 | 模板 / 前端 | 测试脚本 | CT |
|---|---|---|---|---|---|---|
| 046 | 规则硬编码 → 可编辑规则表 + 确定性复算 🟡🟢 | F0-4 `score_rules` 表 | `scoring_service` 按事件序列复算，给定序列结果确定 | 管理员规则编辑页 | `37_editable_score_rules.py` | CT14 |
| 047 | 被动红分 tick 随难度、暂停即停 ✅🟢 | 复用 `score_ticker`；改读规则表 | 暂停/结束停止 tick 的回归 | 无 | 并入 37 | CT14 |
| 048 | 破百终局 + 双方结果公告补全 🟡🟢 | 复用胜负判定；补蓝方胜态与终局事件 | `_check_red_win` 扩展蓝胜；触发全局公告 | 终局提示 | `38_win_breach_outcome.py` | CT14 |
| 049 | CMS 游戏分与 TLR 成绩明确区分标注 🟡🟢 | 无新增表；UI/导出加来源标签 | 报告与界面统一 "CMS learning score" 标签 + 书面说明 | 所有分数处标签 | 并入 38 | CT14 |
| 050 | Socket.IO 近实时推送 ✅🟢 | 已实现 | 多浏览器无刷新同步回归 | `app.js` | `39_realtime_sync.py`（扩展现有 03） | CT15 |
| 055 | 可选五段计时自动升级、不覆盖有效防守清除 ❌🟢（optional） | `app_config` 开关 + 五阈值；规则引擎判断不覆盖蓝方清除 | 计时推进服务（受 1D.3 优先级约束） | 教师开关 | `40_five_stage_timer.py` | CT13 |
| 056 | 报告补响应时间、完整成败判定 🟡🟢 | `events` 时间戳算响应耗时；补成败字段 | `report()` 聚合 10 项要素 | `teacher/report.html` | `41_report_content.py` | CT18 |
| 057 | 时间线补 level/override/error/origin 🟡🟢 | 复用 `incident_events`（含 source/origin） | 时间线查询补全维度 | 报告时间线区 | 并入 41 | CT18 |
| 058 | 本地 PDF/CSV 导出 + 打印版（当前无任何导出）❌🟢 | 无新增表；本地渲染 | 新增 `/report/<id>/export.csv`、`/export.pdf`（reportlab 离线装，缺则 CSV+打印 HTML 兜底） | 报告页导出按钮 | `42_report_export.py` | CT18 |
| 059 | 参与度 + 规则式改进建议 ✅🟢 | 已有 `build_ari_analysis`；补学习结果与规则映射 | 增强规则建议（非实时 AI） | 报告复盘区 | 并入 41 | CT18 |

### 批次 6：系统管理、合规与交付证据（CMS-060~068，→ CT19~CT23）

| ID | 差距要点 | 数据层 | 路由 / 服务 | 模板 / 前端 | 测试脚本 / 证据 | CT |
|---|---|---|---|---|---|---|
| 060 | 本地自托管、无云依赖 ✅🟢 | 无 | 断网启动演练；依赖清单核查 | 无 | `43_airgap_startup.py` | CT19 |
| 061 | schema/迁移/管理员备份导出恢复 ❌🟢 | F0-1 迁移框架；新增备份/恢复服务（含 SQLite 一致性校验、仅管理员） | `/admin/backup`、`/admin/restore`，写审计 | 管理员备份页 | `44_backup_restore.py` | CT19 |
| 062 | 不可篡改审计、覆盖账号/权限/会话/分数/复位/凭证 ❌🟢 | F0-2 哈希链审计 + 导出 | 全特权动作接入 `write_audit`；校验链接口 | 审计查看/导出页 | `45_immutable_audit.py` | CT19 |
| 063 | 统一服务配置（映射/端口/网络/密钥密存/时区/保留）+ 文档 🟡🟡 | F0-3 `app_config`；密钥密存 | 管理员配置页；配置项不入库明文密钥 | 系统配置页 | `46_service_config.py` | CT19 |
| 064 | Web 诊断视图（错误/网关状态/版本/最后成功消息时间）🟡🟡 | 复用运行状态；新增诊断聚合（不泄密） | `/admin/diagnostics` | 诊断页 | `47_diagnostics_view.py` | CT19 |
| 065 | 离线操作员手册（按 v2 增补）🟡🟢 | 无 | 编写/更新 `docs/` 操作手册覆盖登录→备份恢复全流程 | 文档 | 手册评审清单 | CT23 |
| 066 | 无障碍 + 10 学生 3 教职工并发稳定 🟡🟡 | 无 | 并发脚本（5 红 5 蓝 + 3 教职工）；字号/配色/键盘核查 | 无障碍样式调整 | `48_concurrency_a11y.py` + 人工记录 | CT20 |
| 067 | 原创源码、无旧供应商代码、许可登记 🟡🟡 | 无 | provenance 审查、第三方许可登记表、干净机器安装演练 | 文档 | `49_provenance_licence.py` + 登记表 | CT21 |
| 068 | ARI 未来接口占位 + 文档（无 live ARI）🟡🟢 | 占位 adapter 接口（非可运行） | 显式 plugin hook 占位 + 模式说明文档 | 文档 | `50_ari_placeholder.py` | CT22 |

---

## 四、依赖关系与建议实施顺序

```
批次0 共享地基（F0-1~F0-6：迁移/审计/配置/规则表/事件表/会话策略）
   │  所有后续批次都依赖它，必须最先完成
   ├─► 批次1 账号安全（001-006）── 审计/会话策略的首个消费方，先打通留痕
   ├─► 批次6a 061/062（迁移+备份恢复+不可篡改审计）── 与批次0同源，建议紧随
   ├─► 批次2 会话生命周期（007-015）── 状态机/模板/等候室，玩法前置
   │      └─► 批次3 红蓝/Rogue（016,020-024,026,033-035）
   │             └─► 批次4 教师监督+通信（027,028,030-032,037-041）
   ├─► 批次5a 计分规则（046-049,055）── 依赖 F0-4 规则表
   ├─► 批次5b 实时与报告（050,056-059）── 057/058 依赖 F0-5 事件表
   └─► 批次6b 系统管理与交付证据（060,063-068）── 多为配置/文档/压测，收尾
```

**关键耦合（避免返工）**：
- `008/013`（状态机/复位）、`022`（10 点位视图）、`057`（时间线）、`062`（审计）、`046`（计分）共同依赖批次 0 的 `incident_events` 与 canonical 字段——地基必须先按 1D.5 建对。
- `032/040`（公告字段/全局公告）是 A 类 TV1（042）的数据源，字段结构需预留 `scenario/level` 维度，但本期不接 Unity。
- `022` 网页 10 点位视图与 A 类 `044` 共享同一份状态，本期以模拟数据驱动并标注 mock。

## 五、9 个"中等强度 🟡"项的处理原则

合同 1C 对这些项的**行为与验收条件均已写明**，RTM 标"中"仅指表结构未指定；依 1D.5 技术自由条款，由我方设计数据结构并留档待签认：

| ID | 自设计内容 | 兜底/待签认 |
|---|---|---|
| 005 | 保留策略表结构、删除作业 | E6-1 保留天数校方未定 → 可配置 + 默认学期末删除 |
| 015 | `session_templates` 表与快照格式 | 不含学生身份，新建会话生成新身份 |
| 016 | `mission_briefings` 结构化 JSON | 按 1D.1 红队屏要素组织 |
| 032 | `bulletin_fields` 标题字段模型 | 自由文本公告已存在，补约定字段 |
| 041 | 投递状态枚举与保留/导出策略 | 复用 005 保留配置 |
| 063 | `app_config` 统一配置模型与密存方式 | 密钥只存密文引用，不入明文 |
| 064 | 诊断聚合的数据来源与脱敏规则 | 不泄露密钥/凭证 |
| 066 | 并发压测脚本与无障碍核查表 | 可读性需人工/现场确认（CT20） |
| 067 | provenance 审查与许可登记表模板 | 属流程性证据（CT21），非功能码 |

## 六、风险、外部依赖与边界

1. **无外部硬依赖阻塞 B 类**：外部输入清单 E1（新闻媒体）、E2（AR 位姿）、E3（TLR 契约）、E5（iPad 签名）均只阻塞 A 类；B 类仅 E6-1/E6-3 两条软政策，以"可配置 + 保守默认/待签认"兜底。
2. **PDF 导出依赖**：venv 现无 reportlab/fpdf。气隙环境需离线 wheel 预装；预装前 CMS-058 先交付 **CSV + 打印优化 HTML**（合同允许 "PDF and/or CSV"），不阻塞。
3. **测试形态**：沿用现有独立编号脚本风格（`11_`~`50_`），离线 service 测试不依赖开服；HTTP 测试针对本地 5001 端口。每批次必须新增对应测试，不允许只打勾。
4. **不可破坏边界**：仅改 `gateway/cms_v2/`；`gateway/cms/` 与 `tlr_gateway.py` 零改动；默认只新增向后兼容适配，不改既有四类网关事件（1D.5）；气隙，无外部 API/CDN。
5. **分值规则**：现有精确分值在 Dreemar 书面确认前 1:1 保留，仅迁移到可编辑规则表（CMS-046/E6-3），不擅自改数值。
6. **合同状态**：PDF 页眉为 Rev.4 "NOT YET SIGNED"，按现基线开发；若签署版改动，走书面范围变更。

## 七、验收与可追溯纪律（合同 1D.6）

- 每个 CMS-ID 至少映射一个 CT 用例（见各表 CT 列），交付时提供"需求→代码路径→测试→结果（Pass/Fail/Blocked/NA）"登记，客观证据为准。
- mock 输入必须显式标注 mock/live，不得以模拟器结果冒充实测（1D.5）。
- B 类全部可在无 Unity、无 TLR、无公网环境下完成开发与自测；真机/iPad/现场项留待 A 类与 CT24。
- 全部源码、测试、部署脚本须能在干净机器、无个人凭证下独立安装运行（CT23）。

## 八、条目计数核对

| 批次 | CMS-ID | 数量 |
|---|---|---|
| 批次1 账号安全 | 001-006 | 6 |
| 批次2 会话生命周期 | 007-015 | 9 |
| 批次3 红蓝/Rogue | 016,020,021,022,023,024,026,033,034,035 | 10 |
| 批次4 教师/通信 | 027,028,030,031,032,037,038,039,040,041 | 10 |
| 批次5 计分/实时/报告 | 046,047,048,049,050,055,056,057,058,059 | 10 |
| 批次6 系统管理 | 060,061,062,063,064,065,066,067,068 | 9 |
| **合计** | | **54** |

> 本计划仅覆盖 B 类 54 项；A 类 17 项（017/018/019/025/029/036/042/043/044/045/051/052/053/054/069/070/071）另立《CMS_A类功能开发计划》。

---

## 八之补、评审缺口补强登记（2026-11-28）

外部代码评审指出的实现/证据不足已按以下方式补齐；均只在 `gateway/cms_v2/` 内实现，未改旧 `gateway/cms/` 与 `gateway/tlr_gateway.py`。

| CMS-ID | 已补齐的实现 | 可重复证据与验收边界 |
|---|---|---|
| 011 | `difficulty_profiles` 三档独立行，教师可编辑；新会话、严重度、被动 tick 实际读取数据库，非法参数拒绝，修改留审计 | `19_difficulty_profiles.py`、`52_gap_remediation.py`；教师“Teaching Tools”三档表单 |
| 046/047 | 逐攻防动作规则实时生效；状态、事件、实际增减分在 `BEGIN IMMEDIATE` 事务中同时入账；提示、教师调整、Rogue、tick 统一账本；逐事件 0–100 钳制确定性重放；reset 新纪元 | `37_editable_score_rules.py`、`52_gap_remediation.py`、`54_concurrent_mixed_writes.py`；复算保留旧账本且不改写实时状态 |
| 063 | Windows CNG AES-256-GCM 认证加密，独立本地密钥文件/环境密钥，历史明文启动升级；数据库与 SQLite 在线备份均不含原文，错误密钥/篡改拒绝解密 | `46_service_config.py`、`52_gap_remediation.py`；另以独立 `cryptography` AESGCM 与 Windows CNG 双向互操作验证。保护边界为“仅数据库泄露”；部署目录和密钥 ACL 仍须现场配置 |
| 064 | 仅真实 HTTP 成功推进最后成功消息时间；失败写可恢复错误；恢复保留历史并写解决时间；页面展示未解决告警与错误历史 | `47_diagnostics_view.py`、`52_gap_remediation.py`；本机 TLR HTTP 16/16 冒烟通过，学校真机联机仍按外部依赖验收 |
| 066 | 10 学生+3 教职工真实 HTTP/Socket.IO 隔离身份、私聊隔离、实时同步、重连；13 身份并发混合写入；全站跳转主内容、导航/公告 live region、清晰焦点、对比度和表单名称 | `48_concurrency_a11y.py`、`54_concurrent_mixed_writes.py`、`browser_rehearsal_53.py`（两轮）、`55_browser_a11y.py`（真实 Chrome/axe，六页面 WCAG 2.1 A/AA 自动检查零违规）。**人工读屏、完整键盘旅程、实体 iPad 与学校现场仍为现场待验，不以 axe 自动检查冒充完整合规证明** |

隔离测试数据库迁移版本已推进至 v11：新增 m009 难度/诊断元数据、m010 原子计分账本/计分纪元、m011 完整动作规则。本轮 `11–54` 的 41 个隔离功能回归脚本、13 身份并发混合写入、两轮 13 身份网络演练及六页面真实 Chrome 自动检查通过。早期 `01–10` 支持 `CMS_TEST_BASE` 指向隔离实例；点位服务测试也改为临时数据库。早期脚本原有失败仍打印 PASS/退出码恒 0 等问题已修正，非确定性 ARI 建议只记录，不冒充实测失败。`06_readme_12step_regression.py` 在本机真实 TLR HTTP 网关下通过 16/16（属本机 HTTP mock/集成冒烟，非学校真机 CT24）。

## 九、交付可追溯登记（合同 1D.6，需求→代码→测试→结果）

> 以下为初版交付登记；上述“评审缺口补强登记”及其实际测试结果为最新证据。运行环境：Python 3.11 + Flask + SQLite + 本地 Socket.IO，无 CDN/公有云依赖。模拟结果不能代替真实 Unity/TLR、人工无障碍或学校现场验收。

| CMS-ID | 代码路径 | 测试脚本 | 结果 |
|---|---|---|---|
| 001 会话到期 | `app.py` `_session_expired`/`validate_session`；`app_config` | `13_accounts_security.py` | Pass |
| 002 越权审计 | `app.py` `role_required`(result=denied) | `13_accounts_security.py` | Pass |
| 003 停用/编辑/改角色 | `app.py` `/api/users/<id>/disable|profile|role`；`database.py` | `13_accounts_security.py` | Pass |
| 004 改密旧凭证失效 | `database.py` `set_password`(轮换 token) | `13_accounts_security.py` | Pass |
| 005 保留/删除 | `app.py` `/api/admin/retention`；`database.py` `delete_training_records` | `36_message_history_retention.py` | Pass |
| 006 五角色仪表盘 | `app.py` 五套路由/模板 | `02_render_all_roles.py` | Pass |
| 007 会话扩展字段 | `migrations.py` m002；`app.py` `/api/sessions` | `15_session_creation_fields.py` | Pass |
| 008/012/013 状态机/复位 | `session_state.py`；`app.py` `/status`/`/reset` | `16_state_machine_transitions.py`、`20_reset_keep_audit.py` | Pass |
| 009 等候室守卫 | `app.py` `_guard_lobby` | `17_waiting_lobby_guard.py` | Pass |
| 010 改派同步 | `app.py` `/assign` + Socket `team_reassigned` | `18_team_reallocation_sync.py`、`33` | Pass |
| 011 难度 profile | `difficulty_profiles`；`session_state.py`；`app.py` `/difficulty_profiles` | `19_difficulty_profiles.py`、`52_gap_remediation.py` | Pass（三档独立编辑与实际应用） |
| 014 场景参数/5 点位 | `session_state.py` `validate_session_extensions`；`AR_SITE_IDS` | `21_scenario_parameters.py` | Pass |
| 015 会话模板 | `database.py` `session_templates`；`app.py` `/api/templates` | `22_session_templates.py` | Pass |
| 016 任务简报 | `database.py` `mission_briefings`；`app.py` `/briefing` | `23_red_briefing.py` | Pass |
| 020/021 攻击目录/进度 | `app.py` `RED_ATTACKS`/`perform_attack` | `24_simulated_attack_catalogue.py` | Pass |
| 022 10 点位视图 | `database.py` `site_health_overview` | `25_blue_infra_view.py` | Pass |
| 023/024/026 防守/补丁时长 | `app.py` `BLUE_DEFENCES`/`patch_window_seconds`；m006 | `26_defence_catalogue.py` | Pass |
| 033 Rogue 治理 | `app.py` `role_required`；审计 | `27_rogue_governance.py` | Pass |
| 034 并发症/可用性 | `app.py` `COMPLICATIONS`/`api_complication`；m007 | `28_rogue_complications.py` | Pass |
| 035 定时指令 | `database.py` `scheduled_instructions`；`process_due_instructions` | `29_rogue_scheduled_audit.py` | Pass |
| 027/028/030 监督/总览/提示 | `app.py` `/oversight`/`/battle_overview`；`api_hint` 计数 | `30_oversight_presence.py` | Pass |
| 031 事故批注 | `database.py` `annotate_event`；`app.py` `/annotation` | `31_annotation_audit.py` | Pass |
| 032/040 公告字段/自动广播 | `database.py` `bulletin_fields`；`app.py` `evaluate_countdown_warning` | `32_bulletin_editing.py`、`35_global_notices.py` | Pass |
| 037/038 频道隔离 | `app.py` `on_join`(leave 旧房间)/`on_chat`；m008 | `33_chat_channel_isolation.py` | Pass |
| 039 个人私聊 | `database.py` `direct_messages`；`app.py` `/direct_message` | `34_direct_message.py` | Pass |
| 041 通信历史/保留 | `database.py` `chat_history`；`app.py` `/chat_history` | `36_message_history_retention.py` | Pass |
| 046/047 规则表/复算/tick | `scoring_service.py`；`score_ledger`；逐动作规则；`app.py` `/score_rules`/`/recompute_scores` | `37_editable_score_rules.py`、`52_gap_remediation.py`、`54_concurrent_mixed_writes.py` | Pass（含全事件账本、原子并发与复位纪元） |
| 048/049 终局/分数标签 | `app.py` `end_session`(蓝胜公告)；`reporting.py` SCORE_LABEL | `38_win_breach_outcome.py` | Pass |
| 050 实时同步 | `app.py` Socket emit_* | `39_realtime_sync.py`、`03_socketio_events.py` | Pass |
| 055 五段计时 | `five_stage.py`；`app.py` `/five_stage` | `40_five_stage_timer.py` | Pass |
| 056/057/059 报告内容/时间线/建议 | `reporting.py` `build_report`/`_response_times` | `41_report_content.py` | Pass |
| 058 CSV/打印导出 | `reporting.py` `report_to_csv`/`report_to_html`；`app.py` `/export.*` | `42_report_export.py` | Pass（CSV+打印HTML，reportlab 未装按合同走 CSV/HTML 兜底） |
| 060 气隙自托管 | 全栈；本地 socket.io 资产 | `43_airgap_startup.py` | Pass |
| 061 备份/恢复 | `system_service.py`；`app.py` `/admin/backup|restore` | `44_backup_restore.py` | Pass |
| 062 不可篡改审计 | `database.py` `write_audit`/`verify_audit_chain`；`app.py` `/audit/*` | `45_immutable_audit.py` | Pass |
| 063 统一配置 | `secret_store.py`；`app.py` `/admin/config`；`database.py` `app_config` | `46_service_config.py`、`52_gap_remediation.py` + 独立 AES-GCM 互操作 | Pass（Windows CNG 认证密文；密钥 ACL 部署待验） |
| 064 诊断视图 | `system_service.py` `diagnostics`；`gateway_client.py`；`system_errors` | `47_diagnostics_view.py`、`52_gap_remediation.py` | Pass（真实成功时间与恢复错误、本机 TLR HTTP 冒烟；学校真机联机待验） |
| 065 操作手册 | `docs/CMS_v2操作员手册.md` | 文档评审 | Pass |
| 066 并发/无障碍 | 10 学生+3 教职工真实 HTTP/Socket.IO；原子账本；全站无障碍样式与语义 | `48_concurrency_a11y.py`、`54_concurrent_mixed_writes.py`、`browser_rehearsal_53.py`、`55_browser_a11y.py` | Pass（本机并发、两轮同步、六页 axe）；人工读屏/实体 iPad/现场验收待验(CT20) |
| 067 原创性/许可 | `docs/CMS_原创性与第三方许可登记.md` | `49_provenance_licence.py` | Pass |
| 068 ARI 占位 | `system_service.py` `AriAdapterPlaceholder`；`docs/CMS_ARI未来接口占位说明.md` | `50_ari_placeholder.py` | Pass（无 live ARI，占位+文档） |

### 迁移版本登记
版本化迁移已推进至 **v11**（`migrations._STEPS`）：m001 地基表 → m002 审计/加列 → m003 默认配置 → m004 默认计分规则 → m005 凭证令牌 → m006 会话补丁覆盖 → m007 目标可用性 → m008 私聊频道重建 → m009 难度/诊断元数据 → m010 原子计分账本 → m011 完整动作规则。全新库与旧库升级路径由 `11/12` 及本轮 `52` 测试覆盖；启动时自动执行，不需要提交开发数据库。

### 说明
- 所有 mock 输入（10 点位健康、canonical 事件、并发症）均显式标注 `origin=mock`，未冒充实测（1D.5）。
- CMS-058 因气隙环境无 reportlab，按合同 "PDF and/or CSV" 交付 CSV + 打印优化 HTML 兜底；如需原生 PDF，离线预装 reportlab 后可平滑扩展。
- A 类 17 项（Unity/TLR 联动）不在本次范围，另立计划。
- **2026-11-28 A 类后续证据**：权威状态/适配器/恢复与 TV1 服务已完成 CMS 侧专项测试 `56–58` 及 `simulator_replay.py`，逐条可追溯结果见 `docs/交接_A类功能开发现状与实施计划.md` 第十一节与 `docs/CMS_合同范围基线与需求跟踪矩阵.md` 的 A 类增补。Unity DemoScene 接入与真实 TLR/iPad/学校现场仍为待验边界，不能据 B 类全绿推定 A 类端到端完成。
