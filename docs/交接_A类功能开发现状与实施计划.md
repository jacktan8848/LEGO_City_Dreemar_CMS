# 交接说明：CMS A 类功能开发现状与实施计划

> **用途**：供新会话直接接手合同 A 类 17 项的 Unity / TLR 联动开发。新会话开头可引用本文件，并要求先复核本文列出的最新源码，再开始实现。
>
> **核查时间**：2026-11-28（21:18 前）。本文是源码实证盘点与实施建议，不是合同验收通过证明。
>
> **A 类范围**：`CMS-017/018/019/025/029/036/042/043/044/045/051/052/053/054/069/070/071`，共 17 项。
>
> **当前结论**：CMS B 类与 Unity 分级资源已有较强基础，但 A 类尚没有一项可据此直接认定为合同端到端完成。核心工作是把 CMS 的权威场景状态、适配器与 Unity 新 DemoScene 接成同一条闭环。

---

## 一、开工前必须遵守的范围和边界

1. **唯一范围来源**：`docs/确认合同.pdf`，重点为附件 1C、1D.1–1D.6、3A 的 CT04–CT17。辅助基线见 `docs/CMS_合同范围基线与需求跟踪矩阵.md`。
2. **B 类范围记录**：`docs/CMS_B类功能开发计划.md`。其中“评审缺口补强登记”是最新状态，早于该节的 v8 测试描述是历史记录。
3. **不得修改**：`gateway/cms/`、`gateway/tlr_gateway.py` 只读零改动。CMS 新工作仅在 `gateway/cms_v2/` 中进行。
4. **协议边界**：默认新增向后兼容适配器，不改变现有四类网关事件，不重设计网关；如确需协议重设计，必须先取得书面变更授权。
5. **气隙**：无 CDN、无公有云、无外部在线 API；SQLite + Flask + 本地 Socket.IO；新闻、视频和前端依赖全部本地化。
6. **计分与 B 类回归**：既有精确分值规则未经合同条目要求不得擅改。A 类重构不得破坏 B 类现有账号、会话、聊天、原子计分账本、报告、审计、诊断与权限行为。
7. **原创性**：合同要求新 CMS / Unity 源码独立原创，不能以“包内已有旧供应商代码”为完成依据。已有资源可复用前须完成来源/许可登记；本轮仅核查结构，没有判定 provenance 合规。
8. **范围排除**：不做 live ARI/LLM、AI 审批、六维教育量规、跨班排名、班级实体/无密码入班、八屏信息架构、多租户、SSO/MFA 等 Brief 独有内容。
9. **证据纪律**：每个 CMS-ID 对应至少一个 CT；用“需求 → 代码 → 测试 → Pass/Fail/Blocked/NA”登记。mock/live 必须明示，模拟器结果不能冒充真实 TLR 或实体 iPad 验收。

---

## 二、当前版本与工作树提醒

| 项目 | 核查到的新提交 | 说明 |
|---|---|---|
| CMS 根仓库 | `34b211c`（2026-11-28 18:56，`fix b class all issues`） | 18:56 有另一会话补强 B 类，优先于先前 `827e7bc` 的核查结论 |
| Unity 独立仓库 | `697ad98`（2026-11-26 15:47，观察者模式微调） | 核查时工作树干净；Unity 有自己的 Git 仓库 |
| 未提交内容 | CMS 根目录下若干 docs 修改及 `docs/验收结果.png`，非本盘点会话所作 | 不要覆盖、清理或提交他人未提交改动 |

**建议新会话先执行**：`git status --short`、`git pull`（确认用户当前终端操作完成后）、阅读最新 B 类补强文档；随后按本文给出的路径复核源码。若源码与本文冲突，以当前源码和合同为准并更新本文。

---

## 三、CMS B 类现状：可复用，但不能直接当 A 类完成

### 3.1 已有网页与后台能力

B 类 54 项已有实际 UI 入口，不再只是 API。主要包括：

- 管理员操作台：备份/恢复、诊断、配置、审计校验与导出、ARI 占位；
- 教师工具：监督、战斗总览、五段计时、公告字段、计分规则、定时指令；
- 红蓝工作台：结构化简报、队伍/全局聊天、个人私聊、动作目录；
- 会话：状态机、模板、难度配置、参与者管理；
- 报告：数据展示、CSV/打印 HTML 导出、复算、批注；
- 后续补强：三档难度实际生效、全事件原子计分账本、AES-GCM 密项静态加密、真实网关诊断、13 身份并发和浏览器无障碍自动检查。

相关文件：`gateway/cms_v2/app.py`、`database.py`、`migrations.py`、`scoring_service.py`、`system_service.py`、`reporting.py`、`templates/`、`static/app.js`。

### 3.2 B 类测试最新状态（不要沿用旧 v8 说法）

- 当前数据库迁移已到 **v11**，新增难度/诊断记录、原子计分账本和完整动作规则。
- 最新 B 类文档称：`11–54` 的 41 个隔离功能回归、13 身份并发混合写入、两轮网络演练、六页面真实 Chrome/axe 自动检查通过。
- `06_readme_12step_regression.py` 有本机 HTTP 网关 16/16 冒烟记录，但这不等于学校真机 CT24 或真实 TLR 认证验收。
- 本盘点会话曾在 **较早 B 类版本**单独执行 `11_foundation_migration.py`、`51_feature_ui_entrypoints.py` 并均通过；一次批量采集因 Windows 控制台 GBK 解码异常不能作为整批验收证据。后来其他会话已修复早期脚本错误码/编码等问题，最新结果以新会话在最新提交上的复核为准。
- 运行脚本时建议设置 UTF-8，并检查输出中的实际 FAIL 与退出码，不能只看进程返回 0。PowerShell 示例：`$env:PYTHONIOENCODING='utf-8'` 后用项目 venv 执行测试。

### 3.3 与 A 类有关、但仍是 mock/地基的 CMS 能力

- `incident_events` 已有 canonical 字段与 `event_id` 唯一约束；`record_incident_event()` 可拒绝重复插入。
- 但正常攻击/防守主路径仍未调用它，当前主要消费者是 B 类测试、报告及 mock 点位展示。
- `database.site_health_overview()` 仍是按事件写入顺序“后写覆盖”的简单推导，缺少版本、优先级、陈旧事件保护、教师锁、有效防守锁和并发事务语义。
- 教师页虽显示 10 点位卡片，红蓝页仍主要只有 Power/Water 两张总卡；`scenario_state` 仍以全局 `severity` / `power_status` / `water_status` 为主。
- `five_stage.py` 主要是 B 类威胁水位计算，尚未成为遵守 A 类优先级的真实事件生产者；`022/028/055/057` 后续应统一消费权威场景状态，不要另建第二套状态模型。
- `gateway_client.py` 以简单 HTTP 出站调用为主；网关可达性诊断已有，但尚不是完整的入站授权适配器、持久发件箱或恢复对账。

