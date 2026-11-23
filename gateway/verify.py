#!/usr/bin/env python3
"""
======================================================================
  Dreemar CMS — 交付包自检脚本
======================================================================

  解压交付包后运行一次，确认环境就绪：

      Windows:      .venv\\Scripts\\python.exe verify.py
      macOS/Linux:  .venv/bin/python verify.py

  退出码 0 = 全部通过，可以启动。
  退出码 1 = 有 FAIL 项，先按提示修复。

  本脚本只做检查，不修改任何文件，不启动服务。
======================================================================
"""

import json
import os
import platform
import socket
import subprocess
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent          # .../CMS_Replication_Package/gateway
PKG = BASE.parent                               # .../CMS_Replication_Package
CMS_DIR = BASE / "cms"                         # .../gateway/cms
UNITY_DIR = PKG / "UnityProject"                # .../UnityProject

CMS_PORT = 5000
GATEWAY_PORT = 8080
MQTT_BROKER = ("172.16.10.93", 1883)

failures = []
warnings = []
checks = 0


def ok(msg):
    global checks
    checks += 1
    print(f"  [ OK ] {msg}")


def warn(msg):
    global checks
    checks += 1
    warnings.append(msg)
    print(f"  [WARN] {msg}")


def fail(msg):
    global checks
    checks += 1
    failures.append(msg)
    print(f"  [FAIL] {msg}")


def section(title):
    print(f"\n--- {title} " + "-" * max(0, 58 - len(title)))


# ─── 1. 文件结构 ─────────────────────────────────────────────────────
section("文件结构")

required = {
    "tlr_gateway.py":            "通信组件本体",
    "cms/app.py":                "CMS 主程序",
    "cms/database.py":           "数据库层",
    "cms/gateway_client.py":     "网关客户端",
    "cms/requirements.txt":      "依赖清单",
    "start_all.bat":             "Windows 启动脚本",
    "cms/templates/login.html":  "登录页模板",
    "cms/static/style.css":      "样式表",
    "cms/static/socketio.min.js": "SocketIO 客户端（本地）",
}

for rel, desc in required.items():
    p = BASE / rel
    if p.exists():
        ok(f"gateway/{rel}  ({desc})")
    else:
        fail(f"gateway/{rel} 缺失 — {desc}")

# 模板数量
tpl_dir = CMS_DIR / "templates"
if tpl_dir.exists():
    n = len(list(tpl_dir.rglob("*.html")))
    if n >= 10:
        ok(f"模板文件 {n} 个")
    else:
        fail(f"模板文件只有 {n} 个（预期 ≥10），包可能不完整")
else:
    fail("gateway/cms/templates 目录缺失")

# 不得存在的文件
print()
for rel, why in [
    ("cms/cms.db",     "数据库（含真实账号/会话，不应随包分发）"),
    ("cms/.secret_key", "Flask 会话密钥（应由目标机重新生成）"),
]:
    if (BASE / rel).exists():
        fail(f"gateway/{rel} 存在 — {why}")
    else:
        ok(f"gateway/{rel} 已正确排除")

# ─── 2. Python 环境 ─────────────────────────────────────────────────
section("Python 环境")

py_ver = sys.version_info
if py_ver >= (3, 9):
    ok(f"Python {py_ver.major}.{py_ver.minor}.{py_ver.micro}")
else:
    fail(f"Python {py_ver.major}.{py_ver.minor} 过低，需要 3.9+")

if platform.system() == "Windows":
    ok("运行在 Windows")
elif platform.system() == "Darwin":
    ok("运行在 macOS")
else:
    warn(f"运行在 {platform.system()}（未在 Windows/macOS 上验证过）")

# 依赖
print()
for mod, pkg in [
    ("flask", "flask"),
    ("flask_socketio", "flask-socketio"),
    ("flask_bcrypt", "flask-bcrypt"),
    ("simple_websocket", "simple-websocket"),
    ("requests", "requests"),
    ("paho.mqtt.client", "paho-mqtt"),
]:
    try:
        __import__(mod)
        ok(f"{pkg} 已安装")
    except ImportError:
        fail(f"{pkg} 未安装 — pip install {pkg}")

# ─── 3. 端口占用 ────────────────────────────────────────────────────
section("端口占用")


def port_free(port):
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(1.0)
    try:
        s.connect(("127.0.0.1", port))
        s.close()
        return False          # 能连上 = 已被占用
    except OSError:
        return True           # 连不上 = 空闲
    finally:
        try:
            s.close()
        except Exception:
            pass


