# 局域网 CMS 与 iPad 联调说明书

> **适用工程**：`gateway/cms_v2/` + `UnityProject/Assets/Demo/LegoCityDemo/Scenes/DemoScene.unity`  
> **适用日期**：2026-11-29；如源码或配置入口变化，以实际源码为准。  
> **用途**：在本地局域网内安装 Development Build，连接 CMS，调试十点位权威状态、TV1 屏幕播放和断线恢复。  
> **不是**：真实 TLR 授权联机、学校正式部署、双 iPad 验收通过或 CT24 现场验收证明。

## 1. 先理解连接方式

本轮使用 **DemoScene 直接轮询 CMS**：

```text
教师浏览器 ─┐
           ├─> Windows 上的 CMS v2 <── HTTP 轮询 ── iPad 1 / iPad 2
学生浏览器 ─┘          │
                       └─> SQLite 测试数据库、事件、审计、TV1 队列
```

- iPad 必须明确配置 CMS 电脑的局域网 IP 和端口；同一 Wi-Fi 不代表 App 能自动发现 CMS。
- CMS 示例地址为 `http://192.168.1.50:5000`，实际使用时替换 IP、端口和会话 ID。
- iPad 上**不能**使用 `localhost` 或 `127.0.0.1`，它们指向 iPad 自身。
- 本流程不启动旧 `gateway/tlr_gateway.py`，不使用旧 `:8080/status`，不修改 `gateway/cms/` 或 `gateway/tlr_gateway.py`。
- `unity_sync_mode=direct_poll` 只改变 Unity 获取快照的方式；真实 TLR 输入仍未授权，所有模拟来源保持 `mock / liveVerified=false`。

## 2. 设备和资料准备

| 项目 | 要求 | 完成确认 |
|---|---|---|
| Windows 电脑 | 运行 CMS；接入与 iPad 相同且允许设备互访的 LAN；建议有线连接 | 记录实际 IPv4 |
| Mac | Unity `6000.3.11f1`、iOS Build Support、兼容的 Xcode | 记录版本 |
| iPad | 支持目标 iPadOS；USB 连接 Mac；安装 Development Build | 记录机型、iPadOS、UDID |
| Apple 签名 | iPad 已加入开发者账号；有效 Development 证书和 Provisioning Profile | 不以免费账号做长期交付 |
| CMS 运行环境 | Python 3.11 和 `gateway/cms_v2/requirements.txt` 依赖；气隙机器用离线包 | `py -3.11 --version` |
| Unity 工程 | 包含当前未提交的 CMS 接入代码和 StreamingAssets 中的 P1–P5/W1–W5.mp4 | 核对构建来源 |
| AR 点位数据 | 合法、已锁定、已保存的 placement JSON；不是测试脚本虚构的快照 | 记录文件版本 |
| 实体标记 | 名称/版本与 Unity Reference Image Library 的 `LegoCity` 匹配；尺寸、朝向和现场光照固定 | 拍照记录 |
| 测试管理 | 指定 Unity、CMS、现场记录人员；准备录屏、日志和缺陷表 | 记录负责人 |

**版本注意**：当前 Unity 工作树存在未提交修改。复制到 Mac 时必须包含这些修改，不能只拉取旧提交。不要复制 `Library/`，也不要在 Windows 上启动第二个 Unity 实例覆盖正在使用的工程。

## 3. 网络与 Windows CMS 准备

### 3.1 固定 CMS 主机地址

1. 让网络管理员为 Windows CMS 主机设置固定 IPv4 或 DHCP 地址预留。
2. 在 Windows PowerShell 执行 `ipconfig`，记录正确网卡的 IPv4、SSID/LAN 和端口。
3. iPad 和 Windows 必须能互访。访客 Wi-Fi、AP Isolation、Client Isolation 或限制性 VLAN 会阻止连接。
4. 只开放测试所需的最小端口；下面以 CMS TCP `5000` 为例，实际端口按批准值调整。
5. 如需创建 Windows 防火墙规则，由授权管理员在“Windows Defender 防火墙 → 高级安全 → 入站规则”中新增：程序/端口限定到本次 CMS 服务、配置文件限定为实际专用网络。测试结束后删除临时规则，不直接关闭整台机器的防火墙。

### 3.2 使用隔离数据库启动可供 iPad 访问的 CMS