---

## 四、Unity 真实现状：资源完整，新场景与 CMS 尚未接通

### 4.1 已具备、不要重复制作或索取

- `UnityProject/Assets/LEGO_L5_Export/Prefabs/` 已有 **P1–P5、W1–W5 各 L1–L5，共 50 个预制体**。
- `L5Catalog.asset`、`L5LevelCatalog.asset`、`l5_manifest.json` 均已有 50 个点位等级条目，包括 W3、W5。
- 旧文档“只有 8 个点位”“W3/W5 缺资源或 manifest 登记”“仅 L5 预制体”等均已过时。
- `LEGOTimelineLevelController.cs` 有 Exclusive/Cumulative 播放模式；但 A 类仍需在场景级统一落实合同 1D.2 的激活规则，不能只凭枚举名称判定合规。
- 当前 Unity：`6000.3.11f1`；目标为 AR Foundation / ARKit、iOS。

### 4.2 新 DemoScene 的本地界面与资源基础

主要文件：

- `Assets/Demo/LegoCityDemo/DemoEffectController.cs`：主界面、扫描、Edit/Show/Observe、保存/导出/导入；
- `L5EffectManager.cs`：点位/等级打开、状态缓存、可见性、位姿与锚点；
- `L5ShowController.cs`：多点位展示，各自 timeline 并行；
- `L5ObserverController.cs`：导入位姿重现与观察模式微调；
- `L5Catalog.cs`：按 pointId + level 查找；
- `Tests/L5AllLevelsTests.cs`、`L5ShowLevelTests.cs`、`L5VisibleStateTests.cs` 等：全点位等级与显示/播放测试。

**限制**：`L5EffectManager.Open()` 主要面向“当前一个点位/等级”的编辑流程，不是 CMS 驱动的 10 点位持续权威状态。现有 Unity 测试也不等于 CMS 联动、双 iPad、真实锚点或 1D.2 全矩阵已通过；本次未实际运行 Unity Test Runner。

### 4.3 两条互不相通的链路（A 类首要架构事实）

| 链路 | 已有能力 | 缺口 |
|---|---|---|
| `Assets/Scenes/SampleScene.unity` | `EventListener.cs`、`AREffectController.cs`、`TVAnnouncerUI.cs`；轮询网关 `/status`；通用特效和文字公告 | 仅四类事件和 LOW–CRITICAL，没有点位/Level 权威状态 |
| `Assets/Demo/LegoCityDemo/Scenes/DemoScene.unity` | 50 个分级资源、校准、Edit/Show/Observe、位姿导入导出 | 没有 CMS 事件监听和状态同步 |

两个场景均在 `EditorBuildSettings.asset` 中启用。**A 类应在 DemoScene 建立单一、可测试的运行时呈现器**，而不是继续扩展旧 `AREffectController` 作为第二套玩法状态。最终使用哪个构建场景、如何保留编辑器工具，要在实现前明确。

### 4.4 旧 EventListener 的真实限制

`Assets/TextMesh Pro/scripts/EventListener.cs`：

- 仅识别 `POWER_STATION_ATTACK / WATER_ATTACK / CLEAR_ALL / ANNOUNCEMENT`；
- 数据结构只有 eventId/type/severity/source/ts/geo/meta，无 session、scenario level、action、版本等；
- 以单事件 severity 做简单优先级，不符合教师锁 > 会话控制 > 防守/TLR OFF > 普通红方 > 建议类；
- `GetCurrentEventType()` 返回 lastEventId 而非 type，节流判断存在缺陷；
- 仅记忆单个 lastEventId，无每点位状态、断线快照、重放对账、过期事件保护；
- 编辑器默认禁用轮询，Trainer 手动触发可演示，但不能算 CMS 联动验收。

### 4.5 新闻、校准、操作员保护

- 新闻样片仅 `Assets/StreamingAssets/LEGO_P1_NEWS.mp4`；另一个 `DemoTechtropolis.mp4` 是演示视频，不应算作第二条新闻。
- `ScreenVideoButton.cs` 固定播放 P1 样片，显示在屏幕中间的 UI overlay，**不是 TV1 固定 AR 点位**。
- `TVAnnouncerUI.cs` 支持标题、字幕、滚动文字、对比度和 reduced motion，但没有媒体队列、内容 ID 映射、重播/停止、碰撞仲裁。
- 已有校准/编辑界面与编辑器诊断工具，但缺统一的运行诊断屏：相机注册、活动场景、事件源、tracker、网关/CMS 状态、版本与脱敏错误。
- `UiLockController.cs` 使用源码固定密码，注释已明确只是防误触；不得把它当成安全操作员认证。新诊断入口应采用受保护的本地操作员模式，不向学生 Web 登录页暴露。

---

## 五、A 类 17 项逐项现状与剩余工作

| CMS-ID | 可复用基础 | 剩余合同工作 | 主要 CT |
|---|---|---|---|
| 017 Power 控制 | P1–P5 五级预制体、基础 power API | 全局 Level 1–5；P1…PN 累积呈现；旧点位强度随全局级别增长；CMS/适配器/Unity/教师同步 | CT04 |
| 018 Water 控制 | W1–W5 五级预制体、基础 water API | 同上，独立水场景 | CT05 |
| 019 双场景隔离 | `multi_attack` 雏形、两种 UI 状态 | 每会话水电独立 Level、版本和清除；新闻不串台；两个场景可各自升级/降级 | CT06 |
| 025 降级与清除 | 基础防守目录、emergency clear | 可配置 L4→L2、L0 策略；防守成功驱动同一点位状态；阻止迟到红事件复活 | CT07/13 |
| 029 教师事故接管 | 教师页面、会话控制、审计 | 选 P/W、升降级、暂停、复位/清除、显式释放；override 原因/actor/时间；持续锁和可预测仲裁 | CT09 |
| 036 教师压过 Rogue | Rogue 权限与基础严重度动作 | 紧急清除覆盖 Rogue/红蓝/迟到 TLR；锁内拒绝或排队规则；释放后普通更新恢复 | CT09/10 |
| 042 十新闻映射 | 公告字段、文字 TV UI、P1 样片 | 5 水 5 电内容 ID、按 scenario+Level 唯一映射、自动+教师/Rogue 手动、正确标题/媒体/字幕、固定 TV1 | CT12 |
| 043 单广播队列 | 即发即弃公告 | 单队列；并发不重叠；确定性教师优先/排队规则；重播、停止、状态可见 | CT12 |
| 044 权威 AR 控制 | canonical 表、10 点位 mock 展示、分级资源 | 每会话 P/W Level 0–5；1D.2 状态矩阵；10 点位实际状态；规范化快照/增量；双 iPad 同步 | CT06/13 |
| 045 Unity 操作员诊断 | 校准 UI、编辑器诊断、界面锁 | 受保护运行诊断；相机注册、活动场景、事件源、tracker、连接/版本/脱敏错误；非学生入口 | 合同 1C，无单列 CT |
| 051 重连与重同步 | Socket.IO 自动重连基础 | 浏览器和 iPad 权威快照；场景/点位/分数/计时恢复；版本化；重连不重复攻击、不丢结果 | CT15 |
| 052 网关故障韧性 | CMS 继续运行、网关警告和诊断 | 醒目持续警告；持久发件箱/状态队列；恢复去重对账；失败不冒称 AR 已执行 | CT16 |
| 053 幂等与顺序 | event_id 唯一约束、canonical 字段 | 所有入口统一校验；非法 Level 拒绝；重复、乱序、迟到、畸形事件；事务原子性与回放去重 | CT16/17 |
| 054 权威优先级 | 会话状态机、基础权限和审计 | 教师安全锁 > 结束/暂停/到期 > 已验证 TLR OFF/批准蓝清 > 普通红方 > 建议/计时；全程留日志 | CT09/17 |
| 069 授权 TLR 适配器 | 简单出站 gateway_client | 新适配器接收/校验/鉴权/映射/日志；未授权来源拒绝；兼容旧四类事件，不修改网关 | CT16 |
| 070 本地模拟器/回放 | B 类测试和本机 HTTP 冒烟 | 独立测试工具覆盖 begin/set/decrease/clear/duplicate/disconnect/reconnect/report；干净环境可重放全部状态 | CT16（并支撑 CT04–09/17） |
| 071 TLR 安全配置 | 统一配置、密存、诊断脱敏 | 主题清单、schema、连接、认证、站点访问矩阵；mock/live 标记；源码和公开日志不含生产密钥 | CT16 |

