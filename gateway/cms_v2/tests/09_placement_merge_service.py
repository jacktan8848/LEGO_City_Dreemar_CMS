# -*- coding: utf-8 -*-
"""Offline service-layer checks for multi-file placement merge (no HTTP)."""
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import database as db
import placement_service as ps

db.DB_PATH = Path(tempfile.mkdtemp(prefix="cms_placement09_")) / "cms.db"
ps.PLACEMENT_DIR = Path(tempfile.mkdtemp(prefix="cms_placement09_files_"))
db.init_db()
fails = 0
created_ids = []


def check(name, cond):
    global fails
    print(("[ok] " if cond else "[FAIL] ") + name)
    if not cond:
        fails += 1


def effect(path, x, hierarchy=None):
    return {
        "hierarchyPath": hierarchy or f"P1/P1_L5/{path}",
        "path": path, "displayName": path,
        "locked": True, "shown": True, "hasPose": True, "adjusted": True,
        "offset": {"x": x, "y": 0.0, "z": 0.0},
        "rotation": {"x": 0.0, "y": 0.0, "z": 0.0, "w": 1.0},
        "scale": {"x": 1.0, "y": 1.0, "z": 1.0},
    }


def point(pid, *, revision_point=False, root_x=None, effects=None, locked=False):
    p = {"pointId": pid, "level": 5, "markerName": pid,
         "locked": locked, "hasAnchor": False, "effects": effects or []}
    if root_x is not None:
        p.update({"hasRoot": True,
                  "rootOffset": {"x": root_x, "y": 0.0, "z": 0.0},
                  "rootRotation": {"x": 0.0, "y": 0.0, "z": 0.0, "w": 1.0},
                  "rootScale": {"x": 1.0, "y": 1.0, "z": 1.0}})
    return p


def doc(points, revision=1, signature="sig"):
    return json.dumps({
        "version": 2, "revision": revision, "source": "client-field",
        "sceneName": "LEGO_Accident_Effects", "coordinateSpace": "marker-relative",
        "units": "metres", "signature": signature,
        "exportedAtUtc": "2026-11-25T10:00:00Z", "points": points,
    }).encode("utf-8")


user = {"id": 1, "display_name": "Dreemar Admin", "role": "dreemar_admin"}

# Idempotency: drop leftovers from an earlier interrupted run of this test.
for row in db.list_placement_files():
    if row["source"] == "cms-merged":
        ps.delete_file(row["stored_filename"])
        db.delete_placement_file(row["id"])

# 1. disjoint points union -------------------------------------------------
file_a = doc([point("P1"), point("W1")], revision=1)
file_b = doc([point("P3"), point("W2")], revision=2)
res = ps.merge_uploads([("a.json", file_a), ("b.json", file_b)], user)
created_ids.append(res["row"]["id"])
check("merge returns a row", bool(res["row"]))
check("union has 4 points", res["point_count"] == 4)
check("point ids union", res["point_ids"] == "P1,W1,P3,W2")
check("no conflicts on disjoint merge", res["conflicts"] == [])
check("merged revision = max+1 = 3", res["revision"] == 3)
check("row flagged with cms-merged source", res["row"]["source"] == "cms-merged")

# The stored file must itself pass the standard validator and keep shape.
stored = ps.stored_path(res["row"]["stored_filename"]).read_text(encoding="utf-8")
parsed, meta = ps.validate_and_parse(stored)
check("merged file re-validates", meta["point_count"] == 4)
check("no internal underscore keys leak",
      all(not k.startswith("_") for p in parsed["points"] for k in p.keys()))

# 2. effect union + first-occurrence-wins conflict -------------------------
fx_a1 = effect("FX_A", 1.0)
fx_a2 = effect("FX_A", 9.0)          # same stable path, different pose
fx_b = effect("FX_B", 2.0)
f1 = doc([point("P1", effects=[fx_a1])], revision=1)
f2 = doc([point("P1", effects=[fx_a2, fx_b])], revision=2)
res2 = ps.merge_uploads([("f1.json", f1), ("f2.json", f2)], user)
created_ids.append(res2["row"]["id"])
merged2 = json.loads(ps.stored_path(res2["row"]["stored_filename"]).read_text(encoding="utf-8"))
p1 = next(p for p in merged2["points"] if p["pointId"] == "P1")
paths = [e["path"] for e in p1["effects"]]
check("effects unioned by path (no duplicate)", sorted(paths) == ["FX_A", "FX_B"])
kept = next(e for e in p1["effects"] if e["path"] == "FX_A")
check("conflicting effect keeps first occurrence", kept["offset"]["x"] == 1.0)
check("effect conflict reported",
      any(c["kind"] == "effect_pose" and c["effect"].endswith("FX_A")
          for c in res2["conflicts"]))

# 3. root pose conflict: higher revision wins -----------------------------
low = doc([point("W1", root_x=0.2)], revision=1)
high = doc([point("W1", root_x=0.9)], revision=5)
res3 = ps.merge_uploads([("low.json", low), ("high.json", high)], user)
created_ids.append(res3["row"]["id"])
merged3 = json.loads(ps.stored_path(res3["row"]["stored_filename"]).read_text(encoding="utf-8"))
w1 = next(p for p in merged3["points"] if p["pointId"] == "W1")
check("higher-revision root pose wins", w1["rootOffset"]["x"] == 0.9)
check("root conflict reported", any(c["kind"] == "root_pose" for c in res3["conflicts"]))

# 4. error: fewer than two files -------------------------------------------
try:
    ps.merge_uploads([("only.json", file_a)], user)
    check("single file rejected", False)
except ps.PlacementMergeError:
    check("single file rejected", True)

try:
    ps.merge_uploads([], user)
    check("empty selection rejected", False)
except ps.PlacementMergeError:
    check("empty selection rejected", True)

# 5. error: one bad file in the batch names the offender -------------------
bad = json.dumps({"version": 1, "points": []}).encode("utf-8")  # missing coordinateSpace
try:
    ps.merge_uploads([("good.json", file_a), ("broken.json", bad)], user)
    check("invalid batch file rejected", False)
except ps.PlacementValidationError as exc:
    check("invalid batch file rejected", "broken.json" in str(exc))

# 6. identical merged content is de-duplicated -----------------------------
try:
    ps.merge_uploads([("a.json", file_a), ("b.json", file_b)], user)
    check("duplicate merge rejected", False)
except FileExistsError:
    check("duplicate merge rejected", True)

# cleanup ------------------------------------------------------------------
for fid in created_ids:
    row = db.get_placement_file(fid)
    if row:
        ps.delete_file(row["stored_filename"])
        db.delete_placement_file(fid)
check("merged rows cleaned up",
      all(db.get_placement_file(i) is None for i in created_ids))

print("\nMERGE SERVICE FAILURES:", fails)
raise SystemExit(1 if fails else 0)
