# CMS 合同功能——外部输入资料索取清单

- **目的**：列出"完整构建《确认合同.pdf》全部 CMS 功能（CMS-001~071 / CT01~CT24）"仍需从外部取得的资料；包内已具备者不计入索取。
- **依据**：合同附件1E.4《外部依赖登记》、附件4《资产与责任》、附件1A，并结合 2026-11-23 对交付包（含 `UnityProject/`）的实证核查。
- **2026-11-28 复核**：`StreamingAssets/P1.mp4…P5.mp4、W1.mp4…W5.mp4` 十个视频均已提供，`l5_manifest.json` 已有 W3/W5 登记；下方 E1/E2 的历史“缺媒体/缺登记”描述已过时，不再索取或重复制作。十个新闻的内容审批、物理 TV1 位姿、现场锚点、真实 TLR 契约及 iPad 签名仍为外部/现场待验项。
- **原则（合同 1D.5/1E.4）**：外部输入未到位不得停摆，一律先用占位件/协议等价模拟器交付并标注 mock/live；现场日期与凭证可后补，代码与文档 12/1 前仍须全量交付。

## 一、包内已具备、无需索取（先消除误判）
| 能力 | 包内证据 |
|---|---|
| 10 点位 L5 特效预制体 | `UnityProject/Assets/LEGO_L5_Export/Prefabs/` 下 P1–P5、W1–W5 共 10 个 `*_L5.prefab` 齐全 |
| 特效 ID 与资产路径登记 | `LEGO_L5_Export/Resources/L5FxIds.txt`（含 P1–P5、W1–W5 的 FX id 与 prefab 路径） |
| L5 点位状态机/播放/放置系统 | `L5EffectManager.cs`、`L5PlacementStore/Exporter/Json.cs`、`L5Catalog.asset`、`l5_manifest.json` |
| 新闻播放组件 | `MobileARTemplateAssets/Scripts/TVAnnouncerUI.cs` |
| 网关事件轮询入口 | `TextMesh Pro/scripts/EventListener.cs`（当前仅识别 4 类事件，见第三节内部待办） |
| 1 个新闻样片 | `StreamingAssets/LEGO_P1_NEWS.mp4`（仅 1 个，其余 9 个缺） |
| 环境音/特效音 | `Resources/Audio/`、ProceduralLightning 雷声库等 |
| CMS 现状源码与全部技术文档 | `gateway/cms_v2/`、`docs/` 全套 md/pdf/docx |

## 二、必须外部输入的资料（按主题）

### E1 新闻媒体与脚本 —— 阻塞 CMS-042/043、CT12、AT06/07　【P0】
| # | 需索取资料 | 提供方 | 不到位的临时交付 |
|---|---|---|---|
| E1-1 | **10 条新闻脚本全文**（Water News 1–5、Power News 1–5），含标题、正文、字幕文案 | Dreemar（合同附件4 明确供 ten scripts） | 先用占位文案+可编辑新闻包，审批后替换 |
| E1-2 | **9 个缺失的新闻成片**（视频/音频），现仅 P1 一个 mp4；含配音与字幕文件（srt/vtt） | Dreemar 内容审批 / 媒体制作方 | 获批占位片，CMS 队列与映射逻辑先全量做完 |
| E1-3 | 内容/艺术审批确认（适合儿童、AT07 音频+字幕质量） | Dreemar | 占位件标 "pending approval" |
| E1-4 | TV1 在乐高城的**唯一物理点位**确认与拍摄朝向 | 校方现场+Dreemar | 先用逻辑 TV1 标识，现场校准 |

### E2 物理 AR 位姿与点位登记 —— 阻塞 CMS-017/018/044、CT04/05/06/13、AT01–05/15　【P0】
| # | 需索取资料 | 提供方 | 不到位的临时交付 |
|---|---|---|---|
| E2-1 | **10 点位真实物理位姿**（位置/旋转/缩放/高度），L5Placement 系统在但包内**无已导出的位姿 JSON 数据**，需现场测量 | 校方现场访问（1E.4：on-site measurements） | 注册表结构先建、坐标留空，模拟器先跑 |
| E2-2 | **补全 `l5_manifest.json` 缺登的 W3、W5 条目**（prefab 资产已在，缺 controller/director/timeline 登记；P 系列与 W1/W2/W4 已登记） | Unity 侧/现场确认 | 按 P 系列同构先建占位登记 |
| E2-3 | **两台 iPad 固定观察点位**、机型与 iPadOS 版本（合同 Schedule 1A 签署项） | Dreemar/校方 | 先按通用 iPad 分辨率开发适配 |
| E2-4 | Marker 标记图 artwork 与现场摆放位置图（11-location marker map） | 现场+设计 | 用临时 marker，现场替换 |
| E2-5 | 现场校准窗口与现场联系人、允许的测量时间 | 校方 | 办公室 marker 预演（合同允许作技术预览，不算验收） |

