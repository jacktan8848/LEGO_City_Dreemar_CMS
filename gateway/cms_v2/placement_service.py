"""
======================================================================
  Dreemar CMS — Unity L5 placement file service (upload side)
======================================================================

  Handles the marker-relative placement JSON exported by the Unity
  L5PlacementExporter (lego_city_placements.json / L5PlacementExport).

  The CMS only stores, validates and versions these files. It never
  rewrites the pose data, so a downloaded file deserialises back into
  the same L5PlacementExport shape Unity wrote. The iPad pull/download
  path will be added later; this module is upload-side only for now.

  Validation mirrors L5PlacementImportService.ReadFromFile on the Unity
  side: the text must contain "points" and "coordinateSpace", and the
  schema version must be a positive integer.
======================================================================
"""

import hashlib
import json
import re
import time
from pathlib import Path

import database as db

BASE_DIR = Path(__file__).resolve().parent
PLACEMENT_DIR = BASE_DIR / "placements"

# Keep uploads bounded; placement JSON is small (tens of KB).
MAX_UPLOAD_BYTES = 5 * 1024 * 1024  # 5 MB

_SAFE_STEM = re.compile(r"[^A-Za-z0-9._-]+")


class PlacementValidationError(ValueError):
    """Raised when an uploaded file is not a usable placement file."""


def _ensure_dir():
    PLACEMENT_DIR.mkdir(parents=True, exist_ok=True)


def validate_and_parse(raw_text):
    """Validate raw JSON text and return (parsed_dict, metadata).

    Mirrors the Unity importer's structural checks, plus a contractual
    check that every pointId belongs to the ten physical points.
    """
    if not raw_text or not raw_text.strip():
        raise PlacementValidationError("file is empty")

    # Unity L5PlacementImportService refuses anything that does not carry
    # both markers, so an unrelated JSON file is rejected up front.
    if '"points"' not in raw_text or '"coordinateSpace"' not in raw_text:
        raise PlacementValidationError(
            "not a placement file: missing 'points' or 'coordinateSpace'"
        )

    try:
        data = json.loads(raw_text)
    except json.JSONDecodeError as exc:
        raise PlacementValidationError(f"invalid JSON: {exc.msg}") from exc

    if not isinstance(data, dict):
        raise PlacementValidationError("top-level JSON must be an object")

    version = data.get("version")
    if not isinstance(version, int) or version <= 0:
        raise PlacementValidationError("missing or invalid schema 'version'")

    points = data.get("points")
    if not isinstance(points, list) or not points:
        raise PlacementValidationError("'points' must be a non-empty list")

    point_ids = []
    for idx, point in enumerate(points):
        if not isinstance(point, dict):
            raise PlacementValidationError(f"point #{idx} is not an object")
        pid = point.get("pointId")
        if not isinstance(pid, str) or not pid.strip():
            raise PlacementValidationError(f"point #{idx} has no pointId")
        if pid not in db.PLACEMENT_POINT_IDS:
            raise PlacementValidationError(
                f"pointId '{pid}' is not one of {', '.join(db.PLACEMENT_POINT_IDS)}"
            )
        point_ids.append(pid)

    metadata = {
        "version": version,
        "revision": data.get("revision") if isinstance(data.get("revision"), int) else None,
        "source": data.get("source") if isinstance(data.get("source"), str) else None,
        "scene_name": data.get("sceneName") if isinstance(data.get("sceneName"), str) else None,
        "coordinate_space": data.get("coordinateSpace"),
        "units": data.get("units") if isinstance(data.get("units"), str) else None,
        "signature": data.get("signature") if isinstance(data.get("signature"), str) else None,
        "exported_at_utc": data.get("exportedAtUtc") if isinstance(data.get("exportedAtUtc"), str) else None,
        "point_count": len(points),
        "point_ids": ",".join(point_ids),
    }
    return data, metadata


def content_hash(raw_bytes):
    """SHA-256 of the exact uploaded bytes, used for dedupe and integrity."""
    return hashlib.sha256(raw_bytes).hexdigest()


def _stored_filename(original_filename, content_hash_hex):
    """Build a safe, unique-on-disk name; never trust the client name."""
    stem = Path(original_filename or "placement.json").stem
    stem = _SAFE_STEM.sub("_", stem).strip("._") or "placement"
    ts = time.strftime("%Y%m%d_%H%M%S")
    return f"{ts}_{stem}_{content_hash_hex[:10]}.json"


