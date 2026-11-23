# -*- coding: utf-8 -*-
"""生成《CMS 现状与新增功能要求》Word 文档。"""
from docx import Document
from docx.shared import Pt, RGBColor, Cm
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.oxml.ns import qn

DOC = Document()

# ---------- 全局中文字体 ----------
style = DOC.styles["Normal"]
style.font.name = "Microsoft YaHei"
style.font.size = Pt(10.5)
style.element.rPr.rFonts.set(qn("w:eastAsia"), "Microsoft YaHei")

for lvl, sz in ((1, 16), (2, 13.5), (3, 11.5)):
    hs = DOC.styles[f"Heading {lvl}"]
    hs.font.name = "Microsoft YaHei"
    hs.element.rPr.rFonts.set(qn("w:eastAsia"), "Microsoft YaHei")
    hs.font.size = Pt(sz)
    hs.font.color.rgb = RGBColor(0x1F, 0x3B, 0x57)


def h1(text):
    DOC.add_heading(text, level=1)


def h2(text):
    DOC.add_heading(text, level=2)


def h3(text):
    DOC.add_heading(text, level=3)


def para(text, bold=False):
    p = DOC.add_paragraph()
    r = p.add_run(text)
    r.bold = bold
    return p


def bullet(text):
    DOC.add_paragraph(text, style="List Bullet")


def numbered(text):
    DOC.add_paragraph(text, style="List Number")


def table(headers, rows, widths=None):
    t = DOC.add_table(rows=1, cols=len(headers))
    t.style = "Light Grid Accent 1"
    t.alignment = WD_TABLE_ALIGNMENT.CENTER
    hdr = t.rows[0].cells
    for i, htext in enumerate(headers):
        hdr[i].text = ""
        run = hdr[i].paragraphs[0].add_run(htext)
        run.bold = True
        run.font.size = Pt(9.5)
    for row in rows:
        cells = t.add_row().cells
        for i, val in enumerate(row):
            cells[i].text = ""
            run = cells[i].paragraphs[0].add_run(str(val))
            run.font.size = Pt(9.5)
    if widths:
        for row in t.rows:
            for i, w in enumerate(widths):
                row.cells[i].width = Cm(w)
    DOC.add_paragraph()
    return t


# ================= 封面 =================
title = DOC.add_paragraph()
title.alignment = WD_ALIGN_PARAGRAPH.CENTER
r = title.add_run("Dreemar AR Lego City\nCMS 现状梳理与新增功能要求说明书")
r.bold = True
r.font.size = Pt(22)
r.font.color.rgb = RGBColor(0x1F, 0x3B, 0x57)

sub = DOC.add_paragraph()
sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
sub.add_run(
    "依据：现有复刻包源码（gateway/cms、tlr_gateway.py、Unity EventListener）\n"
    "及《Dreemar Lego City CMS TLR Rogue Admin Brief》V1.0（2026-11-21）"
).font.size = Pt(11)

meta = DOC.add_paragraph()
meta.alignment = WD_ALIGN_PARAGRAPH.CENTER
meta.add_run("编制日期：2026-11-23    版本：V1.0    用途：CMS 复刻与二期建设需求基线").font.size = Pt(10)

DOC.add_page_break()

# ================= 引言 =================
h1("一、文档目的与范围")
para("本文档分为两大部分：")
numbered("第一部分（第二、三章）基于交付包内实际源码，梳理当前已建成并通过实测的 CMS 系统与通信协议，作为复刻工作的功能冻结基线。")
numbered("第二部分（第四章）对照 2026-11-21 签发的新版功能规格 Brief V1.0，逐条列出需要新加入源码的功能要求，并标注与现状的差距、涉及的系统层及工程不确定性。")
para("约束前提：通信网关（tlr_gateway.py）与 Unity AR 工程原则上保留；系统运行于气隙隔离局域网，单台 Windows PC，浏览器接入，禁止外部 CDN。")

