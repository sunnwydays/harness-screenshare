"""Scaffold a valid v1 review folder from before/after images or clips."""
import json
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from .. import video
from ..usage import ROOT
from .manifest import (
    SIDES,
    VALID_CHECK_STATES,
    VALID_PLAYBACK_TYPES,
    VIDEO_EXTS,
    image_dimensions,
    load_manifest,
    validate_review_id,
)

IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".gif", ".webp")
UNRECORDED = "not recorded"


def new_id(prefix):
    return f"{prefix}-{datetime.now(timezone.utc):%Y%m%d-%H%M%S}-{uuid4().hex[:6]}"


def media_size(path):
    """Return (kind, (width, height)) for a supported image or clip."""
    path = Path(path)
    ext = path.suffix.lower()
    if ext in VIDEO_EXTS:
        meta = video.probe(str(path))
        return "clip", (meta["width"], meta["height"])
    if ext in IMAGE_EXTS:
        size = image_dimensions(path)
        if not size:
            raise ValueError(f"Could not read the image size of {path.name}")
        return "image", size
    raise ValueError(f"Choose an image ({', '.join(IMAGE_EXTS)}) or a video ({', '.join(VIDEO_EXTS)}): {path.name}")


def write_review(review_id, manifest, copies):
    """Copy sources into a new data/reviews/<id>/, validate, then move it into place.

    copies maps a file name inside the review to its source path. Originals stay untouched.
    """
    validate_review_id(review_id)
    folder = ROOT / "reviews" / review_id
    if folder.exists():
        raise ValueError(f"Review folder already exists: {review_id}")
    tmp = folder.with_name(review_id + ".incomplete")
    try:
        tmp.mkdir(parents=True)
        for name, source in copies.items():
            shutil.copy2(source, tmp / name)
        (tmp / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        load_manifest(tmp, review_id=review_id)
        os.replace(tmp, folder)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return folder


def parse_check(text, scope):
    """'Name=passed' or 'Name=failed->passed' into a manifest check."""
    name, sep, states = text.rpartition("=")
    before, arrow, state = states.strip().rpartition("->")
    name, state, before = name.strip(), state.strip(), before.strip()
    if not sep or not name or state not in VALID_CHECK_STATES or (arrow and before not in VALID_CHECK_STATES):
        raise ValueError(f"--check takes NAME=STATE or NAME=BEFORE->STATE with states "
                         f"{', '.join(VALID_CHECK_STATES)}: {text!r}")
    check = {"name": name, "scope": scope, "state": state}
    if arrow:
        check["before_state"] = before
    return check


def init(review_id=None, before=None, after=None, title="", expected="", watch="", fixture="",
         revisions=(None, None), edits=(None, None), missing=(None, None), triggers=(0, 0),
         playback="real-time", checks=(), scope="change", previous=None):
    """Create data/reviews/<id>/ with copied media and a v1 manifest; return the ID."""
    if playback not in VALID_PLAYBACK_TYPES:
        raise ValueError(f"--playback must be one of {', '.join(VALID_PLAYBACK_TYPES)}")
    sources = dict(zip(SIDES, (before, after)))
    if not any(sources.values()):
        raise ValueError("Pass --before, --after or both")
    review_id = review_id or new_id("demo")
    manifest_sides, copies, kinds, sizes = {}, {}, set(), {}
    for i, side in enumerate(SIDES):
        source = sources[side]
        if not source:
            manifest_sides[side] = None
            continue
        source = Path(source).resolve()
        if not source.is_file():
            raise ValueError(f"--{side} is not an existing file: {source}")
        kind, sizes[side] = media_size(source)
        kinds.add(kind)
        name = side + source.suffix.lower()
        copies[name] = source
        entry = {
            "revision": (revisions[i] or UNRECORDED).strip() or UNRECORDED,
            "local_edits": (edits[i] or "").strip(),
            "media": name,
            "capture_type": "clip" if kind == "clip" else "screenshot",
        }
        if kind == "clip":
            entry |= {"trigger_ms": triggers[i], "playback": playback}
        manifest_sides[side] = entry
    if len(kinds) > 1:
        raise ValueError("Use two images or two clips, not one of each")
    width, height = sizes.get("after") or sizes["before"]
    labels = " and ".join(f"{s} ({Path(sources[s]).name})" for s in SIDES if sources[s])
    manifest = {
        "version": 1,
        "title": title.strip() or f"Compare {labels}",
        "expected_behavior": expected.strip() or "Describe the intended change.",
        "what_to_watch": watch.strip() or "Differences between the two sides.",
        "fixture": fixture.strip() or Path(sources["after"] or sources["before"]).stem,
        "viewport": {"width": width, "height": height},
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        **manifest_sides,
        "checks": [parse_check(c, scope) for c in checks],
    }
    for i, side in enumerate(SIDES):
        if not sources[side] and missing[i]:
            manifest[f"{side}_missing_reason"] = missing[i]
    if previous:
        manifest["previous_review"] = previous
    if kinds == {"clip"}:
        manifest["trigger_label"] = "Trigger"
    write_review(review_id, manifest, copies)
    return review_id