def save_upload(original_filename, raw_bytes, user):
    """Validate, de-duplicate, persist and register one placement upload.

    Returns the new placement_files row. Raises PlacementValidationError
    on bad input. Duplicate content (same hash) raises FileExistsError
    carrying the existing row so the caller can report it cleanly.
    """
    if len(raw_bytes) > MAX_UPLOAD_BYTES:
        raise PlacementValidationError(
            f"file too large (max {MAX_UPLOAD_BYTES // (1024 * 1024)} MB)"
        )

    raw_text = raw_bytes.decode("utf-8", errors="strict")
    data, meta = validate_and_parse(raw_text)
    return _persist_upload(original_filename, raw_bytes, data, meta, user)


def _persist_upload(original_filename, raw_bytes, data, meta, user):
    """Dedupe, write to disk and register one already-validated placement.

    Shared by the single upload path and the multi-file merge path so both
    land rows with identical integrity guarantees. Raises FileExistsError
    carrying the existing row when the content hash is already stored.
    """
    digest = content_hash(raw_bytes)
    existing = db.get_placement_by_hash(digest)
    if existing:
        raise FileExistsError(existing)

    _ensure_dir()
    stored_name = _stored_filename(original_filename, digest)
    target = PLACEMENT_DIR / stored_name
    # Same-second uploads and a previous interrupted run must never overwrite a file.
    collision = 0
    while target.exists():
        collision += 1
        stored_name = f"{Path(stored_name).stem}_{time.time_ns()}_{collision}.json"
        target = PLACEMENT_DIR / stored_name
    target.write_bytes(raw_bytes)

    file_id = db.create_placement_file(
        original_filename=original_filename or stored_name,
        stored_filename=stored_name,
        version=meta["version"],
        revision=meta["revision"],
        source=meta["source"],
        scene_name=meta["scene_name"],
        coordinate_space=meta["coordinate_space"],
        units=meta["units"],
        signature=meta["signature"],
        content_hash=digest,
        exported_at_utc=meta["exported_at_utc"],
        point_count=meta["point_count"],
        point_ids=meta["point_ids"],
        file_size=len(raw_bytes),
        uploaded_by=user["id"],
    )
    return db.get_placement_file(file_id)


def stored_path(stored_filename):
    """Absolute path for a registered stored filename (containment checked)."""
    safe = Path(stored_filename).name  # strip any path component
    return PLACEMENT_DIR / safe


def delete_file(stored_filename):
    """Remove the on-disk file if present; missing file is not an error."""
    target = stored_path(stored_filename)
    if target.exists():
        target.unlink()


# ======================================================================
#  Multi-file merge (CMS-044/062): combine several single-point exports
#  into one downloadable placement collection.
#
#  Each input is a normal Unity L5PlacementExport JSON. They are merged
#  without rewriting any pose numbers: points are grouped by
#  (pointId, level), and within a point the sub-effects are unioned by
#  their stable path. The merged document keeps the L5PlacementExport
#  shape, so a download deserialises back into Unity unchanged.
# ======================================================================

# At least two files are needed for a meaningful merge; cap the count and
# the total bytes so the air-gapped box cannot be overwhelmed by one call.
MAX_MERGE_FILES = 20
MAX_MERGE_BYTES = MAX_MERGE_FILES * MAX_UPLOAD_BYTES

_MERGE_SOURCE = "cms-merged"


class PlacementMergeError(ValueError):
    """Raised when the set of uploaded files cannot be merged."""


def _point_key(point):
    """Merge key of one point group. Defaults to L5 to match Unity reader."""
    level = point.get("level")
    if not isinstance(level, int) or level <= 0:
        level = 5
    return point["pointId"], level


def _effect_key(effect):
    """Stable identity of one sub-effect inside a point.

    Mirrors L5PlacementExporter, which writes the full hierarchy path as
    the stable name and keeps the leaf 'path' as a fallback.
    """
    for name in ("hierarchyPath", "path", "displayName"):
        value = effect.get(name)
        if isinstance(value, str) and value.strip():
            return value
    return None


def _meta_from_merged(merged, point_ids, revision):
    """Build the placement_files metadata tuple for a merged document."""
    return {
        "version": merged.get("version"),
        "revision": revision,
        "source": _MERGE_SOURCE,
        "scene_name": merged.get("sceneName")
        if isinstance(merged.get("sceneName"), str) else None,
        "coordinate_space": merged.get("coordinateSpace"),
        "units": merged.get("units")
        if isinstance(merged.get("units"), str) else None,
        # A merged document carries no single-session signature; store NULL.
        "signature": None,
        "exported_at_utc": merged.get("exportedAtUtc")
        if isinstance(merged.get("exportedAtUtc"), str) else None,
        "point_count": len(merged.get("points", [])),
        "point_ids": ",".join(point_ids),
    }


