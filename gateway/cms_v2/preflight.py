"""
======================================================================
  Dreemar CMS — event-day pre-flight check
======================================================================

  Run before starting the stack (start_all.bat does this for you):
      .venv\\Scripts\\python.exe preflight.py

  Exit code 0 = safe to start. Non-zero = fix the FAIL items first.
======================================================================
"""

import os
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
CMS_PORT = int(os.environ.get("CMS_PORT", "5000"))
GATEWAY_PORT = 8080
MQTT_BROKER = ("172.16.10.93", 1883)

failures = 0
warnings = 0


def ok(msg):
    print(f"  [ OK ]  {msg}")


def warn(msg):
    global warnings
    warnings += 1
    print(f"  [WARN]  {msg}")


def fail(msg):
    global failures
    failures += 1
    print(f"  [FAIL]  {msg}")


def listening_pids(port):
    """PIDs of processes LISTENING on the port (via netstat)."""
    try:
        out = subprocess.run(
            ["netstat", "-ano", "-p", "TCP"],
            capture_output=True, text=True, timeout=15,
        ).stdout
    except Exception:
        return None
    pids = set()
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 5 and parts[3] == "LISTENING":
            if parts[1].endswith(f":{port}"):
                pids.add(parts[4])
    return pids


print("=" * 60)
print("  Dreemar CMS pre-flight check")
print("=" * 60)

# 1. Dependencies
try:
    import flask, flask_socketio, flask_bcrypt, simple_websocket, requests  # noqa: F401,E401
    ok("Python dependencies installed (flask, socketio, bcrypt, ...)")
except ImportError as e:
    fail(f"missing Python package: {e.name} — run pip install -r requirements.txt")

# 2. Static assets
if (BASE_DIR / "static" / "socketio.min.js").exists():
    ok("Local socket.io client present (air-gap safe)")
else:
    fail("static/socketio.min.js is missing — dashboards will not update live")

# 3. Database
try:
    import database as db
    db.init_db()
    ok(f"Database ready ({db.DB_PATH.name})")
    admin = db.get_user_by_username("admin")
    if admin:
        from flask_bcrypt import check_password_hash
        if check_password_hash(admin["password_hash"], "dreemar2026"):
            warn("admin still has the DEFAULT password — change it before the event")
        else:
            ok("Admin default password has been changed")
except Exception as e:
    fail(f"database error: {e}")

# 4. Ports must be free (one instance only — stale servers cause ghost bugs)
for name, port in (("CMS", CMS_PORT), ("Gateway", GATEWAY_PORT)):
    pids = listening_pids(port)
    if pids is None:
        warn(f"could not check port {port} (netstat unavailable)")
    elif pids:
        fail(f"{name} port {port} already in use by PID(s) {', '.join(sorted(pids))} — "
             f"close the old window(s) first (never run two instances)")
    else:
        ok(f"{name} port {port} is free")

# 5. MQTT broker reachability (only matters on the war-games LAN)
s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
s.settimeout(2)
try:
    s.connect(MQTT_BROKER)
    ok(f"TLR MQTT broker reachable at {MQTT_BROKER[0]}:{MQTT_BROKER[1]}")
except OSError:
    warn(f"TLR MQTT broker NOT reachable ({MQTT_BROKER[0]}) — fine off-site; "
         f"on event day check the CWAG_CITY-WIFI connection")
finally:
    s.close()

# 6. Disk space
free_gb = shutil.disk_usage(BASE_DIR).free / 1e9
if free_gb < 1:
    fail(f"only {free_gb:.1f} GB free disk space")
else:
    ok(f"{free_gb:.0f} GB free disk space")

# 7. This PC's LAN address (what students type into their browsers)
try:
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    probe.connect(("10.255.255.255", 1))
    lan_ip = probe.getsockname()[0]
    probe.close()
    print()
    print(f"  Students connect to:  http://{lan_ip}:{CMS_PORT}")
except OSError:
    pass

print("=" * 60)
print(f"  {failures} failure(s), {warnings} warning(s)")
print("=" * 60)
sys.exit(1 if failures else 0)