**状态口径**：以上均可登记为“有部分地基/资产，但 A 类端到端未完成”；不要登记为 Pass。

---

## 六、推荐架构与不可混淆的规则

### 6.1 权威状态与呈现职责

建议建立单一权威场景状态服务（CMS 新模块）：

- 每 `session_id + scenario` 独立持有 Level 0–5、版本、override/防守状态；
- 红、蓝、教师、Rogue、模拟器、TLR 入站事件全部走同一校验/仲裁入口；
- 持久化权威状态、事件、必要的发件箱/同步状态，重要状态转换写审计；
- 浏览器 Socket.IO 与 Unity 快照/增量均从同一状态派生；
- Unity 只消费状态和呈现，不在本地自行裁决教师/TLR/红蓝冲突；
- B 类 `022/028/055/057` 改为读取同一权威状态，保留其已有 UI/报告入口。

### 6.2 合同 1D.2 累积矩阵（必须逐条测试）

对 Power 的 P1–P5 或 Water 的 W1–W5，在全局 Level N：

| 全局 Level | 点位 1 | 点位 2 | 点位 3 | 点位 4 | 点位 5 |
|---|---|---|---|---|---|
| 0 | Off | Off | Off | Off | Off |
| 1 | Intensity 1 | Off | Off | Off | Off |
| 2 | Intensity 2 | Intensity 1 | Off | Off | Off |
| 3 | Intensity 3 | Intensity 2 | Intensity 1 | Off | Off |
| 4 | Intensity 4 | Intensity 3 | Intensity 2 | Intensity 1 | Off |
| 5 | Intensity 5 | Intensity 4 | Intensity 3 | Intensity 2 | Intensity 1 |

- “50 个预制体”不等于已满足该矩阵；需要同时保持激活点位、升降级无重复实例、物理锚点稳定。
- `maximum simultaneous targets 1–3` 是网络挑战目标上限，**不是 AR 点位上限**；Level 5 必须允许同场景五个 AR 点位同时激活。
- 场景全局 Level 与点位本地 intensity 要分清，不要把 `P1_L5` 误认为全局 Level 5 的全部表现。

### 6.3 协议建议

- 按 1D.5 定义 CMS 侧 canonical 事件与权威快照；不得声称它们就是现有 TLR 协议。
- 真实 TLR schema 未到位时，在适配器边界做显式映射和兼容策略；旧网关继续工作。
- 使用持久版本/序列防止旧快照覆盖新状态；设计明确的事件时间、接收顺序、会话和来源验证规则。
- 所有 mock/live/manual 来源均入库并在 UI/报告中保留，模拟只证明协议等价路径。

---

## 七、建议实施批次与完成门槛

> 新会话可从批次 0/1 开工。每个批次都要同步做 UI、离线测试与 CT 证据，不只写服务接口。

### 批次 0：开工复核与基线保护

1. 确认最新提交、当前终端 pull 完成、两套仓库工作树状态；不覆盖其他会话改动。
2. 复核 B 类 `52–55`、迁移 v11 和真实 Unity 当前源码，运行相关回归并记录实际结果。
3. 写清 DemoScene 的运行模式与旧 SampleScene 的兼容边界；确定不修改旧网关的实现方案。
4. 新建 A 类测试编号可沿用现有编号递增，不复用已有 `01–55`。

### 批次 1：权威状态核心（优先 044 + 053 + 054）

- 建立正式迁移、状态/事件服务、校验、幂等、顺序/版本、优先级和 override 数据模型。
- 将全部控制入口逐步迁移到同一服务，保留原子计分账本与 B 类既有分值。
- 完成 1D.2 全矩阵、非法/重复/乱序事件、冲突优先级、锁释放的单元/服务测试。
- **门槛**：无 Unity 也能用测试证明两个场景的权威状态及所有仲裁结果确定、可持久恢复。

### 批次 2：适配器、模拟器与故障恢复（069/070/071 + 051/052 基础）

- 新授权适配器、schema/主题/站点矩阵、无生产密钥配置。
- 本地 CLI 或受控 Web 回放器，可生成已知 payload、重复/乱序/断线事件。
- 持久同步发件状态或等价机制，恢复后只呈现最新合法状态，不重复触发攻击。
- **门槛**：干净库中独立回放全部场景；网关断线时 CMS 聊天/会话继续，恢复对账可重复验证。

### 批次 3：Unity 新场景接入（017/018/019/025 + 044/051 Unity 部分）

- 在 DemoScene 增加新的状态传输/快照组件与多点位运行时呈现器，复用 L5Catalog、锚点/位姿系统，避免破坏 Edit/Show/Observe。
- 支持 P/W 独立 0–5、1D.2 累积、升降级、清除、断线快照；本地模拟源明确标注。
- 兼容旧 SampleScene 仅作适配/回归，不让两套呈现器同时控制同一事件。
- **门槛**：Unity 测试验证 50 种资源解析、矩阵、实例无重复、陈旧事件不复活；随后补 Editor/实机运行证据。

### 批次 4：教师/Rogue 控制与操作员诊断（029/036/045 + 051/052 UI）