# ================= 第一部分：现状 =================
h1("二、现有系统架构与通信协议（源码事实）")

h2("2.1 总体架构")
para("系统由三个软件组件构成，CMS 与 Unity 之间没有直接连接，全部经网关中转：")
table(
    ["组件", "位置 / 端口", "技术", "职责"],
    [
        ["CMS 控制室", "gateway/cms，端口 5000", "Flask + Flask-SocketIO（threading 模式）+ SQLite + bcrypt", "登录鉴权、会话编排、游戏引擎、计分、聊天、ARI 顾问、报告"],
        ["TLR 网关", "gateway/tlr_gateway.py，端口 8080", "Python 标准库 http.server + paho-mqtt", "MQTT 订阅翻译为事件 JSON；HTTP 邮箱队列供 Unity 轮询"],
        ["Unity AR 客户端", "2 台 iPad，Unity 6000.3.11f1", "C#，EventListener.cs 协程轮询", "每秒 GET /status 取事件，播放对应 AR 特效与公告"],
    ],
    widths=[3.2, 3.6, 4.8, 5.4],
)
para("数据流：浏览器 → CMS(:5000) → HTTP 调用网关(:8080) → Unity 轮询 /status 取走事件；"
     "另一路事件来源为 TLR 树莓派经 MQTT(:1883) 推入网关。两路事件对 Unity 透明。")

h2("2.2 通信协议现状")
h3("2.2.1 网关 HTTP 端点（CMS 与 Unity 的唯一集成点）")
table(
    ["端点", "方法", "调用方", "作用"],
    [
        ["/status", "GET", "Unity（每 1 秒）", "返回该设备 IP 未消费的最早事件；无事件时返回心跳 {status:online, version:1.1.0}"],
        ["/fire/power", "GET", "CMS", "入队一条 POWER_STATION_ATTACK / HIGH 事件"],
        ["/fire/water", "GET", "CMS", "入队一条 WATER_ATTACK / HIGH 事件"],
        ["/fire/clear", "GET", "CMS", "入队一条 CLEAR_ALL 事件"],
        ["/announce", "POST", "CMS", "入队 ANNOUNCEMENT 事件，body 为 {text, severity}"],
    ],
)
h3("2.2.2 事件 JSON 结构（四类事件）")
para("事件类型仅有 POWER_STATION_ATTACK、WATER_ATTACK、CLEAR_ALL、ANNOUNCEMENT；"
     "严重度为 LOW / MEDIUM / HIGH / CRITICAL 四档。字段包含 eventId(UUID)、type、severity、source、ts(ISO8601)、geo(锚点权重数组)、meta。")
h3("2.2.3 MQTT 映射")
table(
    ["MQTT 主题", "映射事件", "TLR Pi GPIO", "载荷规则"],
    [
        ["cwag/wind、coal、station、grid2", "POWER_STATION_ATTACK", "17 / 2 / 2 / 3", "ON 触发，OFF 发 CLEAR_ALL"],
        ["cwag/hydro", "WATER_ATTACK", "27", "同上"],
        ["cwag/transport、emergency、school", "仅记录不触发", "4 / 14 / 20", "范围外主题"],
    ],
)
para("Broker 地址 172.16.10.93:1883 硬编码于网关顶部，无认证、QoS 0；同时订阅 cwag/# 与 Cwag/# 以兼容大小写。")
h3("2.2.4 投递与容错机制")
bullet("多设备投递：网关按客户端 IP 记录已投递 eventId（consumed_by_ip），事件保留 15 秒，每台设备每事件恰好收到一次。")
bullet("MQTT 离网容错：HTTP 线程为非 daemon，MQTT 使用 connect_async + retry_first_connection；Broker 不可达时 HTTP 照常服务、后台静默重连，进程不退出。")
bullet("CMS 侧网关客户端为 fire-and-forget，2 秒超时；网关宕机时游戏逻辑继续运行，仅提示 AR 特效未触发。")
bullet("Unity 侧去重节流：eventId 去重、3 秒同类型节流窗、严重度优先级过滤、失败退避重连（注：源码中 GetCurrentEventType() 返回 eventId 而非 type，节流判断存在缺陷，复刻时需修正）。")

