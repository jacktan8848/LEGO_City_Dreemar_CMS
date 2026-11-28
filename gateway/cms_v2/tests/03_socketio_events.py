# -*- coding: utf-8 -*-
import os
import time
import threading
import requests
import socketio

BASE = os.environ.get("CMS_TEST_BASE", "http://127.0.0.1:5001")
results = []
def check(name, cond, detail=""):
    results.append((name, bool(cond), detail))
    print(f"[{'PASS' if cond else 'FAIL'}] {name} {detail}")

import sys

def http_login(u, p):
    s = requests.Session()
    r = s.post(BASE + "/login", data={"username": u, "password": p}, allow_redirects=False)
    assert r.status_code == 302, (u, r.status_code)
    return s

def cookie_header(sess):
    return "; ".join(f"{k}={v}" for k, v in sess.cookies.get_dict().items())

class Listener:
    def __init__(self, name, http_sess):
        self.name = name
        self.events = []
        self.lock = threading.Lock()
        self.sio = socketio.Client(reconnection=False, logger=False, engineio_logger=False)
        hdr = {"Cookie": cookie_header(http_sess)}
        @self.sio.on("*")
        def catch(event, data):
            with self.lock:
                self.events.append((event, data))
        self.sio.connect(BASE, headers=hdr, transports=["polling"])
    def wait(self, event, timeout=8, **match):
        end = time.time() + timeout
        while time.time() < end:
            with self.lock:
                for ev, data in self.events:
                    if ev == event and all(data.get(k) == v for k, v in match.items()):
                        return data
            time.sleep(0.2)
        return None
    def last(self, event):
        with self.lock:
            return next((data for ev, data in reversed(self.events) if ev == event), None)
    def saw(self, event):
        with self.lock:
            return any(ev == event for ev, _ in self.events)
    def close(self):
        try: self.sio.disconnect()
        except Exception: pass

admin = http_login("admin", "dreemar2026")
teacher = http_login("teacher1", "demo1234")
red_s = http_login("red1", "demo1234")
blue_s = http_login("blue1", "demo1234")

# fresh timed session (1 minute) so timer_update fires quickly
r = admin.post(BASE + "/api/sessions", json={"name": "Realtime Test", "difficulty": "medium",
              "time_limit_minutes": 1}).json()
sid = r["session_id"]
import re
# map username->id from the users page (button order is data-reset-pw then data-name)
html = admin.get(BASE + "/teacher/users").text
ids = {name: int(uid) for uid, name in
       re.findall(r'data-reset-pw="(\d+)"\s+data-name="([^"]+)"', html)}
assert "red1" in ids and "blue1" in ids, ids

red = Listener("red", red_s)
blue = Listener("blue", blue_s)
staff = Listener("staff", teacher)
time.sleep(1)
admin.post(BASE + f"/api/sessions/{sid}/assign", json={"user_id": ids["red1"], "team": "red"})
admin.post(BASE + f"/api/sessions/{sid}/assign", json={"user_id": ids["blue1"], "team": "blue"})
admin.post(BASE + f"/api/sessions/{sid}/status", json={"status": "active"})

for L in (red, blue, staff):
    L.sio.emit("join", {"session_id": sid})
time.sleep(1.5)

# 1. presence
expected = {ids["red1"], ids["blue1"]}
deadline = time.time() + 6
presence = None
while time.time() < deadline:
    candidate = staff.last("presence_update")
    if candidate and expected.issubset(set(candidate["online"])):
        presence = candidate
        break
    time.sleep(0.2)
check("presence_update", presence is not None, str(presence))

# 2. timer
t = staff.wait("timer_update", 5)
check("timer_update (timed session)", t and isinstance(t.get("remaining_seconds"), int), str(t))

# 3. red attack -> score_update / attack_fired / event_logged
red_s.post(BASE + "/api/attack", json={"action": "power_attack"})
check("score_update on attack", staff.wait("score_update", 6) is not None)
check("attack_fired event", staff.wait("attack_fired", 6) is not None)
check("event_logged (attack feed)", staff.wait("event_logged", 6) is not None)

# 4. announcement -> announcement + stats_update
teacher.post(BASE + "/api/announce", json={"text": "Test broadcast", "severity": "HIGH", "session_id": sid})
ann = staff.wait("announcement", 6, text="Test broadcast")
check("announcement event", ann and ann.get("text") == "Test broadcast", str(ann))
check("stats_update after announcement", staff.wait("stats_update", 6) is not None)

# 5. hint to red only -> red gets hint_sent, blue does not
teacher.post(BASE + "/api/hint", json={"team": "red", "message": "red secret hint", "session_id": sid})
check("hint_sent reaches Red room", red.wait("hint_sent", 6) is not None)
time.sleep(1)
check("hint_sent isolated from Blue room", not blue.saw("hint_sent"))

# 6. blue patch -> patch_active (30s)
blue_s.post(BASE + "/api/defence", json={"action": "patch_vulnerability"})
patch = staff.wait("patch_active", 6)
check("patch_active with 30s window", patch and patch.get("seconds") == 30, str(patch))

# 7. chat over socket, global channel -> staff and blue receive
red.sio.emit("chat_message", {"session_id": sid, "channel": "global", "message": "hello from red"})
got_staff = staff.wait("chat_message", 6, message="hello from red")
got_blue = blue.wait("chat_message", 6, message="hello from red")
check("socket chat delivered (staff)", got_staff is not None)
check("socket chat delivered (blue)", got_blue is not None)

# 8. params_changed on staff
teacher.post(BASE + f"/api/sessions/{sid}/params",
             json={"difficulty": "hard", "max_simultaneous_targets": 2, "tools_per_team": 5,
                   "security_strength": 3, "recovery_speed": 1, "hint_budget": 7, "ari_level": 1})
check("params_changed event", staff.wait("params_changed", 6) is not None)

# 9. ARI best-effort 仅观测；无规则命中时正确保持静默。确定性终局预警由 04 严格验证。
ari = staff.wait("ari_suggestion", 18)
print("[INFO] ari_suggestion best-effort:",
      str(ari)[:100] if ari else "no rule matched; correctly silent")

# 10. end session -> session_status + session_ended with report_url
teacher.post(BASE + f"/api/sessions/{sid}/status", json={"status": "ended"})
ss = staff.wait("session_status", 6, status="ended")
ended = staff.wait("session_ended", 6)
check("session_status ended", ss is not None, str(ss))
check("session_ended with report_url", ended and "report_url" in ended, str(ended))
check("students also receive session_ended", red.wait("session_ended", 6) is not None)

for L in (red, blue, staff):
    L.close()

fails = [n for n, ok, _ in results if not ok]
print("\n==== SOCKETIO SUMMARY: %d/%d passed, failures=%s ====" %
      (len(results) - len(fails), len(results), fails))
sys.exit(1 if fails else 0)