- 教师页实际可选 P/W、升降级、暂停、清除/复位、接管原因、显式释放及当前锁状态。
- Rogue/红蓝动作在锁内按合同拒绝或排队，界面明确反馈，日志可追溯。
- Unity 受保护操作员屏展示注册、场景、事件源、tracker、连接/版本/脱敏错误。
- **门槛**：完成 CT09/15/16/17 的浏览器+适配器+Unity 状态闭环；学生端不能访问特权诊断。

### 批次 5：TV1 十条映射与单队列（042/043）

- 建立内容注册表、可编辑标题/字幕、scenario+level 到唯一内容 ID 的映射。
- 单 TV1 媒体呈现、自动与教师/Rogue 手动触发、碰撞排队/优先级、重播/停止。
- 先用明确标注的获批占位媒体/字幕打通逻辑，9 个真实成片到位后替换，不静默缩减交付。
- **门槛**：10 个内容 ID 各播放一次且内容正确，水电并发不重叠、不串台；真实媒体验收单独标记。

### 批次 6：端到端 CT 证据与现场条件

- 汇总 CT04–CT17，衔接已有 CT01–03/18–23，准备 CT24 学校现场包。
- 完成双 iPad、固定视角、10 点位位姿、相机重启/重定位、性能及断线恢复实测。
- 实测与模拟严格分列；外部缺失写 Blocked 及具体依赖，不写 Pass。

---

## 八、外部依赖：不阻塞开发，但阻塞对应 live/现场验收

| 依赖 | 当前情况 | 可先交付 |
|---|---|---|
| E1 新闻脚本/媒体/审批、TV1 物理点 | 只有 P1 新闻样片；其余 9 个成片/字幕/脚本待提供 | 10 个内容 ID、注册表、队列、标注占位媒体 |
| E2 10 点位现场位姿、TV1、双固定 iPad 视角 | 预制体/登记齐全；现场坐标未齐。CMS 已上传样例仅 P1/P2/W1，不能当 10 点位实测 | 位姿导入/注册、占位校准、模拟器 |
| E3 TLR 真实主题/schema/凭证/站点矩阵/窗口 | 尚无书面真实契约与授权测试证据 | 协议等价适配器与模拟器、安全配置框架 |
| E4 学校现场 | 学校窗口待确认 | 内部 CT 与干净环境复现包 |
| E5 iPad 签名/具体机型 | 真机签名与部署条件待落实 | 可重建 Unity 工程、开发构建与部署说明 |

详见 `docs/CMS_外部输入资料清单.md`。**E2 中“W3/W5 manifest 缺登记”需修正：当前已齐全。**

---

## 九、最容易踩的坑

1. 不要再开发 B 类已有网页，也不要依据旧交接文档重复修复 B 类早期问题。
2. 不要把旧 SampleScene 的四类事件轮询说成新 DemoScene 已完成 CMS 联动。
3. 不要只把 severity 字符串映射为 Level，或只触发 P1/W1；合同是 10 点位累积矩阵。
4. 不要让攻击、教师、Rogue、TLR 各自直接改 `scenario_state`，绕过统一仲裁。
5. 不要只依赖 `event_id UNIQUE` 就宣称完整幂等；非法 Level、旧事件、并发写入、重连和失败恢复都要测。
6. 不要用 Unity 本地 priority 代替 CMS 权威优先级，也不要让断线重放重新执行攻击。
7. 不要在网关离线时只 toast 后丢事件；需要持续警告和可验证的恢复对账。
8. 不要把 P1 屏幕视频按钮或 TV 文字公告当成 TV1 十条新闻交付。
9. 不要把源码固定密码、编辑器菜单诊断当作安全操作员诊断模式。
10. 不要在测试输出有 UnicodeDecodeError/FAIL 时仍写“全部通过”；测试脚本必须返回真实失败码。
11. 不要修改 `gateway/cms/` 或 `gateway/tlr_gateway.py`；不要为省事新增在线 CDN、外部媒体或云服务。
12. 不要重置开发数据库、清理未提交文档、覆盖他人修改；测试使用隔离数据库/端口。

---

## 十、新会话可直接使用的启动指令（历史交接）

> 下段为开工时指令；当前代码已推进，接手时请以第十一节和实际源码为准。

> 请阅读 `docs/交接_A类功能开发现状与实施计划.md`，先复核当前两套仓库最新源码、B 类后续补强和本文列出的 Unity/CMS 断点。接着按合同 1D.2/1D.3/1D.5 从“批次 1：044+053+054 权威场景状态核心”开始实现，并补对应离线测试和 CT 可追溯登记。保持 `gateway/cms/`、`gateway/tlr_gateway.py` 只读，气隙运行，不重复开发 B 类，不把 mock 或旧 Unity 演示当成 A 类验收通过。若源码已变化，先列出差异再继续，不要覆盖未提交改动。

---

## 十一、本轮 A 类实际进度与 CT 可追溯登记（2026-11-28）

### 11.0 新会话从这里开始（2026-11-29 保存）

**将下面这段连同文档名带到新会话：**

> 请先读 `docs/交接_A类功能开发现状与实施计划.md` 第十一节，直接从 11.6 开始。A 类 CMS/Unity UI 和 DemoScene 代码已实现，CMS 隔离回归与 Unity CMS 3 项 PlayMode 已通过，不要重做。用户已手动打开 Unity Editor，准备进行真实 HTTP 联调；当前截图显示 `Water_04_Container` Prefab Mode，并非运行中的 DemoScene。保持 Editor 与未提交改动，不清理/覆盖。先按 11.6 启动临时数据库的隔离 CMS，退出 Prefab Mode 并打开 DemoScene，然后让 Unity 实际拉取 CMS 快照。此前没有完成过可视化 Editor↔CMS 联调，不得把模拟快照 PlayMode 称为联调通过。

**开工核对：**

1. 工作树当前有多处未提交的 CMS/docs 改动，以及新模块和 `56–58` 测试；它们包含本轮实现，**不是可删除的临时产物**。`docs/验收结果.png` 等他人改动继续保留。新会话先 `git status --short`，必要时 `git diff`，不要 reset、checkout 覆盖或擅自提交。
2. 第 1–10 节主要是开工前盘点与历史计划；其中“仅 P1 新闻”“W3/W5 manifest 缺登记”“从批次 1 开工”等描述已过时，以本节为准。外部依赖更新见 `docs/CMS_外部输入资料清单.md` 顶部复核说明。
3. 本轮 CMS 新文件：`incident_authority.py`、`tlr_adapter.py`、`news_service.py`、`simulator_replay.py`、`tests/56_authoritative_state.py`、`tests/57_adapter_recovery.py`、`tests/58_controls_news.py`；迁移为 m012–m014，路由和教师 UI 在 `app.py`、`templates/teacher/operations.html`。
4. Unity 复用重点：DemoScene 的 `L5EffectManager`、`L5ShowController`、`L5Catalog`、锚点/位姿导入导出，以及可迁移的 `TVAnnouncerUI`/视频按钮。不要让旧 SampleScene 与 DemoScene 同时裁决同一状态。
5. 临时隔离测试服务在收尾时已停止，没有需要接续等待的后台作业。测试必须使用临时数据库/独立端口，不得重置开发 `cms.db`。