**不要直接运行 `tests/run_isolated_server.py` 给 iPad 使用**：它固定监听 `127.0.0.1`，只适用于本机测试。也不要直接运行默认 `app.py` 后使用开发库 `cms.db` 做联调。

下面的 PowerShell 示例只在当前进程内生成随机临时 Token、创建临时 SQLite，并监听 `0.0.0.0`。它不写入真实 TLR 凭证，不修改开发库。命令应在 `gateway/cms_v2/` 目录执行。

```powershell
# 进入 CMS v2 目录；路径按实际工作区调整
Set-Location 'd:\project\legocity\CMS_Replication_Package\CMS_Replication_Package\gateway\cms_v2'

# 可选：已有依赖环境则跳过；离线机器使用经批准的离线 wheel
py -3.11 -m pip install -r requirements.txt

# 生成仅用于本次隔离测试的随机 Token；不要打印、提交或写入报告
$bytes = New-Object byte[] 32
[Security.Cryptography.RandomNumberGenerator]::Fill($bytes)
$env:CMS_UNITY_VIEWER_TOKEN = [Convert]::ToBase64String($bytes)

# 本次 DemoScene 使用 Unity 直接轮询；TLR 不进入 live 模式
$env:CMS_UNITY_SYNC_MODE = 'direct_poll'
$env:CMS_TLR_INPUT_MODE = 'disabled'
$env:CMS_PORT = '5000'
$env:PYTHONIOENCODING = 'utf-8'

# 创建独立临时库，再启动监听局域网的隔离 CMS
py -3.11 -c "import tempfile; from pathlib import Path; import database as db; db.DB_PATH=Path(tempfile.mkdtemp(prefix='cms_ipad_lan_'))/'cms.db'; db.init_db(); db.create_user('teacher1','demo1234','teacher','LAN Test Teacher'); db.create_user('red1','demo1234','red_team','Attacker Test'); db.create_user('blue1','demo1234','blue_team','Cyber Team Test'); print('LAN_ISOLATED_DATABASE='+str(db.DB_PATH),flush=True); import app; [app.socketio.start_background_task(task) for task in (app.score_ticker,app.timer_ticker,app.instruction_ticker,app.ari_ticker)]; app.socketio.run(app.app,host='0.0.0.0',port=5000,debug=False,use_reloader=False,allow_unsafe_werkzeug=True)"
```

保留启动输出中的 `LAN_ISOLATED_DATABASE` 路径，用于备份和恢复排查。不要删除它或默认开发库。

**临时初始化账号**：本示例包含 `admin / dreemar2026` 和 `teacher1 / demo1234`。它们仅限一次性隔离测试，启动后由管理员修改；不得用于生产、公网或正式学校部署。关闭终端会停止服务；重新执行会新建空数据库，如需保留会话，应在停止前完成导出/备份，或按第 8 节用原数据库恢复。

### 3.3 创建和启动测试会话

1. Windows 浏览器访问 `http://127.0.0.1:5000/login`，以教师账号登录。
2. 进入 **Sessions**，创建测试会话，水电双场景选择 **`MIXED`**（Brief 的 Combined 在 CMS 中对应此枚举），明确难度和时限。
3. 记录系统返回的 **Session ID**，后续 iPad 配置使用同一个 ID。
4. 如需学生端联动，先创建学生账号、分配红/蓝队伍；确认等候室不能执行玩法。
5. 点击 **Start / Resume**，使会话进入 `active`。
6. 教师进入 **Teaching Tools → Incident Authority Control**，确认页面能读取 Power/Water 权威状态和 TV1 队列。
7. 先不要将任何 mock 结果称为真实 TLR 结果。

### 3.4 先用另一台设备检查网络

在 iPad Safari 或另一台同 LAN 设备浏览器访问：

```text
http://192.168.1.50:5000/login
```

把地址替换为实际值。能看到 CMS 登录页，才继续安装和配置 Unity。浏览器可以访问不代表 Viewer Token 正确，但可排除大部分 IP、端口和防火墙问题。

## 4. 用 Mac 构建新版 App，并安装到 iPad

> Windows 电脑可以直接运行 CMS，但不能直接生成 iOS 安装包。Unity 的 iOS 构建和 Xcode 签名仍需一台装有 Xcode、iOS 开发模块的 Mac；已有可测试的新版 IPA 时，可直接按本机现有分发方式安装。

