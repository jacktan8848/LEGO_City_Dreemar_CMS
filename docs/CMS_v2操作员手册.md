# CMS v2 操作员手册（CMS-065 → CT23）

> 本手册面向现场操作员，覆盖 `gateway/cms_v2/` 的完整操作流程：登录与账号 → 会话生命周期 → 红蓝/Rogue 演练 → 教师监督与通信 → 报告导出 → 备份恢复与诊断。所有操作均在气隙环境（本机 + 局域网）内完成，无云依赖。

## 0. 启动与前置检查

1. 安装依赖：`pip install -r requirements.txt`（气隙环境用离线 wheel）。
2. 初始化数据库：`python database.py`（首次自动播种 admin 账号与 ARI 系统账号）。
3. 启动服务：`python app.py`（默认端口见配置；TTL 网关 `:8080` 可选，气隙下未启动网关时玩法照常，仅 AR 特效跳过并提示）。
4. 前置自检：`python preflight.py`（依赖、本地 socket.io 资产、端口、磁盘、数据库）。

## 1. 登录与账号（CMS-001~006）

- 登录：`/login`。会话有绝对有效期与空闲超时（`app_config` 的 `session_lifetime_minutes` / `idle_timeout_minutes`），到期自动跳回登录。
- 角色：`dreemar_admin`（系统管理员）、`teacher`（教师）、`red_team`/`blue_team`（学生）、`rogue_admin`（情景控制）。各角色进入不同仪表盘。
- 账号管理（管理员/教师）：创建、停用/启用、编辑显示名、调整角色、重置密码。改密后旧会话立即失效。
- 自助改密：`/account`。
- 数据保留（管理员）：`/api/admin/retention` 按保留期清理训练记录（保留账号与审计）。

## 2. 会话生命周期（CMS-007~015）

- 创建：`/api/sessions`，可填班级标识、场景类型、计划红/蓝人数、到期规则（`end`/`freeze`/`continue`）、攻击频率/强度/突发条件、难度。
- 状态机：`waiting → active ⇄ paused → ended`，非法转换返回 409 并留 denied 审计。等候室（非 active）禁止一切玩法动作。
- 复位：`/api/sessions/<id>/reset` 清运行态、回 waiting，保留历史与审计。
- 改派：`/api/sessions/<id>/assign` 会中换队，Socket 强制刷新房间与聊天范围。
- 模板：`/api/templates` 保存/复用会话配置（不含学生身份），从模板建会话生成新身份。

## 3. 红队 / 蓝队 / Rogue（CMS-016,020-024,026,033-035）

- 红队：结构化任务简报（目标/扇区/阶段/约束/工具/进度）、11 种模拟攻击目录（含过载/流量/数据窃取/提权等），逐次尝试有结果与进度反馈。
- 蓝队：双场景 10 点位基础设施健康视图、10 项防守目录、可配置补丁时长（默认 30s，可被会话覆盖）。
- Rogue（独立授权，防提权，教师可监督）：严重度升降、安全强度、分数微调、并发症注入（风暴/断电/断网/交通/紧急，持久化目标可用性）、定时指令（按队伍/全局到期投递）。

## 4. 教师监督与通信（CMS-027,028,030-032,037-041）

- 监督：`/api/sessions/<id>/oversight` 逐人队伍/在线状态/最近活动/掉线；`/api/sessions/<id>/battle_overview` 战斗总览。
- 提示：带预算与已用计数回显。
- 事故批注：`/api/events/<id>/annotation`，写审计、可在报告复盘读取。
- 公告字段：`/api/bulletin_fields` 维护约定新闻标题（不改源码），`broadcast=true` 自动进全局频道。
- 通信：红/蓝私有频道服务端隔离（换队自动撤旧房间）、个人级私聊（教师↔学生）、全局公告与倒计时预警、通信历史按角色授权查询。

## 5. 报告与导出（CMS-046~050,055-059）

- 难度配置：教师或管理员进入 **Teaching Tools → Difficulty Profiles**，分别编辑 Easy/Medium/Hard，保存后立即持久化并写审计；新会话按对应档位读取参数。非法/缺项输入会被服务端拒绝。
- 计分规则：管理员进入 **Teaching Tools → Score Rules**，可按动作搜索、启停、调整分值和冷却。教师只读。`/api/sessions/<id>/recompute_scores` 对账本逐事件确定性复算（含提示、教师调整、Rogue、被动 tick；不依赖时间/随机），报告页也可触发复算。reset 开始新计分纪元，旧账本仍保留。
- 终局：红破百判红胜并发全局公告；红未破百结束判蓝胜并补发胜态公告。
- 报告：`/report/<id>` 页面 + `/api/sessions/<id>/report_data` 数据。含响应时间、完整成败判定、10 点位健康、canonical 时间线（level/override/error/origin）、参与度与规则式建议。
- 导出：`/report/<id>/export.csv`（UTF-8 BOM，Excel 兼容）、`/report/<id>/export.html`（打印优化，浏览器"打印为 PDF"）。分数统一标注 "CMS learning score"，区别于 TLR 平台成绩。
- 五段计时（可选，默认关闭）：`/api/sessions/<id>/five_stage` 开关，按进度升档，不覆盖蓝方有效清除。