### E3 TLR 真实接口契约 —— 阻塞 CMS-069/070/071、CT16、1D.5　【P1】
| # | 需索取资料 | 提供方 | 不到位的临时交付 |
|---|---|---|---|
| E3-1 | TLR 批准的**接口规范**：MQTT 主题完整清单、每条消息 schema/字段、QoS、大小写约定 | TLR/校园 IT 书面许可 | 协议等价模拟器（合同明确允许），全量 mock 测试 |
| E3-2 | Broker 连接方式、**认证方式、设备证书**（现包内硬编码 172.16.10.93:1883 无认证） | TLR/校园 IT | 配置项预留、密钥密存，先用无认证 mock |
| E3-3 | **站点访问矩阵**（哪些主题/靶机允许 CMS 触达） | TLR owner | 矩阵框架先写、访问项标 pending |
| E3-4 | 联调测试窗口与可用权限 | TLR/校园 IT | 记录"未做 live 测试"，不以 mock 冒充实测（合同明令） |

### E4 学校现场与验收 —— 阻塞 CT24、AT15　【P2】
| # | 需索取资料 | 提供方 | 不到位的临时交付 |
|---|---|---|---|
| E4-1 | 学校 UAT/课堂演示的**访问时间窗口**（CT24） | 校方 | 12/1 前完成全部内部/模拟/独立复现测试，现场日期另记 |
| E4-2 | 现场 LAN 条件（SSID/VLAN/网段/防火墙端口 5000、8080 放行） | 校园 IT | 按 CWAG_CITY-WIFI 既有参数预设 |
| E4-3 | 现场观察记录人与验收反馈渠道 | Dreemar | 缺陷登记表先行 |

### E5 设备与签名（影响 iPad 端交付，非纯 CMS 后端）　【P1】
| # | 需索取资料 | 提供方 | 不到位的临时交付 |
|---|---|---|---|
| E5-1 | 两台 iPad 确切机型/iPadOS（Schedule 1A 签署） | Dreemar | 通用 iOS 构建 |
| E5-2 | **付费 Apple Developer 账号**（免费账号 7 天过期，长期交付硬性要求，PROJECT_OVERVIEW 标注 pending） | Dreemar | 开发期用本地签名，交付前必须落实 |
| E5-3 | 若 Schedule 1A 指定 Android：目标设备型号与 ARCore 支持确认 | Dreemar | Stage1 无 Android 要求，暂不投入 |

### E6 政策与规则确认（合规与验收口径）　【P1】
| # | 需索取资料 | 提供方 | 不到位的临时交付 |
|---|---|---|---|
| E6-1 | **数据保留/删除策略的具体期限与默认值**（CMS-005 要求可配置，但政策基线需校方定） | 校方/Dreemar | 先做成可配置项+保守默认（如学期末删除），待确认 |
| E6-2 | 澳洲儿童安全/隐私的**书面合规细则**（化名、最小化已在做，需校方认可口径） | 校方 | 按最小化原则实现，留合规评审接口 |
| E6-3 | **计分规则表的书面基线确认**（CMS-046 要求可编辑+确定性复算；现有源码精确分值需 Dreemar 书面确认即验收算法，避免验收争议） | Dreemar | 把现有分值做成可编辑规则表并附算法说明待签认 |

> 注：SSO/MFA、多租户、六维教育量规、AI 管道等属**超合同排除项**（见项目规则与 RTM），不列入本索取清单。

## 三、包内技术待办（非外部输入，但阻塞联调，需排期）
1. **Unity 事件桥接未接线**：`EventListener.cs` 现仅识别 POWER_STATION_ATTACK / WATER_ATTACK / CLEAR_ALL / ANNOUNCEMENT 四类、按四档 severity 处理；**无 Level 0–5、无 W1–W5/P1–P5 点位解析**。需把网关新 level 事件接到已存在的 `L5EffectManager`（对应 CMS-044/053）。
2. **`l5_manifest.json` 登记不完整**：缺 W3、W5 两个点位条目（预制体本身齐全）。
3. **EventListener 节流缺陷**：`GetCurrentEventType()` 返回 eventId 而非 type，重复/节流判断失效（复刻时需修正，CMS-053 幂等要求）。
4. **网关协议边界需决策**：level 状态快照/幂等字段是新增向后兼容适配器，还是走书面协议变更（合同 1D.5：默认不改网关）。

## 四、建议的对接动作（可直接发给 Dreemar/校方/TLR）
1. 发一份正式《外部依赖请求函》，按 E1–E6 编号逐项索要，并注明每项阻塞的 CMS-ID 与 CT 用例。
2. 对 E1、E2、E3 三项 P0/P1，要求对方给出**预计提供日期**；逾期即按合同走占位/模拟器交付并书面记录。
3. 每项资料到位后在本清单回填"到位日期/版本/存放位置"，作为 1D.6 可追溯登记与 CT 证据的一部分。