### 4.1 准备工程

1. 将当前完整 `UnityProject/` 复制到 Mac，排除 `Library/`、临时日志、测试数据库和本地凭证。
2. 确认十个视频位于 `UnityProject/Assets/StreamingAssets/P1.mp4`…`P5.mp4`、`W1.mp4`…`W5.mp4`。
3. 用 Unity Hub 选择 **6000.3.11f1** 打开工程，等待导入完成；Console 中不得有阻断构建的 C# 编译错误。
4. 打开 **File → Build Settings**，切换到 **iOS**。
5. 确认 **`Assets/Demo/LegoCityDemo/Scenes/DemoScene.unity` 已启用且位于场景列表第 0 位**，避免启动到旧 `SampleScene`。
6. 正式使用可不勾选 **Development Build**，`CMS connection` 在 Release 也可用。若需详细 Tracker、日志和版本诊断，再勾选 **Development Build**，必要时选择 **Script Debugging**；受保护的 `Operator` 页面只在 Debug/Development Build 出现。
7. 记录新的版本号和构建号；不要沿用旧包号造成现场版本混淆。
8. 构建 Xcode 工程。

### 4.2 签名并安装

1. 用 Xcode 打开生成的 `.xcodeproj`；如工程提供 `.xcworkspace`，优先按实际依赖要求打开工作区。
2. 用 USB 连接并解锁 iPad，选择“信任此电脑”。
3. Xcode 选择该实体 iPad，**不要选 Simulator**。
4. 在 **Signing & Capabilities** 选择经批准的 Team，使用 Development 签名，确认 Bundle Identifier 与 Provisioning Profile 匹配。
5. 检查相机权限说明已存在；当前 Unity 工程的 `cameraUsageDescription` 为检测 LEGO Marker。
6. 因使用局域网 HTTP，构建/发布前由 iOS 负责人核查 ATS 与 `NSLocalNetworkUsageDescription` 等实际生成配置；不得为省事全局放开不安全的任意网络加载，正式部署优先采用学校批准的 HTTPS 或受控 LAN 安全方案。
7. 点击 **Run (⌘R)** 安装并启动。此时无需先导出 IPA。
8. 首次启动时允许 **相机** 和 **本地网络** 权限。若误拒绝，到 iPad **设置 → 隐私与安全性 → 相机 / 本地网络** 中重新允许。
9. 如需 IPA，再在 Xcode 使用 **Product → Archive → Distribute App → Development**，只分发给已登记设备。IPA 导出不是 USB 调试的必经步骤。

## 5. 可选：首次 Operator 诊断口令设置

当前 `CmsViewerSettings.cs` 只在 `UNITY_EDITOR` 下读取 `CMS_UNITY_ENDPOINT` 等环境变量；**iPad 不会继承 Windows 或 Mac 的环境变量**。正式 Release 和 Development 均通过 App 右下角 `CMS connection` 填写地址、Session ID、Device ID 和 Token，不依赖电脑环境变量或预置配置文件。

当前 `CmsOperatorDiagnostics.cs` 的安全门为：

- 仅在 Debug/Development Build 中创建 `Operator` 按钮；
- 首次直接在 iPad 设置带盐保存的本机操作员凭据，不需要从电脑预置文件；
- 没有默认密码，不能绕过或猜测密码；
- 成功解锁后仅维持约 300 秒配置窗口。

**普通连接不需要初始化，也不需要 Operator 口令。** 如果不需要调试诊断，跳过本节，直接按第 6 节的 `CMS connection` 操作。

只有首次使用 Debug/Development Build 的 `Operator` 诊断时，才按以下步骤设置本机口令：

1. 点击 **Operator**，在首次设置界面输入 12–128 位口令，并在 **Confirm new passphrase** 中再次输入。
2. 点击 **Set up**。该口令只用于解锁本设备的诊断功能，CMS 不保存这个口令，教师密码和 Viewer Token 也不能替代它。
3. 口令保存后可直接进入诊断页面；以后点击 **Operator**，输入该口令并点击 **Unlock**。
4. 不要把口令写进源码、截图、Git 或共享文档。忘记口令时可使用第 10 节的本机重置方法。

`Operator` 页面也保留连接字段，方便开发者排查；但普通联网不需要经过它。

## 6. 在 iPad 上填写 CMS 地址（Release 和 Development 相同）