h2("2.3 CMS 功能与数据模型现状")
h3("2.3.1 五个角色与权限")
table(
    ["角色", "落地页", "权限边界（服务端强制）"],
    [
        ["dreemar_admin", "/admin", "全部账号与会话管理、查看所有报告"],
        ["teacher", "/teacher", "建会话、分队、难度参数、提示、TV 公告、改分、暂停/结束、报告"],
        ["red_team", "/red", "攻击面板（10 秒冷却）、队伍聊天、接收提示"],
        ["blue_team", "/blue", "防守面板、系统状态、队伍聊天、接收提示"],
        ["rogue_admin", "/rogue", "严重度控制、绕过冷却直接攻击、并发症、双向提示、支援/破坏"],
    ],
)
para("另有隐藏系统账号 ari（随机 48 位密码，无人登录），供规则顾问写入日志与聊天。")

h3("2.3.2 数据库表（SQLite，7 张表）")
table(
    ["表名", "主要内容"],
    [
        ["users", "账号、bcrypt 密码哈希、五种角色 CHECK 约束"],
        ["sessions", "会话状态(waiting/active/paused/ended)、难度、时限、同屏目标数(1-3)、每队工具数(3-11)、安全强度、恢复速度、提示预算、ari_level"],
        ["session_participants", "学生-会话-队伍(red/blue/observer)，联合唯一"],
        ["events", "attack/blocked/defence/announcement/hint/severity_change/clear 全量动作日志"],
        ["chat_messages", "red/blue/global/teacher_private 四频道聊天"],
        ["scenario_state", "每会话电力/水务状态、红蓝分数、当前严重度、活动攻击类型"],
    ],
)

h3("2.3.3 游戏规则（精确分值，复刻须 1:1 保持）")
table(
    ["动作 / 规则", "效果"],
    [
        ["红队发动攻击", "+5 红分，触发网关 AR 事件，按钮 10 秒冷却"],
        ["升级严重度", "+3 红分"],
        ["未防守的活动攻击", "按难度每 10/5/3 秒（易/中/难）被动 +1 红分"],
        ["强化防火墙 / 隔离系统", "-5 / -10 红分"],
        ["恢复备份", "-15 红分、+10 蓝分"],
        ["应急响应", "-20 红分，清除活动攻击并调用 /fire/clear 清除 AR"],
        ["补丁漏洞", "30 秒内阻断红队攻击（Rogue 直连攻击按设计绕过）"],
        ["锁定访问 / 提升安全等级", "+5 / +10 蓝分"],
        ["胜负", "红分到 100 红队胜；会话结束未到 100 蓝队胜；教师可手动改分"],
    ],
)

h3("2.3.4 实时层、ARI 与报告")
bullet("SocketIO：客户端加入房间 session_<id>；服务端推送 score_update、attack_fired、defence_deployed、chat_message、announcement、session_status、hint_sent、timer_update、presence_update、patch_active、ari_suggestion、params_changed、session_ended 等事件。")
bullet("ARI 规则顾问（约 140 行，纯离线）：15 秒评估一次、规则冷却 180 秒；5 条硬编码规则（蓝队响应迟滞、红队沉默、比分一边倒、全场停滞注入风暴、终局预警）；三档 0 关闭 / 1 仅教师建议 / 2 可自动发提示。")
bullet("战后报告 build_ari_analysis：模板化统计点评（攻防比、蓝队平均反应时间、成员活跃度、补丁拦截数、聊天量），非生成式 AI；含每学生动作明细。")
bullet("前端形态：13 个 Jinja 模板服务端渲染 + 原生 app.js（约 370 行）+ 本地 socketio.min.js，无构建步骤、无 CDN，暗色主题、iPad 适配。")

