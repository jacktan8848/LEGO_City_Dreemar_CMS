# CMS 复刻包 — 交付说明

本包用于在**另一台电脑**上复刻 Dreemar CMS 控制室与 TLR 通信组件。

打包时间：2026-11-23
来源：`/Users/jieyu/Documents/project/legocity/dreemar-ar-legocity-source`

---

## 1. 包内容

```
CMS_Replication_Package/
├── gateway/                  ← 服务器侧（Windows / macOS 均可运行）
│   ├── cms/                  CMS 本体
│   │   ├── app.py            Flask + SocketIO 主程序（路由、游戏引擎、计分 ticker）
│   │   ├── database.py       SQLite 架构 + 种子数据
│   │   ├── gateway_client.py 调用通信组件的 HTTP 客户端
│   │   ├── preflight.py      活动日前自检
│   │   ├── requirements.txt
│   │   ├── templates/        15 个 HTML 模板（各角色面板）
│   │   └── static/           style.css / app.js / socketio.min.js（本地，无 CDN）
│   ├── tlr_gateway.py        通信组件本体：MQTT → JSON 翻译 + HTTP 出口
│   ├── mock-emitter.js       无 MQTT 时的事件模拟器
│   ├── mqtt_test_publisher.py MQTT 测试发布器
│   ├── start_all.bat         Windows 一键启动（Windows 用这个）
│   ├── start_all.command     macOS 一键启动
│   ├── stop_all.command
│   ├── verify.py             交付包自检（37 项检查）
│   ├── verify.bat            Windows 自检入口（双击即可）
│   └── verify.sh             macOS/Linux 自检入口
├── UnityProject/             ← Unity AR 工程（含全部资源与通信脚本）
│   ├── Assets/               1.4GB，156 个 C# 脚本，1574 个 .meta
│   ├── Packages/
│   └── ProjectSettings/
└── docs/                     ← 协议与运行手册
    ├── CMS_BUILD_BRIEF.md        完整技术规格（复刻的唯一权威依据）
    ├── CMS_User_Manual.md        CMS 用户手册
    ├── CMS_Remaining_Features.md 待实现功能
    ├── PROJECT_OVERVIEW.md
    ├── SECURITY_OVERVIEW.md
    ├── DEVICE_TESTING_RUNBOOK.md 设备测试流程
    ├── FACILITATOR_RUNBOOK.md    引导员手册
    ├── TAFE_OPERATOR_GUIDE.md
    └── DEMO_SCRIPT.md
```

---

## 2. 通信架构（复刻时不要改动这条链路）

```
TLR MQTT Broker (172.16.10.93:1883)
    │  订阅 cwag/# 主题
    ▼
tlr_gateway.py (:8080)          ← 通信组件：把 MQTT 消息翻译成 Unity 期望的 JSON
    │  GET /status  (Unity 每秒轮询一次，取走即清空)
    ▼
EventListener.cs (Unity 侧)     ← 事件去重 / 节流 / 优先级分发
    ▲
    │  POST /announce, GET /fire/power|water|clear
CMS (:5000)                     ← 控制室，通过 gateway_client.py 调用网关
```

**唯一集成点就是 HTTP。** CMS 不直接碰 MQTT，Unity 不直接碰 MQTT。

### 事件 JSON 协议

```json
{
  "eventId": "uuid",
  "type": "POWER_STATION_ATTACK",
  "severity": "HIGH",
  "source": "TLR_RANGE/station",
  "ts": "2026-07-10T...",
  "geo": [
    {"anchorId": "SUBSTATION_A", "weight": 0.7},
    {"anchorId": "CBD_FEEDER_1", "weight": 0.3}
  ],
  "meta": {"team": "RED", "note": "power_compromise_station", "advisory": "Stay clear of downed lines"}
}
```

`type` 取值：`POWER_STATION_ATTACK` / `WATER_ATTACK` / `CLEAR_ALL` / `ANNOUNCEMENT`
`severity` 取值：`LOW` / `MEDIUM` / `HIGH` / `CRITICAL`

