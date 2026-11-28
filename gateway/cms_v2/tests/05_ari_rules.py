# -*- coding: utf-8 -*-
import os, re, sys, time, threading, requests, socketio
BASE = os.environ.get("CMS_TEST_BASE", "http://127.0.0.1:5001")
def login(u, p):
    s = requests.Session(); s.post(BASE + "/login", data={"username": u, "password": p}, allow_redirects=False); return s
def hdr(s): return {"Cookie": "; ".join(f"{k}={v}" for k, v in s.cookies.get_dict().items())}
events = []; lock = threading.Lock()
sio = socketio.Client(reconnection=False)
@sio.on("*")
def c(ev, d):
    if ev == "ari_suggestion":
        with lock: events.append(d)
admin = login("admin", "dreemar2026"); teacher = login("teacher1", "demo1234")
red_s, blue_s = login("red1", "demo1234"), login("blue1", "demo1234")
ids = {n: int(i) for i, n in re.findall(r'data-reset-pw="(\d+)"\s+data-name="([^"]+)"', admin.get(BASE + "/teacher/users").text)}
sid = admin.post(BASE + "/api/sessions", json={"name": "ARI Verify", "difficulty": "medium"}).json()["session_id"]
admin.post(BASE + f"/api/sessions/{sid}/assign", json={"user_id": ids["red1"], "team": "red"})
admin.post(BASE + f"/api/sessions/{sid}/assign", json={"user_id": ids["blue1"], "team": "blue"})
admin.post(BASE + f"/api/sessions/{sid}/status", json={"status": "active"})
sio.connect(BASE, headers=hdr(teacher), transports=["polling"]); sio.emit("join", {"session_id": sid})
teacher.post(BASE + f"/api/sessions/{sid}/scores", json={"red": 90, "blue": 10})
time.sleep(17)
sio.disconnect()
print("ARI events captured:", len(events))
for e in events: print(" -", e.get("text", "")[:90])
texts = " ".join(e.get("text", "").lower() for e in events)
print("\nendgame rule fired:", "full breach" in texts or "85+" in texts)
print("lopsided rule fired:", "dominating" in texts)
endgame = "full breach" in texts or "85+" in texts
lopsided = "dominating" in texts
sys.exit(0 if endgame and lopsided else 1)