# ================= 第二部分：新增功能要求 =================
h1("三、新版 Brief V1.0 需新增到源码的功能要求")
para("以下逐条对照新规格与现状，标注差距性质：【新建】=源码中不存在；【扩展】=已有雏形需增强；"
     "【协议变更】=需改动网关事件契约或 Unity 桥接；【治理】=流程与合规类要求。")

h2("3.1 事件模型升级：10 点位 × 6 等级状态体系")
table(
    ["编号", "新增要求（Brief 依据）", "差距性质", "涉及层 / 实现要点"],
    [
        ["N1", "建立 10 个物理点位：水务 W1–W5、电力 P1–P5，维护点位注册表（target_id、anchor_id、坐标、AR 资产 ID）", "新建 / 协议变更", "新增数据库表 target_registry；CMS 需点位管理界面；注册表数据须与 Unity 资产登记一致，不得猜测坐标"],
        ["N2", "每类事件支持 Level 0–5，升到 N 级时 1~N 号点位累积激活且早期点位保持/增强（非互斥片段）", "新建 / 协议变更", "网关事件契约需新增等级字段与状态快照；Unity L5EffectManager 已有点位状态机但未接网关，需桥接 EventListener"],
        ["N3", "每个点位支持 preview / activate / intensify / mitigate / recover / reset / replay 七种操作", "新建", "CMS 新增点位操作 API；网关增加对应事件类型（现仅 4 类事件）"],
        ["N4", "状态版本化：单调递增 state_version、事件幂等键 idempotency_key、set-state 幂等、重连拉取最新快照对账", "协议变更", "网关需从“消费即焚邮箱”演进为“状态快照 + 事件流”；/status 响应附带版本号"],
        ["N5", "乱序/重复/迟到消息不得双触发或回滚状态；教师 reset 不得被误判为新攻击（AT10、AT11、AT22）", "协议变更", "网关去重逻辑升级（现仅按 IP+eventId 去重）；增加版本号判定与显式 reset 事件"],
        ["N6", "水务与电力状态独立并行、互不污染，支持教师开启合并场景（AT08）", "扩展", "scenario_state 表现为单活动攻击，需重构为两套独立点位状态"],
        ["N7", "效果由状态驱动而非标记扫描驱动；单点位活动时长约 10–15 秒（以最终资产时长为准）", "扩展", "与 Unity 侧对齐时长参数"],
    ],
)

h2("3.2 TV1 市长公告系统")
table(
    ["编号", "新增要求", "差距性质", "实现要点"],
    [
        ["N8", "固定显示屏 TV1，内置 10 个新闻片段（Water News 1–5、Power News 1–5），新等级精确映射一个片段", "新建", "需媒体资产登记（现包内仅 1 个 LEGO_P1_NEWS.mp4）；CMS 维护片段映射表"],
        ["N9", "公告排队、字幕、教师优先级覆盖、静音、重播；并发公告入队，全场仅一个 TV 点位", "新建", "网关增加公告队列语义（现为即发即弃）；Unity TVAnnouncerUI 需支持队列与字幕"],
        ["N10", "重试/重复消息不得重播片段（AT09）", "协议变更", "依托 N4 的幂等键实现"],
    ],
)