## 5A. 权威事故与 TV1 新闻控制（CMS-029/036/042/043/044/051~054）

- 教师/管理员进入 **Teaching Tools → Incident Authority Control**，选择 POWER/WATER、Level 0–5，并填写接管原因。`Set level` 为显式教师接管，`Clear + lock` 清除并锁定场景，`Pause` 暂停，`Release override` 明确释放锁；普通会话复位仍用 `Reset session`，它创建新 epoch 且不删除历史/审计。
- 锁内 Rogue/红方/普通 TLR 输入被拒绝，HTTP 409 的 `outcome=rejected_lock`，**不会进入待重放攻击队列**。释放后保持安全等级，不复活锁内攻击。学生无事故覆盖权限。
- 同一页的 **TV1 News Broadcast Queue** 提供 P1–P5/W1–W5 映射、手动优先播放、停止和重播。POWER/WATER 的全局 Level N 分别映射 Pn.mp4/Wn.mp4（例如 WATER L3 映射 W3.mp4）；P1/W1 等累积特效由权威快照独立驱动，不为每个累积点位重复播新闻。
- Unity 尚未接入时，这些控件只证明 CMS 权威状态与队列，不代表现场 VFX/视频已显示。TV1 是单一新闻输出频道，不是第 11 个事故点位；视频与 VFX 的 Unity 并行呈现待 Unity 工程同步后完成。
- **Unity/TLR Recovery & Diagnostics** 提供完整快照、设备版本确认、待发出箱与重试。`sent/acknowledged` 不自动等于 VFX 或新闻已实际呈现；新闻另有 `presented/completed` 设备确认，严禁在 UI 或报告中混为现场验收。

## 6. 系统管理（CMS-060~068）

- 备份：`/api/admin/backup` 在线一致备份到 `backups/`；`/api/admin/backups` 列出。
- 恢复：`/api/admin/restore`（校验完整性 + 保留恢复前快照 + 防路径穿越），仅管理员。
- 审计：`/api/admin/audit/verify` 校验不可篡改哈希链；`/api/admin/audit/export` 导出 CSV。
- 配置：**System Operations → Service Configuration** 统一服务配置。密项以 Windows CNG AES-256-GCM 认证加密存储，网页不回显明文；密钥独立于数据库和备份。部署时优先用 `CMS_CONFIG_KEY_FILE` 指定受限 ACL 密钥文件（或 `CMS_CONFIG_KEY` 提供 Base64 编码的 32 字节密钥），生产设置 `CMS_STRICT_CONFIG_KEY=1` 禁止开发回退；不得将数据库与密钥一起交付。数据库泄露保护不等于整台主机泄露保护，部署目录和密钥文件 ACL 仍须限制。
- 诊断：**System Operations → Diagnostics** 聚合网关状态、最后真实成功消息时间、数据库完整性、审计链、版本和可恢复错误历史（脱敏）。网关失败记录未解决错误，恢复后保留历史并记录解决时间。
- ARI 占位：`/api/admin/ari/contract`、`/api/admin/ari/suggest`（无 live ARI，见《CMS_ARI未来接口占位说明》）。

## 7. 测试与可追溯

- 浏览器验收依赖按 `requirements.txt` 中注释离线安装（`axe-playwright-python` 与独立互操作用 `cryptography`），并准备 Chromium；这些测试依赖不进入 CMS 基本运行链路。
- 测试脚本位于 `gateway/cms_v2/tests/`（核心离线编号 11–52；浏览器演练 53、并发 54、无障碍 55；A 类权威/适配器/新闻专项 56–58）。离线脚本不依赖 Unity、网关或公网；早期在线脚本 01–06/08 需启动隔离服务，06 还需本机 TLR HTTP 网关。运行隔离服务：`$env:CMS_REGRESSION_PORT='5057'; py -3.11 tests/run_isolated_server.py`，另一终端用 `$env:CMS_TEST_BASE='http://127.0.0.1:5057'` 执行在线脚本；隔离数据库不会覆盖开发数据，08 的审计核查也改走该隔离服务的授权导出接口。
- 本轮 `56_authoritative_state.py`、`57_adapter_recovery.py`、`58_controls_news.py` 均返回零失败；`py -3.11 -B simulator_replay.py` 在干净临时 SQLite 中完成 20 项检查并输出 `passed=true`，其 `liveVerified=false` 必须保留。全量隔离回归已按服务类型分别执行；未在本轮重复运行需额外网关的 06、需真实 Chrome/axe 的 55，以及实体 Unity/iPad/真实 TLR 验收。
- 需求→代码→测试→结果的登记见《CMS_合同范围基线与需求跟踪矩阵》与本计划文档。