def merge_uploads(named_files, user):
    """Validate, merge and persist several placement files as one collection.

    ``named_files`` is a list of ``(original_filename, raw_bytes)`` tuples in
    the order the staff member selected them. Returns a dict describing the
    merge, including the new placement row and a per-file report.

    Raises PlacementValidationError when any individual file is unusable and
    PlacementMergeError for merge-set problems (too few/many files, no data).
    A merge whose combined content already exists raises FileExistsError.
    """
    if not named_files:
        raise PlacementMergeError("no files selected")
    if len(named_files) < 2:
        raise PlacementMergeError("select at least two placement files to merge")
    if len(named_files) > MAX_MERGE_FILES:
        raise PlacementMergeError(
            f"too many files (max {MAX_MERGE_FILES} per merge)"
        )

    total_bytes = 0
    parsed = []          # (filename, data, meta)
    file_reports = []    # one human-readable line per input
    for index, (filename, raw_bytes) in enumerate(named_files, start=1):
        if not isinstance(raw_bytes, (bytes, bytearray)):
            raise PlacementValidationError(f"file #{index} has no content")
        total_bytes += len(raw_bytes)
        if total_bytes > MAX_MERGE_BYTES:
            raise PlacementMergeError(
                f"combined files too large (max {MAX_MERGE_BYTES // (1024 * 1024)} MB)"
            )
        try:
            raw_text = bytes(raw_bytes).decode("utf-8", errors="strict")
            data, meta = validate_and_parse(raw_text)
        except PlacementValidationError as exc:
            raise PlacementValidationError(
                f"{filename or 'file #' + str(index)}: {exc}"
            ) from exc
        parsed.append((filename, data, meta))
        file_reports.append({
            "filename": filename,
            "point_count": meta["point_count"],
            "point_ids": meta["point_ids"],
            "revision": meta["revision"],
        })

    merged, conflicts, max_revision = _merge_documents(
        [data for _, data, _ in parsed]
    )

    point_ids = [p["pointId"] for p in merged["points"]]
    # The merged file is a fresh revision of the combined set, not one of the
    # source revisions; carry the highest source revision and step it once.
    merged_revision = (max_revision or 1) + 1
    merged["revision"] = merged_revision
    merged["source"] = _MERGE_SOURCE
    # A merged signature from the inputs no longer describes this document;
    # drop it so consumers do not mistake it for a single-session export.
    merged["signature"] = ""

    merged_text = json.dumps(merged, ensure_ascii=False, indent=2)
    merged_bytes = merged_text.encode("utf-8")
    meta = _meta_from_merged(merged, point_ids, merged_revision)

    output_name = _merged_filename(parsed)
    row = _persist_upload(output_name, merged_bytes, merged, meta, user)

    return {
        "row": row,
        "file_count": len(parsed),
        "point_count": len(point_ids),
        "point_ids": ",".join(point_ids),
        "conflicts": conflicts,
        "files": file_reports,
        "revision": merged_revision,
    }


def _merge_documents(documents):
    """Pure merge of validated placement dicts; returns (merged, conflicts, max_revision)."""
    # Header values are taken from the first document, since every valid file
    # shares the same marker-relative schema; only the pose bodies differ.
    first = documents[0]
    merged = {
        "version": first.get("version", 2),
        "revision": first.get("revision") if isinstance(first.get("revision"), int) else 1,
        "source": _MERGE_SOURCE,
        "sceneName": first.get("sceneName"),
        "coordinateSpace": first.get("coordinateSpace", "marker-relative"),
        "units": first.get("units", "metres"),
        "frame": first.get("frame", ""),
        "exportedAtUtc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "unityVersion": first.get("unityVersion"),
        "appBuild": first.get("appBuild"),
        "signature": "",
        "points": [],
    }

    # (pointId, level) -> merged point dict, preserving first-seen order.
    groups = {}
    order = []
    max_revision = 0
    conflicts = []

    for doc in documents:
        rev = doc.get("revision")
        doc_revision = rev if isinstance(rev, int) else 0
        if doc_revision > max_revision:
            max_revision = doc_revision

        for point in doc.get("points", []):
            key = _point_key(point)
            if key not in groups:
                groups[key] = _new_group(point, doc_revision)
                order.append(key)
            else:
                _merge_point(groups[key], point, doc_revision, key, conflicts)

    merged["points"] = [_public_point(groups[key]) for key in order]
    return merged, conflicts, max_revision