h2("3.3 无密码入班与班级编排")
table(
    ["编号", "新增要求", "差距性质", "实现要点"],
    [
        ["N11", "学生免注册免密码：仅输入显示昵称，凭短班级码或二维码加入，服务端签发限时会话 token", "新建", "新增 join code / token 体系；与现有 bcrypt 账号体系并存（教职工仍走账号密码，建议预留 SSO/MFA）"],
        ["N12", "等候室、入班审批/花名册匹配、重名警告、重连 token、教师可移除/改名/重新分配学生", "新建", "现有 waitForSession 轮询可复用为等候室雏形；需新增审批状态机"],
        ["N13", "角色防冒充：特殊用户名不能获取教师/Rogue 权限；可关闭公开昵称排行榜、投影显示匿名首字母", "新建", "服务端角色判定不依赖客户端输入；新增隐私开关"],
        ["N14", "Class 班级实体：名称、人数、时长、可复用标记；课程模板保存与复用；花名册化名导入", "新建", "新增 classes、roster、lesson_templates 表"],
        ["N15", "开课前设备就绪检查、场景与 AI 计划预览后再 Start；量化目标：教师 5 分钟内开班（AT01）、学生 30 秒入班（AT02）", "新建", "设备在线诊断面板（现有 presence 机制可扩展）"],
        ["N16", "三种结束条件：计时型（带预警）、成就阈值型、混合型（先到先止）", "扩展", "现仅支持计时/手动/红队破百；需新增成就型与混合型规则引擎"],
        ["N17", "8 屏信息架构：仪表盘、班级设置、课程设计器、实时控制台（W/P 地图+四态图例）、队伍工作区、Rogue 面板、报告排名、Super Admin", "新建", "前端整体信息架构重构的主要依据"],
    ],
)

h2("3.4 Rogue Admin AI：受监管动作管道")
table(
    ["编号", "新增要求", "差距性质", "实现要点"],
    [
        ["N18", "自然语言指令解析为白名单结构化动作（SET_RESILIENCE、ADVANCE_LEVEL、SEND_HINT、ADJUST_TIMER、GENERATE_DEBRIEF 等），缺参数时才追问", "新建", "现有 ARI 仅 5 条阈值 if/else，无任何 LLM/解析组件；气隙环境须明确本地模型或仅规则降级方案"],
        ["N19", "七步受监管管道：意图解析→身份/范围/安全校验→变更预览（新旧值、风险、一键 undo）→重大变更教师显式审批→经 CMS 规则执行→不可篡改审计（含原 prompt、审批人、回滚引用）→失败保持原状禁止静默部分生效", "新建", "新增 ai_proposals、audit_log 表与审批队列；现有 events 表可承接审计但缺审批/回滚字段"],
        ["N20", "AI 五档模式：关/仅红/仅蓝/均衡双向/仅教师；会中可切换，全程审计并按透明度要求告知学生", "扩展", "现有 ari_level 0/1/2 可演进为五档枚举"],
        ["N21", "AI 治理：改进提案卡（证据、指标、负责人、状态）须 Super Admin 审批；AI 不得自行改代码、装包、改权限或全局模板", "治理 / 新建", "提案工作流与权限隔离"],
        ["N22", "教练动力学：分级提示（宽问题→精准线索，不直接给答案）、停滞/一边倒/挂机检测、对等提示预算、私聊不交叉泄露；禁止推断儿童心理状态", "扩展", "现有 ARI 已有停滞检测与提示预算雏形，可增强；需新增提示分级与跨队隔离校验"],
        ["N23", "外部 AI 断连时确定性降级：本地规则玩法、计分、报告不中断（AT20）", "扩展（已具备基础）", "现有 ARI 规则引擎天然满足，作为离线降级层保留"],
        ["N24", "提示注入防护：聊天/事件载荷不得授予 AI 额外权限", "新建", "AI 动作一律走白名单 + 教师审批，不直接采信学生输入"],
    ],
)