### 11.1 已实现的 CMS 侧闭环

- **权威事故核心**：`migrations.py` m012–m014、`incident_authority.py`。每会话 POWER/WATER 独立 Level 0–5，按 1D.2 派生 P1–P5/W1–W5 累积强度；所有红/蓝/教师/Rogue/TLR/模拟器事件共用规范化、鉴权、哈希幂等、顺序/epoch 和优先级入口。教师 Clear + lock 持续生效，释放不复活被拒绝的攻击。
- **适配与恢复**：`tlr_adapter.py` 提供独立 HMAC 输入、脱敏配置矩阵、持久出箱、重试、版本化 Unity 快照及设备确认。`simulator_replay.py` 是独立临时库 CLI，输出 JSON 且明确 `origin=mock`、`liveVerified=false`。
- **教师与新闻操作台**：`app.py` 与 `templates/teacher/operations.html` 提供事故设级/清除锁/暂停/释放、恢复诊断，以及 P1–P5/W1–W5 的 TV1 目录、单活动队列、手动优先、停止/重播。`news_service.py` 自动入队只随全局等级上升触发，降级、重连和重复请求不会重新播新闻。
- **媒体复核**：`UnityProject/Assets/StreamingAssets/` 中 P1.mp4–P5.mp4、W1.mp4–W5.mp4 均已存在，CMS `mediaFile` 与之一一对应；不再需要索取“缺失的 9 个成片”。它们尚未被 Unity DemoScene 消费，媒体内容审批另计。
- **边界保持**：改动仅在 `gateway/cms_v2/` 及 `docs/`；未改 `gateway/cms/`、`gateway/tlr_gateway.py` 或 Unity 工程，未改既有精确分值规则。

### 11.2 需求 → 代码 → 测试 → 结果

| CMS-ID / CT | 实现证据 | 本轮客观测试 | 结果 / 未决边界 |
|---|---|---|---|
| 017/018 / CT04、05 | `incident_authority.py` 双场景矩阵；`app.py` 权威快照 | `56` 全 L0–L5 矩阵、`58` 十次设级与十点位激活 | **部分 Pass**：CMS 状态通过；DemoScene 特效消费、现场位姿未接入/未实测 |
| 019 / CT06 | 每场景独立版本、epoch、点位与 newsCue | `56`、`57`、`58` | **部分 Pass**：CMS 隔离通过；Unity 双场景并行呈现待验 |
| 025 / CT07、13 | 可配置 DEFEND/CLEAR 与 NonMonotonicSequence | `56` 防守 L4→L2、迟到事件拒绝；回放 20 项 | **部分 Pass**：仲裁通过；Unity 降级/清除待验 |
| 029/036 / CT09、10 | `app.py` `/authority/events`；`teacher/operations.html` | `58`：Rogue 合法降级、锁内升级 409、原因必填、学生 403、显式释放 | **CMS Pass / Unity 待验** |
| 042/043 / CT12 | `news_service.py` 十项 catalog 和持久队列；TV1 API/UI | `58`：P1–P5/W1–W5 映射、仅一条 playing、手动优先、重复幂等、停止后切换 | **CMS Pass / Unity 播放待验**；TV1 物理位姿与内容审批待外部确认 |
| 044 / CT13 | m012/m013；`snapshot()` 10 点位状态 | `56` 52 项；回放全矩阵 | **部分 Pass**：服务端权威快照通过；双 iPad 特效未验 |
| 045 / 无单列 CT | 教师恢复诊断 UI | `58` 检查事故控制、TV1、恢复入口和现场警示 | **部分 Pass**：CMS 诊断有；Unity 受保护运行诊断屏待实现 |
| 051/052 / CT15、16 | `tlr_adapter.py` 出箱、恢复、设备版本确认 | `57` 16 项；`56` 断线不伪报、旧 epoch 不复活 | **CMS/模拟 Pass**：真实设备/网络恢复待验 |
| 053/054 / CT16、17 | `incident_authority.py` 接收凭据、版本与审计 | `56` 重复/冲突/乱序/锁内不排队/解锁不复活；CLI 回放 | **CMS Pass** |
| 069/070/071 / CT16 | `tlr_adapter.py`、`simulator_replay.py`、安全配置矩阵 | `57` HMAC 拒绝/接受/重放、越权/脱敏、独立回放 | **Mock Pass / Live Blocked**：真实 schema、凭证与授权测试窗口未到 |

### 11.3 本轮回归运行记录

- `56_authoritative_state.py`：**52/52 通过**；`57_adapter_recovery.py`：**16/16 通过**；`58_controls_news.py`：**37/37 通过**。
- `simulator_replay.py`：**20/20 通过**，输出 `passed=true`、`liveVerified=false`。报告中的 `pendingAfterPoll` 描述复位后新 epoch 的待发清屏，不是旧攻击复活。
- 隔离脚本 `01–05、07–58` 已运行；首轮唯一失败 `08_placement_http.py` 是错误指向默认 HTTP 服务且直接读开发库路径。随后启动独立端口 5057 和临时 SQLite，01/02/03/04/05/08 全部通过；08 的审计断言已改为管理员授权导出，不再访问开发数据库。
- 汇总脚本曾把输出中的 `FAILURES: 0` 文本误判成失败；登记依据实际退出码和真实失败断言，不把零失败计数当错误。
- 本轮未重复运行需另开 TLR 网关的 `06`、真实 Chrome/axe 的 `55`；未做 Unity Test Runner、双 iPad、真实 TLR 或 CT24。它们不写作 Pass。

### 11.4 后续主要实现入口

11.5 已完成 DemoScene 的代码接入与 UI 补齐；后续以实机 CT、真实 TLR 和旧测试缺陷处理为主，不重新实现已完成组件。

### 11.5 UI 与 DemoScene 接入完成登记（2026-11-29）

**CMS Web 已接通的入口**

- `teacher/session.html`：六项场景参数（时限、补丁时长、攻击频率/强度、并发症触发、到期规则）均有表单并实际提交；难度按钮显式传 `apply_profile=true`，不是只修改难度名称。
- `teacher/operations.html`：十点位权威强度、教师接管/锁/释放、持续 TLR 断线警示与重试、TV1 播放/停止/重播及同步诊断均读取真实接口。
- `blue_team/dashboard.html`：十点位基础设施与防守实际结果/计分反馈；`admin/operations.html`：保留策略、指定会话训练记录删除及审计保留说明。
- `rogue_admin/dashboard.html`：手动 TV1 入队/停止；`base.html` + `static/app.js`：按角色授权的通信历史查询与 CSV 导出，无按钮的页面安全初始化。