1. 打开 `LEGO City AR`，确认启动的是 `DemoScene`。
2. 点击界面右下角的 **`CMS connection`**，不需要输入 Operator 密码。
3. 在 **`CMS Device Connection`** 页面填写：

| 字段 | 示例 | 说明 |
|---|---|---|
| `CMS endpoint` | `http://192.168.1.50:5000` | 只填协议、IP、端口；不要追加 `/api/unity/...` |
| `Session ID` | `1` | 填教师实际创建并启动的会话 ID，不一定是 1 |
| `Device ID` | `ipad-1` | 两台 iPad 分别使用 `ipad-1`、`ipad-2`，不可同名 |
| `Viewer token (write only)` | 本次临时随机 Token | 与 CMS 环境变量一致；不是教师密码或 Operator 口令 |

4. 点击 **Save / Connect**。Token 不回显；CMS 地址等配置会保存到本机 `cms_viewer.json`。以后只改 Server IP 时可以保留已保存的 Token，不需要重填。
5. 观察 `Source` 和 `Connection` 状态；点击 **Close** 返回主界面。需要停止轮询时点 **Disconnect**，不会删除已保存配置。
6. Debug/Development 构建可通过 `Operator` 进一步检查状态：
   - `Source` 应为 `CMS direct_poll`；
   - `Connection` 应从 Connecting 变为 CMS 已连接状态；
   - `Last successful snapshot` 持续更新；
   - 教师 **Unity/TLR Recovery & Diagnostics** 应显示 `direct_poll`、`mock`、`liveVerified=false`。
7. 如果是 `ViewerConfigurationRequired`、`HTTP 403` 或 `SnapshotUnavailable`，先看第 10 节，不要反复点击制造重复事件。

## 7. 准备 AR 点位，再让 CMS 控制显示

### 7.1 没有合法 placement 时

CMS 可以成功连接，但十点位不会显示，这是设计上的安全门，不一定是网络故障。可能看到：

```text
PreparedCompositionCount = 0
ActiveSiteCount = 0
PresenterReady = False
Import saved data first, then select CMS mode.
```

### 7.2 首次现场标定

1. 退出 CMS 模式，进入 **Edit**。
2. 扫描实体 `LegoCity` Marker，保持标记平整、无遮挡、光照稳定。
3. 按已批准的点位图逐个配置 P1–P5、W1–W5 及其需要的 Level 组合。
4. 每个点位的位置、旋转、缩放/范围、子特效、音频等完成后，执行 **Locked / 锁定**。只保存但未锁定的内容不能作为 CMS 正式呈现依据。
5. 点击 **Save all data**，再点击 **Export saved data** 导出 placement JSON；保留原文件副本，记录点位版本、扫描标记版本和现场照片。
6. 编辑/触控当前仍有已知回归风险。若无法稳定锁定、拖动或保存，停止登记该点位通过，记录缺陷，不用截图或强行改 JSON 冒充标定成功。

### 7.3 在另一台 iPad 复用标定

1. 通过批准的本地方式把 placement JSON 放到目标 iPad 可访问的 **文件** 中。
2. 点击 **Import saved data** 选择该文件。
3. 确认导入点位数和锁定子特效数量符合预期。
4. 选择 **CMS** 模式，重新扫描同一版本的实体 Marker。导入或扫码只准备休眠组合，**不应自动播放攻击**。
5. 等状态显示 `CMS mode effects are ready. Waiting for CMS show/hide.` 后，才在教师端发起测试。

## 8. 按顺序执行联调测试

以下每一步均记录：构建号、iPad 型号/iPadOS、Session ID、时间、实际结果、截图/录屏、日志和 Pass/Fail/Blocked。不得只写“正常”。

### 8.1 未准备时不误显示

- 删除/不导入合法 placement 的全新测试安装中，CMS 设置一个 Level。
- **预期**：快照可到达，但 `ActiveSiteCount=0`，不显示未定位特效；教师端不把快照获取当成 AR 已执行。
- **注意**：不要用删除已有正式点位数据的方式做此测试；优先使用专用测试设备或经批准的隔离数据。

### 8.2 Power 累积与降级

1. 教师选择 `POWER`、Level 1，填写原因并 **Set level**。
2. **预期**：P1 intensity 1；P2–P5 关闭。
3. 依次设置 Level 2、3、4、5。
4. **预期矩阵**：

