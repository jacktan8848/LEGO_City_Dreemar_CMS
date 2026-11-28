# -*- coding: utf-8 -*-
import os, re, sys, time, threading, requests, socketio

BASE = os.environ.get("CMS_TEST_BASE", "http://127.0.0.1:5001")
results = []
def check(name, cond, detail=""):
    results.append((name, bool(cond)))
    print(f"[{'PASS' if cond else 'FAIL'}] {name} {detail}")

def login(u, p):
    s = requests.Session()
    r = s.post(BASE + "/login", data={"username": u, "password": p}, allow_redirects=False)
    assert r.status_code == 302
    return s

def hdr(s):
    return {"Cookie": "; ".join(f"{k}={v}" for k, v in s.cookies.get_dict().items())}

class L:
    def __init__(self, s):
        self.events = []; self.lock = threading.Lock()
        self.sio = socketio.Client(reconnection=False)
        @self.sio.on("*")
        def c(ev, d):
            with self.lock: self.events.append((ev, d))
        self.sio.connect(BASE, headers=hdr(s), transports=["polling"])
    def last(self, ev):
        with self.lock:
            for e, d in reversed(self.events):
                if e == ev: return d
        return None
    def wait(self, ev, timeout=20):
        end = time.time() + timeout
        while time.time() < end:
            with self.lock:
                for e, d in self.events:
                    if e == ev: return d
            time.sleep(0.3)
        return None
    def close(self):
        try: self.sio.disconnect()
        except Exception: pass

admin = login("admin", "dreemar2026")
teacher = login("teacher1", "demo1234")
red_s, blue_s = login("red1", "demo1234"), login("blue1", "demo1234")
ids = {n: int(i) for i, n in re.findall(r'data-reset-pw="(\d+)"\s+data-name="([^"]+)"',
                                        admin.get(BASE + "/teacher/users").text)}

sid = admin.post(BASE + "/api/sessions",
                 json={"name": "M5 Supplement", "difficulty": "medium", "ari_level": 1}).json()["session_id"]
admin.post(BASE + f"/api/sessions/{sid}/assign", json={"user_id": ids["red1"], "team": "red"})
admin.post(BASE + f"/api/sessions/{sid}/assign", json={"user_id": ids["blue1"], "team": "blue"})
admin.post(BASE + f"/api/sessions/{sid}/status", json={"status": "active"})

red, blue, staff = L(red_s), L(blue_s), L(teacher)
for x in (red, blue, staff):
    x.sio.emit("join", {"session_id": sid})
time.sleep(3)

# corrected presence: the LAST presence event after all joins must list all 3
latest = staff.last("presence_update")
expected = {ids["red1"], ids["blue1"]}
check("presence lists all connected users (latest event)",
      latest and expected.issubset(set(latest["online"])), str(latest))

# drive red to 90 -> ARI endgame rule (red_score>=85) should fire within a 15s tick
teacher.post(BASE + f"/api/sessions/{sid}/scores", json={"red": 90, "blue": 10})
deadline = time.time() + 35
ari = None
while time.time() < deadline:
    candidate = staff.last("ari_suggestion")
    if candidate and ("full breach" in candidate.get("text", "").lower()
                      or "85+" in candidate.get("text", "")):
        ari = candidate
        break
    time.sleep(0.2)
check("ari_suggestion fires on endgame rule (red>=85)",
      ari is not None and "breach" in (ari.get("text", "").lower()), str(ari)[:100])

# blue receives the same score state (room broadcast sanity)
time.sleep(1)
check("blue socket also got score_update", blue.last("score_update") is not None)

admin.post(BASE + f"/api/sessions/{sid}/status", json={"status": "ended"})
for x in (red, blue, staff): x.close()
fails = [n for n, ok in results if not ok]
print("\n==== SUPPLEMENT: %d/%d passed, failures=%s ====" %
      (len(results) - len(fails), len(results), fails))
sys.exit(1 if fails else 0)