**Unity DemoScene 已接通的入口**

- `CmsAuthoritativePresenter` + `CmsDemoRuntime`：导入/扫码只准备休眠 Level 组合，一个 Level 可以含多个子特效；CMS 快照负责显示/隐藏，不在本地裁决攻击。新闻独立消费，不等待 AR 准备或播放完成。
- `CmsTV1Player` 复用 `ScreenVideoButton` 的屏幕 overlay，不新增 TV1 物理锚点；上报 presented/completed，保存本机完成令牌，重连/重启不重复播放。
- `CmsPresentationSettings` 提供本地持久音量、静音、字幕、减少 UI 动画、高对比度；减少动画不改变已编排的 Level 特效。
- `CmsModeOverlay` 持续区分扫码/追踪和 CMS 连接状态；`CmsOperatorDiagnostics` 仅在 debug/development 本地操作员入口显示，凭据不写回显，诊断不包含 token/服务端响应体。
- 修复专项测试发现的三项真实问题：编辑↔CMS 切换后设置/状态条保持可更新、持久完成令牌参与恢复防重播、静音立即应用至 `AudioListener.volume`。

**本轮客观测试证据**

- CMS 隔离回归：除 `06`（需独立真实网关）与 `55`（需真实 Chrome/axe）外，按编号执行 `01–05、07–58`，最终 `SUITE_FAILURES=0`；包含独立临时数据库/端口 5057 的 HTTP placement 测试。开发 `cms.db` 未重置。
- `py -3.11 -m compileall -q app.py tlr_adapter.py tests`：退出码 0。
- Unity `LegoCityDemo.Tests.CmsModePlayModeTests`：**3/3 通过**，退出码 0。证据：`UnityProject/TestResults/CmsModePlayModeTests.xml`；覆盖休眠组合、多个子特效、升降级、编辑↔CMS 状态条、偏好双向切换、静音/字幕、TV1 实际启动回执与恢复不重播。
- Unity 全量 PlayMode：**70/74 通过，4 项失败，不能登记全量零回归**。证据：`UnityProject/TestResults/AllPlayModeTests.xml`。失败为 `DragStaysInThePlaneThatFacesTheCamera`、`AConfirmedSubEffectTakesPartInTheShow`、`TouchOnTheBigButtonMakesTheEffectBigger`、`TouchOnEffect_SelectsAndMovesIt`；CMS 三项在全量中也全部通过。末项日志含 AR Simulation `ObjectDisposedException`。这些是原有编辑/触控/特效测试，后续需单独核对基线，不得为了全绿绕过断言或改动合同外规则。
- 编辑器批处理日志含本机 Rider 插件目录缺失与 licensing 日志，但专项和全量 Test Runner 均生成了完整 XML；结果以 XML 和退出码为准，不把这些环境日志等同于功能失败。

**仍未转为 Pass 的现场边界**

- 十点位现场位姿、双 iPad 同步、相机重启/重定位、实机 TV1 解码/回执、真实网络断线恢复、真实 TLR schema/凭证/授权窗口、CT24 仍需实测；本地 mock 和 Editor PlayMode 不替代这些验收。
- 保留全部未提交 CMS、Unity、docs 与他人文件；未修改 `gateway/cms/`、`gateway/tlr_gateway.py`，未引入 CDN、公有云、外部 API 或新 AI 工作流。

### 11.6 新会话：可视化 Editor ↔ CMS 真实 HTTP 联调（2026-11-29 09:15 保存）

#### 当前现场，不是历史推测

- 用户已手动打开 Unity **6000.3.11f1** 工程 `UnityProject/`。桌面截图确认 Editor 顶部显示 `Unity 6000.3.11f1 Personal`；工程已导入 1888 个资产。不要同时启动第二个 Unity 实例覆盖 Library。
- **当前 Editor 停在 `Water_04_Container` 的 Prefab Mode**，Hierarchy 是 `Water_04_Container`。未进入 Play，未运行 DemoScene。下一步先点 Hierarchy 顶部返回箭头，打开 `Assets/Demo/LegoCityDemo/Scenes/DemoScene.unity`，检查 Console 编译错误。
- 用户明确说“编辑器我打开了，你现在可以cms连接unity进行验证了”，随后要求保存到新会话。**截至保存，没有启动隔离 CMS，没有发真实 Unity HTTP 请求，没有改 Unity 配置，没有联调结果。**
- 联调开始前的桌面只做了 `computer_screenshot`，无 Editor 输入或改动。没有需接续的联调后台服务。

#### 联调入口及真实参数

1. 在新会话工作区 `gateway/cms_v2/`，用现有 `tests/run_isolated_server.py` 启动本地 CMS。它已创建隔离临时 SQLite 和教师账号，不需再写服务器脚本：
   - PowerShell：`$env:CMS_REGRESSION_PORT='5057'; py -3.11 tests/run_isolated_server.py`
   - 仅监听 `127.0.0.1:5057`；教师登录 `teacher1 / demo1234`。默认管理员为 `admin / dreemar2026`，见账号初始化。记录输出中的 `ISOLATED_REGRESSION_DATABASE`。
   - 可直接设置 `$env:CMS_UNITY_SYNC_MODE='direct_poll'`，确保这是 Unity 直接轮询 CMS，不是旧 TLR 网关；不要把开发库 `cms.db` 当测试库。
2. 用真实 HTTP 或浏览器登录教师页，创建并激活会话，记录实际 `session_id`。事故设级通过 `POST /api/sessions/<id>/authority/events`，需要 `scenario=POWER/WATER`、`action=SET_LEVEL`、`level` 和 `metadata.reason`；同 URL 支持 Clear/Lock/Release。手动新闻通过 `/api/sessions/<id>/tv1/manual`，提交 `scenario`、`level`。
3. **Unity 连接参数**（先读取运行时再写，不输出真实 token 到交接/日志）：
   - `CmsViewerSettings`：`endpoint=http://127.0.0.1:5057`、`sessionId=实际ID`、`deviceId=editor-cms-a`、`viewerToken=临时测试 token`。
   - 服务端把临时 token 配置为 `unity_viewer_token`（管理员 `/api/admin/config`，`is_secret=true`），或用同一进程的 `CMS_UNITY_VIEWER_TOKEN` 环境变量。客户端请求头是 `X-CMS-Viewer-Token`。
   - Unity `Load()` 仅在 `UNITY_EDITOR` 下读取进程环境变量 `CMS_UNITY_ENDPOINT`、`CMS_UNITY_VIEWER_TOKEN`、`CMS_UNITY_DEVICE_ID`、`CMS_UNITY_SESSION_ID`。现有 Editor 未必有这些环境变量，不能假定已注入。可以验证参数能否通过本机环境注入；若不能，需经用户许可添加**仅在 UNITY_EDITOR 使用的联调助手**，保存到 `CmsViewerSettings.SettingsPath`。它是本地临时配置，不得提交生产密钥。
