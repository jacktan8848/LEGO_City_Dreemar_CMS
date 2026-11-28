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

- 计分规则：管理员可在 `/api/score_rules` 查看/调整规则表；`/api/sessions/<id>/recompute_scores` 对给定事件序列确定性复算（不依赖时间/随机）。
- 终局：红破百判红胜并发全局公告；红未破百结束判蓝胜并补发胜态公告。
- 报告：`/report/<id>` 页面 + `/api/sessions/<id>/report_data` 数据。含响应时间、完整成败判定、10 点位健康、canonical 时间线（level/override/error/origin）、参与度与规则式建议。
- 导出：`/report/<id>/export.csv`（UTF-8 BOM，Excel 兼容）、`/report/<id>/export.html`（打印优化，浏览器"打印为 PDF"）。分数统一标注 "CMS learning score"，区别于 TLR 平台成绩。
- 五段计时（可选，默认关闭）：`/api/sessions/<id>/five_stage` 开关，按进度升档，不覆盖蓝方有效清除。

## 6. 系统管理（CMS-060~068）

- 备份：`/api/admin/backup` 在线一致备份到 `backups/`；`/api/admin/backups` 列出。
- 恢复：`/api/admin/restore`（校验完整性 + 保留恢复前快照 + 防路径穿越），仅管理员。
- 审计：`/api/admin/audit/verify` 校验不可篡改哈希链；`/api/admin/audit/export` 导出 CSV。
- 配置：`/api/admin/config` 统一服务配置（密钥密存、脱敏回显、写审计）。
- 诊断：`/api/admin/diagnostics` 聚合网关状态/数据库完整性/审计链/版本/计数（脱敏）。
- ARI 占位：`/api/admin/ari/contract`、`/api/admin/ari/suggest`（无 live ARI，见《CMS_ARI未来接口占位说明》）。

## 7. 测试与可追溯

- 离线测试脚本位于 `gateway/cms_v2/tests/`（编号 01–50），每批次对应独立脚本，全部可在无 Unity、无网关、无公网环境运行。
- 需求→代码→测试→结果的登记见《CMS_合同范围基线与需求跟踪矩阵》与本计划文档。