h2("3.5 评估、报告与数据契约")
table(
    ["编号", "新增要求", "差距性质", "实现要点"],
    [
        ["N25", "100 分六维量规：任务结果 25、分析推理 20、决策时机 20、协作沟通 15、记录反思 10、合规操守 10；量规版本化、报告可由事件历史复现", "新建", "新增 rubrics、assessment_evidence 表；现有红蓝 0-100 分数保留为游戏分，与评估分分离"],
        ["N26", "丰富遥测：进出时间、角色变更、识别耗时、响应耗时、推理记录、提示接受度、等级变化、教师/AI 干预、课后反思；区分实测动作与 AI 解读，禁止以队绩杜撰个人贡献", "新建", "events 表扩字段或新增 telemetry 表；学生反思提交界面"],
        ["N27", "三种排名视图：个人纵向、班内、跨班（化名+标准化+机构批准）；默认私密，公开须教师开启", "新建", "排名服务与隐私开关"],
        ["N28", "标准化个人报告：强项/弱项挂事件 ID 证据、个人与队伍贡献区分、练习建议、往期对比、教师可编辑审批", "扩展", "现有 report 含每学生动作明细，可作为数据源重构报告模板"],
        ["N29", "导出 PDF、CSV 与结构化数据 API；另有班级聚合报告与 Super Admin 平台报告；报告 60 秒内生成", "新建", "气隙环境选本地渲染方案（如 reportlab/内置 CSV），不得依赖外部服务"],
        ["N30", "八类正式数据契约：班级、会话（含 state_version、rubric_version）、参与者、点位注册表、训练事件（含 idempotency_key）、AI 提案、评估证据、媒体派发、变更提案", "新建", "作为二期数据库设计与 API 设计的强制字段清单"],
    ],
)

h2("3.6 安全、隐私、治理与无障碍")
table(
    ["编号", "新增要求", "差距性质", "实现要点"],
    [
        ["N31", "教职工 SSO/MFA、学生短期 token、学校/班级多租户隔离；Super Admin 管理组织、模板、AI 策略、数据保留与发布审批", "新建", "现为单租户单 admin；需新增租户模型与认证扩展"],
        ["N32", "数据最小化与化名、保留/删除策略、第三方 AI 数据处理协议、澳洲隐私与儿童安全合规", "治理 / 新建", "离线默认符合最小化；AI 上云部分须单独合规评审"],
        ["N33", "紧急控制：暂停、取消全部模拟动作、重置到 Level 0、禁用音频，学生动作无法覆盖（AT15）", "扩展", "现有暂停/结束可扩展，需补“一键复位 Level 0 + 静音”"],
        ["N34", "全量审计：教师与 AI 的每次变更保留 before/after diff；改进提案走评审流不可自动上线", "新建", "审计表与变更治理工作流"],
        ["N35", "无障碍硬指标：全部新闻片段与 AI 提示配字幕、键盘导航、高对比、响应式、无 AR 头显也能完成评估", "扩展", "前端重设计时纳入验收标准"],
        ["N36", "参数体系扩张：基础设施韧性、响应窗口、警报噪音、恢复延迟、攻击压力、线索数、AI 教练强度/语气、最高严重度上限、安全停止阈值", "扩展", "sessions 表已有部分参数字段，按清单补全"],
    ],
)

h2("3.7 非功能指标与验收基线")
table(
    ["指标", "Brief 目标值", "现状"],
    [
        ["教师建班耗时", "无技术支持 5 分钟内（AT01）", "无班级/模板概念，当前需手工建账号+建会话"],
        ["学生入班耗时", "30 秒（AT02）", "账号密码登录，无入班码机制"],
        ["实时传播延迟", "仪表盘 ≤2 秒、AR 可见 ≤5 秒", "Unity 轮询间隔 1 秒，实测约 1 秒，基本满足"],
        ["并发负载", "40 学生 + 1 教师 + 10 点位 + TV1", "未做负载测试；threading 模式 + SQLite 需压测验证"],
        ["报告生成", "60 秒内", "HTML 即时渲染；PDF/CSV 导出待建"],
        ["断网韧性", "外部 AI 断连后全功能继续（AT20）", "无外部 AI 依赖，天然满足"],
        ["重连恢复", "设备重连对齐最新等级快照、不重复触发（AT10）", "仅 15 秒事件邮箱，无状态快照，需新建"],
    ],
)
para("Brief 共定义 22 条验收测试 AT01–AT22，覆盖建班、入班、权限、定时/成就结束、等级累积、并行场景、TV 映射、"
     "AI 审批管道、提示隔离、停止权、分数可复现、个人报告、排名、提案治理、断网降级、越权防护、复位保历史等，"
     "建议作为二期每个里程碑的验收用例直接引用。")