4. Unity `Connect()` 后，DemoScene 通过真实 `GET /api/unity/sessions/<sid>/snapshot?deviceId=editor-cms-a` 获取快照；`CmsDemoRuntime` 自动轮询，权威 AR 确认 POST 回 `/snapshot`，新闻 presented/completed 回 `/news/ack`。
5. 正式 AR 呈现前必须导入/已有 `L5PlacementStore` 数据，选择 CMS 模式并识别 LEGO CITY 标记。Editor 没有现场相机则使用 XR Simulation；**不要用 `RecordSharedAnchor` 的人工注入冒充物理扫码**。已有正式导入路径为 `Import saved data` → `L5ImportBridge.OnPlacementFilePicked(path)`；可以读取已有合法 placement JSON，但不覆盖现有 `lego_city_placements.json`。CMS 模式导入/扫码后所有 Level 保持休眠，不应自动播放。
6. `ScreenVideoButton` 由既有 Demo UI 创建；`CmsTV1Player` 复用它，TV1 是屏幕 overlay、独立于 AR marker。CMS 的 P1–P5/W1–W5.mp4 已在 `UnityProject/Assets/StreamingAssets/`。

#### 必须实际采集的联调证据

- Editor 从本地编辑进入 CMS，HTTP 状态、轮询数、最后成功时间、连接状态可见；教师页能读取对应同步状态。
- CMS 设 Power L3、Water L2 等，快照 `scenarios`、十点位 `sites` 和 Unity `Presenter.ActiveSiteCount` 一致；扫码前不显示，准备后 CMS 才显示/隐藏；降级、Clear + Lock、Release 不复活旧攻击。
- TV1 在 VFX 未准备时仍能启动，视频真的 `isPlaying` 后才 presented；完成有 completed；再拉同一快照不重播；停止/手动切换只有一条当前播放。
- 课堂设置中的音量/静音/字幕/减少 UI 动画/高对比度真实可见，状态条编辑↔CMS 可切换。操作员诊断的解锁需要现有已配置凭据；**没有默认密码，不能编造**。无凭据时先记录 Not provisioned，不绕过安全门。
- 停一次隔离 CMS 再恢复，Editor 显示连接丢失但保留最后合法状态；恢复后轮询、点位确认和新闻回执恢复，不重复攻击/新闻。
- 每项保存 Editor/教师页截图、实际 HTTP 响应摘要和必要日志；写 mock/direct_poll/Editor 实测边界。物理扫码、iPad、真实 TLR 仍 Blocked，不能写成已验收。

#### 保存边界

- 不改 `gateway/cms/`、`gateway/tlr_gateway.py`，不重做 UI/状态核心，不清理旧测试日志/XML/截图，不 reset 或提交当前未提交工作。
- 现有 Unity 全量 PlayMode 是 70/74，CMS 三项 3/3；4 个旧失败见 11.5。联调与这 4 项分开记录。

### 11.7 官方 Unity MCP 真实 HTTP 联调（2026-11-29 09:52）

#### 工具与有效环境

- Unity 官方 MCP（`user-unity-mcp`）已实测连接成功：Unity `6000.3.11f1`，活动场景 `Assets/Demo/LegoCityDemo/Scenes/DemoScene.unity`。通过 `Unity_RunCommand` 进入真实 Play 并调用生产 `CmsDemoRuntime.Connect()`；没有用桌面鼠标/键盘、模拟快照或人工 marker 冒充联调。
- Console 没有本轮 CMS C# 编译错误；保留既有 Rider 目录缺失异常和账号/Logcat/MCP 签名校验警告。后者不阻塞 MCP 命令与本地 HTTP。
- **5057 的旧观察全部作废**：该端口被先前遗留测试实例占用，本轮最初启动的服务并未绑定它，实际响应来自旧测试数据库。它没有命中开发库；此前基于路径查询所作“误写开发库”的中间判断已撤回。旧实例/数据均保留，不擅自清理。
- 有效环境改用空闲 `5067`：临时库 `C:\Users\Administrator\AppData\Local\Temp\cms_online_regression_0s543deg\cms.db`，只有一个会话 `1 / Editor HTTP MCP isolated 5067 / active`。以 `CMS_UNITY_SYNC_MODE=direct_poll` 和临时 viewer token 启动；token 不登记。恢复时显式让 `database.DB_PATH` 指向这个原临时库，启动打印 `RECOVERY_SESSION_COUNT=1`，不是新建库。
- 有效 CMS 在收尾仍监听 `http://127.0.0.1:5067`，原库中 Power L3、Water L2 和 TV1 历史保留。Unity 仍 Play，但已调用 `Disconnect()` 停止轮询，避免不断重复错误。未退出 Editor、未清理未提交文件。

#### 实测通过与未通过

| 检查 | 客观证据 | 结论 |
|---|---|---|
| CMS 真实快照 | `GET /api/unity/sessions/1/snapshot?deviceId=editor-cms-a` 返回 200；POWER/WATER version=1；P1/P2/P3=3/2/1，W1/W2=2/1，其余关闭 | **HTTP Pass** |
| Unity 真实消费 | `Connected=True`、`Source=CMS direct_poll`；约 09:47:06 实测累计 `PollCount=95`、`LastSuccessUtc` 持续更新；调用的是生产 Connect | **阶段 Pass**，随后被 TV1 校验阻塞 |
| 未准备 AR 门控 | `PreparedCompositionCount=0`、`ActiveSiteCount=0`、`PresenterReady=False`；无合法 placement、marker `Tracking lost`；未注入模拟放置 | **隐藏符合边界**；不宣称十点位 AR 已呈现或验收 |
| TV1 实际播放 | P3 时 `TV1=Playing P3`、底层 `ScreenVideoButton.IsPlaying=True`；之后自然变为 `Completed W2`，`IsPlaying=False` | **实际 Editor 视频播放/完成 Pass** |
| TV1 回执/持久化 | P3/W2 各恰好一条 presented、completed，设备均为 `editor-cms-a`；两条队列均为 `stopped / completed`；重启服务后仍只有这四条回执，未新增新闻 | **回执与持久化 Pass** |
| TV1 队列推进与恢复 | 两片段完成后，空队列快照仍触发 `InvalidNewsCue: channel, epoch, play token or media mapping is invalid`；`Connected=False`，最后成功停在 `2026-11-29 01:47:43 UTC`。两个不同临时库均复现 | **Fail / 后续阻塞**，需先复现并修复空队列的已完成 cue 校验 |
| 新闻请求重复 | 播放期间每秒有两条 `POST /news/ack 200`；同一视频的 presented/completed 在同一轮询被入队；SQLite 唯一约束去重 | **需专项回归**；当前持久回执正确，但不能据此宣称网络重试正常 |
| 鉴权负向 | 显式错误 viewer token 后 `SnapshotUnavailable (HTTP 403)`、`Connected=False` | **Pass** |
| 教师同步 API | `GET /api/sessions/1/sync` 200；`direct_poll`、`mockLive=mock`、`liveVerified=false`、两个出箱 `pending/AwaitingUnityPoll` | **API Pass / AR 确认未发生** |
| 教师操作台页面 | battle_overview、sync、tv1/queue 均 HTTP 200 且 `ok=true`，但权威强度、诊断、TV1 一直显示“正在读取”；运行时 `window.CMS` 不存在，见 `operations.html:145` 与 `app.js:3` | **UI Fail**，HTTP 成功不能冒称 UI 已接通 |
| 真实断线 | 只停止本轮 5067 CMS，Unity `CONNECTION LOST - retaining last legal state`、`SnapshotUnavailable (HTTP 0)`，保留最后合法 epoch 和 `Completed W2` | **断线提示/保留 Pass** |
| 原库恢复 | 恢复同一临时库，`RECOVERY_SESSION_COUNT=1`；CMS 会话、新闻、回执保留，Unity `RecoveryCount=1`，无新闻重播；仍被 InvalidNewsCue 阻塞 | **恢复部分 Pass / 整体 Blocked** |