| 全局 Level | P1 | P2 | P3 | P4 | P5 |
|---|---:|---:|---:|---:|---:|
| 0 | 0 | 0 | 0 | 0 | 0 |
| 1 | 1 | 0 | 0 | 0 | 0 |
| 2 | 2 | 1 | 0 | 0 | 0 |
| 3 | 3 | 2 | 1 | 0 | 0 |
| 4 | 4 | 3 | 2 | 1 | 0 |
| 5 | 5 | 4 | 3 | 2 | 1 |

5. Level 4 后按已配置防守规则降级，再 Clear；检查旧点位是否保持、增强、降级和关闭，是否有重复实例、残影或重复音频。

### 8.3 Water 累积与 P1/W2 优先回归

1. 先独立测试 P1 和 W2，不要一开始就展示全部十点位。
2. `WATER` Level 1：W1=1，其余关闭。
3. `WATER` Level 2：W1=2、W2=1，其余关闭；重点记录 W2 是否仍漂移或失效。
4. 依次测到 Level 5：W1–W5 应分别为 5、4、3、2、1。
5. 对 P1/W2 分别执行冷启动、扫描、Level 1–5、固定视角内小幅移动、丢失/重获跟踪、App 重启。
6. **只有学校 iPad 或 agreed physical replica 的实测成功后，才可把对应回归标为 Fixed；视频预览不算通过。**

### 8.4 双场景、暂停和教师锁

1. 设置 Power L3、Water L2，确认 Power 为 P1/P2/P3=3/2/1，Water 为 W1/W2=2/1。
2. 改变 Water，不影响 Power 的等级、版本、点位和 TV1 映射。
3. 教师暂停：特效按当前实现隐藏，恢复后不重复播放历史事件。
4. 教师 **Clear + lock**：记录原因；锁内 Rogue/红方升级应拒绝 HTTP 409。
5. **Release override**：保持清除状态，不复活锁内攻击。

### 8.5 TV1 播放与恢复

1. 教师手动选择 P1，再选择 W2 或 P2，测试正常播放、手动优先、停止和重播。
2. **预期**：同一时刻最多一个当前新闻；视频实际 `isPlaying` 后才上报 `presented`，自然结束后上报 `completed`。
3. 拉取同一快照、恢复网络或重启服务后，不重复播放已完成新闻。
4. 检查字幕、音量、静音和对应 scenario+Level 内容。
5. **当前实现边界**：`CmsTV1Player` 复用屏幕 overlay 播放器，没有实体 TV1 空间表面/锚点。本测试只能登记“屏幕 TV1 播放”，不能登记 Brief 的固定空间 TV1 或完整 CT12 现场通过。

### 8.6 断线和原库恢复

1. 先保存当前隔离数据库路径、Session ID、App 构建号和必要截图。
2. 只停止本次 CMS 进程，不关闭其他用户服务。
3. **预期**：iPad 显示 `CONNECTION LOST - retaining last legal state`，最后合法状态保留；不得伪报新特效已执行。
4. 用**同一个原隔离数据库**重新监听 `0.0.0.0` 和相同端口。需先让该 CMS 进程读取同一个 Viewer Token，例如恢复已批准的配置，或在恢复进程设置同一临时 Token；Token 不得打印到报告。
5. **预期**：恢复后轮询、状态确认和新闻回执恢复，不重复攻击或新闻；教师同步页记录真实恢复状态。
6. 如果新建了数据库或改了 Session ID，这不是原会话恢复测试，应标 Fail/重新测试，不能写成恢复成功。

## 9. 双 iPad 测试

单台 Editor 或单台 iPad 成功不等于双 iPad 通过。

1. 两台 iPad 安装**同一构建版本**，连接同一 CMS、同一 Session ID。
2. 分别使用不同 Device ID：`ipad-1`、`ipad-2`。
3. 两台分别导入同一批准的 placement 版本，并按各自批准的固定观察位置重新扫描/校准。
4. 执行 Power/Water L0–L5、降级、Clear+Lock、Release、TV1 播放和重连。
5. 检查两台的状态、点位强度、版本、残影和音频；检查一台断线、另一台在线时互不影响。
6. 保存每台设备的独立日志、录屏和回执；只有两台均通过，才能登记“双 iPad 同步通过”。

