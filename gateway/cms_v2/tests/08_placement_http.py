# -*- coding: utf-8 -*-
"""HTTP end-to-end checks for the placement upload feature (needs server on 5001)."""
import io
import json
import os
import sys
import uuid
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

BASE = os.environ.get("CMS_TEST_BASE")
if not BASE:
    print("SKIP: 08 需要独立 HTTP 测试服务；请设置 CMS_TEST_BASE（不得默认写开发库）。")
    sys.exit(0)
fails = 0


def check(name, cond, extra=""):
    global fails
    print(("[ok] " if cond else "[FAIL] ") + name + (f"  {extra}" if extra and not cond else ""))
    if not cond:
        fails += 1


def placement(points):
    return json.dumps({
        "version": 2, "revision": 1, "source": "client-field",
        "sceneName": "LEGO_Accident_Effects", "coordinateSpace": "marker-relative",
        "units": "metres", "signature": "sig-" + str(points) + "-" + str(uuid.uuid4()),
        "exportedAtUtc": "2026-11-23 10:00:00 UTC",
        "points": [{"pointId": p, "level": 5, "markerName": p, "hasAnchor": True,
                    "rootOffset": {"x": 0.1, "y": 0.2, "z": 0.3}, "effects": []}
                   for p in points],
    })


# --- bootstrap accounts via admin ---
adm = requests.Session()
r = adm.post(BASE + "/login", data={"username": "admin", "password": "dreemar2026"},
             allow_redirects=False)
check("admin login", r.status_code in (302, 200), str(r.status_code))
for uname, role in (("p_teacher", "teacher"), ("p_red", "red_team")):
    adm.post(BASE + "/api/users", json={"username": uname, "password": "demo1234",
                                        "role": role, "display_name": uname})

teacher = requests.Session()
teacher.post(BASE + "/login", data={"username": "p_teacher", "password": "demo1234"})
red = requests.Session()
red.post(BASE + "/login", data={"username": "p_red", "password": "demo1234"})
anon = requests.Session()

# --- 1. auth / role enforcement ---
check("anon page redirects to login",
      anon.get(BASE + "/teacher/placements", allow_redirects=False).status_code in (301, 302))
check("anon upload 401",
      anon.post(BASE + "/api/placements/upload").status_code == 401)
check("red cannot open page",
      red.get(BASE + "/teacher/placements", allow_redirects=False).status_code in (301, 302))
red_up = red.post(BASE + "/api/placements/upload",
                  files={"file": ("a.json", placement(["P1"]), "application/json")})
check("red upload forbidden 403", red_up.status_code == 403, str(red_up.status_code))

# --- 2. validation ---
bad_marker = json.dumps({"version": 1, "points": []})  # no coordinateSpace
r = teacher.post(BASE + "/api/placements/upload",
                 files={"file": ("bad.json", bad_marker, "application/json")})
check("reject file missing markers 400", r.status_code == 400, str(r.status_code))

bad_point = placement(["X9"])
r = teacher.post(BASE + "/api/placements/upload",
                 files={"file": ("badpoint.json", bad_point, "application/json")})
check("reject unknown pointId 400", r.status_code == 400, str(r.status_code))

r = teacher.post(BASE + "/api/placements/upload",
                 files={"file": ("notes.txt", b"hello", "text/plain")})
check("reject non-json extension 400", r.status_code == 400, str(r.status_code))

# --- 3. valid upload + metadata ---
payload = placement(["P1", "P2", "W1"])
r = teacher.post(BASE + "/api/placements/upload",
                 files={"file": ("lego_city_placements.json", payload, "application/json")})
check("valid upload 200", r.status_code == 200 and r.json().get("ok"), str(r.status_code))
fid = r.json()["id"]
check("reports 3 points", r.json().get("point_count") == 3, r.text)

# --- 4. duplicate content ---
r = teacher.post(BASE + "/api/placements/upload",
                 files={"file": ("again.json", payload, "application/json")})
check("duplicate content 409", r.status_code == 409, str(r.status_code))

# second distinct file
payload2 = placement(["W1", "W2", "W3", "W4", "W5", "P1", "P2", "P3", "P4", "P5"])
r = teacher.post(BASE + "/api/placements/upload",
                 files={"file": ("full.json", payload2, "application/json")})
check("full 10-point upload 200", r.status_code == 200, r.text)
fid2 = r.json()["id"]

# --- 5. activation ---
r = teacher.post(BASE + f"/api/placements/{fid2}/activate")
check("activate 200", r.status_code == 200 and r.json().get("ok"), r.text)
page = teacher.get(BASE + "/teacher/placements").text
check("page shows Active badge", "Active" in page and "full.json" in page)
check("page renders coverage tags", page.count("point-tag") >= 10)

# --- 6. download integrity ---
r = teacher.get(BASE + f"/api/placements/{fid2}/download")
check("download 200", r.status_code == 200, str(r.status_code))
check("download bytes identical", r.content == payload2.encode("utf-8"))

# --- 7. delete ---
r = teacher.post(BASE + f"/api/placements/{fid}/delete")
check("delete 200", r.status_code == 200 and r.json().get("ok"), r.text)
check("download after delete 404",
      teacher.get(BASE + f"/api/placements/{fid}/download").status_code == 404)

# --- 8. audit trail present ---
# 审计通过隔离 CMS 的授权导出接口读取，禁止误连开发 cms.db。
r = adm.get(BASE + "/api/admin/audit/export")
check("audit export 200", r.status_code == 200, str(r.status_code))
audit_text = r.content.decode("utf-8-sig") if r.status_code == 200 else ""
check("audit has upload/activate/delete/rejected",
      all(action in audit_text for action in
          ("placement_uploaded", "placement_activated", "placement_deleted",
           "placement_upload_rejected")))

print("\nHTTP PLACEMENT FAILURES:", fails)
raise SystemExit(1 if fails else 0)