# ================= 差距总览与建议 =================
h1("四、差距总览与实施建议")
h2("4.1 新增要求统计")
table(
    ["领域", "新建", "扩展", "协议/治理类", "条目数"],
    [
        ["事件模型（3.1）", "N1、N3", "N6、N7", "N2、N4、N5", "7"],
        ["TV1 公告（3.2）", "N8、N9", "—", "N10", "3"],
        ["入班与编排（3.3）", "N11–N15、N17", "N16", "—", "7"],
        ["AI 管道（3.4）", "N18、N19、N21、N24", "N20、N22、N23", "N21（治理）", "7"],
        ["评估报告（3.5）", "N25–N27、N29、N30", "N28", "—", "6"],
        ["安全治理（3.6）", "N31、N32、N34", "N33、N35、N36", "N32、N34", "6"],
    ],
)
para("合计 36 项要求；其中 N2、N4、N5、N10 涉及网关事件契约与 Unity 桥接的协议变更，"
     "是工程不确定性最高的部分，且与“通信部分保留”的原则存在边界冲突，需先行决策。")

h2("4.2 关键技术决策点（开工前须确认）")
numbered("通信边界：网关与 Unity 是绝对冻结，还是允许向后兼容地新增等级事件、状态快照与公告队列端点（建议允许新增、不破坏现有四类事件）。")
numbered("AI 形态：气隙网络内是否允许本地模型；若不允许，本期 Rogue Admin 仅实现“规则引擎 + 人工审批队列”，LLM 管道留接口待后续。")
numbered("本期范围：建议一期先做 1:1 功能复刻 + 全新界面（含 ARI 规则保留与 EventListener 节流缺陷修复），二期按本文件 N 编号逐项建设。")
numbered("Unity 前置：L5EffectManager 与 W/P 预制体已存在但未接网关，N1–N10 落地前需先完成 Unity 侧事件桥接与资产登记。")
numbered("合规与账号：无密码入班与多租户涉及隐私合规评审；教职工 SSO/MFA 的可用性需与 TAFE IT 确认。")

h2("4.3 建议的分期路线")
table(
    ["阶段", "范围", "对应条目", "交付物"],
    [
        ["一期：复刻换皮", "保留 Flask/SQLite/网关，全面重做前端设计系统；修正已知缺陷；功能与现状 1:1", "现状全部 + N23 基础", "可运行、可演示、可按原 12 步实测验收的新 CMS"],
        ["二期 A：协议与点位", "点位注册表、等级事件契约、状态快照与幂等、Unity 桥接、TV1 片段队列", "N1–N10", "支持 W1–W5/P1–P5 累积等级的事件链路（AT06–AT11）"],
        ["二期 B：教学编排", "无密码入班、班级/模板/花名册、三种结束条件、8 屏信息架构", "N11–N17", "5 分钟开班、30 秒入班（AT01–AT05）"],
        ["二期 C：AI 与评估", "受监管 AI 管道（先规则+审批队列）、六维量规、证据遥测、PDF/CSV 报告、排名", "N18–N30", "AT12–AT20 验收通过"],
        ["二期 D：治理合规", "多租户、MFA、审计 diff、隐私保留、无障碍、40 人压测", "N31–N36", "AT21–AT22 与全量非功能指标达标"],
    ],
)

para("注：本文件全部“现状”描述均来自交付包源码核实；全部“新增要求”均溯及 Brief V1.0 对应章节，"
     "条目编号 N1–N36 可作为后续需求跟踪矩阵（RTM）的主键使用。")

# ================= 保存 =================
out = r"d:\project\legocity\CMS_Replication_Package\CMS_Replication_Package\docs\CMS_现状与新增功能要求说明书.docx"
DOC.save(out)
print("saved:", out)