### MQTT 主题映射

| 主题 | 映射为 | TLR Pi GPIO |
|---|---|---|
| `cwag/wind` | POWER_STATION_ATTACK | 17 |
| `cwag/coal` | POWER_STATION_ATTACK | 2 |
| `cwag/station` | POWER_STATION_ATTACK | 2 |
| `cwag/grid2` | POWER_STATION_ATTACK | 3 |
| `cwag/hydro` | WATER_ATTACK | 27 |
| `cwag/transport` | 仅记录，不触发 | 4 |
| `cwag/emergency` | 仅记录，不触发 | 14 |
| `cwag/school` | 仅记录，不触发 | 20 |

载荷 `"ON"` → 触发攻击；`"OFF"` → 触发对应类型的 CLEAR_ALL。

### 网关 HTTP 端点

| 端点 | 方法 | 作用 |
|---|---|---|
| `/status` | GET | Unity 每秒轮询；返回最新事件并清空。空队列时返回心跳 `{"status":"online",...}` |
| `/fire/power` | GET | 手动触发 POWER_STATION_ATTACK |
| `/fire/water` | GET | 手动触发 WATER_ATTACK |
| `/fire/clear` | GET | 手动触发 CLEAR_ALL |
| `/announce` | POST | 推送自定义 `ANNOUNCEMENT` 事件，body `{"text":"...","severity":"LOW"}` |

---

## 3. 在目标机器上跑起来

### 3.1 前置条件

- Python 3.9+
- Unity 2021.3+（打开 `UnityProject/`）
- **无网络环境**：所有依赖必须提前装好（详见 `docs/CMS_BUILD_BRIEF.md` 的 Air-gapped 章节）

### 3.2 装依赖（务必在有网时做完）

```bash
cd gateway
python -m venv .venv

# Windows
.venv\Scripts\pip install -r cms\requirements.txt
pip install paho-mqtt

# macOS / Linux
.venv/bin/pip install -r cms/requirements.txt
pip install paho-mqtt
```

注意 `requirements.txt` **不含 `paho-mqtt`**——那是通信组件 `tlr_gateway.py` 的依赖，要单独装。

### 3.3 启动

```bash
# Windows：双击 start_all.bat
# macOS：./start_all.command
```

或手动分两个终端：

```bash
cd gateway
.venv/bin/python tlr_gateway.py      # :8080
.venv/bin/python cms/app.py            # :5000
```

浏览器打开 `http://<本机IP>:5000`。

### 3.4 首次运行会自动建库

`cms.db` **不在本包内**（含真实账号与会话记录，已刻意排除）。
首次启动时 `database.py` 的 `init_db()` 会自动创建空库并写入种子账号：

| 账号 | 密码 | 角色 | 说明 |
|---|---|---|---|
| `admin` | `dreemar2026` | dreemar_admin | 活动前**必须**在 Admin 页改掉默认密码 |
| `ari` | 随机（48 位十六进制） | rogue_admin | **系统账号**，供规则型 ARI 顾问自动发提示用。密码随机不可猜，**没有人会用它登录**。见 `database.py` 的 `seed_ari()` |

种子逻辑见 `gateway/cms/database.py` 的 `seed_admin()` / `seed_ari()`。`ari` 的密码不打印到日志，需要时可用 admin 账号在用户页重置。

### 3.5 Unity 侧

用 Unity 打开 `UnityProject/`。场景：`Assets/Scenes/SampleScene.unity`（场景中已挂载 `EventListener`）。

`EventListener.cs` 的 Inspector 参数：

| 字段 | 默认值 | 说明 |
|---|---|---|
| `emitterURL` | `http://localhost:8080` | 改成运行网关那台机器的 IP |
| `pollInterval` | `1.0` | 轮询间隔（秒） |
| `disablePollingInEditor` | `true` | 编辑器 Play 模式跳过 HTTP 轮询；改 false 才能在编辑器里联调 |

