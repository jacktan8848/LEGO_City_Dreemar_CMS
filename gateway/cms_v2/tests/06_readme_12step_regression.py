# -*- coding: utf-8 -*-
"""M6 回归：在干净的 cms_v2 库上完整复现 README §5 的 12 步端到端流程。"""
import os, re, sys, time, requests

CMS = os.environ.get("CMS_TEST_BASE", "http://127.0.0.1:5001")
GW = "http://127.0.0.1:8080"
R = []
def ck(step, cond, detail=""):
    R.append((step, bool(cond)))
    print(f"[{'PASS' if cond else 'FAIL'}] {step}  {detail}")

def sess(): return requests.Session()
def login(s, u, p):
    return s.post(CMS + "/login", data={"username": u, "password": p}, allow_redirects=False)

def drain_gateway():
    for _ in range(10):
        try: requests.get(GW + "/status", timeout=2)
        except Exception: break

def poll_gateway_type(want, timeout=6):
    end = time.time() + timeout
    seen = []
    while time.time() < end:
        try:
            d = requests.get(GW + "/status", timeout=2).json()
        except Exception as e:
            return None, f"gateway error {e}"
        t = d.get("type")
        if t: seen.append(t)
        if t == want: return d, seen
        time.sleep(0.3)
    return None, f"never saw {want}; seen={seen}"

# --- 2. GET / -> 302 /login ---
r = requests.get(CMS + "/", allow_redirects=False)
ck("2. GET / 302->/login", r.status_code == 302 and "/login" in r.headers["Location"])

# --- 3. admin login -> 302 /admin ---
admin = sess()
r = login(admin, "admin", "dreemar2026")
ck("3. admin login 302->/admin", r.status_code == 302 and r.headers["Location"].endswith("/admin"))

# --- 4/5. create red1 / blue1 ---
r = admin.post(CMS + "/api/users", json={"username": "red1", "password": "demo1234",
              "role": "red_team", "display_name": "red1"}).json()
red_id = r.get("user_id")
if not red_id and r.get("error") == "username already taken":
    red_id = int(re.search(r'data-reset-pw="(\d+)"\s+data-name="red1"', admin.get(CMS + "/teacher/users").text).group(1))
ck("4. red1 available", isinstance(red_id, int), str(r))
r = admin.post(CMS + "/api/users", json={"username": "blue1", "password": "demo1234",
              "role": "blue_team", "display_name": "blue1"}).json()
blue_id = r.get("user_id")
if not blue_id and r.get("error") == "username already taken":
    blue_id = int(re.search(r'data-reset-pw="(\d+)"\s+data-name="blue1"', admin.get(CMS + "/teacher/users").text).group(1))
ck("5. blue1 available", isinstance(blue_id, int), str(r))

# --- 6. red1 login -> /red, GET /red 200 ---
red = sess()
r = login(red, "red1", "demo1234")
red_landing = r.status_code == 302 and r.headers["Location"].endswith("/red")
r2 = red.get(CMS + "/red")
ck("6. red1 login->/red and GET /red 200", red_landing and r2.status_code == 200,
   f"login={r.status_code} get={r2.status_code}")

# --- 7. create a fresh session; this regression uses a newly isolated service ---
r = admin.post(CMS + "/api/sessions", json={"name": "Acceptance Run", "difficulty": "medium", "tools_per_team": 11}).json()
sid = r.get("session_id"); ck("7. create session", r.get("ok") and isinstance(sid, int), str(r))

# --- 8. assign teams ---
a1 = admin.post(CMS + f"/api/sessions/{sid}/assign", json={"user_id": red_id, "team": "red"}).json()
a2 = admin.post(CMS + f"/api/sessions/{sid}/assign", json={"user_id": blue_id, "team": "blue"}).json()
ck("8. assign red1/blue1", a1.get("ok") and a2.get("ok"), f"{a1} {a2}")

# --- 9. start session ---
st = admin.post(CMS + f"/api/sessions/{sid}/status", json={"status": "active"}).json()
ck("9. session active", st.get("ok"), str(st))

# --- 10. red power attack: red_score=5 + gateway POWER_STATION_ATTACK ---
drain_gateway()
att = red.post(CMS + "/api/attack", json={"action": "power_attack"}).json()
ev, seen = poll_gateway_type("POWER_STATION_ATTACK")
state = red.get(CMS + f"/api/state/{sid}").json().get("state", {})
ck("10a. attack ok red_score=5", att.get("ok") and att.get("red_score") == 5, str(att))
ck("10b. gateway queued POWER_STATION_ATTACK/HIGH", ev is not None and ev.get("severity") == "HIGH", str(seen))
ck("10c. state active_attack=power, red=5",
   state.get("active_attack") == "power" and state.get("red_score") == 5, str(state)[:120])

# --- 11. blue emergency_response: red=0 blue=15 + gateway CLEAR_ALL ---
blue = sess(); login(blue, "blue1", "demo1234")
d = blue.post(CMS + "/api/defence", json={"action": "emergency_response"}).json()
ev2, seen2 = poll_gateway_type("CLEAR_ALL")
ck("11a. emergency_response red=0 blue=15",
   d.get("ok") and d.get("red_score") == 0 and d.get("blue_score") == 15, str(d))
ck("11b. gateway queued CLEAR_ALL", ev2 is not None, str(seen2))

# --- 12. announce -> ok; report timeline contains 4 event kinds ---
an = admin.post(CMS + "/api/announce",
                json={"text": "Acceptance broadcast", "severity": "LOW", "session_id": sid}).json()
ck("12a. announcement ok", an.get("ok"), str(an))
time.sleep(0.5)
report = admin.get(CMS + f"/report/{sid}").text
kinds = {k: (k in report) for k in ("attack", "defence", "announce", "severity")}
ck("12b. report records attack/defence/announce/severity", all(kinds.values()), str(kinds))

# --- role isolation ---
iso = True; detail = []
for path in ("/red", "/blue", "/rogue"):
    if admin.get(CMS + path, allow_redirects=False).status_code != 302: iso = False; detail.append(path)
anon = requests.get(CMS + "/teacher", allow_redirects=False)
if not (anon.status_code == 302 and "/login" in anon.headers["Location"]): iso = False; detail.append("anon")
bad = sess().post(CMS + "/login", data={"username": "admin", "password": "x"})
if bad.status_code != 200: iso = False; detail.append("badpw")
ck("13. role isolation + auth guards", iso, str(detail))

fails = [s for s, ok in R if not ok]
print("\n==== M6 REGRESSION: %d/%d passed, failures=%s ====" % (len(R) - len(fails), len(R), fails))
sys.exit(1 if fails else 0)
