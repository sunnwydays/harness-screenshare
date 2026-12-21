"""Open one screenshot or recording in the pen and dictation viewer."""
import json
import os
import shutil
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from . import compare, video
from .usage import ROOT

IMAGE_EXTS = (".png", ".jpg", ".jpeg", ".gif", ".webp")


def create(source, title="", note=""):
    """Copy one target into a new single-layout review and return its ID."""
    source = Path(source).resolve()
    if not source.is_file():
        raise ValueError("Choose an existing screenshot or recording file")
    ext = source.suffix.lower()
    if ext not in IMAGE_EXTS + compare.VIDEO_EXTS:
        raise ValueError(f"Choose an image ({', '.join(IMAGE_EXTS)}) or a video ({', '.join(compare.VIDEO_EXTS)})")
    is_clip = ext in compare.VIDEO_EXTS
    if is_clip:
        meta = video.probe(str(source))
        size = meta["width"], meta["height"]
    else:
        size = compare.image_dimensions(source)
        if not size:
            raise ValueError("Could not read the image size")

    stamp = datetime.now(timezone.utc)
    review_id = f"annotate-{stamp:%Y%m%d-%H%M%S}-{uuid4().hex[:6]}"
    folder = ROOT / "reviews" / review_id
    tmp = folder.with_name(review_id + ".incomplete")
    target = {
        "revision": "working tree",
        "local_edits": "",
        "capture_type": "clip" if is_clip else "screenshot",
        "media": "target" + ext,
    }
    if is_clip:
        target |= {"trigger_ms": 0, "playback": "real-time"}
    manifest = {
        "version": 1,
        "layout": "single",
        "title": title.strip() or source.name,
        "expected_behavior": note.strip() or "Draw on the target and say what to change.",
        "what_to_watch": "Pen marks and comments saved in this session.",
        "fixture": source.name,
        "viewport": {"width": size[0], "height": size[1]},
        "created_at": stamp.isoformat(timespec="seconds"),
        "trigger_label": "Start",
        "before": None,
        "after": target,
        "checks": [],
    }
    try:
        tmp.mkdir(parents=True)
        shutil.copy2(source, tmp / target["media"])
        (tmp / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        compare.load_manifest(tmp, review_id=review_id)
        os.replace(tmp, folder)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return review_id