---

## 3.6 交付包自检（**解压后第一件事**）

包里带了自检脚本。解压后先跑一次，确认环境就绪：

```bash
# Windows：双击 gateway\verify.bat
# macOS / Linux：
cd gateway && ./verify.sh
```

它会检查 37 项：

| 分类 | 检查内容 |
|---|---|
| 文件结构 | 9 个关键文件是否齐全、模板数量 ≥10、确认 `cms.db`/`.secret_key` **未被误打包** |
| Python 环境 | 版本 ≥3.9、6 个依赖是否安装、操作系统 |
| 端口占用 | 5000 / 8080 是否空闲 |
| MQTT 连通 | broker 能否解析与连接 |
| 源码完整性 | 5 个 `.py` 语法编译 + 13 个 Jinja 模板语法渲染 |
| Unity 工程 | 工程结构、`EventListener.cs` 是否存在、`.cs`/`.meta` 数量、Unity 版本 |

退出码 **0 = 环境就绪**；非 0 则列出所有 FAIL 项。

> 自检脚本用**包内 venv** 的 Python 运行（`verify.bat`/`.sh` 会自动优先选 `.venv`）。
> 如果提示缺依赖，按提示执行：
> ```bash
> python -m venv .venv
> .venv/bin/pip install -r cms/requirements.txt
> pip install paho-mqtt
> ```

---

## 4. 联调验证（没有真 MQTT 时）

包内带了 `mock-emitter.js` 和 `mqtt_test_publisher.py`，可在没有 TLR 硬件时验证全链路。

**方式 A — 用 mock 模拟网关**（不需要 MQTT）：

```bash
cd gateway
node mock-emitter.js
```

**方式 B — 用真实网关 + MQTT 测试发布器**：

```bash
cd gateway
.venv/bin/python tlr_gateway.py          # 终端 1
.venv/bin/python mqtt_test_publisher.py   # 终端 2
```

**验证 CMS → 网关 → Unity 打通**：

```bash
curl http://localhost:8080/status
curl http://localhost:8080/fire/power
curl -X POST http://localhost:8080/announce \
  -H "Content-Type: application/json" \
  -d '{"text":"Test announcement","severity":"LOW"}'
```

Unity 侧应在 1 秒内响应。

**预检脚本**（活动前跑）：

```bash
cd gateway
.venv/bin/python cms/preflight.py
```

退出码 0 = 可以启动。它会检查端口占用、Python 依赖、MQTT broker 连通性。

---

## 4.4 CMS HTTP API 参考（复刻时用得上）

以下端点已实测可用。CMS 前后端交互几乎全部走 JSON API。

| 方法 | 端点 | 作用 | 所需角色 |
|---|---|---|---|
| POST | `/api/users` | 创建账号 `{username,password,role,display_name}` | dreemar_admin |
| POST | `/api/users/<id>/delete` | 删除账号 | dreemar_admin |
| POST | `/api/users/<id>/password` | 重置他人密码 | dreemar_admin |
| POST | `/api/me/password` | 改自己密码 | 任意登录用户 |
| POST | `/api/sessions` | 创建会话 `{name,difficulty}` | teacher / admin |
| POST | `/api/sessions/<id>/status` | 切换状态 `{status}` | teacher / admin |
| POST | `/api/sessions/<id>/params` | 设置时限/目标数/工具数 | teacher / admin |
| POST | `/api/sessions/<id>/difficulty` | 调难度 | teacher / admin |
| POST | `/api/sessions/<id>/assign` | 分配队伍 `{user_id,team}` | teacher / admin |
| POST | `/api/sessions/<id>/scores` | 手动改分 | teacher / admin |
| GET | `/api/state/<id>` | 当前战况快照 | 参与会话的用户 |
| GET | `/api/my_session` | 当前用户被分配的会话 | 任意登录用户 |
| POST | `/api/attack` | 红队攻击 `{action,session_id}` | red_team |
| POST | `/api/defence` | 蓝队防守 `{action,session_id}` | blue_team |
| POST | `/api/announce` | TV 公告 `{text,severity,session_id}` | teacher / rogue_admin |
| POST | `/api/hint` | 发送提示 `{team,message}` | teacher / rogue_admin |
| POST | `/api/complication` | 制造状况 | rogue_admin |
| POST | `/api/rogue/severity` | 调严重度 | rogue_admin |
| POST | `/api/rogue/security` | 调安全等级 | rogue_admin |
| POST | `/api/rogue/nudge` | 推一把任一方 | rogue_admin |