def _new_group(point, doc_revision):
    """A fresh merged point seeded from the first occurrence."""
    group = {
        "pointId": point["pointId"],
        "level": point.get("level") if isinstance(point.get("level"), int) and point["level"] > 0 else 5,
        "markerName": point.get("markerName") or point["pointId"],
        "levelNode": point.get("levelNode"),
        "locked": bool(point.get("locked", False)),
        "hasAnchor": bool(point.get("hasAnchor", False)),
        "anchorPosition": point.get("anchorPosition"),
        "anchorRotation": point.get("anchorRotation"),
        "hasRoot": bool(point.get("hasRoot", False)),
        "rootOffset": point.get("rootOffset"),
        "rootRotation": point.get("rootRotation"),
        "rootScale": point.get("rootScale"),
        # Revision of the source document that currently owns the root pose.
        "_root_revision": doc_revision,
        # Stable path -> effect dict, so equal sub-effects union, not duplicate.
        "_effects": {},
        "_effect_order": [],
    }
    for effect in point.get("effects", []) or []:
        ekey = _effect_key(effect)
        if ekey is None:
            continue
        group["_effects"][ekey] = effect
        group["_effect_order"].append(ekey)
    return group


def _merge_point(group, incoming, incoming_revision, key, conflicts):
    """Fold one incoming point into an existing merged group."""
    pid, level = key

    # Root / full-effect pose: the higher source-revision document wins.
    # Recorded as a conflict only when both carry a root pose and the numbers
    # actually differ, so an identical re-export stays silent.
    if incoming.get("hasRoot"):
        if group.get("hasRoot") and not _same_pose(group, incoming):
            incoming_wins = incoming_revision >= group["_root_revision"]
            conflicts.append({
                "pointId": pid, "level": level, "kind": "root_pose",
                "resolution": "kept higher revision" if incoming_wins
                else "kept earlier revision",
            })
            if incoming_wins:
                _copy_root(group, incoming)
                group["_root_revision"] = incoming_revision
        elif not group.get("hasRoot"):
            _copy_root(group, incoming)
            group["_root_revision"] = incoming_revision
        # Anchor info fills in only when the group had none.
        if not group.get("hasAnchor") and incoming.get("hasAnchor"):
            group["hasAnchor"] = True
            group["anchorPosition"] = incoming.get("anchorPosition")
            group["anchorRotation"] = incoming.get("anchorRotation")

    group["locked"] = group.get("locked", False) or bool(incoming.get("locked", False))

    for effect in incoming.get("effects", []) or []:
        ekey = _effect_key(effect)
        if ekey is None:
            continue
        if ekey in group["_effects"]:
            existing = group["_effects"][ekey]
            if not _same_effect(existing, effect):
                conflicts.append({
                    "pointId": pid, "level": level, "kind": "effect_pose",
                    "effect": ekey, "resolution": "kept first occurrence",
                })
            # First occurrence wins; do not silently overwrite a pose.
            continue
        group["_effects"][ekey] = effect
        group["_effect_order"].append(ekey)


def _public_point(group):
    """Return the L5PointExport-shaped dict, stripping internal merge keys."""
    return {
        "pointId": group["pointId"],
        "level": group["level"],
        "markerName": group["markerName"],
        "levelNode": group["levelNode"],
        "locked": group["locked"],
        "hasAnchor": group["hasAnchor"],
        "anchorPosition": group["anchorPosition"],
        "anchorRotation": group["anchorRotation"],
        "hasRoot": group["hasRoot"],
        "rootOffset": group["rootOffset"],
        "rootRotation": group["rootRotation"],
        "rootScale": group["rootScale"],
        "effects": [group["_effects"][k] for k in group["_effect_order"]],
    }


def _copy_root(group, point):
    for field in ("hasRoot", "rootOffset", "rootRotation", "rootScale",
                  "hasAnchor", "anchorPosition", "anchorRotation", "levelNode"):
        if field in point:
            group[field] = point[field]


def _same_pose(a, b):
    return (a.get("rootOffset") == b.get("rootOffset")
            and a.get("rootRotation") == b.get("rootRotation")
            and a.get("rootScale") == b.get("rootScale"))


def _same_effect(a, b):
    return (a.get("offset") == b.get("offset")
            and a.get("rotation") == b.get("rotation")
            and a.get("scale") == b.get("scale"))


def _merged_filename(parsed):
    """Deterministic, safe output name for the combined collection."""
    ts = time.strftime("%Y%m%d_%H%M%S")
    return f"lego_city_placements_merged_{ts}.json"
