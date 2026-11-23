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
    _, meta = validate_and_parse(raw_text)

    digest = content_hash(raw_bytes)
    existing = db.get_placement_by_hash(digest)
    if existing:
        raise FileExistsError(existing)

    _ensure_dir()
    stored_name = _stored_filename(original_filename, digest)
    target = PLACEMENT_DIR / stored_name
    # Guard against an improbable name collision.
    if target.exists():
        stored_name = f"{Path(stored_name).stem}_{int(time.time())}.json"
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
