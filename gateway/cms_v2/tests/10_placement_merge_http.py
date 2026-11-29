# -*- coding: utf-8 -*-
"""HTTP-layer checks for the multi-file merge endpoint.

Uses Flask's in-process test client, so it needs no running server and no free
port. It exercises the real routing stack: role enforcement, per-file
validation, the merge service, download integrity and the audit trail.
"""
import io
import json
import sys
import tempfile
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import database as db
import placement_service as ps
import app as app_module

db.DB_PATH = Path(tempfile.mkdtemp(prefix="cms_placement10_")) / "cms.db"
ps.PLACEMENT_DIR = Path(tempfile.mkdtemp(prefix="cms_placement10_files_"))
db.init_db()
fails = 0
created_ids = []


def check(name, cond, extra=""):
    global fails
    print(("[ok] " if cond else "[FAIL] ") + name + (f"  {extra}" if extra and not cond else ""))
    if not cond:
        fails += 1


def placement(points, revision=1, signature=None):
    return json.dumps({
        "version": 2, "revision": revision, "source": "client-field",
        "sceneName": "LEGO_Accident_Effects", "coordinateSpace": "marker-relative",
        "units": "metres", "signature": signature or ("sig-" + str(points) + str(uuid.uuid4())),
        "exportedAtUtc": "2026-11-25T10:00:00Z",
        "points": [{"pointId": p, "level": 5, "markerName": p, "hasAnchor": True,
                    "rootOffset": {"x": 0.1, "y": 0.2, "z": 0.3}, "effects": []}
                   for p in points],
    })


# A dedicated red-team user for role enforcement (unique name per run).
red_name = "m_red_" + uuid.uuid4().hex[:8]
db.create_user(red_name, "demo1234", "red_team", red_name)

client = app_module.app.test_client()

# Idempotency: remove any merged rows left by an earlier interrupted run.
for row in db.list_placement_files():
    if row["source"] == "cms-merged":
        ps.delete_file(row["stored_filename"])
        db.delete_placement_file(row["id"])

# --- 0. authentication / role enforcement ---------------------------------
anon = app_module.app.test_client()
r = anon.post("/api/placements/merge", data={})
check("anon merge 401", r.status_code == 401, str(r.status_code))

red = app_module.app.test_client()
red.post("/login", data={"username": red_name, "password": "demo1234"})
r = red.post("/api/placements/merge", data={})
check("red team merge forbidden 403", r.status_code == 403, str(r.status_code))

teacher = app_module.app.test_client()
r = teacher.post("/login", data={"username": "admin", "password": "dreemar2026"},
                 follow_redirects=False)
check("staff login", r.status_code in (302, 200), str(r.status_code))

# --- 1. input guards -------------------------------------------------------
r = teacher.post("/api/placements/merge", data={})
check("no files -> 400", r.status_code == 400, str(r.status_code))

single = {"files": (io.BytesIO(placement(["P1"]).encode()), "one.json")}
r = teacher.post("/api/placements/merge", data=single, content_type="multipart/form-data")
check("single file -> 400", r.status_code == 400, str(r.status_code))

bad = json.dumps({"version": 1, "points": []})  # missing coordinateSpace marker
mixed = {"files": [
    (io.BytesIO(placement(["P1"]).encode()), "good.json"),
    (io.BytesIO(bad.encode()), "broken.json"),
]}
r = teacher.post("/api/placements/merge", data=mixed, content_type="multipart/form-data")
check("batch with invalid file -> 400 and names offender",
      r.status_code == 400 and "broken.json" in r.get_json().get("error", ""),
      r.get_data(as_text=True))

not_json = {"files": [
    (io.BytesIO(placement(["P1"]).encode()), "a.json"),
    (io.BytesIO(b"hello"), "notes.txt"),
]}
r = teacher.post("/api/placements/merge", data=not_json, content_type="multipart/form-data")
check("non-json extension -> 400", r.status_code == 400, str(r.status_code))

# --- 2. successful merge across two files ---------------------------------
payload_a = placement(["P1", "W1"], revision=2)
payload_b = placement(["P3", "W2", "P1"], revision=4)  # P1 overlaps
data = {"files": [
    (io.BytesIO(payload_a.encode()), "site_a.json"),
    (io.BytesIO(payload_b.encode()), "site_b.json"),
]}
r = teacher.post("/api/placements/merge", data=data, content_type="multipart/form-data")
check("valid merge 200", r.status_code == 200 and r.get_json().get("ok"),
      r.get_data(as_text=True))
body = r.get_json()
merged_id = body["id"]
created_ids.append(merged_id)
check("reports union of 4 distinct points", body["point_count"] == 4, str(body))
check("returns a download url", body.get("download_url", "").endswith(f"/download"))
check("reports 2 source files", body["file_count"] == 2)

# --- 3. download the merged collection and verify it is a usable placement
r = teacher.get(body["download_url"])
check("download 200", r.status_code == 200, str(r.status_code))
merged = json.loads(r.data.decode("utf-8"))
check("downloaded merge has unioned points",
      sorted(p["pointId"] for p in merged["points"]) == ["P1", "P3", "W1", "W2"])
check("downloaded merge re-validates as placement",
      ps.validate_and_parse(r.data.decode("utf-8"))[1]["point_count"] == 4)
check("merged source tagged", merged["source"] == "cms-merged")

# --- 4. identical merge is de-duplicated -----------------------------------
data2 = {"files": [
    (io.BytesIO(payload_a.encode()), "site_a.json"),
    (io.BytesIO(payload_b.encode()), "site_b.json"),
]}
r = teacher.post("/api/placements/merge", data=data2, content_type="multipart/form-data")
check("identical merge -> 409", r.status_code == 409, str(r.status_code))

# --- 5. audit trail ---------------------------------------------------------
import sqlite3
conn = sqlite3.connect(Path(__file__).resolve().parent.parent / "cms.db")
actions = {row[0] for row in conn.execute(
    "SELECT DISTINCT action FROM audit_log WHERE action LIKE 'placement_merge%'")}
check("audit has placement_merged", "placement_merged" in actions, str(actions))

# --- 6. merged row appears on the management page --------------------------
page = teacher.get("/teacher/placements").text
check("placements page renders", "Merge multiple placement files" in page)
check("merge panel present", 'id="merge-submit"' in page)

# cleanup via the real delete endpoint
for fid in created_ids:
    r = teacher.post(f"/api/placements/{fid}/delete")
    check(f"cleanup merged row {fid}", r.status_code == 200 and r.get_json().get("ok"))

print("\nHTTP MERGE FAILURES:", fails)
raise SystemExit(1 if fails else 0)