SocketIO 事件（服务端 → 客户端）：`attack_fired` / `defence_deployed` / `score_update` / `chat_message` / `announcement` / `session_status` / `hint_sent`
客户端 → 服务端：`connect` / `join` / `disconnect` / `chat_message`

所有客户端加入房间 `session_<session_id>`。

---

## 5. 已验证的端到端流程（2026-11-23 实测）

以下流程在打包后的副本上完整跑通，可作为另一台机器的验收标准：

```
1. 启动 → 自动建 cms.db + 种子 admin / ari
2. GET /            → 302 → /login
3. POST /login      → 302 → /admin        （admin / dreemar2026）
4. POST /api/users  → {"ok":true,"user_id":3}   建 red1 (red_team)
5. POST /api/users  → {"ok":true,"user_id":4}   建 blue1 (blue_team)
6. red1 登录        → 302 → /red ；GET /red → 200
7. POST /api/sessions            → session_id=1
8. POST /api/sessions/1/assign   → {"ok":true}   red1→red, blue1→blue
9. POST /api/sessions/1/status   → {"ok":true}   status=active
10. red1 POST /api/attack {"action":"power_attack"}
        → {"ok":true,"red_score":5}
        → 网关 /status 立刻可取到 POWER_STATION_ATTACK / HIGH 事件
        → scenario_state: red_score=5, active_attack=power
11. blue1 POST /api/defence {"action":"emergency_response"}
        → {"ok":true,"red_score":0,"blue_score":15}
        → 网关队列出现 CLEAR_ALL 事件
12. POST /api/announce → {"ok":true}
        → events 表记录: severity_change / attack / defence / announcement
```

角色隔离同时验证通过：admin 访问 `/red` `/blue` `/rogue` 被 302 拦截；未登录访问 `/teacher` 被 302 到 `/login`；错误密码登录返回 200（停留在登录页）而非 302。

---

## 5.5 复刻时的关键约束

1. **通信组件是 sacred** — 不要重写 `tlr_gateway.py`。CMS 只能新增 `/announce` 端点，其余保持原样。
2. **Unity 工程是 sacred** — 复刻时不要改 AR 效果逻辑，CMS 通过 HTTP 触发即可。
3. **SQLite only** — 不要引入 PostgreSQL / MySQL / Redis。
4. **无 CDN** — 所有 CSS/JS 必须本地提供（`static/socketio.min.js` 已含在包内）。
5. **单服务器** — CMS 与网关跑在同一台 Windows 机器上。CMS 端口 5000，网关端口 8080。
6. **Flask-SocketIO async_mode 用 `threading`**（不是 eventlet/gevent，Windows 上更稳）。
7. **MQTT broker 不可达时网关必须仍保活 HTTP** — 本包中的 `tlr_gateway.py` 已合并该改进（见下方 §6）。

---

## 6. 已应用的改进：MQTT 离网容错

原始 `tlr_gateway.py` 在 broker 不可达时，HTTP 服务线程是 **daemon 线程**且 MQTT 用的是阻塞式 `connect()`：

```python
http_thread = threading.Thread(target=run_http_server, daemon=True)   # daemon = 进程退出即死
...
client.connect(MQTT_BROKER, MQTT_PORT, MQTT_KEEPALIVE)                # 阻塞，broker 不通就抛异常
client.loop_forever()
```

