"""Open one screenshot or recording in the pen and dictation viewer."""
from datetime import datetime, timezone
from pathlib import Path

from .compare import scaffold


def create(source, title="", note=""):
    """Copy one target into a new single-layout review and return its ID."""
    source = Path(source).resolve()
    if not source.is_file():
        raise ValueError("Choose an existing screenshot or recording file")
    kind, size = scaffold.media_size(source)
    is_clip = kind == "clip"
    review_id = scaffold.new_id("annotate")
    target = {
        "revision": "working tree",
        "local_edits": "",
        "capture_type": "clip" if is_clip else "screenshot",
        "media": "target" + source.suffix.lower(),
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
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "trigger_label": "Start",
        "before": None,
        "after": target,
        "checks": [],
    }
    scaffold.write_review(review_id, manifest, {target["media"]: source})
    return review_id
