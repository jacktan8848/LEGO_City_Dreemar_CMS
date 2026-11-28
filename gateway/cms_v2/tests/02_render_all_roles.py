# -*- coding: utf-8 -*-
import os
import sys
import requests

BASE = os.environ.get("CMS_TEST_BASE", "http://127.0.0.1:5001")

def login(u, p):
    s = requests.Session()
    r = s.post(BASE + "/login", data={"username": u, "password": p}, allow_redirects=False)
    return s, r.status_code, r.headers.get("Location")

# admin creates teacher + rogue
adm = requests.Session()
adm.post(BASE + "/login", data={"username": "admin", "password": "dreemar2026"})
for uname, role in (("teacher1", "teacher"), ("rogue1", "rogue_admin")):
    r = adm.post(BASE + "/api/users", json={"username": uname, "password": "demo1234",
                                            "role": role, "display_name": uname})
    print("create", uname, r.status_code)

checks = [
    ("admin", "dreemar2026", ["/admin", "/teacher", "/teacher/sessions",
                              "/teacher/sessions?session_id=1", "/teacher/users", "/report/1", "/account"]),
    ("teacher1", "demo1234", ["/teacher", "/teacher/sessions",
                              "/teacher/sessions?session_id=1", "/teacher/users", "/report/1", "/account"]),
    ("red1", "demo1234", ["/red", "/account"]),
    ("blue1", "demo1234", ["/blue", "/account"]),
    ("rogue1", "demo1234", ["/rogue", "/account"]),
]
fails = 0
for user, pw, paths in checks:
    s, code, loc = login(user, pw)
    print(f"\n== {user} login {code} -> {loc}")
    for path in paths:
        r = s.get(BASE + path)
        bad = ("jinja2" in r.text.lower() and "error" in r.text.lower()) or "Traceback" in r.text or r.status_code != 200
        flag = "FAIL" if bad else "ok"
        if bad:
            fails += 1
        print(f"  [{flag}] {r.status_code} {path}  ({len(r.text)} bytes)")
print("\nRENDER FAILURES:", fails)
sys.exit(1 if fails else 0)
