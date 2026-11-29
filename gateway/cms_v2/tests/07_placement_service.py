# -*- coding: utf-8 -*-
"""Offline service-layer checks for placement upload (no HTTP server)."""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import database as db
import placement_service as ps

db.DB_PATH = Path(tempfile.mkdtemp(prefix="cms_placement07_")) / "cms.db"
ps.PLACEMENT_DIR = Path(tempfile.mkdtemp(prefix="cms_placement07_files_"))
db.init_db()

# A valid marker-relative placement shaped like Unity L5PlacementExport.
valid = {
    "version": 2, "revision": 3, "source": "client-field",
    "sceneName": "LEGO_Accident_Effects", "coordinateSpace": "marker-relative",
    "units": "metres", "signature": "sig-abc", "exportedAtUtc": "2026-11-23 10:00:00 UTC",
    "points": [
        {"pointId": "P1", "level": 5, "markerName": "P1", "hasAnchor": True,
         "rootOffset": {"x": 0.1, "y": 0.2, "z": 0.3}, "effects": []},
        {"pointId": "W1", "level": 5, "markerName": "W1", "hasAnchor": True,
         "rootOffset": {"x": 0.0, "y": 0.0, "z": 0.0}, "effects": []},
    ],
}
user = {"id": 1, "display_name": "Dreemar Admin", "role": "dreemar_admin"}
fails = 0

def check(name, cond):
    global fails
    print(("[ok] " if cond else "[FAIL] ") + name)
    if not cond:
        fails += 1

# 1. valid parse + metadata
_, meta = ps.validate_and_parse(json.dumps(valid))
check("valid file parses, 2 points", meta["point_count"] == 2 and meta["point_ids"] == "P1,W1")
check("coordinate space captured", meta["coordinate_space"] == "marker-relative")

# 2. rejection rules mirroring Unity importer
for label, text in [
    ("empty", ""),
    ("missing markers", json.dumps({"version": 1, "points": []})),
    ("bad version", '{"coordinateSpace":"marker-relative","points":[],"version":0}'),
    ("not json", '{"points": "coordinateSpace": oops'),
]:
    try:
        ps.validate_and_parse(text)
        check(f"reject {label}", False)
    except ps.PlacementValidationError:
        check(f"reject {label}", True)

bad_point = dict(valid, points=[{"pointId": "X9", "level": 5}])
try:
    ps.validate_and_parse(json.dumps(bad_point))
    check("reject unknown pointId", False)
except ps.PlacementValidationError:
    check("reject unknown pointId", True)

# 3. save + dedupe + activation + audit
raw = json.dumps(valid).encode("utf-8")
row = ps.save_upload("lego_city_placements.json", raw, user)
check("saved row id assigned", row["id"] > 0)
check("file landed on disk", ps.stored_path(row["stored_filename"]).exists())
check("hash recorded", len(row["content_hash"]) == 64)

try:
    ps.save_upload("copy.json", raw, user)
    check("duplicate content rejected", False)
except FileExistsError:
    check("duplicate content rejected", True)

db.set_active_placement(row["id"])
check("active set", db.get_active_placement_file()["id"] == row["id"])
db.write_audit(1, "Dreemar Admin", "placement_uploaded", "placement_file", row["id"], {"x": 1})
audit = db.list_audit(5)
check("audit appended", any(a["action"] == "placement_uploaded" for a in audit))

# 4. delete removes disk + row
ps.delete_file(row["stored_filename"])
db.delete_placement_file(row["id"])
check("deleted row gone", db.get_placement_file(row["id"]) is None)
check("deleted file gone", not ps.stored_path(row["stored_filename"]).exists())

print("\nSERVICE FAILURES:", fails)
raise SystemExit(1 if fails else 0)