后果：战演现场若 broker 未上线（离网、无 Tailscale、CWAG 断网），**整个网关进程会退出**，CMS 连不上 `:8080`，CMS 里的手动攻击按钮和 `/announce` 全部失效。

**本包已合并修复**（与 `gateway/tlr_gateway 2.py` 中的版本逐字节一致）：

```python
http_thread = threading.Thread(target=run_http_server, daemon=False)  # 非 daemon，进程靠它保活
...
client.connect_async(MQTT_BROKER, MQTT_PORT, MQTT_KEEPALIVE)          # 异步连接，不阻塞
client.loop_forever(retry_first_connection=True)                      # paho 自行无限重试
```

行为变化：
- broker 不可达 → HTTP 照常服务，MQTT 在后台静默重连
- broker 恢复 → 自动接上实时事件流，无需重启
- 进程不再因 broker 故障而退出

**已实测验证**（broker 指向 RFC 保留的不可路由地址 `203.0.113.99`）：

```
GET  /status    → 200  {"status":"online", ..., "broker":"203.0.113.99:1883"}
GET  /fire/power → 200  事件正常入队
POST /announce   → 200  {"ok": true}
GET  /status     → 返回 POWER_STATION_ATTACK / HIGH（Unity 可正常取走）
进程存活，未崩溃
```

原仓库里的 `gateway/tlr_gateway 2.py`（旧版副本）已排除在包外——其改进已并入 `tlr_gateway.py`。

---

## 7. 环境信息（供对照）

| 项 | 值 |
|---|---|
| 原机 CMS 地址 | `http://0.0.0.0:5000` |
| 原机网关地址 | `http://0.0.0.0:8080` |
| MQTT Broker | `172.16.10.93:1883`（无认证，QoS 0） |
| 战演 Wi-Fi | `CWAG_CITY-WIFI` / `1620$ CONTROL.` |
| VLAN | 100（完全隔离，无互联网） |
| 终端设备 | iPad Pro 12.9"（浏览器）、讲师笔记本 |
| 原始 MQTT 映射来源 | TLR 树莓派源码，2026-07-10 现场确认 |

---

## 8. 打包时已排除的内容

| 项 | 原因 |
|---|---|
| `gateway/cms/cms.db` | 含 11 个历史会话、聊天记录、4 个带密码哈希的真实账号 |
| `gateway/cms/.secret_key` | Flask session 密钥，目标机首次运行自动生成 |
| `gateway/cms/logs/`、`cms.log` | 运行日志 |
| `gateway/cms/.venv/` | 虚拟环境（需按 §3.2 重建） |
| `gateway/*.pid`、`gateway.log` | 运行时状态 |
| `__pycache__/` | Python 字节码缓存 |
| `UnityProject/Assets/_Recovery/` | Unity 崩溃恢复临时目录 |
| `gateway/tlr_gateway 2.py` | 旧版副本（其 MQTT 容错改进已并入 `tlr_gateway.py`，见 §6） |
| `gateway/Project Proposal - *.pdf` | 商业文档 |
| 根目录 `*.docx` 商务/合同文件 | 私人与财务文件 |

---

## 9. 已知的移植注意事项

1. **`.secret_key` 不在包内** — 首次启动自动生成新密钥，已有浏览器 session 会失效（需重新登录），这是预期行为。
2. **MQTT broker IP `172.16.10.93`** 写死在 `tlr_gateway.py` 顶部。如果目标环境 broker 地址不同，改那里的 `MQTT_BROKER` 常量。
3. **Unity 需要重新导入资源** — 首次打开 `UnityProject/` 时 Unity 会重建 `Library/`（约 1-2GB，取决于磁盘）。包内不含 `Library/`。
4. **Unity 许可证** — 目标机需要有效 Unity 许可证，且 iOS 构建模块（ARFoundation + iOS Build Support）需已安装。
5. **Unity 工程 `Packages/manifest.json`** 指定了依赖版本，目标机需能访问 Unity 包仓库；若离线，需提前把包缓存下来。