#### 下一轮范围

1. 先用真实快照单元测试复现“最后 cue 完成→空 current→旧 playToken”的校验，以及 ack 重复入队；保持严格 cue 校验，不能用放宽协议或吞掉错误掩盖。修复后验证后续等级/暂停/降级不卡死、无旧新闻重播。
2. 修复教师 `CMS.sessionId` 作用域问题并补浏览器脚本错误断言，而非只测接口/表单 HTML。
3. 十点位正式呈现仍需合法 placement 和实体 marker；未配置操作员凭据，记 `Not provisioned`，没有绕过诊断门。未验证课堂设置可见性、相机重启/重定位、双 iPad、真实 TLR、CT24。
- 本轮只在本文追加记录，没有改 CMS/Unity 生产代码；不重复实现已完成 UI/状态核心，不清理工作树。

### 11.8 空队列、回执与教师页修复后复测（2026-11-29 10:44）

#### 修复范围

- `CmsSnapshotContract.cs`：真实 HTTP 的 `newsQueue.current:null` 经 `JsonUtility` 反序列化后显式还原为 `null`，避免把空 cue 当成待播放新闻；`newsQueue` 容器及严格 cue 校验均保留。
- `CmsDemoRuntime.cs`：以 `playToken:status` 去重回执；成功后的键在本运行时保留，失败才释放并保留待发数据，允许后续重试，不靠吞掉错误掩盖失败。
- `static/app.js` 显式共享 `window.CMS`；`operations.html` 用 `Object.entries` 读取字典形式的 `authoritative_scenarios`。
- `CmsModePlayModeTests.cs` 的空队列夹具使用真实 HTTP 的 scenario 字典及显式 `current:null`，不用 `JsonUtility.ToJson()` 虚构 CMS null 序列化行为；同时断言空对象仍返回 `InvalidNewsCue`。早期反射误取输入参数、数组夹具造成的 3/4 失败均已作废，不登记为通过。
- 上述修改只在 `cms_v2` 与 Unity CMS 文件中进行；未改 `gateway/cms/`、`gateway/tlr_gateway.py`，未 reset 或清理未提交工作。

#### 客观复测证据

| 检查 | 本轮证据 | 结论 |
|---|---|---|
| CMS 专项 Unity 测试 | 通过 Unity MCP 从编辑模式启动 PlayMode；`C:\Users\Administrator\AppData\LocalLow\DemoCo\LEGO City AR\TestResults.xml` 最终 `result=Passed`、4/4，覆盖真实 null 空队列/非法空 cue、准备不展示、课堂设置、完成与恢复不重播 | **Pass**，不代替 75 项全量回归 |
| 修复后的空队列持续消费 | 10:24 首次复测 `Connected=True`、`PollCount=13`，之后达 288；最终去重代码重新 Play 后 `PollCount=21`，P2 完成后达 177，`LastSuccessUtc` 持续更新，TV1=`Idle`、token 为空，不再出现 `InvalidNewsCue` | **Pass** |
| 教师页真实状态 | 页面 `window.CMS.sessionId=1`；显示 Power/Water 实际等级、版本、锁状态、来源 mock、`TLR MOCK · Unity direct_poll` 和 TV1 当前状态，不再停在“正在读取” | **UI Pass** |
| 教师 UI → Unity 真实播放 | 通过页面“手动播放 / 优先入队”选择 P1，随后最终代码选择 P2；Unity 分别报告 `Playing P1/P2`，底层 `ScreenVideoButton.IsPlaying=True`，播放完成后返回空闲 | **Pass（Editor 视频）** |
| 回执去重 | 最终 P2 的 `presented` 为 02:41:14、`completed` 为 02:41:41；完成后再次查询 `presented` 未被刷新；SQLite 各保留一条对应状态。首次 P1 仍出现 presented 刷新，随后已定位并修复成功键过早移除的问题，不将 P1 旧结果冒充最终去重通过 | **最终正常路径 Pass**；失败重试/重复 HTTP 未做网络故障注入 |
| 教师 Clear & Lock → Release | UI 提交后 Power L3→L0/version 2 且 teacher lock；释放后仍 L0/version 3、released，没有复活旧事故；Unity 继续真实轮询 | **Pass** |
| 恢复与持久化边界 | 11.7 的原库恢复后任务虽以 `4294967295` 结束，但日志显示原库加载成功、5067 服务正常；本轮检查其 HTTP 仍 200，临时会话/历史/回执保留。服务结束状态本身不算自动重连新证据 | **持久化保留；修复前 RecoveryCount=1 保留为原证据** |
| AR / mock-live 边界 | 仍为 `PreparedCompositionCount=0`、`ActiveSiteCount=0`、`PresenterReady=False`、marker `Tracking lost`；教师诊断仍 `mock / live unverified`，两个 AR 快照待确认 | **符合门控，不宣称物理 AR 已验收** |

- 独立 CMS 回归在修复阶段已跑 `58_controls_news.py` 39/39、角色 UI 入口、通信历史/权限及会话渲染 23/23；本轮教师真实浏览器行为补足“HTTP 200 但 UI 未绑定”的缺口。
- 收尾时 Unity 保留在真实 DemoScene Play，隔离 CMS 仍在 5067；未停止用户服务、未清理临时库或测试 XML。75 项全量 PlayMode 未在本轮重跑，既有 70/74 的四项旧失败仍见 11.5。
- 尚未验证：真实 iPad、合法 placement/实体 marker 下十点位 VFX、相机重启/重定位、双 iPad、真实 TLR、物理网络断线、CT24；本机 Editor 与本地 HTTP 结果不能替代这些验收。