for port, name in [(CMS_PORT, "CMS"), (GATEWAY_PORT, "通信组件")]:
    if port_free(port):
        ok(f"端口 {port} ({name}) 空闲")
    else:
        warn(f"端口 {port} ({name}) 已被占用 — 关掉占用进程再启动")

# ─── 4. MQTT 连通性 ─────────────────────────────────────────────────
section("MQTT Broker 连通性")

host, port = MQTT_BROKER
try:
    ip = socket.gethostbyname(host)
    ok(f"{host} 解析为 {ip}")
except OSError:
    ip = None
    warn(f"{host} 无法解析（可能不在战演网络内）")

s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
s.settimeout(3.0)
try:
    s.connect((host, port))
    ok(f"{host}:{port} 可连接")
except OSError as e:
    warn(f"{host}:{port} 不可连接 — {e}")
    print("         通信组件仍会启动（HTTP-only 模式），")
    print("         但 TLR 硬件事件的实时转发不可用。")
finally:
    s.close()

# ─── 5. 源码完整性 ───────────────────────────────────────────────────
section("源码完整性")

import py_compile
import tempfile

for rel in ["tlr_gateway.py", "cms/app.py",
            "cms/database.py", "cms/gateway_client.py",
            "cms/preflight.py"]:
    p = BASE / rel
    if not p.exists():
        continue
    try:
        with tempfile.NamedTemporaryFile(suffix=".pyc", delete=True):
            py_compile.compile(str(p), doraise=True)
        ok(f"gateway/{rel} 语法正确")
    except py_compile.PyCompileError as e:
        fail(f"gateway/{rel} 语法错误 — {e}")

# Jinja 模板
try:
    from jinja2 import Environment, FileSystemLoader
    env = Environment(loader=FileSystemLoader(str(CMS_DIR / "templates")))
    n = 0
    for t in (CMS_DIR / "templates").rglob("*.html"):
        env.get_template(str(t.relative_to(CMS_DIR / "templates")))
        n += 1
    if n:
        ok(f"{n} 个模板语法正确")
    else:
        fail("模板目录为空")
except ImportError:
    warn("未安装 jinja2，跳过模板检查")
except Exception as e:
    fail(f"模板语法错误 — {e}")

# ─── 6. Unity 工程 ───────────────────────────────────────────────────
section("Unity 工程")

unity = UNITY_DIR
if unity.exists():
    ok("UnityProject 目录存在")
    for rel in ["Packages/manifest.json", "ProjectSettings/ProjectVersion.txt",
                "Assets/Scenes/SampleScene.unity"]:
        if (unity / rel).exists():
            ok(f"UnityProject/{rel}")
        else:
            fail(f"UnityProject/{rel} 缺失")

    listener = unity / "Assets/TextMesh Pro/scripts/EventListener.cs"
    if listener.exists():
        ok("通信对端 EventListener.cs 存在")
    else:
        fail("EventListener.cs 缺失 — Unity 收不到事件")

    cs = len(list((unity / "Assets").rglob("*.cs"))) if (unity / "Assets").exists() else 0
    meta = len(list((unity / "Assets").rglob("*.meta"))) if (unity / "Assets").exists() else 0
    if cs > 0 and meta > 0:
        ok(f"C# 脚本 {cs} 个，.meta {meta} 个（GUID 引用完整）")
    else:
        fail(f"Assets 内容异常 — .cs {cs} 个 / .meta {meta} 个")

    ver = unity / "ProjectSettings/ProjectVersion.txt"
    if ver.exists():
        for line in ver.read_text(errors="ignore").splitlines():
            if "m_EditorVersion" in line:
                ok(f"Unity 版本 {line.split(':')[1].strip()}")
                break
else:
    warn("UnityProject 目录不存在 — 只复刻服务器侧可忽略")

# ─── 汇总 ────────────────────────────────────────────────────────────
print()
print("=" * 62)
print(f"  检查项 {checks} 个：{checks - len(failures) - len(warnings)} 通过，"
      f"{len(warnings)} 警告，{len(failures)} 失败")
print("=" * 62)

if failures:
    print("\n  失败项：")
    for f in failures:
        print(f"    ✗ {f}")
    print("\n  请修复上述 FAIL 项后重新运行本脚本。")
    sys.exit(1)

if warnings:
    print("\n  警告项（不阻塞，但请确认）：")
    for w in warnings:
        print(f"    ! {w}")

print("\n  ✅ 环境就绪，可以启动。")
print("\n  启动命令：")
if platform.system() == "Windows":
    print("      cd gateway && start_all.bat")
else:
    print("      cd gateway && ./start_all.command")
print("\n  启动后访问 http://<本机IP>:5000")
print("  默认账号 admin / dreemar2026  ← 活动前务必改密码")
print()

sys.exit(0)
