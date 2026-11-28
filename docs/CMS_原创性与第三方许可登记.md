# CMS 原创性与第三方许可登记（CMS-067 → CT21）

> 本登记用于证明交付的 `gateway/cms_v2/` 为原创源码、无旧供应商代码，且所有第三方依赖均为知名开源库，已逐项登记许可。属流程性交付证据（CT21）。

## 1. 原创性声明

- `gateway/cms_v2/` 下全部应用源码（`app.py`、`database.py`、`migrations.py`、`session_state.py`、`scoring_service.py`、`reporting.py`、`five_stage.py`、`system_service.py`、`placement_service.py`、`gateway_client.py`、`preflight.py`）为本项目原创编写。
- 不包含任何旧供应商 / 旧系统的专有代码、品牌标识或许可受限片段。
- 核心源码经自动化扫描（`tests/49_provenance_licence.py`）确认无旧供应商标识、无硬编码个人凭证（API key / 私钥 / 个人密码）。

## 2. 第三方依赖许可登记

| 依赖 | 用途 | 许可 | 说明 |
|---|---|---|---|
| Flask | Web 框架 / 路由 / 会话 | BSD-3-Clause | 核心 Web 栈 |
| Flask-SocketIO | 浏览器间近实时推送 | MIT | 基于 python-socketio / engineio |
| Flask-Bcrypt | 口令哈希 | BSD | 凭证安全 |
| simple-websocket | Socket.IO 传输 | MIT | 本地 WebSocket |
| requests | 到本机 TLR 网关的 HTTP 调用 | Apache-2.0 | 仅访问 `localhost:8080`，无外部 API |
| SQLite（Python 标准库 sqlite3） | 本地数据库 | Python 标准库 / 公有领域 | 无独立安装 |

> 全部依赖通过 `gateway/cms_v2/requirements.txt` 锁定来源，可在气隙环境用离线 wheel 预装，运行期不访问任何公有云 / CDN / 外部 API。

## 3. 前端本地资产

- `static/socketio.min.js`：Socket.IO 浏览器客户端，本地托管（无 CDN 外链）。
- 模板引用的脚本/样式均为本地资源，不引用外部 CDN。

## 4. 凭证与密钥

- 系统不内置任何真实第三方凭证；默认管理员口令仅用于本地首次登录，需在现场更换。
- 密钥类配置（如未来 TLR token）仅以密文引用形式入 `app_config`（`is_secret=1`），接口与诊断均脱敏回显。

## 5. 干净机器安装演练

- 依赖清单见 `requirements.txt`；在干净机器上 `pip install -r requirements.txt` 后，`python database.py` 初始化、`python app.py` 启动即可，无需任何个人凭证。
- 验证脚本：`tests/49_provenance_licence.py`、`tests/43_airgap_startup.py`。