## 10. 常见故障排查

| 现象 | 优先检查 | 处理 |
|---|---|---|
| Safari 也打不开 CMS | IP/网段、SSID、AP 隔离、CMS 监听地址、防火墙、端口 | 先恢复浏览器到登录页的连通性，再调 Unity |
| `ViewerConfigurationRequired` | 地址是否含 http/https、Session ID 是否大于 0、Device ID/Token 是否为空 | 在 CMS connection 页面补全后 Save / Connect |
| `SnapshotUnavailable (HTTP 403)` | Viewer Token 是否与本次 CMS 进程一致；是否重启后新建了配置环境 | 使用同一临时 Token，不使用教师密码 |
| `SnapshotUnavailable (HTTP 0)` | CMS 是否停止、地址是否变化、本地网络权限是否拒绝 | 查服务、IP、权限；保留最后合法状态 |
| 找不到 `Operator` | 是否为 Release 而非 Development/Debug Build | Release 不需要 Operator；直接使用右下角 `CMS connection`。需要诊断时再构建 Development Build |
| 没有诊断口令 | 这是首次使用 Operator | 直接输入 12–128 位新口令两次，点击 Set up；没有默认密码，也不需要电脑预置文件 |
| 已连接但无 AR | placement 是否导入、是否锁定、是否扫描 `LegoCity`、Presenter 是否 Ready | 先完成第 7 节；不要伪造 AR 确认 |
| `Tracking lost / Limited` | 标记版本、尺寸、光照、遮挡、相机和固定观察位置 | 恢复同一坐标系，记录重定位证据 |
| 点位拖动/锁定异常 | 已知 Unity 编辑/触控回归 | 记录 Fail，结合全量测试结果修复，不绕过断言 |
| 视频不出声 | iPad 静音、音量、App 课堂偏好、视频解码和 AudioListener | 实际测 iPad 视频和音频，不以 Editor 通过代替 |
| 旧攻击/新闻复活 | epoch、版本、Token、完成回执、原库恢复路径 | 保存快照和回执，登记 Fail；不要仅重启掩盖 |
| 教师页“正在读取” | 浏览器脚本错误、Session ID、实际 API 响应 | 检查 Console 和网络响应；HTTP 200 不等于 UI 成功 |

## 11. 测试记录模板

每次测试附一份不含 Token、密码、密钥和敏感网络凭证的记录：

| 字段 | 记录内容 |
|---|---|
| 日期/操作员 |  |
| CMS 版本/提交/工作树标识 |  |
| Unity 工程来源、App 版本和构建号 |  |
| iPad 型号、iPadOS、Device ID |  |
| CMS 主机与端口 | 只记批准的地址，不记任何密钥 |
| Session ID / 隔离数据库标识 |  |
| Marker、placement 文件版本 |  |
| 测试编号和步骤 |  |
| 预期/实际结果 |  |
| 状态 | Pass / Fail / Blocked / NA |
| 证据 | 截图、录屏、XML、日志、教师端回执 |
| 缺陷负责人和复测版本 |  |

## 12. 结束前检查与已知边界

- [ ] 使用 DemoScene，不是旧 SampleScene。
- [ ] 使用独立测试库，没有重置或污染开发 `cms.db`。
- [ ] 所有输入保持 mock/live 明示，没有连接未经授权的 TLR。
- [ ] 两台 iPad 各自留存证据，没有把单 Editor 结果扩大成双 iPad 通过。
- [ ] P1/W2 的 Fixed 状态有实机复测支撑。
- [ ] 十个点位的位姿、累积、降级、清除、重连和音频均单独记录。
- [ ] TV1 屏幕播放与固定空间 TV1 要求分开登记。
- [ ] 十个 MP4 的存在不等于内容审批、字幕、可编辑母版和许可资产已交付。
- [ ] Unity 既有全量 PlayMode 曾为 **70/74，通过 70、失败 4**；后续 CMS 专项修复后尚无全量重跑证据。失败涉及拖动平面、已确认子特效、触摸放大和触摸选中移动，不能宣称零回归。
- [ ] 真机/学校网络、真实 TLR、双 iPad 和 CT24 未实际执行的项目均写 Blocked，不写 Pass。
- [ ] 停止临时服务后，清理临时防火墙规则和临时凭证；保留经批准的测试数据库、日志和证据，不上传敏感信息。
