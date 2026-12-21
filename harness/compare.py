"""Validate a v1 review manifest and write an offline compare.html."""
import base64
import hashlib
import html
import json
import math
import os
import re
import statistics
import struct
import subprocess
from pathlib import Path
from urllib.parse import quote, urlparse

from . import feedback, video
from .usage import ROOT

VALID_CAPTURE_TYPES = ("screenshot", "crop", "mock", "clip", "frames")
STATIC_CAPTURE_TYPES = ("screenshot", "crop", "mock")
CLIP_CAPTURE_TYPES = ("clip", "crop", "mock")
FRAMES_CAPTURE_TYPES = ("frames", "crop", "mock")
VALID_PLAYBACK_TYPES = ("real-time", "simulated")
VIDEO_EXTS = (".mp4", ".webm", ".mkv", ".mov", ".avi", ".flv", ".m4v", ".ts")
VALID_CHECK_STATES = ("passed", "failed", "unverified")
VALID_PREVIEW_STATES = ("verified", "expired", "unverified")
VALID_PREVIEW_LABELS = ("before", "after", "mock")
SIDES = ("before", "after")
VALID_LAYOUTS = ("compare", "single")


def _esc(value):
    return html.escape(str(value), quote=True)


def _rel_url(posix_path):
    return "/".join(quote(part, safe="") for part in posix_path.split("/"))


def _has_control_chars(value):
    return any(ord(ch) < 32 for ch in value)


def _require_nonempty_str(obj, key, context="manifest"):
    value = obj.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{context}.{key} must be a non-empty string")
    return value


def _require_str(obj, key, context="manifest"):
    value = obj.get(key)
    if not isinstance(value, str):
        raise ValueError(f"{context}.{key} must be a string")
    return value


def _is_positive_int(value):
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _is_nonneg_int(value):
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _is_finite_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _is_nonneg_number(value):
    return _is_finite_number(value) and value >= 0


def _is_positive_number(value):
    return _is_finite_number(value) and value > 0


def _median_step(times_ms, fallback_fps=None, duration_ms=None):
    if len(times_ms) >= 2:
        diffs = [b - a for a, b in zip(times_ms, times_ms[1:]) if b > a]
        if diffs:
            return float(statistics.median(diffs))
    if fallback_fps is not None and _is_positive_number(fallback_fps):
        return 1000.0 / float(fallback_fps)
    if duration_ms is not None and times_ms and duration_ms > times_ms[0]:
        return float(duration_ms - times_ms[0])
    return 1000.0 / 60.0


def _is_reparse_point(path):
    return path.is_symlink() or (hasattr(os.path, "isjunction") and os.path.isjunction(path))


def validate_review_id(value):
    if not isinstance(value, str) or not value or value != value.strip() or len(value) > 128:
        raise ValueError("Review ID must be 1 to 128 non-padded characters")
    if value in (".", "..") or _has_control_chars(value):
        raise ValueError("Review ID must not be '.' or '..' or contain control characters")
    if any(ch in value for ch in ("/", "\\", ":")):
        raise ValueError("Review ID must not contain path separators or colons")
    path = Path(value)
    if path.is_absolute() or path.parts != (value,):
        raise ValueError("Review ID must be a single folder name")
    return value


def review_dir(review_id):
    valid_id = validate_review_id(review_id)
    reviews_root = (ROOT / "reviews").resolve()
    folder = ROOT / "reviews" / valid_id
    if not folder.exists() or not folder.is_dir():
        raise ValueError(f"Unknown review folder: {valid_id}")
    if _is_reparse_point(folder):
        raise ValueError("Review folder must not be a symlink or junction")
    resolved = folder.resolve()
    if resolved.parent != reviews_root:
        raise ValueError("Review folder escapes data/reviews")
    return folder


def resolve_relative_path(folder, rel, field):
    if not isinstance(rel, str) or not rel or _has_control_chars(rel):
        raise ValueError(f"Invalid relative path for {field}")
    if rel.startswith(("/", "\\")) or ":" in rel or Path(rel).is_absolute():
        raise ValueError(f"Path escapes review folder ({field}): absolute paths are not allowed")
    parts = re.split(r"[/\\]", rel)
    if any(part in ("", ".", "..") for part in parts):
        raise ValueError(f"Path escapes review folder ({field}): invalid path segment")
    folder_resolved = folder.resolve()
    cur = folder
    for part in parts:
        cur = cur / part
        if _is_reparse_point(cur):
            raise ValueError(f"Path escapes review folder ({field}): symlinks and junctions are not allowed")
    target_resolved = cur.resolve(strict=False)
    if target_resolved == folder_resolved or not target_resolved.is_relative_to(folder_resolved):
        raise ValueError(f"Path escapes review folder ({field})")
    return "/".join(parts), cur


def image_dimensions(path):
    """Read image (width, height) for PNG, GIF, JPEG, or WebP without external tools."""
    if not path.is_file():
        return None
    try:
        data = path.read_bytes()
    except OSError:
        return None
    if len(data) < 10:
        return None
    # PNG
    if data[:8] == b"\x89PNG\r\n\x1a\n" and len(data) >= 24 and data[12:16] == b"IHDR":
        w, h = struct.unpack(">II", data[16:24])
        return (w, h) if w > 0 and h > 0 else None
    # GIF
    if data[:6] in (b"GIF87a", b"GIF89a"):
        w, h = struct.unpack("<HH", data[6:10])
        return (w, h) if w > 0 and h > 0 else None
    # WebP
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP" and len(data) >= 30:
        chunk = data[12:16]
        if chunk == b"VP8X" and len(data) >= 30:
            w = 1 + int.from_bytes(data[24:27], "little")
            h = 1 + int.from_bytes(data[27:30], "little")
            return (w, h) if w > 0 and h > 0 else None
        if chunk == b"VP8L" and len(data) >= 25 and data[20] == 0x2F:
            bits = int.from_bytes(data[21:25], "little")
            w = (bits & 0x3FFF) + 1
            h = ((bits >> 14) & 0x3FFF) + 1
            return (w, h) if w > 0 and h > 0 else None
        if chunk == b"VP8 " and len(data) >= 30 and data[23:26] == b"\x9d\x01\x2a":
            w, h = struct.unpack("<HH", data[26:30])
            w &= 0x3FFF
            h &= 0x3FFF
            return (w, h) if w > 0 and h > 0 else None
        return None
    # JPEG
    if data[:2] == b"\xff\xd8":
        i = 2
        length = len(data)
        while i + 1 < length:
            if data[i] != 0xFF:
                return None
            while i < length and data[i] == 0xFF:
                i += 1
            if i >= length:
                return None
            marker = data[i]
            i += 1
            if marker in (0xD8, 0xD9) or 0xD0 <= marker <= 0xD7 or marker == 0x01:
                continue
            if i + 2 > length:
                return None
            seg_len = struct.unpack(">H", data[i:i + 2])[0]
            if seg_len < 2 or i + seg_len > length:
                return None
            if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
                if seg_len < 7:
                    return None
                h, w = struct.unpack(">HH", data[i + 3:i + 7])
                return (w, h) if w > 0 and h > 0 else None
            i += seg_len
    return None


def _parse_viewport(value):
    if isinstance(value, str) and value.strip():
        return value
    if isinstance(value, dict):
        w, h = value.get("width"), value.get("height")
        if _is_positive_int(w) and _is_positive_int(h):
            return f"{w} × {h}"
    raise ValueError("manifest.viewport must be a non-empty string or {width, height} with positive ints")


def _parse_crop(value, context):
    if value is None:
        return None
    if isinstance(value, str):
        return value.strip() or None
    if isinstance(value, list) and len(value) == 4:
        x, y, w, h = value
        if _is_nonneg_int(x) and _is_nonneg_int(y) and _is_positive_int(w) and _is_positive_int(h):
            return f"{w} × {h} at ({x}, {y})"
    raise ValueError(f"{context}.crop must be a string or [x, y, width, height]")


def _parse_preview(value, context, default_label=None, require_interactive=False):
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ValueError(f"{context} must be an object or null")
    url = _require_nonempty_str(value, "url", context)
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"{context}.url must use http or https with a host")
    status = value.get("status")
    if status not in VALID_PREVIEW_STATES:
        raise ValueError(f"{context}.status must be one of {', '.join(VALID_PREVIEW_STATES)}")
    verified_at = value.get("verified_at")
    if verified_at is not None and not isinstance(verified_at, str):
        raise ValueError(f"{context}.verified_at must be a string")

    raw_label = value.get("label")
    if raw_label is None:
        if require_interactive or default_label is None:
            raise ValueError(f"{context}.label must be one of {', '.join(VALID_PREVIEW_LABELS)}")
        label = default_label
    elif raw_label not in VALID_PREVIEW_LABELS:
        raise ValueError(f"{context}.label must be one of {', '.join(VALID_PREVIEW_LABELS)}")
    else:
        label = raw_label

    raw_action = value.get("action")
    if raw_action is None:
        if require_interactive:
            raise ValueError(f"{context}.action must be a non-empty string")
        action = ""
    elif not isinstance(raw_action, str) or (require_interactive and not raw_action.strip()):
        raise ValueError(f"{context}.action must be a non-empty string")
    else:
        action = raw_action.strip()

    raw_simulated = value.get("simulated")
    if raw_simulated is None:
        if require_interactive:
            raise ValueError(f"{context}.simulated must be a non-empty string")
        simulated = ""
    elif not isinstance(raw_simulated, str) or (require_interactive and not raw_simulated.strip()):
        raise ValueError(f"{context}.simulated must be a non-empty string")
    else:
        simulated = raw_simulated.strip()

    return dict(
        url=url,
        status=status,
        verified_at=(verified_at or "").strip(),
        label=label,
        action=action,
        simulated=simulated,
    )


def _parse_previews(raw):
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValueError("manifest.previews must be a list")
    return [
        _parse_preview(item, f"manifest.previews[{idx}]", require_interactive=True)
        for idx, item in enumerate(raw)
    ]


def _parse_playback(raw, defaults, context):
    playback = raw.get("playback", defaults.get("playback"))
    if playback not in VALID_PLAYBACK_TYPES:
        raise ValueError(f"{context}.playback must be one of {', '.join(VALID_PLAYBACK_TYPES)}")
    playback_note = raw.get("playback_note", defaults.get("playback_note", ""))
    if playback_note is None:
        playback_note = ""
    if not isinstance(playback_note, str):
        raise ValueError(f"{context}.playback_note must be a string")
    trigger_label = raw.get("trigger_label", defaults.get("trigger_label", "Trigger"))
    if trigger_label is None:
        trigger_label = "Trigger"
    if not isinstance(trigger_label, str) or not trigger_label.strip():
        raise ValueError(f"{context}.trigger_label must be a non-empty string")
    return playback, playback_note, trigger_label.strip()


def _parse_frames_side(raw, side_name, folder, defaults, common):
    context = f"manifest.{side_name}"
    if "media" in raw and raw["media"] is not None:
        raise ValueError(f"{context} must not specify both 'media' and 'frames'")
    capture_type = raw.get("capture_type")
    if capture_type not in FRAMES_CAPTURE_TYPES:
        raise ValueError(f"{context}.capture_type must be one of {', '.join(FRAMES_CAPTURE_TYPES)}")
    raw_frames = raw.get("frames")
    if not isinstance(raw_frames, list) or not raw_frames:
        raise ValueError(f"{context}.frames must be a non-empty list")
    trigger_ms = raw.get("trigger_ms")
    if not _is_nonneg_number(trigger_ms):
        raise ValueError(f"{context}.trigger_ms must be a non-negative finite number")
    playback, playback_note, trigger_label = _parse_playback(raw, defaults, context)

    fps = raw.get("fps")
    if fps is not None and not _is_positive_number(fps):
        raise ValueError(f"{context}.fps must be a positive finite number")

    frames = []
    times_ms = []
    missing_frames = []
    dims = None
    prev_t = None
    for idx, item in enumerate(raw_frames):
        item_ctx = f"{context}.frames[{idx}]"
        if not isinstance(item, dict):
            raise ValueError(f"{item_ctx} must be an object")
        frame_raw = _require_nonempty_str(item, "media", item_ctx)
        frame_rel, frame_path = resolve_relative_path(folder, frame_raw, f"{side_name}.frames[{idx}].media")
        time_ms = item.get("time_ms")
        if not _is_nonneg_number(time_ms):
            raise ValueError(f"{item_ctx}.time_ms must be a non-negative finite number")
        time_ms = float(time_ms)
        if prev_t is not None and time_ms <= prev_t:
            raise ValueError(f"{item_ctx}.time_ms must strictly increase")
        prev_t = time_ms
        exists = frame_path.is_file() and frame_path.stat().st_size > 0
        if not exists:
            missing_frames.append(frame_rel)
        elif dims is None:
            dims = image_dimensions(frame_path)
        frames.append(dict(media=frame_rel, time_ms=time_ms, exists=exists))
        times_ms.append(time_ms)

    start_ms = times_ms[0]
    duration_raw = raw.get("duration_ms")
    if duration_raw is not None:
        if not _is_finite_number(duration_raw) or float(duration_raw) <= times_ms[-1]:
            raise ValueError(f"{context}.duration_ms must be a finite number greater than the last frame time")
        end_ms = float(duration_raw)
        frame_step_ms = _median_step(times_ms, fallback_fps=fps, duration_ms=end_ms)
    else:
        frame_step_ms = _median_step(times_ms, fallback_fps=fps)
        end_ms = times_ms[-1] + frame_step_ms

    trigger_ms = float(trigger_ms)
    if trigger_ms < start_ms - 1e-6 or trigger_ms > end_ms + 1e-6:
        raise ValueError(f"{context}.trigger_ms must fall within [{start_ms:g}, {end_ms:g}] ms")

    return dict(
        **common,
        kind="frames",
        media=frames[0]["media"],
        media_exists=len(missing_frames) == 0,
        missing_frames=missing_frames,
        frames=frames,
        times_ms=times_ms,
        dimensions=dims,
        capture_type=capture_type,
        playback=playback,
        playback_note=playback_note,
        trigger_ms=trigger_ms,
        trigger_label=trigger_label,
        start_ms=start_ms,
        end_ms=end_ms,
        frame_step_ms=frame_step_ms,
    )


def _parse_clip_side(raw, side_name, folder, defaults, common):
    context = f"manifest.{side_name}"
    capture_type = raw.get("capture_type")
    if capture_type not in CLIP_CAPTURE_TYPES:
        raise ValueError(f"{context}.capture_type must be one of {', '.join(CLIP_CAPTURE_TYPES)}")
    media_raw = _require_nonempty_str(raw, "media", context)
    media_rel, media_path = resolve_relative_path(folder, media_raw, f"{side_name}.media")
    trigger_ms = raw.get("trigger_ms")
    if not _is_nonneg_number(trigger_ms):
        raise ValueError(f"{context}.trigger_ms must be a non-negative finite number")
    trigger_ms = float(trigger_ms)
    playback, playback_note, trigger_label = _parse_playback(raw, defaults, context)

    media_exists = media_path.is_file() and media_path.stat().st_size > 0
    if media_exists:
        try:
            meta = video.probe(str(media_path))
        except (subprocess.CalledProcessError, ValueError, KeyError, OSError) as exc:
            raise ValueError(f"Could not probe video clip for {side_name}: {exc}") from exc
        stream = meta["stream"]
        dims = (meta["width"], meta["height"])
        times_ms = [float(t) for t in meta["times"]]
        start_ms = times_ms[0]
        end_ms = float(meta["duration_ms"])
        frame_step_ms = _median_step(times_ms, duration_ms=end_ms)
        if trigger_ms < start_ms - 1e-6 or trigger_ms > end_ms + 1e-6:
            raise ValueError(f"{context}.trigger_ms must fall within [{start_ms:g}, {end_ms:g}] ms")
    else:
        stream = None
        dims = None
        times_ms = []
        start_ms = 0.0
        end_ms = trigger_ms
        frame_step_ms = 1000.0 / 60.0

    return dict(
        **common,
        kind="clip",
        stream=stream,
        media=media_rel,
        media_exists=media_exists,
        missing_frames=[],
        frames=[],
        times_ms=times_ms,
        dimensions=dims,
        capture_type=capture_type,
        playback=playback,
        playback_note=playback_note,
        trigger_ms=trigger_ms,
        trigger_label=trigger_label,
        start_ms=start_ms,
        end_ms=end_ms,
        frame_step_ms=frame_step_ms,
    )


def _parse_side(raw, side_name, folder, fallback_reason, defaults=None):
    defaults = defaults or {}
    context = f"manifest.{side_name}"
    if raw is None:
        return dict(side=side_name, missing=True, missing_reason=fallback_reason)
    if not isinstance(raw, dict):
        raise ValueError(f"{context} must be an object or null")
    if "missing_reason" in raw and "media" not in raw and "frames" not in raw:
        reason = _require_nonempty_str(raw, "missing_reason", context)
        return dict(side=side_name, missing=True, missing_reason=reason)
    revision = _require_nonempty_str(raw, "revision", context)
    local_edits = _require_str(raw, "local_edits", context)
    full_media_rel = full_media_path = None
    full_media_exists = False
    if raw.get("full_media") is not None:
        full_raw = _require_nonempty_str(raw, "full_media", context)
        full_media_rel, full_media_path = resolve_relative_path(
            folder, full_raw, f"{side_name}.full_media"
        )
        full_media_exists = full_media_path.is_file() and full_media_path.stat().st_size > 0
    crop = _parse_crop(raw.get("crop"), context)
    default_label = "mock" if raw.get("capture_type") == "mock" else side_name
    preview = _parse_preview(raw.get("preview"), f"{context}.preview", default_label=default_label)
    common = dict(
        side=side_name,
        missing=False,
        revision=revision,
        local_edits=local_edits,
        full_media=full_media_rel,
        full_media_exists=full_media_exists,
        crop=crop,
        preview=preview,
    )

    if "frames" in raw and raw["frames"] is not None:
        return _parse_frames_side(raw, side_name, folder, defaults, common)

    media_is_video = isinstance(raw.get("media"), str) and Path(raw["media"]).suffix.lower() in VIDEO_EXTS
    if raw.get("capture_type") == "clip" or "trigger_ms" in raw or media_is_video:
        return _parse_clip_side(raw, side_name, folder, defaults, common)

    media_raw = _require_nonempty_str(raw, "media", context)
    media_rel, media_path = resolve_relative_path(folder, media_raw, f"{side_name}.media")
    capture_type = raw.get("capture_type")
    if capture_type not in STATIC_CAPTURE_TYPES:
        raise ValueError(f"{context}.capture_type must be one of {', '.join(STATIC_CAPTURE_TYPES)}")
    media_exists = media_path.is_file() and media_path.stat().st_size > 0
    dims = image_dimensions(media_path) if media_exists else None
    return dict(
        **common,
        kind="image",
        media=media_rel,
        media_exists=media_exists,
        dimensions=dims,
        capture_type=capture_type,
    )


def _parse_checks(raw):
    if not isinstance(raw, list):
        raise ValueError("manifest.checks must be a list")
    checks = []
    for idx, item in enumerate(raw):
        context = f"manifest.checks[{idx}]"
        if not isinstance(item, dict):
            raise ValueError(f"{context} must be an object")
        name = _require_nonempty_str(item, "name", context)
        scope = _require_nonempty_str(item, "scope", context)
        state = item.get("state")
        if state not in VALID_CHECK_STATES:
            raise ValueError(f"{context}.state must be one of {', '.join(VALID_CHECK_STATES)}")
        before_state = item.get("before_state")
        if before_state is not None and before_state not in VALID_CHECK_STATES:
            raise ValueError(f"{context}.before_state must be one of {', '.join(VALID_CHECK_STATES)}")
        detail = item.get("detail", "")
        if not isinstance(detail, str):
            raise ValueError(f"{context}.detail must be a string")
        checks.append(dict(
            name=name,
            scope=scope,
            state=state,
            before_state=before_state,
            detail=detail,
        ))
    return checks


def load_manifest(folder, review_id=None):
    manifest_path = folder / "manifest.json"
    if not manifest_path.exists() or not manifest_path.is_file():
        raise ValueError("Missing manifest.json in review folder")
    if _is_reparse_point(manifest_path):
        raise ValueError("manifest.json must not be a symlink")
    raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("manifest.json must contain a JSON object")
    version = raw.get("version")
    if isinstance(version, bool) or version != 1:
        raise ValueError("manifest.version must be 1")
    title = _require_nonempty_str(raw, "title")
    expected_behavior = _require_nonempty_str(raw, "expected_behavior")
    what_to_watch = _require_nonempty_str(raw, "what_to_watch")
    fixture = _require_nonempty_str(raw, "fixture")
    viewport = _parse_viewport(raw.get("viewport"))

    current_id = review_id if review_id is not None else folder.name
    previous_review = None
    if raw.get("previous_review") is not None:
        previous_review = validate_review_id(raw["previous_review"])
        if previous_review == current_id:
            raise ValueError("manifest.previous_review must not reference the review itself")

    created_at = ""
    if raw.get("created_at") is not None:
        if not isinstance(raw["created_at"], str) or _has_control_chars(raw["created_at"]):
            raise ValueError("manifest.created_at must be a string without control characters")
        created_at = raw["created_at"].strip()

    previews = _parse_previews(raw.get("previews"))

    defaults = {}
    if "playback" in raw and raw["playback"] is not None:
        if raw["playback"] not in VALID_PLAYBACK_TYPES:
            raise ValueError(f"manifest.playback must be one of {', '.join(VALID_PLAYBACK_TYPES)}")
        defaults["playback"] = raw["playback"]
    if "playback_note" in raw and raw["playback_note"] is not None:
        if not isinstance(raw["playback_note"], str):
            raise ValueError("manifest.playback_note must be a string")
        defaults["playback_note"] = raw["playback_note"]
    if "trigger_label" in raw and raw["trigger_label"] is not None:
        defaults["trigger_label"] = _require_nonempty_str(raw, "trigger_label")

    sides = {}
    for side_name in SIDES:
        reason_key = f"{side_name}_missing_reason"
        default_reason = f"No {side_name} capture provided."
        if reason_key in raw and raw[reason_key] is not None:
            default_reason = _require_nonempty_str(raw, reason_key)
        sides[side_name] = _parse_side(raw.get(side_name), side_name, folder, default_reason, defaults)

    if sides["before"]["missing"] and sides["after"]["missing"]:
        raise ValueError("Manifest must include at least one side (before or after)")
    layout = raw.get("layout", "compare")
    if layout not in VALID_LAYOUTS:
        raise ValueError(f"manifest.layout must be one of {', '.join(VALID_LAYOUTS)}")
    if layout == "single" and (not sides["before"]["missing"] or sides["after"]["missing"]):
        raise ValueError("manifest.layout 'single' needs only an after side (the target)")

    present_kinds = {s["kind"] for s in sides.values() if not s["missing"]}
    if "image" in present_kinds and len(present_kinds) > 1:
        raise ValueError("Cannot mix static image and motion clip/frames in the same review")
    mode = "static" if present_kinds == {"image"} else "motion"

    checks = _parse_checks(raw.get("checks"))
    return dict(
        version=1,
        mode=mode,
        layout=layout,
        trigger_label=defaults.get("trigger_label", "Trigger"),
        title=title,
        expected_behavior=expected_behavior,
        what_to_watch=what_to_watch,
        fixture=fixture,
        viewport=viewport,
        previous_review=previous_review,
        created_at=created_at,
        previews=previews,
        before=sides["before"],
        after=sides["after"],
        checks=checks,
    )


def summarize(data):
    checks = data["checks"]
    passed = sum(1 for c in checks if c["state"] == "passed")
    failed = sum(1 for c in checks if c["state"] == "failed")
    unverified = sum(1 for c in checks if c["state"] == "unverified")
    fixed = sum(1 for c in checks if c["before_state"] == "failed" and c["state"] == "passed")

    single = data.get("layout") == "single"
    missing_sides = [] if single else [s for s in SIDES if data[s]["missing"]]
    missing_media = [s for s in SIDES if not data[s]["missing"] and not data[s]["media_exists"]]
    missing_full = [
        s for s in SIDES
        if not data[s]["missing"] and data[s]["full_media"] and not data[s]["full_media_exists"]
    ]
    mock_sides = [s for s in SIDES if not data[s]["missing"] and data[s]["capture_type"] == "mock"]
    expired_previews = [
        s for s in SIDES
        if not data[s]["missing"] and data[s]["preview"] and data[s]["preview"]["status"] == "expired"
    ]
    unverified_previews = [
        s for s in SIDES
        if not data[s]["missing"] and data[s]["preview"] and data[s]["preview"]["status"] == "unverified"
    ]
    interactive = data.get("previews") or []
    expired_interactive = sum(1 for p in interactive if p["status"] == "expired")
    unverified_interactive = sum(1 for p in interactive if p["status"] == "unverified")

    if failed:
        status, label = "failed", "FAILED"
    elif missing_media or missing_full:
        status, label = "missing-media", "MISSING MEDIA"
    elif (
        missing_sides
        or mock_sides
        or expired_previews
        or unverified_previews
        or expired_interactive
        or unverified_interactive
        or unverified
        or not checks
    ):
        status, label = "attention", "UNVERIFIED / NEEDS REVIEW"
    else:
        status, label = "passed", "PASSED"
    if single and status == "attention":
        label = "ANNOTATE"

    return dict(
        status=status,
        label=label,
        total=len(checks),
        passed=passed,
        failed=failed,
        unverified=unverified,
        fixed=fixed,
        missing_sides=missing_sides,
        missing_media=missing_media,
        missing_full=missing_full,
        mock_sides=mock_sides,
        expired_previews=expired_previews,
        unverified_previews=unverified_previews,
        expired_interactive_previews=expired_interactive,
        unverified_interactive_previews=unverified_interactive,
    )


def _one_line(text):
    return " ".join(str(text).split())


def format_observation(data, summary):
    title = _one_line(data["title"])
    if data.get("layout") == "single":
        check_part = "single target for annotation"
    elif summary["total"] == 0:
        check_part = "no checks recorded (unverified)"
    else:
        parts = []
        if summary["passed"]:
            parts.append(f"{summary['passed']} passed")
        if summary["failed"]:
            parts.append(f"{summary['failed']} failed")
        if summary["unverified"]:
            parts.append(f"{summary['unverified']} unverified")
        check_part = ", ".join(parts)
        if summary["fixed"]:
            check_part += f" ({summary['fixed']} failed before, passed after)"

    notes = []
    for side in summary["missing_sides"]:
        notes.append(f"{side} side missing ({_one_line(data[side]['missing_reason'])})")
    if summary["missing_media"]:
        notes.append(f"missing media on {', '.join(summary['missing_media'])}")
    if summary["missing_full"]:
        notes.append(f"missing full image on {', '.join(summary['missing_full'])}")
    if summary["mock_sides"]:
        notes.append(f"mock capture on {', '.join(summary['mock_sides'])}")
    if summary["expired_previews"]:
        notes.append(f"expired preview on {', '.join(summary['expired_previews'])}")
    if summary["unverified_previews"]:
        notes.append(f"unverified preview on {', '.join(summary['unverified_previews'])}")
    if summary.get("expired_interactive_previews"):
        n = summary["expired_interactive_previews"]
        notes.append(f"{n} expired interactive preview" + ("" if n == 1 else "s"))
    if summary.get("unverified_interactive_previews"):
        n = summary["unverified_interactive_previews"]
        notes.append(f"{n} unverified interactive preview" + ("" if n == 1 else "s"))
    if data.get("mode") == "motion":
        present = [s for s in SIDES if not data[s]["missing"]]
        playbacks = {s: data[s]["playback"] for s in present}
        unique = set(playbacks.values())
        if len(unique) == 1:
            notes.append(f"{next(iter(unique))} playback")
        else:
            notes.append(", ".join(f"{s} {playbacks[s]}" for s in present))

    tail = "; ".join([check_part, *notes])
    return f"{title} — {tail}."


def _list_review_ids():
    reviews_root = ROOT / "reviews"
    if not reviews_root.exists() or not reviews_root.is_dir() or _is_reparse_point(reviews_root):
        return []
    ids = []
    root_resolved = reviews_root.resolve()
    for entry in sorted(reviews_root.iterdir(), key=lambda p: p.name):
        if _is_reparse_point(entry) or not entry.is_dir():
            continue
        if entry.resolve().parent != root_resolved:
            continue
        try:
            validate_review_id(entry.name)
        except ValueError:
            continue
        manifest = entry / "manifest.json"
        if manifest.is_file() and not _is_reparse_point(manifest):
            ids.append(entry.name)
    return ids


def _read_light_manifest(folder):
    """Read basic manifest metadata without invoking ffprobe."""
    manifest_path = folder / "manifest.json"
    if not manifest_path.is_file() or _is_reparse_point(manifest_path):
        raise ValueError("Missing or invalid manifest.json")
    raw = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("manifest.json must be an object")
    if isinstance(raw.get("version"), bool) or raw.get("version") != 1:
        raise ValueError("manifest.version must be 1")
    return raw


def resolve_revision_chain(review_id, data):
    """Return revision chain ordered oldest -> newest (current last), with cycle protection."""
    reviews_root = (ROOT / "reviews").resolve()
    chain = [dict(
        id=review_id,
        title=data["title"],
        exists=True,
        has_compare=True,
        created_at=data.get("created_at", ""),
        current=True,
        error="",
    )]
    visited = {review_id}
    prev_id = data.get("previous_review")
    while prev_id:
        if prev_id in visited:
            chain.append(dict(
                id=prev_id,
                title=prev_id,
                exists=False,
                has_compare=False,
                created_at="",
                current=False,
                error="cycle detected",
            ))
            break
        visited.add(prev_id)
        try:
            validate_review_id(prev_id)
            folder = ROOT / "reviews" / prev_id
            if _is_reparse_point(folder):
                raise ValueError("symlink or junction")
            if not folder.is_dir():
                chain.append(dict(
                    id=prev_id,
                    title=prev_id,
                    exists=False,
                    has_compare=False,
                    created_at="",
                    current=False,
                    error="folder missing",
                ))
                break
            if folder.resolve().parent != reviews_root:
                raise ValueError("escapes data/reviews")
            raw = _read_light_manifest(folder)
            title = raw.get("title") if isinstance(raw.get("title"), str) and raw["title"].strip() else prev_id
            created_at = raw.get("created_at") if isinstance(raw.get("created_at"), str) else ""
            has_compare = (folder / "compare.html").is_file() and not _is_reparse_point(folder / "compare.html")
            chain.append(dict(
                id=prev_id,
                title=title,
                exists=True,
                has_compare=has_compare,
                created_at=created_at.strip(),
                current=False,
                error="",
            ))
            next_prev = raw.get("previous_review")
            prev_id = next_prev if isinstance(next_prev, str) and next_prev.strip() else None
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            chain.append(dict(
                id=prev_id,
                title=prev_id,
                exists=False,
                has_compare=False,
                created_at="",
                current=False,
                error=str(exc),
            ))
            break
    chain.reverse()
    return chain


def _preview_label_pill(label):
    if label == "mock":
        return '<span class="pill capture-mock">MOCK PREVIEW</span>'
    if label == "before":
        return '<span class="pill pill-neutral">BEFORE PREVIEW</span>'
    return '<span class="pill pill-info">AFTER PREVIEW</span>'


def _render_preview(preview, media_exists=True):
    if not preview:
        return ""
    url_text = _esc(preview["url"])
    status = preview["status"]
    label_pill = _preview_label_pill(preview.get("label", "after"))
    verified_at = f' <span class="muted">({_esc(preview["verified_at"])})</span>' if preview["verified_at"] else ""
    if status == "verified":
        head = (
            f'{label_pill} <span class="pill pill-passed">VERIFIED PREVIEW</span> '
            f'<a href="{url_text}" target="_blank" rel="noopener noreferrer">{url_text}</a>{verified_at}'
        )
        cls = "preview preview-verified"
    elif status == "expired":
        note = "Saved comparison remains readable offline." if media_exists else "No saved media found for this side."
        head = (
            f'{label_pill} <span class="pill pill-warn">PREVIEW EXPIRED</span> '
            f'<span class="expired-url">{url_text}</span>'
            f'{verified_at} '
            f'<span class="muted">{note}</span>'
        )
        cls = "preview preview-expired"
    else:
        head = (
            f'{label_pill} <span class="pill pill-warn">PREVIEW UNVERIFIED</span> '
            f'<span class="plain-url">{url_text}</span>{verified_at}'
        )
        cls = "preview preview-unverified"

    details = []
    if preview.get("action"):
        details.append(f'<div class="preview-detail"><strong>Try:</strong> {_esc(preview["action"])}</div>')
    if preview.get("simulated"):
        details.append(f'<div class="preview-detail"><strong>Simulated:</strong> {_esc(preview["simulated"])}</div>')
    return f'<div class="{cls}"><div class="preview-head">{head}</div>{"".join(details)}</div>'


def _render_interactive_previews(previews):
    if not previews:
        return ""
    cards = [_render_preview(p, media_exists=True) for p in previews]
    return (
        '<section class="card" aria-label="Try it — Interactive previews">'
        '<h2>Try it — Interactive previews</h2>'
        '<p class="muted" style="margin:0 0 10px;">Live previews are optional; this saved comparison remains readable offline after a preview URL expires.</p>'
        f'<div class="preview-list">{"".join(cards)}</div>'
        '</section>'
    )


def _render_revision_history(chain, allow_links=True):
    if len(chain) <= 1:
        return ""
    parts = []
    for item in chain:
        title_esc = _esc(item["title"])
        id_esc = _esc(item["id"])
        if item["current"]:
            parts.append(
                f'<span class="rev-item rev-current" title="{id_esc}">'
                f'{title_esc} <span class="mono">(current)</span></span>'
            )
        elif allow_links and item["exists"] and item["has_compare"]:
            href = _esc(f"../{quote(item['id'], safe='')}/compare.html")
            parts.append(
                f'<a class="rev-item rev-link" href="{href}" title="{id_esc}">'
                f'{title_esc} <span class="mono">({id_esc})</span></a>'
            )
        elif item["exists"]:
            note = "open via index" if allow_links else "previous review"
            parts.append(
                f'<span class="rev-item rev-muted" title="{id_esc}">'
                f'{title_esc} <span class="mono">({id_esc} · {note})</span></span>'
            )
        else:
            err = _esc(item["error"] or "unavailable")
            parts.append(
                f'<span class="rev-item rev-missing" title="{id_esc}">'
                f'{id_esc} ({err})</span>'
            )
    return (
        '<div class="revision-strip" aria-label="Revision history">'
        '<span class="revision-label">Revision history</span>'
        f'<div class="revision-chain">{"<span class=\"arrow\" aria-hidden=\"true\">→</span>".join(parts)}</div>'
        '</div>'
    )


def _media_url(rel, server_ctx):
    encoded = _rel_url(rel)
    if server_ctx is not None:
        return f"/media/{encoded}"
    return encoded


def _render_static_svg_marks(side_data, annotations):
    dims = side_data.get("dimensions")
    if not dims:
        return ""
    w, h = dims
    side_marks = [a for a in annotations if a["side"] == side_data["side"]]
    if not side_marks:
        return ""
    elems = []
    for ann in side_marks:
        ann_id = _esc(ann["id"])
        for stroke in ann.get("strokes", []):
            color = _esc(stroke.get("color", "#ff3b30"))
            width_px = float(stroke.get("width_px", 3))
            pts = stroke.get("points", [])
            if len(pts) == 1:
                cx = float(pts[0]["x"])
                cy = float(pts[0]["y"])
                elems.append(
                    f'<circle data-mark-id="{ann_id}" cx="{cx:.2f}" cy="{cy:.2f}" '
                    f'r="{width_px * 1.5:.2f}" fill="{color}" />'
                )
            elif len(pts) > 1:
                coord_str = " ".join(f"{float(p['x']):.2f},{float(p['y']):.2f}" for p in pts)
                elems.append(
                    f'<polyline data-mark-id="{ann_id}" points="{coord_str}" '
                    f'fill="none" stroke="{color}" stroke-width="{width_px:.2f}" '
                    'stroke-linecap="round" stroke-linejoin="round" vector-effect="non-scaling-stroke" />'
                )
    return (
        f'<svg id="marks-{side_data["side"]}" class="mark-layer" '
        f'viewBox="0 0 {w} {h}" preserveAspectRatio="none" aria-hidden="true">'
        f'{"".join(elems)}</svg>'
    )


def _render_side(side_data, other_missing, max_width, sizes_differ, annotations=None, interactive=False, server_ctx=None, tag=None):
    annotations = annotations or []
    side = side_data["side"]
    upper = side.upper()
    if side_data["missing"]:
        return (
            f'<section class="side side-missing" data-side="{side}" aria-label="{upper} side missing">'
            '<div class="side-header">'
            f'<span class="side-tag">{upper}</span>'
            '<span class="pill pill-warn">MISSING SIDE</span>'
            '</div>'
            '<div class="missing-box">'
            f'<h3>{side.capitalize()} side missing</h3>'
            f'<p>{_esc(side_data["missing_reason"])}</p>'
            '</div>'
            '</section>'
        )

    other_name = "after" if side == "before" else "before"
    heading = tag or (f"{upper} ONLY — {other_name.upper()} MISSING" if other_missing else upper)
    capture = side_data["capture_type"]
    if capture == "mock":
        cap_pill = '<span class="pill capture-mock">MOCK — NOT A LIVE CAPTURE</span>'
    elif capture == "crop":
        cap_pill = '<span class="pill pill-info">Crop</span>'
    else:
        cap_pill = '<span class="pill pill-neutral">Screenshot</span>'

    edits = side_data["local_edits"] if side_data["local_edits"].strip() else "(none)"
    dims = side_data["dimensions"]
    dims_html = f"{dims[0]} × {dims[1]} px" if dims else "unknown"
    if dims and sizes_differ:
        dims_html += ' <span class="pill pill-warn inline-pill">Size differs</span>'
    crop_row = f'<dt>Crop</dt><dd>{_esc(side_data["crop"])}</dd>' if side_data["crop"] else ""

    if side_data["media_exists"]:
        src = _esc(_media_url(side_data["media"], server_ctx))
        style = ""
        if dims and max_width:
            pct = dims[0] / max_width * 100
            style = f' style="width:{pct:.4f}%;max-width:{dims[0]}px;"'
        alt = _esc(f"{side.capitalize()} capture ({side_data['media']})")
        if interactive:
            vb = f' viewBox="0 0 {dims[0]} {dims[1]}" preserveAspectRatio="none"' if dims else ""
            overlays = (
                f'<svg id="marks-{side}" class="mark-layer"{vb} aria-hidden="true"></svg>'
                f'<canvas id="pen-{side}" class="pen-canvas" data-side="{side}" hidden></canvas>'
            )
        else:
            overlays = _render_static_svg_marks(side_data, annotations)
        media_block = (
            '<div class="media-stage">'
            f'<div class="media-frame"{style}>'
            f'<img id="media-{side}" src="{src}" alt="{alt}">'
            f'{overlays}'
            '</div>'
            '</div>'
            '<div class="media-links">'
            f'<a href="{src}" target="_blank" rel="noopener noreferrer">Open image</a>'
            f'<span class="mono muted">{_esc(side_data["media"])}</span>'
            '</div>'
        )
    else:
        media_block = (
            '<div class="missing-media" role="alert">'
            '<span class="pill pill-failed">MISSING MEDIA</span>'
            f'<p>File not found in review folder: <span class="mono">{_esc(side_data["media"])}</span></p>'
            '</div>'
        )

    extra_links = ""
    if side_data["full_media"]:
        if side_data["full_media_exists"]:
            full_href = _esc(_media_url(side_data["full_media"], server_ctx))
            extra_links = (
                '<div class="full-link">'
                f'<a class="button-link" href="{full_href}" target="_blank" rel="noopener noreferrer">'
                'Open full image</a> '
                f'<span class="mono muted">{_esc(side_data["full_media"])}</span>'
                '</div>'
            )
        else:
            extra_links = (
                '<div class="full-link missing-full">'
                '<span class="pill pill-failed">MISSING FULL IMAGE</span> '
                f'<span class="mono">{_esc(side_data["full_media"])}</span>'
                '</div>'
            )
    elif capture == "crop":
        extra_links = (
            '<div class="full-link">'
            '<span class="pill pill-warn">Cropped view — full image not linked</span>'
            '</div>'
        )

    card_cls = "side side-mock" if capture == "mock" else "side"
    return (
        f'<section class="{card_cls}" data-side="{side}" aria-label="{_esc(heading)}">'
        '<div class="side-header">'
        f'<span class="side-tag">{_esc(heading)}</span>'
        f'{cap_pill}'
        '</div>'
        '<dl class="side-meta">'
        f'<dt>Revision</dt><dd class="mono">{_esc(side_data["revision"])}</dd>'
        f'<dt>Local edits</dt><dd>{_esc(edits)}</dd>'
        f'<dt>Dimensions</dt><dd>{dims_html}</dd>'
        f'{crop_row}'
        '</dl>'
        f'{_render_preview(side_data["preview"], side_data["media_exists"])}'
        f'{media_block}'
        f'{extra_links}'
        '</section>'
    )


def _state_badge(state, prefix=""):
    icons = {"passed": "✓", "failed": "✕", "unverified": "?"}
    labels = {"passed": "Passed", "failed": "Failed", "unverified": "Unverified"}
    text = f"{prefix}{icons[state]} {labels[state]}"
    return f'<span class="badge state-{state}">{_esc(text)}</span>'


def _render_checks(checks):
    if not checks:
        return (
            '<div class="empty-checks">'
            '<span class="badge state-unverified">? Unverified</span> '
            '<span>No checks recorded for this review.</span>'
            '</div>'
        )
    rows = []
    for chk in checks:
        if chk["before_state"] is not None:
            outcome = (
                f'<div class="check-states">'
                f'{_state_badge(chk["before_state"], "Before: ")}'
                '<span class="arrow" aria-hidden="true">→</span>'
                f'{_state_badge(chk["state"], "After: ")}'
                '</div>'
            )
        else:
            outcome = f'<div class="check-states">{_state_badge(chk["state"])}</div>'
        detail = f'<p class="check-detail">{_esc(chk["detail"])}</p>' if chk["detail"] else ""
        rows.append(
            '<li class="check-row">'
            '<div class="check-main">'
            f'<div class="check-title">{_esc(chk["name"])}'
            f' <span class="pill pill-neutral">{_esc(chk["scope"])}</span></div>'
            f'{detail}'
            '</div>'
            f'{outcome}'
            '</li>'
        )
    return f'<ul class="checks-list">{"".join(rows)}</ul>'


def _render_checks_card(data, summary):
    return (
        '<section class="card" aria-label="Checks">'
        f'<h2>Checks ({summary["passed"]} passed, {summary["failed"]} failed, {summary["unverified"]} unverified)</h2>'
        f'{_render_checks(data["checks"])}'
        '</section>'
    )


def _render_static_feedback(review_id, annotations):
    serve_cmd = f'python -m harness compare "{review_id}" --serve'
    if not annotations:
        return (
            '<section id="feedback-section" class="card" aria-label="Saved annotations">'
            '<h2>Annotations &amp; feedback (0)</h2>'
            '<p class="muted" style="margin:0;">No marks saved yet. Originals stay clean. '
            f'To draw or dictate a mark, run <span class="mono">{_esc(serve_cmd)}</span>. '
            'Sharing any saved feedback path with an agent is explicit.</p>'
            '</section>'
        )
    rows = []
    for ann in annotations:
        b = ann.get("bounds") or {}
        ms = ann.get("media_size") or {}
        coords = (
            f"x={b.get('x', 0):g}, y={b.get('y', 0):g} "
            f"({b.get('width', 0):g}×{b.get('height', 0):g} px) "
            f"of {ms.get('width', '?')}×{ms.get('height', '?')} px"
        )
        comment = _esc(ann.get("comment") or "")
        comment_html = f'<p class="mark-comment">{comment}</p>' if comment else '<p class="muted mark-comment">(No comment)</p>'
        src = ann.get("comment_source", "none")
        src_badge = f' <span class="pill pill-neutral">{_esc(src)}</span>' if src != "none" else ""
        fb_path = _esc(
            ann.get("bundle_path")
            or ann.get("feedback_path", f"data/reviews/{review_id}/feedback/{ann['id']}.json")
        )
        rows.append(
            f'<li class="mark-card" data-mark-id="{_esc(ann["id"])}">'
            '<div class="mark-card-head">'
            f'<span class="pill pill-info">{_esc(ann["side"].upper())}</span>'
            f'<span class="mono">{_esc(ann["id"])}</span>'
            f'<span class="muted mono">{_esc(coords)}</span>'
            f'{src_badge}'
            '</div>'
            f'{comment_html}'
            f'<div class="mark-path">Local path (share explicitly): <code class="mono">{fb_path}</code></div>'
            '</li>'
        )
    return (
        '<section id="feedback-section" class="card" aria-label="Saved annotations">'
        f'<h2>Annotations &amp; feedback ({len(annotations)})</h2>'
        '<p class="muted" style="margin:0 0 10px;">Saved locally only — originals stay clean. '
        'Nothing is sent automatically; paste a feedback path into your agent chat to share it. '
        f'To add marks, run <span class="mono">{_esc(serve_cmd)}</span>.</p>'
        f'<ul class="marks-list">{"".join(rows)}</ul>'
        '</section>'
    )


def _render_annotation_panel(review_id, server_ctx):
    if server_ctx is not None:
        dictate_hint = "Local Windows dictation via loopback server (no audio leaves your machine)."
    else:
        dictate_hint = "Offline mode: drawing downloads JSON to import via CLI. Run with --serve for direct save and dictation."
    return (
        '<div id="annotation-panel" class="card annotation-panel" data-pen-active="false" data-active-mark="">'
        '<div class="controls-row">'
        '<button type="button" id="btn-pen" class="ctrl-btn" aria-pressed="false">Draw mark (Pen)</button>'
        '<div class="swatch-group" role="group" aria-label="Pen color">'
        '<button type="button" class="swatch-btn" data-color="#ff3b30" style="background:#ff3b30;" aria-label="Red" aria-pressed="true"></button>'
        '<button type="button" class="swatch-btn" data-color="#ffb000" style="background:#ffb000;" aria-label="Amber" aria-pressed="false"></button>'
        '<button type="button" class="swatch-btn" data-color="#00b4d8" style="background:#00b4d8;" aria-label="Cyan" aria-pressed="false"></button>'
        '</div>'
        '<label class="inline-field" for="pen-width">Width '
        '<select id="pen-width">'
        '<option value="2">2 px</option>'
        '<option value="4" selected>4 px</option>'
        '<option value="7">7 px</option>'
        '</select>'
        '</label>'
        '<button type="button" id="btn-pen-undo" class="ctrl-btn" disabled>Undo</button>'
        '<button type="button" id="btn-pen-clear" class="ctrl-btn" disabled>Clear draft</button>'
        '<button type="button" id="btn-toggle-marks" class="ctrl-btn" aria-pressed="false">Hide marks (Clean original)</button>'
        '</div>'
        '<div class="ann-compose">'
        '<div class="ann-meta-row">'
        '<span id="ann-draft-info" class="muted mono">Enable Pen (P) and draw directly on the media.</span>'
        '</div>'
        '<div class="ann-input-row">'
        '<textarea id="ann-comment" rows="2" maxlength="4000" placeholder="Optional comment (typed or dictated)..."></textarea>'
        '<div class="ann-actions">'
        '<button type="button" id="btn-dictate" class="ctrl-btn" aria-pressed="false">Dictate comment</button>'
        '<button type="button" id="btn-save-mark" class="ctrl-btn ctrl-btn-primary" disabled>Save mark</button>'
        '</div>'
        '</div>'
        f'<div id="ann-status" class="muted" role="status" aria-live="polite">{_esc(dictate_hint)}</div>'
        '<div id="ann-saved-path-wrap" class="saved-path-box" hidden>'
        '<span class="saved-path-label">Saved local feedback path (share explicitly):</span> '
        '<code id="ann-saved-path" class="mono"></code> '
        '<button type="button" id="btn-copy-saved-path" class="ctrl-btn ctrl-btn-sm">Copy path to share</button>'
        '</div>'
        '<p class="privacy-note">Saved locally only — originals stay clean. Nothing is sent automatically; paste a feedback path into your agent chat to share it.</p>'
        '</div>'
        '</div>'
    )


def _render_interactive_feedback_section():
    return (
        '<section id="feedback-section" class="card" aria-label="Saved annotations and feedback">'
        '<h2>Annotations &amp; feedback (<span id="marks-count">0</span>)</h2>'
        '<p class="muted" style="margin:0 0 10px;">Coordinates are stored relative to the original media size so marks stay aligned after resizing. Sharing is always explicit.</p>'
        '<ul id="annotations-list" class="marks-list"></ul>'
        '<p id="annotations-empty" class="muted" style="margin:0;">No marks saved yet.</p>'
        '</section>'
    )


CSS = """
:root {
  color-scheme: light;
  --bg: #f4f5f7;
  --surface: #ffffff;
  --border: #d4d8df;
  --text: #1b1f24;
  --muted: #59636e;
  --pass-bg: #1a7f37;
  --pass-fg: #ffffff;
  --pass-soft: #dafbe1;
  --fail-bg: #cf222e;
  --fail-fg: #ffffff;
  --fail-soft: #ffebe9;
  --warn-bg: #fff8c5;
  --warn-border: #9a6700;
  --warn-fg: #6a4700;
  --stage-bg: #26292e;
}
* { box-sizing: border-box; }
body {
  margin: 0;
  padding: 20px;
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", system-ui, sans-serif;
  background: var(--bg);
  color: var(--text);
  line-height: 1.45;
}
main { max-width: 1440px; margin: 0 auto; display: flex; flex-direction: column; gap: 16px; }
.evidence-banner {
  background: #e9eef6;
  border: 1px solid #b6c4d9;
  color: #24364d;
  border-radius: 8px;
  padding: 8px 14px;
  font-size: 13px;
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
}
.evidence-banner a { color: #0969da; font-weight: 600; text-decoration: none; }
.evidence-banner a:hover { text-decoration: underline; }
.card {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 18px 20px;
}
.header-top {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  margin-bottom: 14px;
}
h1 { margin: 0; font-size: 22px; line-height: 1.25; }
h2 { margin: 0 0 12px; font-size: 16px; }
.overall {
  display: inline-flex;
  align-items: center;
  padding: 6px 12px;
  border-radius: 999px;
  font-weight: 700;
  font-size: 13px;
  letter-spacing: 0.03em;
}
.status-passed { background: var(--pass-bg); color: var(--pass-fg); }
.status-failed { background: var(--fail-bg); color: var(--fail-fg); }
.status-missing-media { background: var(--fail-soft); color: var(--fail-bg); border: 2px dashed var(--fail-bg); }
.status-attention { background: var(--warn-bg); color: var(--warn-fg); border: 2px dashed var(--warn-border); }
.meta-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
  gap: 12px;
  margin: 0;
}
.meta-item {
  border: 1px solid #e4e7ec;
  border-radius: 8px;
  padding: 10px 12px;
  background: #fafbfc;
}
.meta-item dt { font-size: 11px; text-transform: uppercase; letter-spacing: 0.05em; color: var(--muted); margin-bottom: 4px; }
.meta-item dd { margin: 0; font-size: 14px; white-space: pre-wrap; word-break: break-word; }
.revision-strip {
  margin-top: 12px;
  padding: 8px 12px;
  border: 1px solid #e4e7ec;
  border-radius: 8px;
  background: #fafbfc;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 12px;
  font-size: 13px;
}
.revision-label {
  font-size: 11px;
  text-transform: uppercase;
  letter-spacing: 0.05em;
  color: var(--muted);
  font-weight: 700;
}
.revision-chain { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
.rev-item { padding: 2px 8px; border-radius: 6px; border: 1px solid #d0d7de; background: #fff; }
.rev-current { background: #1b1f24; color: #fff; border-color: #1b1f24; font-weight: 600; }
.rev-link { color: #0969da; text-decoration: none; font-weight: 600; }
.rev-link:hover { text-decoration: underline; }
.rev-missing { border-style: dashed; border-color: var(--warn-border); background: var(--warn-bg); color: var(--warn-fg); }
.mono { font-family: ui-monospace, SFMono-Regular, Consolas, monospace; font-size: 12.5px; }
.muted { color: var(--muted); font-size: 12.5px; }
.scale-bar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  margin-bottom: 12px;
}
.scale-toggle {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-size: 13px;
  cursor: pointer;
  background: #eef1f5;
  border: 1px solid var(--border);
  border-radius: 6px;
  padding: 5px 10px;
}
#scale-native { position: absolute; opacity: 0; pointer-events: none; }
#scale-native:checked ~ .scale-bar .scale-toggle {
  background: #1b1f24;
  color: #ffffff;
  border-color: #1b1f24;
}
.compare-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 16px;
  align-items: stretch;
}
.compare-grid.single { grid-template-columns: minmax(0, 1fr); }
@media (max-width: 820px) {
  .compare-grid { grid-template-columns: 1fr; }
}
.side {
  background: var(--surface);
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 14px;
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-width: 0;
}
.side-missing { border: 2px dashed var(--warn-border); background: #fffdf0; }
.side-mock { border: 2px solid var(--warn-border); }
.side-header {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
}
.side-tag { font-weight: 700; font-size: 13px; letter-spacing: 0.04em; }
.side-meta {
  display: grid;
  grid-template-columns: max-content 1fr;
  gap: 4px 12px;
  margin: 0;
  font-size: 13px;
}
.side-meta dt { color: var(--muted); }
.side-meta dd { margin: 0; word-break: break-word; white-space: pre-wrap; }
.pill {
  display: inline-block;
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 11.5px;
  font-weight: 600;
  line-height: 1.5;
}
.inline-pill { margin-left: 6px; vertical-align: middle; }
.pill-neutral { background: #eef1f5; color: #3d444d; border: 1px solid #d0d7de; }
.pill-info { background: #ddf4ff; color: #0969da; border: 1px solid #b6e3ff; }
.pill-passed { background: var(--pass-bg); color: var(--pass-fg); }
.pill-failed { background: var(--fail-bg); color: var(--fail-fg); }
.pill-warn { background: var(--warn-bg); color: var(--warn-fg); border: 1px dashed var(--warn-border); }
.capture-mock {
  background: repeating-linear-gradient(
    -45deg,
    #fff8c5,
    #fff8c5 8px,
    #ffe8a3 8px,
    #ffe8a3 16px
  );
  color: var(--warn-fg);
  border: 2px solid var(--warn-border);
  font-weight: 700;
}
.preview-list { display: flex; flex-direction: column; gap: 8px; }
.preview {
  border-radius: 8px;
  padding: 8px 10px;
  font-size: 12.5px;
  word-break: break-word;
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.preview-head { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; word-break: break-all; }
.preview-detail { font-size: 12.5px; color: var(--text); }
.preview-verified { background: var(--pass-soft); border: 1px solid #82c897; }
.preview-verified a { color: #116329; font-weight: 600; }
.preview-expired, .preview-unverified {
  background: var(--warn-bg);
  border: 1px dashed var(--warn-border);
}
.expired-url { text-decoration: line-through; color: var(--warn-fg); font-family: ui-monospace, SFMono-Regular, Consolas, monospace; }
.plain-url { color: var(--warn-fg); font-family: ui-monospace, SFMono-Regular, Consolas, monospace; }
.media-stage {
  background: var(--stage-bg);
  border: 1px solid #1b1f24;
  border-radius: 8px;
  padding: 10px;
  display: flex;
  justify-content: center;
  align-items: center;
  min-height: 180px;
  overflow: hidden;
  position: relative;
}
.media-frame {
  position: relative;
  display: inline-block;
  line-height: 0;
  max-width: 100%;
}
.media-frame img,
.media-frame video {
  display: block;
  width: 100%;
  height: auto;
  image-rendering: auto;
  box-shadow: 0 0 0 1px rgba(255, 255, 255, 0.25);
}
.mark-layer {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  pointer-events: none;
  z-index: 3;
}
.mark-layer[hidden] { display: none; }
.mark-layer .mark-active {
  filter: drop-shadow(0 0 4px rgba(255, 255, 255, 0.95));
}
.pen-canvas {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  z-index: 4;
  cursor: crosshair;
  touch-action: none;
}
.pen-canvas[hidden] { display: none; }
#scale-native:checked ~ .compare-grid .media-stage {
  justify-content: flex-start;
  overflow: auto;
}
#scale-native:checked ~ .compare-grid .media-frame {
  width: auto !important;
  max-width: none !important;
  flex: 0 0 auto;
}
#scale-native:checked ~ .compare-grid .media-frame img,
#scale-native:checked ~ .compare-grid .media-frame video {
  width: auto !important;
  max-width: none !important;
}
.media-links {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: center;
  gap: 8px;
  font-size: 13px;
}
.media-links a, .button-link { color: #0969da; text-decoration: none; font-weight: 600; }
.media-links a:hover, .button-link:hover { text-decoration: underline; }
.full-link { font-size: 13px; display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
.missing-box {
  border-radius: 8px;
  padding: 24px 16px;
  text-align: center;
  color: var(--warn-fg);
  display: flex;
  flex-direction: column;
  justify-content: center;
  flex: 1;
}
.missing-box h3 { margin: 0 0 6px; font-size: 16px; }
.missing-box p { margin: 0; white-space: pre-wrap; word-break: break-word; }
.missing-media {
  border: 2px dashed var(--fail-bg);
  background: var(--fail-soft);
  color: var(--fail-bg);
  border-radius: 8px;
  padding: 24px 16px;
  text-align: center;
  min-height: 180px;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 8px;
}
.missing-media p { margin: 0; word-break: break-word; }
.checks-list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 8px; }
.check-row {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
  padding: 10px 12px;
  border: 1px solid #e4e7ec;
  border-radius: 8px;
  background: #fafbfc;
}
.check-main { flex: 1 1 320px; min-width: 0; }
.check-title { font-weight: 600; font-size: 14px; }
.check-detail { margin: 4px 0 0; font-size: 13px; color: var(--muted); white-space: pre-wrap; word-break: break-word; }
.check-states { display: flex; align-items: center; flex-wrap: wrap; gap: 6px; }
.arrow { color: var(--muted); font-weight: 700; }
.badge {
  display: inline-block;
  padding: 3px 10px;
  border-radius: 999px;
  font-size: 12px;
  font-weight: 700;
}
.state-passed { background: var(--pass-bg); color: var(--pass-fg); }
.state-failed { background: var(--fail-bg); color: var(--fail-fg); }
.state-unverified { background: var(--warn-bg); color: var(--warn-fg); border: 1.5px dashed var(--warn-border); }
.empty-checks {
  padding: 12px;
  border-radius: 8px;
  border: 1.5px dashed var(--warn-border);
  background: var(--warn-bg);
  color: var(--warn-fg);
  font-size: 13.5px;
}
.annotation-panel {
  display: flex;
  flex-direction: column;
  gap: 10px;
  margin-top: 16px;
}
.controls-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}
.ctrl-btn {
  appearance: none;
  border: 1px solid var(--border);
  background: #f6f8fa;
  color: var(--text);
  border-radius: 6px;
  padding: 6px 12px;
  font-size: 13px;
  font-weight: 600;
  cursor: pointer;
  line-height: 1.3;
}
.ctrl-btn:hover:not(:disabled) { background: #eaeef2; }
.ctrl-btn:disabled { opacity: 0.5; cursor: not-allowed; }
.ctrl-btn:focus-visible { outline: 2px solid #0969da; outline-offset: 1px; }
.ctrl-btn-primary {
  background: #1b1f24;
  color: #ffffff;
  border-color: #1b1f24;
}
.ctrl-btn-primary:hover:not(:disabled) { background: #32383f; }
.ctrl-btn[aria-pressed="true"] {
  background: #0969da;
  color: #ffffff;
  border-color: #0969da;
}
.ctrl-btn-sm { padding: 3px 8px; font-size: 12px; }
.swatch-group { display: inline-flex; align-items: center; gap: 5px; }
.swatch-btn {
  width: 22px;
  height: 22px;
  border-radius: 999px;
  border: 2px solid transparent;
  cursor: pointer;
  padding: 0;
}
.swatch-btn[aria-pressed="true"] {
  border-color: #1b1f24;
  box-shadow: 0 0 0 2px #fff inset;
}
.inline-field { display: inline-flex; align-items: center; gap: 6px; font-size: 12.5px; color: var(--muted); }
.inline-field select {
  border: 1px solid var(--border);
  border-radius: 6px;
  padding: 4px 6px;
  font-size: 12.5px;
  background: #fff;
  color: var(--text);
}
.ann-compose { display: flex; flex-direction: column; gap: 8px; }
.ann-input-row { display: flex; flex-wrap: wrap; gap: 8px; align-items: stretch; }
.ann-input-row textarea {
  flex: 1 1 340px;
  min-height: 46px;
  border: 1px solid var(--border);
  border-radius: 6px;
  padding: 8px 10px;
  font: inherit;
  font-size: 13px;
  resize: vertical;
}
.ann-actions { display: flex; flex-direction: column; gap: 6px; justify-content: center; }
.saved-path-box {
  padding: 8px 10px;
  border-radius: 6px;
  border: 1px solid #82c897;
  background: var(--pass-soft);
  font-size: 12.5px;
  word-break: break-all;
}
.saved-path-box[hidden] { display: none; }
.saved-path-label { font-weight: 600; color: #116329; }
.privacy-note { margin: 0; font-size: 12px; color: var(--muted); }
.marks-list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 8px; }
.mark-card {
  border: 1px solid #e4e7ec;
  border-radius: 8px;
  padding: 10px 12px;
  background: #fafbfc;
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.mark-card.mark-card-active {
  border: 2px solid #0969da;
  background: #f0f7ff;
}
.mark-card-head { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 10px; font-size: 12.5px; }
.mark-comment { margin: 0; font-size: 13.5px; white-space: pre-wrap; word-break: break-word; }
.mark-path { font-size: 12px; color: var(--muted); word-break: break-all; display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
.mark-actions { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
.mark-actions a { color: #0969da; font-size: 12.5px; font-weight: 600; text-decoration: none; }
.mark-actions a:hover { text-decoration: underline; }
"""

MOTION_CSS = """
.pill-realtime {
  background: #e6f4ea;
  color: #137333;
  border: 1px solid #82c897;
  font-weight: 700;
}
.pill-simulated {
  background: #f3e8ff;
  color: #6b21a8;
  border: 1.5px dashed #7e22ce;
  font-weight: 700;
}
.motion-controls {
  display: flex;
  flex-direction: column;
  gap: 12px;
  margin-bottom: 16px;
}
.controls-readout {
  margin-left: auto;
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 12px;
  font-size: 13px;
}
.scrubber-wrap {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
#scrubber {
  width: 100%;
  margin: 0;
  cursor: pointer;
  accent-color: #0969da;
}
.alignment-map {
  display: flex;
  flex-direction: column;
  gap: 6px;
  padding: 10px 12px;
  border: 1px solid #e4e7ec;
  border-radius: 8px;
  background: #fafbfc;
}
.map-row {
  display: grid;
  grid-template-columns: 64px 1fr;
  align-items: center;
  gap: 10px;
}
.map-label {
  font-size: 11px;
  font-weight: 700;
  text-transform: uppercase;
  letter-spacing: 0.04em;
  color: var(--muted);
}
.map-track {
  position: relative;
  height: 18px;
  background: #e9ecef;
  border-radius: 4px;
  overflow: visible;
}
.map-bar {
  position: absolute;
  top: 3px;
  height: 12px;
  border-radius: 3px;
  background: #0969da;
  opacity: 0.85;
}
.map-bar-before { background: #cf222e; }
.map-bar-after { background: #1a7f37; }
.map-bar-lead {
  position: absolute;
  top: 0;
  bottom: 0;
  left: 0;
  background: rgba(255, 255, 255, 0.38);
  border-right: 1px solid rgba(255, 255, 255, 0.85);
}
.map-trigger {
  position: absolute;
  top: -3px;
  bottom: -3px;
  width: 2px;
  background: #1b1f24;
  z-index: 2;
  pointer-events: none;
}
.map-playhead {
  position: absolute;
  top: -4px;
  bottom: -4px;
  width: 2px;
  background: #0969da;
  z-index: 3;
  pointer-events: none;
}
.map-mark-pin {
  position: absolute;
  top: -5px;
  width: 8px;
  height: 8px;
  margin-left: -4px;
  border-radius: 999px;
  background: #ff3b30;
  border: 1.5px solid #fff;
  box-shadow: 0 0 0 1px #1b1f24;
  z-index: 4;
  cursor: pointer;
  padding: 0;
}
.map-legend {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 8px;
  font-size: 11.5px;
  color: var(--muted);
}
.media-stage-motion.side-ended {
  box-shadow: inset 0 0 0 2px #9a6700;
}
.stage-status {
  position: absolute;
  top: 10px;
  right: 10px;
  padding: 4px 10px;
  border-radius: 999px;
  font-size: 11.5px;
  font-weight: 700;
  letter-spacing: 0.03em;
  background: rgba(255, 248, 197, 0.96);
  color: #6a4700;
  border: 1.5px solid #9a6700;
  pointer-events: none;
  z-index: 5;
}
.stage-status[hidden] { display: none; }
.telemetry {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px 14px;
  padding: 8px 10px;
  border-radius: 8px;
  border: 1px solid #e4e7ec;
  background: #fafbfc;
  font-size: 12.5px;
}
.telemetry-item { display: inline-flex; align-items: baseline; gap: 5px; }
.telemetry-label { color: var(--muted); font-size: 11.5px; }
.side-live-badge {
  display: inline-block;
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.03em;
  background: #eef1f5;
  color: #3d444d;
  border: 1px solid #d0d7de;
}
.side-live-badge.live-waiting {
  background: #eef1f5;
  color: #59636e;
  border: 1px dashed #8c959f;
}
.side-live-badge.live-lead {
  background: #ddf4ff;
  color: #0969da;
  border: 1px solid #b6e3ff;
}
.side-live-badge.live-trigger {
  background: #1b1f24;
  color: #ffffff;
  border-color: #1b1f24;
}
.side-live-badge.live-active {
  background: var(--pass-soft);
  color: #116329;
  border: 1px solid #82c897;
}
.side-live-badge.live-ended {
  background: var(--warn-bg);
  color: var(--warn-fg);
  border: 1.5px dashed var(--warn-border);
}
.missing-frames-list {
  margin: 4px 0 0;
  padding: 0;
  list-style: none;
  font-size: 12px;
  word-break: break-all;
}
.shortcuts-note {
  font-size: 11.5px;
  color: var(--muted);
}
"""

INDEX_CSS = """
.index-list { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 10px; }
.index-row {
  border: 1px solid var(--border);
  border-radius: 10px;
  background: var(--surface);
  padding: 14px 16px;
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  align-items: center;
  gap: 12px;
}
.index-main { flex: 1 1 360px; min-width: 0; display: flex; flex-direction: column; gap: 4px; }
.index-title { font-size: 16px; font-weight: 700; display: flex; flex-wrap: wrap; align-items: center; gap: 8px; }
.index-meta { font-size: 12.5px; color: var(--muted); display: flex; flex-wrap: wrap; align-items: center; gap: 6px 12px; }
.index-actions { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; }
.reopen-link {
  display: inline-block;
  padding: 6px 12px;
  border-radius: 6px;
  background: #1b1f24;
  color: #ffffff;
  text-decoration: none;
  font-size: 13px;
  font-weight: 600;
}
.reopen-link:hover { background: #32383f; }
"""

VIEWER_JS = r"""(function () {
  "use strict";
  const dataEl = document.getElementById("motion-data");
  if (!dataEl) return;
  const cfg = JSON.parse(dataEl.textContent);
  const isMotion = cfg.mode === "motion";
  const isServer = Boolean(cfg.server && cfg.server.token);
  const SVG_NS = "http://www.w3.org/2000/svg";

  const controls = document.getElementById("motion-controls");
  const btnPlay = document.getElementById("btn-play");
  const btnReplay = document.getElementById("btn-replay");
  const btnTrigger = document.getElementById("btn-trigger");
  const btnBack = document.getElementById("btn-step-back");
  const btnFwd = document.getElementById("btn-step-fwd");
  const btnSpeed = document.getElementById("btn-speed");
  const scrubber = document.getElementById("scrubber");
  const sharedRelEl = document.getElementById("shared-rel-time");
  const playheads = Array.from(document.querySelectorAll(".map-playhead"));

  const annPanel = document.getElementById("annotation-panel");
  const btnPen = document.getElementById("btn-pen");
  const btnUndo = document.getElementById("btn-pen-undo");
  const btnClear = document.getElementById("btn-pen-clear");
  const btnToggleMarks = document.getElementById("btn-toggle-marks");
  const penWidthSel = document.getElementById("pen-width");
  const swatchBtns = Array.from(document.querySelectorAll(".swatch-btn"));
  const annComment = document.getElementById("ann-comment");
  const btnDictate = document.getElementById("btn-dictate");
  const btnSave = document.getElementById("btn-save-mark");
  const annDraftInfo = document.getElementById("ann-draft-info");
  const annStatus = document.getElementById("ann-status");
  const savedPathWrap = document.getElementById("ann-saved-path-wrap");
  const savedPathEl = document.getElementById("ann-saved-path");
  const btnCopySaved = document.getElementById("btn-copy-saved-path");
  const marksListEl = document.getElementById("annotations-list");
  const marksCountEl = document.getElementById("marks-count");
  const marksEmptyEl = document.getElementById("annotations-empty");

  const minRel = isMotion ? cfg.min_rel_ms : 0;
  const maxRel = isMotion ? cfg.max_rel_ms : 1;
  const span = Math.max(1, maxRel - minRel);

  const rawStops = [minRel, 0, maxRel];
  const sideMap = {};
  const sides = cfg.sides.map((s) => {
    const card = document.querySelector('[data-side="' + s.side + '"]');
    const media = document.getElementById("media-" + s.side);
    const stage = card ? card.querySelector(".media-stage") : null;
    const overlay = card ? card.querySelector(".stage-status") : null;
    const badge = card ? card.querySelector(".side-live-badge") : null;
    const origEl = card ? card.querySelector(".orig-time") : null;
    const relEl = card ? card.querySelector(".rel-time") : null;
    const frameEl = card ? card.querySelector(".frame-info") : null;
    const openLink = card ? card.querySelector(".open-media-link") : null;
    const markSvg = document.getElementById("marks-" + s.side);
    const penCanvas = document.getElementById("pen-" + s.side);
    if (isMotion && s.playable) {
      for (const t of s.times_ms) {
        const rel = t - s.trigger_ms;
        if (rel >= minRel - 0.05 && rel <= maxRel + 0.05) rawStops.push(rel);
      }
      rawStops.push(s.start_ms - s.trigger_ms);
      rawStops.push(s.end_ms - s.trigger_ms);
    }
    const obj = Object.assign({}, s, {
      card,
      media,
      stage,
      overlay,
      badge,
      origEl,
      relEl,
      frameEl,
      openLink,
      markSvg,
      penCanvas,
      lastFrameIdx: -1,
      lastTargetSec: null,
      currentOrigMs: isMotion ? s.trigger_ms : null,
      currentRelMs: isMotion ? 0 : null,
      currentFrameIdx: 0,
      preloaded: [],
    });
    if (isMotion && obj.playable && obj.kind === "frames") {
      obj.preloaded = obj.frame_urls.map((url) => {
        const img = new Image();
        img.src = url;
        return img;
      });
    }
    sideMap[s.side] = obj;
    return obj;
  });

  rawStops.sort((a, b) => a - b);
  const stops = [];
  for (const val of rawStops) {
    const clamped = Math.max(minRel, Math.min(maxRel, val));
    if (!stops.length || clamped - stops[stops.length - 1] > 1.0) {
      stops.push(clamped);
    }
  }

  const state = {
    relMs: minRel,
    playing: false,
    rate: 1,
    rafId: null,
    playStartWall: 0,
    playStartRel: minRel,
    annotations: Array.isArray(cfg.annotations) ? cfg.annotations.slice() : [],
    marksVisible: true,
    activeMarkId: "",
    penActive: false,
    penColor: "#ff3b30",
    penWidth: penWidthSel ? Number(penWidthSel.value) || 4 : 4,
    commentSource: "none",
    draft: {
      side: null,
      sourceMs: null,
      relMs: null,
      frameIndex: null,
      media: null,
      mediaSize: null,
      strokes: [],
    },
    drawing: false,
    currentStroke: null,
    recording: false,
    recorder: null,
    recChunks: [],
    recStream: null,
  };

  function fmtSec(ms, signed) {
    const sec = ms / 1000;
    const text = sec.toFixed(3) + " s";
    if (signed && sec > 0) return "+" + text;
    return text;
  }

  function frameIndexAt(timesMs, targetMs) {
    if (!timesMs.length) return 0;
    let lo = 0;
    let hi = timesMs.length - 1;
    let ans = 0;
    while (lo <= hi) {
      const mid = (lo + hi) >> 1;
      if (timesMs[mid] <= targetMs + 0.05) {
        ans = mid;
        lo = mid + 1;
      } else {
        hi = mid - 1;
      }
    }
    return ans;
  }

  function seekTimeForFrame(side, idx) {
    const t0 = side.times_ms[idx];
    const t1 = idx + 1 < side.times_ms.length ? side.times_ms[idx + 1] : side.end_ms;
    const inset = Math.min(Math.max(0, (t1 - t0) * 0.25), 4);
    const maxAllowed = Math.max(side.start_ms, side.end_ms - 0.5);
    return Math.min(t0 + inset, maxAllowed) / 1000;
  }

  function setBadge(el, cls, text) {
    if (!el) return;
    el.className = "side-live-badge " + cls;
    el.textContent = text;
  }

  function setStatus(text) {
    if (annStatus) annStatus.textContent = text;
  }

  function copyText(text) {
    if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
      navigator.clipboard.writeText(text).then(
        () => setStatus("Copied feedback path — paste it into your agent chat to share explicitly."),
        () => fallbackCopy(text)
      );
    } else {
      fallbackCopy(text);
    }
  }

  function fallbackCopy(text) {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.setAttribute("readonly", "");
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    try {
      document.execCommand("copy");
      setStatus("Copied feedback path — paste it into your agent chat to share explicitly.");
    } catch (_) {
      setStatus("Select and copy the path manually: " + text);
    }
    document.body.removeChild(ta);
  }

  function getSideDims(sideObj) {
    if (sideObj && sideObj.dimensions && sideObj.dimensions.length === 2) {
      return { width: sideObj.dimensions[0], height: sideObj.dimensions[1] };
    }
    if (sideObj && sideObj.media) {
      const w = sideObj.media.videoWidth || sideObj.media.naturalWidth;
      const h = sideObj.media.videoHeight || sideObj.media.naturalHeight;
      if (w > 0 && h > 0) return { width: w, height: h };
    }
    return null;
  }

  function markVisibleOnSide(ann, sideObj) {
    if (!state.marksVisible || ann.side !== sideObj.side) return false;
    if (state.activeMarkId && ann.id === state.activeMarkId) return true;
    if (!isMotion) return true;
    if (ann.source_ms === null || ann.source_ms === undefined) return true;
    const tol = Math.max(sideObj.frame_step_ms ? sideObj.frame_step_ms * 0.65 : 25, 25);
    if (sideObj.currentOrigMs !== null && Math.abs(ann.source_ms - sideObj.currentOrigMs) <= tol) {
      return true;
    }
    if (ann.frame_index !== null && ann.frame_index === sideObj.currentFrameIdx) {
      return true;
    }
    return false;
  }

  function renderMarksForSide(sideObj) {
    const svg = sideObj.markSvg;
    if (!svg) return;
    while (svg.firstChild) svg.removeChild(svg.firstChild);
    if (!state.marksVisible) {
      svg.hidden = true;
      return;
    }
    svg.hidden = false;
    const dims = getSideDims(sideObj);
    if (dims) {
      svg.setAttribute("viewBox", "0 0 " + dims.width + " " + dims.height);
      svg.setAttribute("preserveAspectRatio", "none");
    }
    for (const ann of state.annotations) {
      if (!markVisibleOnSide(ann, sideObj)) continue;
      const ms = ann.media_size || dims || { width: 1, height: 1 };
      const targetW = dims ? dims.width : ms.width;
      const targetH = dims ? dims.height : ms.height;
      const isActive = state.activeMarkId === ann.id;
      for (const stroke of ann.strokes || []) {
        const pts = stroke.points || [];
        if (!pts.length) continue;
        const color = stroke.color || "#ff3b30";
        const widthPx = Number(stroke.width_px) || 3;
        if (pts.length === 1) {
          const cx = pts[0].nx !== undefined ? pts[0].nx * targetW : pts[0].x;
          const cy = pts[0].ny !== undefined ? pts[0].ny * targetH : pts[0].y;
          const c = document.createElementNS(SVG_NS, "circle");
          c.setAttribute("data-mark-id", ann.id);
          c.setAttribute("cx", cx.toFixed(2));
          c.setAttribute("cy", cy.toFixed(2));
          c.setAttribute("r", (widthPx * 1.5).toFixed(2));
          c.setAttribute("fill", color);
          if (isActive) c.setAttribute("class", "mark-active");
          svg.appendChild(c);
        } else {
          const coords = pts.map((p) => {
            const px = p.nx !== undefined ? p.nx * targetW : p.x;
            const py = p.ny !== undefined ? p.ny * targetH : p.y;
            return px.toFixed(2) + "," + py.toFixed(2);
          }).join(" ");
          const pl = document.createElementNS(SVG_NS, "polyline");
          pl.setAttribute("data-mark-id", ann.id);
          pl.setAttribute("points", coords);
          pl.setAttribute("fill", "none");
          pl.setAttribute("stroke", color);
          pl.setAttribute("stroke-width", widthPx.toFixed(2));
          pl.setAttribute("stroke-linecap", "round");
          pl.setAttribute("stroke-linejoin", "round");
          pl.setAttribute("vector-effect", "non-scaling-stroke");
          if (isActive) pl.setAttribute("class", "mark-active");
          svg.appendChild(pl);
        }
      }
    }
  }

  function renderAllMarks() {
    for (const s of sides) {
      renderMarksForSide(s);
    }
  }

  function renderTimelinePins() {
    if (!isMotion) return;
    for (const old of Array.from(document.querySelectorAll(".map-mark-pin"))) {
      old.remove();
    }
    for (const ann of state.annotations) {
      if (ann.rel_ms === null || ann.rel_ms === undefined) continue;
      const track = document.querySelector('.map-track[data-track-side="' + ann.side + '"]');
      if (!track) continue;
      const pct = Math.max(0, Math.min(100, ((ann.rel_ms - minRel) / span) * 100));
      const pin = document.createElement("button");
      pin.type = "button";
      pin.className = "map-mark-pin";
      pin.style.left = pct.toFixed(4) + "%";
      pin.title = ann.id + " (" + ann.side + " at " + fmtSec(ann.rel_ms, true) + ")";
      pin.setAttribute("aria-label", "Jump to mark " + ann.id);
      pin.addEventListener("click", () => jumpToMark(ann));
      track.appendChild(pin);
    }
  }

  function markHash(ann) {
    if (ann.rel_ms !== null && ann.rel_ms !== undefined) {
      return "#t=" + Number(ann.rel_ms.toFixed(1)) + "&mark=" + encodeURIComponent(ann.id);
    }
    return "#mark=" + encodeURIComponent(ann.id);
  }

  function jumpToMark(ann) {
    pause(true);
    state.marksVisible = true;
    state.activeMarkId = ann.id;
    if (annPanel) annPanel.setAttribute("data-active-mark", ann.id);
    if (btnToggleMarks) {
      btnToggleMarks.setAttribute("aria-pressed", "false");
      btnToggleMarks.textContent = "Hide marks (Clean original)";
    }
    if (isMotion && ann.rel_ms !== null && ann.rel_ms !== undefined) {
      renderAt(ann.rel_ms, { forceSeek: true });
    } else {
      renderAllMarks();
    }
    renderAnnotationsList();
  }

  function renderAnnotationsList() {
    if (!marksListEl) return;
    while (marksListEl.firstChild) marksListEl.removeChild(marksListEl.firstChild);
    if (marksCountEl) marksCountEl.textContent = String(state.annotations.length);
    if (marksEmptyEl) marksEmptyEl.hidden = state.annotations.length > 0;

    for (const ann of state.annotations) {
      const li = document.createElement("li");
      li.className = "mark-card" + (state.activeMarkId === ann.id ? " mark-card-active" : "");
      li.setAttribute("data-mark-id", ann.id);

      const head = document.createElement("div");
      head.className = "mark-card-head";

      const sidePill = document.createElement("span");
      sidePill.className = "pill pill-info";
      sidePill.textContent = ann.side.toUpperCase();
      head.appendChild(sidePill);

      const idSpan = document.createElement("span");
      idSpan.className = "mono";
      idSpan.textContent = ann.id;
      head.appendChild(idSpan);

      if (isMotion && ann.source_ms !== null && ann.source_ms !== undefined) {
        const tSpan = document.createElement("span");
        tSpan.className = "muted mono";
        const frameTxt = ann.frame_index !== null && ann.frame_index !== undefined ? " · frame " + (ann.frame_index + 1) : "";
        tSpan.textContent = fmtSec(ann.source_ms, false) + " (" + fmtSec(ann.rel_ms || 0, true) + " vs trigger" + frameTxt + ")";
        head.appendChild(tSpan);
      }

      const b = ann.bounds || {};
      const ms = ann.media_size || {};
      const cSpan = document.createElement("span");
      cSpan.className = "muted mono";
      cSpan.textContent = "x=" + b.x + ", y=" + b.y + " (" + b.width + "×" + b.height + " px) of " + ms.width + "×" + ms.height + " px";
      head.appendChild(cSpan);

      if (ann.comment_source && ann.comment_source !== "none") {
        const srcPill = document.createElement("span");
        srcPill.className = "pill pill-neutral";
        srcPill.textContent = ann.comment_source;
        head.appendChild(srcPill);
      }
      li.appendChild(head);

      const commentP = document.createElement("p");
      commentP.className = ann.comment ? "mark-comment" : "muted mark-comment";
      commentP.textContent = ann.comment || "(No comment)";
      li.appendChild(commentP);

      const actions = document.createElement("div");
      actions.className = "mark-actions";

      const jumpBtn = document.createElement("button");
      jumpBtn.type = "button";
      jumpBtn.className = "ctrl-btn ctrl-btn-sm";
      jumpBtn.textContent = "Jump to mark";
      jumpBtn.addEventListener("click", () => jumpToMark(ann));
      actions.appendChild(jumpBtn);

      const hashLink = document.createElement("a");
      hashLink.href = markHash(ann);
      hashLink.textContent = "Reopen link";
      actions.appendChild(hashLink);

      if (isServer) {
        const delBtn = document.createElement("button");
        delBtn.type = "button";
        delBtn.className = "ctrl-btn ctrl-btn-sm";
        delBtn.textContent = "Delete";
        delBtn.addEventListener("click", () => deleteMark(ann.id));
        actions.appendChild(delBtn);
      }
      li.appendChild(actions);

      const pathDiv = document.createElement("div");
      pathDiv.className = "mark-path";
      const pathLabel = document.createElement("span");
      pathLabel.textContent = "Local feedback path (share explicitly): ";
      pathDiv.appendChild(pathLabel);
      const codeEl = document.createElement("code");
      codeEl.className = "mono";
      const fbPath = ann.bundle_path || ann.feedback_path || ("data/reviews/" + cfg.review_id + "/feedback/" + ann.id + ".json");
      codeEl.textContent = fbPath;
      pathDiv.appendChild(codeEl);

      const copyBtn = document.createElement("button");
      copyBtn.type = "button";
      copyBtn.className = "ctrl-btn ctrl-btn-sm";
      copyBtn.textContent = "Copy path to share";
      copyBtn.addEventListener("click", () => copyText(fbPath));
      pathDiv.appendChild(copyBtn);
      li.appendChild(pathDiv);

      marksListEl.appendChild(li);
    }
  }

  function sizeAndDrawDraft(sideObj) {
    const canvas = sideObj.penCanvas;
    if (!canvas || !sideObj.media) return;
    const rect = sideObj.media.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return;
    const dpr = window.devicePixelRatio || 1;
    const targetW = Math.max(1, Math.round(rect.width * dpr));
    const targetH = Math.max(1, Math.round(rect.height * dpr));
    if (canvas.width !== targetW || canvas.height !== targetH) {
      canvas.width = targetW;
      canvas.height = targetH;
    }
    const ctx = canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, rect.width, rect.height);
    if (state.draft.side !== sideObj.side) return;
    for (const stroke of state.draft.strokes) {
      const pts = stroke.points;
      if (!pts.length) continue;
      ctx.strokeStyle = stroke.color;
      ctx.fillStyle = stroke.color;
      ctx.lineWidth = stroke.width_px;
      ctx.lineCap = "round";
      ctx.lineJoin = "round";
      if (pts.length === 1) {
        ctx.beginPath();
        ctx.arc(pts[0].nx * rect.width, pts[0].ny * rect.height, stroke.width_px * 0.75, 0, Math.PI * 2);
        ctx.fill();
      } else {
        ctx.beginPath();
        ctx.moveTo(pts[0].nx * rect.width, pts[0].ny * rect.height);
        for (let i = 1; i < pts.length; i++) {
          ctx.lineTo(pts[i].nx * rect.width, pts[i].ny * rect.height);
        }
        ctx.stroke();
      }
    }
  }

  function redrawAllDrafts() {
    for (const s of sides) {
      if (s.penCanvas && !s.penCanvas.hidden) sizeAndDrawDraft(s);
    }
  }

  function computeDraftBounds() {
    let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
    for (const st of state.draft.strokes) {
      for (const p of st.points) {
        if (p.x < minX) minX = p.x;
        if (p.x > maxX) maxX = p.x;
        if (p.y < minY) minY = p.y;
        if (p.y > maxY) maxY = p.y;
      }
    }
    if (!Number.isFinite(minX)) return null;
    return {
      x: Math.round(minX),
      y: Math.round(minY),
      w: Math.round(maxX - minX),
      h: Math.round(maxY - minY),
    };
  }

  function updateDraftUI() {
    const hasStrokes = state.draft.strokes.length > 0;
    if (btnUndo) btnUndo.disabled = !hasStrokes;
    if (btnClear) btnClear.disabled = !hasStrokes;
    if (btnSave) btnSave.disabled = !hasStrokes;
    if (!annDraftInfo) return;
    if (!hasStrokes) {
      annDraftInfo.textContent = state.penActive
        ? "Pen active — draw on the media (video stays paused)."
        : "Enable Pen (P) and draw directly on the media.";
      return;
    }
    const b = computeDraftBounds();
    const parts = ["Draft on " + state.draft.side.toUpperCase()];
    if (isMotion && state.draft.sourceMs !== null) {
      parts.push("orig " + fmtSec(state.draft.sourceMs, false));
      parts.push("vs trigger " + fmtSec(state.draft.relMs || 0, true));
    }
    if (b) {
      parts.push("box x=" + b.x + ", y=" + b.y + " (" + b.w + "×" + b.h + " px)");
    }
    parts.push(state.draft.strokes.length + " stroke" + (state.draft.strokes.length === 1 ? "" : "s"));
    annDraftInfo.textContent = parts.join(" · ");
  }

  function clearDraft() {
    state.draft = {
      side: null,
      sourceMs: null,
      relMs: null,
      frameIndex: null,
      media: null,
      mediaSize: null,
      strokes: [],
    };
    state.drawing = false;
    state.currentStroke = null;
    redrawAllDrafts();
    updateDraftUI();
  }

  function setPenMode(active) {
    state.penActive = Boolean(active);
    if (state.penActive && isMotion) {
      pause(false);
    }
    if (annPanel) annPanel.setAttribute("data-pen-active", state.penActive ? "true" : "false");
    if (btnPen) {
      btnPen.setAttribute("aria-pressed", state.penActive ? "true" : "false");
      btnPen.textContent = state.penActive ? "Pen ON (Drawing)" : "Draw mark (Pen)";
    }
    for (const s of sides) {
      if (s.penCanvas) {
        s.penCanvas.hidden = !state.penActive;
        if (state.penActive) sizeAndDrawDraft(s);
      }
    }
    updateDraftUI();
  }

  function eventToMediaPoint(ev, sideObj) {
    const rect = sideObj.media.getBoundingClientRect();
    const dims = getSideDims(sideObj);
    if (!dims || rect.width <= 0 || rect.height <= 0) return null;
    const nx = Math.max(0, Math.min(1, (ev.clientX - rect.left) / rect.width));
    const ny = Math.max(0, Math.min(1, (ev.clientY - rect.top) / rect.height));
    return {
      x: Number((nx * dims.width).toFixed(2)),
      y: Number((ny * dims.height).toFixed(2)),
      nx: Number(nx.toFixed(6)),
      ny: Number(ny.toFixed(6)),
      dims,
    };
  }

  function bindPenCanvas(sideObj) {
    const canvas = sideObj.penCanvas;
    if (!canvas) return;
    canvas.addEventListener("pointerdown", (ev) => {
      if (!state.penActive || ev.button !== 0) return;
      ev.preventDefault();
      if (isMotion && state.playing) pause(false);
      if (state.draft.side && state.draft.side !== sideObj.side && state.draft.strokes.length) {
        setStatus("Finish or clear the draft on " + state.draft.side + " before drawing on " + sideObj.side + ".");
        return;
      }
      const pt = eventToMediaPoint(ev, sideObj);
      if (!pt) return;
      if (!state.draft.side) {
        state.draft.side = sideObj.side;
        state.draft.mediaSize = pt.dims;
        if (isMotion) {
          state.draft.sourceMs = Number(sideObj.currentOrigMs.toFixed(3));
          state.draft.relMs = Number(state.relMs.toFixed(3));
          state.draft.frameIndex = sideObj.currentFrameIdx;
          if (sideObj.kind === "frames" && sideObj.frame_urls) {
            state.draft.media = sideObj.media.getAttribute("src") || "";
          } else {
            state.draft.media = sideObj.media_url || "";
          }
        }
      }
      const stroke = {
        color: state.penColor,
        width_px: state.penWidth,
        points: [{ x: pt.x, y: pt.y, nx: pt.nx, ny: pt.ny }],
      };
      state.draft.strokes.push(stroke);
      state.currentStroke = stroke;
      state.drawing = true;
      try { canvas.setPointerCapture(ev.pointerId); } catch (_) {}
      sizeAndDrawDraft(sideObj);
      updateDraftUI();
    });
    canvas.addEventListener("pointermove", (ev) => {
      if (!state.drawing || !state.currentStroke || state.draft.side !== sideObj.side) return;
      const pt = eventToMediaPoint(ev, sideObj);
      if (!pt) return;
      const pts = state.currentStroke.points;
      const prev = pts[pts.length - 1];
      if (Math.hypot(pt.x - prev.x, pt.y - prev.y) < 0.5) return;
      pts.push({ x: pt.x, y: pt.y, nx: pt.nx, ny: pt.ny });
      sizeAndDrawDraft(sideObj);
    });
    function finishStroke(ev) {
      if (!state.drawing) return;
      state.drawing = false;
      state.currentStroke = null;
      try { canvas.releasePointerCapture(ev.pointerId); } catch (_) {}
      sizeAndDrawDraft(sideObj);
      updateDraftUI();
    }
    canvas.addEventListener("pointerup", finishStroke);
    canvas.addEventListener("pointercancel", finishStroke);
  }

  function showSavedPath(fbPath) {
    if (!savedPathWrap || !savedPathEl) return;
    savedPathEl.textContent = fbPath;
    savedPathWrap.hidden = false;
  }

  async function saveMark() {
    if (!state.draft.side || !state.draft.strokes.length) return;
    const comment = annComment ? annComment.value.trim() : "";
    const commentSource = comment ? (state.commentSource === "dictated" ? "dictated" : "typed") : "none";
    const payload = {
      version: 1,
      review_id: cfg.review_id,
      side: state.draft.side,
      media_size: state.draft.mediaSize,
      strokes: state.draft.strokes,
      comment,
      comment_source: commentSource,
    };
    if (isMotion) {
      payload.source_ms = state.draft.sourceMs;
      payload.rel_ms = state.draft.relMs;
      payload.frame_index = state.draft.frameIndex;
    }

    if (isServer) {
      if (btnSave) btnSave.disabled = true;
      try {
        const resp = await fetch("/api/annotations", {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            "X-Harness-Token": cfg.server.token,
          },
          body: JSON.stringify(payload),
        });
        const body = await resp.json();
        if (!resp.ok) {
          setStatus("Could not save mark: " + (body.error || resp.status));
          updateDraftUI();
          return;
        }
        const saved = body.annotation;
        state.annotations.push(saved);
        state.activeMarkId = saved.id;
        state.marksVisible = true;
        if (annPanel) annPanel.setAttribute("data-active-mark", saved.id);
        if (btnToggleMarks) {
          btnToggleMarks.setAttribute("aria-pressed", "false");
          btnToggleMarks.textContent = "Hide marks (Clean original)";
        }
        if (annComment) annComment.value = "";
        state.commentSource = "none";
        clearDraft();
        renderAllMarks();
        renderTimelinePins();
        renderAnnotationsList();
        showSavedPath(body.bundle_path || body.feedback_path);
        setStatus("Saved mark " + saved.id + " locally. Originals unchanged. Share the path explicitly.");
      } catch (_) {
        setStatus("Failed to reach local review server.");
        updateDraftUI();
      }
      return;
    }

    const now = new Date();
    const pad = (n) => String(n).padStart(2, "0");
    const rand = Math.floor(Math.random() * 0xffffff).toString(16).padStart(6, "0");
    const id = "mark-" + now.getUTCFullYear() + pad(now.getUTCMonth() + 1) + pad(now.getUTCDate()) +
      "-" + pad(now.getUTCHours()) + pad(now.getUTCMinutes()) + pad(now.getUTCSeconds()) + "-" + rand;
    let minX = Infinity, maxX = -Infinity, minY = Infinity, maxY = -Infinity;
    for (const st of payload.strokes) {
      for (const p of st.points) {
        if (p.x < minX) minX = p.x;
        if (p.x > maxX) maxX = p.x;
        if (p.y < minY) minY = p.y;
        if (p.y > maxY) maxY = p.y;
      }
    }
    const ms = payload.media_size || { width: 1, height: 1 };
    const localAnn = Object.assign({}, payload, {
      id,
      created_at: now.toISOString().replace(/\.\d+Z$/, "Z"),
      bounds: {
        x: Number(minX.toFixed(2)),
        y: Number(minY.toFixed(2)),
        width: Number((maxX - minX).toFixed(2)),
        height: Number((maxY - minY).toFixed(2)),
        nx: Number((minX / ms.width).toFixed(6)),
        ny: Number((minY / ms.height).toFixed(6)),
        nw: Number(((maxX - minX) / ms.width).toFixed(6)),
        nh: Number(((maxY - minY) / ms.height).toFixed(6)),
      },
      feedback_path: "data/reviews/" + cfg.review_id + "/feedback/" + id + ".json",
    });
    const blob = new Blob([JSON.stringify(localAnn, null, 2) + "\n"], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = id + ".json";
    document.body.appendChild(a);
    a.click();
    document.body.removeChild(a);
    setTimeout(() => URL.revokeObjectURL(url), 1000);

    state.annotations.push(localAnn);
    state.activeMarkId = localAnn.id;
    state.marksVisible = true;
    if (annPanel) annPanel.setAttribute("data-active-mark", localAnn.id);
    if (annComment) annComment.value = "";
    state.commentSource = "none";
    clearDraft();
    renderAllMarks();
    renderTimelinePins();
    renderAnnotationsList();
    showSavedPath('python -m harness feedback "' + cfg.review_id + '" "' + id + '.json"');
    setStatus("Downloaded " + id + ".json. Import it with the command below to persist inside the review folder.");
  }

  async function deleteMark(annId) {
    if (!isServer) return;
    try {
      const resp = await fetch("/api/annotations/" + encodeURIComponent(annId), {
        method: "DELETE",
        headers: { "X-Harness-Token": cfg.server.token },
      });
      if (!resp.ok) {
        const body = await resp.json();
        setStatus("Could not delete mark: " + (body.error || resp.status));
        return;
      }
      state.annotations = state.annotations.filter((a) => a.id !== annId);
      if (state.activeMarkId === annId) {
        state.activeMarkId = "";
        if (annPanel) annPanel.setAttribute("data-active-mark", "");
      }
      renderAllMarks();
      renderTimelinePins();
      renderAnnotationsList();
      setStatus("Deleted mark " + annId + ".");
    } catch (_) {
      setStatus("Failed to reach local review server.");
    }
  }

  async function toggleDictate() {
    if (!isServer) {
      setStatus("Dictation needs --serve mode (python -m harness compare \"" + cfg.review_id + "\" --serve). You can type or press Win+H.");
      return;
    }
    if (state.recording) {
      if (state.recorder && state.recorder.state !== "inactive") {
        state.recorder.stop();
      }
      return;
    }
    if (!navigator.mediaDevices || typeof navigator.mediaDevices.getUserMedia !== "function" || typeof MediaRecorder === "undefined") {
      setStatus("Microphone recording is unavailable in this browser. Type your comment or press Win+H.");
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const chunks = [];
      const rec = new MediaRecorder(stream);
      state.recStream = stream;
      state.recorder = rec;
      state.recChunks = chunks;
      state.recording = true;
      if (btnDictate) {
        btnDictate.setAttribute("aria-pressed", "true");
        btnDictate.textContent = "Stop dictating";
      }
      setStatus("Recording local voice note… click Stop dictating when finished.");
      rec.ondataavailable = (e) => {
        if (e.data && e.data.size > 0) chunks.push(e.data);
      };
      rec.onstop = async () => {
        state.recording = false;
        if (btnDictate) {
          btnDictate.setAttribute("aria-pressed", "false");
          btnDictate.textContent = "Dictate comment";
        }
        stream.getTracks().forEach((t) => t.stop());
        const blob = new Blob(chunks, { type: rec.mimeType || "audio/webm" });
        setStatus("Transcribing locally with Windows speech recognition…");
        try {
          const resp = await fetch("/api/dictate", {
            method: "POST",
            headers: {
              "Content-Type": blob.type || "audio/webm",
              "X-Harness-Token": cfg.server.token,
            },
            body: blob,
          });
          const body = await resp.json();
          if (body.ok && body.text) {
            if (annComment) {
              annComment.value = annComment.value ? (annComment.value.trim() + " " + body.text) : body.text;
            }
            state.commentSource = "dictated";
            setStatus("Dictated locally — check text before saving.");
          } else {
            setStatus(body.error || "No speech recognized. Type your comment or press Win+H.");
          }
        } catch (_) {
          setStatus("Local dictation request failed.");
        }
      };
      rec.start();
    } catch (_) {
      setStatus("Microphone permission denied or unavailable. Type your comment or press Win+H.");
    }
  }

  function renderSide(side, relMs, forceSeek) {
    if (!isMotion || !side.playable || !side.media) return;
    const origMs = side.trigger_ms + relMs;
    const nFrames = side.times_ms.length;
    const tol = 0.05;
    let sideState = "active";
    let idx = 0;
    let origText = "";
    let relText = fmtSec(relMs, true);

    if (origMs < side.start_ms - tol) {
      sideState = "waiting";
      idx = 0;
      const waitMs = side.start_ms - origMs;
      origText = fmtSec(side.start_ms, false) + " (starts in +" + fmtSec(waitMs, false) + ")";
      setBadge(side.badge, "live-waiting", "WAITING (LEAD-IN)");
      if (side.overlay) {
        side.overlay.textContent = "WAITING — LEAD-IN";
        side.overlay.hidden = false;
      }
      if (side.stage) side.stage.classList.remove("side-ended");
    } else if (origMs >= side.end_ms - tol) {
      sideState = "ended";
      idx = Math.max(0, nFrames - 1);
      const endedAtRel = side.end_ms - side.trigger_ms;
      origText = fmtSec(side.end_ms, false) + " (ended)";
      relText = fmtSec(relMs, true) + " (ended at " + fmtSec(endedAtRel, true) + ")";
      setBadge(side.badge, "live-ended", "ENDED — HOLDING LAST FRAME");
      if (side.overlay) {
        side.overlay.textContent = "ENDED — LAST FRAME HELD";
        side.overlay.hidden = false;
      }
      if (side.stage) side.stage.classList.add("side-ended");
    } else {
      idx = frameIndexAt(side.times_ms, origMs);
      origText = fmtSec(origMs, false);
      if (Math.abs(relMs) <= Math.max(1, side.frame_step_ms * 0.5)) {
        setBadge(side.badge, "live-trigger", "AT TRIGGER");
      } else if (relMs < -0.5) {
        setBadge(side.badge, "live-lead", "LEAD-IN");
      } else {
        setBadge(side.badge, "live-active", "ACTIVE");
      }
      if (side.overlay) side.overlay.hidden = true;
      if (side.stage) side.stage.classList.remove("side-ended");
    }

    side.currentOrigMs = sideState === "ended" ? side.end_ms : (sideState === "waiting" ? side.start_ms : origMs);
    side.currentRelMs = relMs;
    side.currentFrameIdx = idx;

    if (side.kind === "frames") {
      if (idx !== side.lastFrameIdx || forceSeek) {
        const url = side.frame_urls[idx];
        if (side.media.getAttribute("src") !== url) {
          side.media.setAttribute("src", url);
        }
        if (side.openLink) side.openLink.setAttribute("href", url);
        side.lastFrameIdx = idx;
      }
    } else if (side.kind === "clip") {
      const video = side.media;
      const shouldPlay = state.playing && sideState === "active";
      if (!shouldPlay) {
        if (!video.paused) video.pause();
        const targetSec = seekTimeForFrame(side, idx);
        side.lastTargetSec = targetSec;
        if (video.readyState >= 1 && (idx !== side.lastFrameIdx || forceSeek)) {
          if (Math.abs(video.currentTime - targetSec) > 0.0005 || forceSeek) {
            try { video.currentTime = targetSec; } catch (_) {}
          }
          side.lastFrameIdx = idx;
        }
      } else {
        if (video.playbackRate !== state.rate) video.playbackRate = state.rate;
        const targetSec = Math.max(side.start_ms, Math.min(side.end_ms - 0.5, origMs)) / 1000;
        side.lastTargetSec = targetSec;
        if (video.readyState >= 1) {
          const diffMs = Math.abs(video.currentTime * 1000 - origMs);
          if (video.paused) {
            if (diffMs > 25) {
              try { video.currentTime = targetSec; } catch (_) {}
            }
            const p = video.play();
            if (p && typeof p.catch === "function") p.catch(() => {});
          } else if (!video.seeking && diffMs > Math.max(45, side.frame_step_ms * 1.5)) {
            try { video.currentTime = targetSec; } catch (_) {}
          }
        }
        side.lastFrameIdx = idx;
      }
    }

    if (side.origEl) side.origEl.textContent = origText;
    if (side.relEl) side.relEl.textContent = relText;
    if (side.frameEl) {
      side.frameEl.textContent = nFrames ? "Frame " + (idx + 1) + " / " + nFrames : "No frames";
    }
    if (side.card) {
      side.card.setAttribute("data-side-state", sideState);
      side.card.setAttribute("data-frame-index", String(idx));
      side.card.setAttribute("data-orig-ms", origMs.toFixed(1));
      side.card.setAttribute("data-rel-ms", relMs.toFixed(1));
    }
    renderMarksForSide(side);
  }

  function renderAt(relMs, opts) {
    if (!isMotion) return;
    const forceSeek = Boolean(opts && opts.forceSeek);
    state.relMs = Math.max(minRel, Math.min(maxRel, relMs));
    if (controls) {
      controls.setAttribute("data-rel-ms", state.relMs.toFixed(1));
      controls.setAttribute("data-playing", state.playing ? "true" : "false");
      controls.setAttribute("data-rate", String(state.rate));
    }
    if (scrubber) scrubber.value = String(Math.round(state.relMs));
    if (sharedRelEl) sharedRelEl.textContent = fmtSec(state.relMs, true);
    const pct = ((state.relMs - minRel) / span) * 100;
    for (const ph of playheads) {
      ph.style.left = pct.toFixed(4) + "%";
    }
    for (const side of sides) {
      renderSide(side, state.relMs, forceSeek);
    }
  }

  function pause(skipRender) {
    if (!isMotion) return;
    state.playing = false;
    if (state.rafId !== null) {
      cancelAnimationFrame(state.rafId);
      state.rafId = null;
    }
    if (btnPlay) {
      btnPlay.textContent = "Play";
      btnPlay.setAttribute("aria-pressed", "false");
    }
    for (const side of sides) {
      if (side.playable && side.kind === "clip" && side.media && !side.media.paused) {
        side.media.pause();
      }
    }
    if (!skipRender) {
      renderAt(state.relMs, { forceSeek: true });
    }
  }

  function tick(now) {
    if (!state.playing) return;
    const elapsed = (now - state.playStartWall) * state.rate;
    const nextRel = state.playStartRel + elapsed;
    if (nextRel >= maxRel) {
      state.playing = false;
      state.rafId = null;
      if (btnPlay) {
        btnPlay.textContent = "Play";
        btnPlay.setAttribute("aria-pressed", "false");
      }
      renderAt(maxRel, { forceSeek: true });
      return;
    }
    renderAt(nextRel, { forceSeek: false });
    state.rafId = requestAnimationFrame(tick);
  }

  function play() {
    if (!isMotion) return;
    if (state.penActive) setPenMode(false);
    if (state.relMs >= maxRel - 0.5) {
      state.relMs = minRel;
    }
    state.playing = true;
    state.playStartWall = performance.now();
    state.playStartRel = state.relMs;
    if (btnPlay) {
      btnPlay.textContent = "Pause";
      btnPlay.setAttribute("aria-pressed", "true");
    }
    renderAt(state.relMs, { forceSeek: true });
    state.rafId = requestAnimationFrame(tick);
  }

  function replay() {
    if (!isMotion) return;
    if (state.rafId !== null) {
      cancelAnimationFrame(state.rafId);
      state.rafId = null;
    }
    state.playing = false;
    renderAt(minRel, { forceSeek: true });
    play();
  }

  function jumpTrigger() {
    if (!isMotion) return;
    pause(true);
    renderAt(Math.max(minRel, Math.min(maxRel, 0)), { forceSeek: true });
  }

  function step(dir) {
    if (!isMotion) return;
    pause(true);
    let target = state.relMs;
    if (dir > 0) {
      for (const s of stops) {
        if (s > state.relMs + 0.5) { target = s; break; }
      }
    } else {
      for (let i = stops.length - 1; i >= 0; i--) {
        if (stops[i] < state.relMs - 0.5) { target = stops[i]; break; }
      }
    }
    renderAt(target, { forceSeek: true });
  }

  function toggleSpeed() {
    if (!isMotion) return;
    const newRate = state.rate === 1 ? 0.5 : 1;
    if (state.playing) {
      const now = performance.now();
      state.playStartRel = Math.min(maxRel, state.playStartRel + (now - state.playStartWall) * state.rate);
      state.playStartWall = now;
    }
    state.rate = newRate;
    if (btnSpeed) {
      btnSpeed.textContent = newRate === 0.5 ? "0.5× (Slow)" : "1× Speed";
      btnSpeed.setAttribute("aria-pressed", newRate === 0.5 ? "true" : "false");
    }
    for (const side of sides) {
      if (side.playable && side.kind === "clip" && side.media) {
        side.media.playbackRate = newRate;
      }
    }
    if (controls) controls.setAttribute("data-rate", String(newRate));
  }

  for (const side of sides) {
    if (isMotion && side.playable && side.kind === "clip" && side.media) {
      side.media.addEventListener("loadedmetadata", () => {
        if (!state.playing && side.lastTargetSec !== null) {
          try { side.media.currentTime = side.lastTargetSec; } catch (_) {}
        }
        renderSide(side, state.relMs, !state.playing);
      });
    }
    bindPenCanvas(side);
  }

  if (btnPlay) btnPlay.addEventListener("click", () => (state.playing ? pause() : play()));
  if (btnReplay) btnReplay.addEventListener("click", replay);
  if (btnTrigger) btnTrigger.addEventListener("click", jumpTrigger);
  if (btnBack) btnBack.addEventListener("click", () => step(-1));
  if (btnFwd) btnFwd.addEventListener("click", () => step(1));
  if (btnSpeed) btnSpeed.addEventListener("click", toggleSpeed);
  if (scrubber) {
    scrubber.addEventListener("input", () => {
      const nextRel = Number(scrubber.value);
      pause(true);
      renderAt(nextRel, { forceSeek: true });
    });
  }

  if (btnPen) btnPen.addEventListener("click", () => setPenMode(!state.penActive));
  if (btnUndo) {
    btnUndo.addEventListener("click", () => {
      if (!state.draft.strokes.length) return;
      state.draft.strokes.pop();
      if (!state.draft.strokes.length) {
        clearDraft();
      } else {
        redrawAllDrafts();
        updateDraftUI();
      }
    });
  }
  if (btnClear) btnClear.addEventListener("click", clearDraft);
  if (btnToggleMarks) {
    btnToggleMarks.addEventListener("click", () => {
      state.marksVisible = !state.marksVisible;
      btnToggleMarks.setAttribute("aria-pressed", state.marksVisible ? "false" : "true");
      btnToggleMarks.textContent = state.marksVisible ? "Hide marks (Clean original)" : "Show marks";
      renderAllMarks();
    });
  }
  if (penWidthSel) {
    penWidthSel.addEventListener("change", () => {
      state.penWidth = Number(penWidthSel.value) || 4;
    });
  }
  for (const sw of swatchBtns) {
    sw.addEventListener("click", () => {
      const c = sw.getAttribute("data-color");
      if (!c) return;
      state.penColor = c;
      for (const other of swatchBtns) {
        other.setAttribute("aria-pressed", other === sw ? "true" : "false");
      }
    });
  }
  if (annComment) {
    annComment.addEventListener("input", () => {
      if (state.commentSource !== "dictated") {
        state.commentSource = annComment.value.trim() ? "typed" : "none";
      }
    });
  }
  if (btnDictate) btnDictate.addEventListener("click", toggleDictate);
  if (btnSave) btnSave.addEventListener("click", saveMark);
  if (btnCopySaved && savedPathEl) {
    btnCopySaved.addEventListener("click", () => copyText(savedPathEl.textContent || ""));
  }

  window.addEventListener("resize", () => {
    renderAllMarks();
    redrawAllDrafts();
  });

  function applyHash() {
    const raw = location.hash ? location.hash.slice(1) : "";
    if (!raw) return false;
    const params = new URLSearchParams(raw);
    const markId = params.get("mark");
    const tStr = params.get("t");
    if (markId) {
      const found = state.annotations.find((a) => a.id === markId);
      if (found) {
        state.marksVisible = true;
        state.activeMarkId = found.id;
        if (annPanel) annPanel.setAttribute("data-active-mark", found.id);
        if (isMotion) {
          pause(true);
          const targetRel = tStr !== null && Number.isFinite(Number(tStr)) ? Number(tStr) : found.rel_ms;
          if (targetRel !== null && targetRel !== undefined) {
            renderAt(targetRel, { forceSeek: true });
          } else {
            renderAt(minRel, { forceSeek: true });
          }
        } else {
          renderAllMarks();
        }
        renderAnnotationsList();
        return true;
      }
    }
    if (isMotion && tStr !== null && /^-?\d+(?:\.\d+)?$/.test(tStr)) {
      const t = Number(tStr);
      if (Number.isFinite(t)) {
        pause(true);
        renderAt(t, { forceSeek: true });
        return true;
      }
    }
    return false;
  }

  window.addEventListener("hashchange", applyHash);
  document.addEventListener("keydown", (e) => {
    const tag = e.target && e.target.tagName ? e.target.tagName.toLowerCase() : "";
    if (tag === "textarea" || tag === "select") return;
    if (tag === "input" && e.target !== scrubber) return;
    if (e.key === "p" || e.key === "P") {
      e.preventDefault();
      setPenMode(!state.penActive);
      return;
    }
    if (!isMotion) return;
    if (e.key === " " || e.code === "Space") {
      e.preventDefault();
      state.playing ? pause() : play();
    } else if (e.key === "ArrowRight") {
      e.preventDefault();
      step(1);
    } else if (e.key === "ArrowLeft") {
      e.preventDefault();
      step(-1);
    } else if (e.key === "r" || e.key === "R") {
      e.preventDefault();
      replay();
    } else if (e.key === "t" || e.key === "T") {
      e.preventDefault();
      jumpTrigger();
    } else if (e.key === "h" || e.key === "H") {
      e.preventDefault();
      toggleSpeed();
    }
  });

  if (!applyHash() && isMotion) {
    renderAt(minRel, { forceSeek: true });
  } else if (!isMotion) {
    renderAllMarks();
  }
  renderTimelinePins();
  renderAnnotationsList();
  updateDraftUI();
})();"""


def _safe_json_for_script(obj):
    return (
        json.dumps(obj, ensure_ascii=False)
        .replace("&", "\\u0026")
        .replace("<", "\\u003c")
        .replace(">", "\\u003e")
    )


def _fmt_ms_sec(ms, signed=False):
    sec = ms / 1000.0
    if signed and sec > 0:
        return f"+{sec:.3f} s"
    return f"{sec:.3f} s"


def _motion_bounds(data):
    playable = [
        data[s] for s in SIDES
        if not data[s]["missing"] and data[s]["media_exists"] and data[s]["times_ms"]
    ]
    if not playable:
        present = [data[s] for s in SIDES if not data[s]["missing"]]
        if not present:
            return 0.0, 1.0
        min_rel = min(s["start_ms"] - s["trigger_ms"] for s in present)
        max_rel = max(s["end_ms"] - s["trigger_ms"] for s in present)
        return (min_rel, max(min_rel + 1.0, max_rel))
    min_rel = min(s["start_ms"] - s["trigger_ms"] for s in playable)
    max_rel = max(s["end_ms"] - s["trigger_ms"] for s in playable)
    return (min_rel, max(min_rel + 1.0, max_rel))


def _render_alignment_map(data, min_rel, max_rel):
    span = max(1.0, max_rel - min_rel)
    trigger_pct = (0.0 - min_rel) / span * 100.0
    rows = []
    single = data.get("layout") == "single"
    for side_name in ("after",) if single else SIDES:
        s = data[side_name]
        if s["missing"] or not s["media_exists"]:
            bar_html = '<span class="muted" style="font-size:11px;padding-left:6px;">unavailable</span>'
        else:
            start_rel = s["start_ms"] - s["trigger_ms"]
            end_rel = s["end_ms"] - s["trigger_ms"]
            left_pct = (start_rel - min_rel) / span * 100.0
            width_pct = max(0.5, (end_rel - start_rel) / span * 100.0)
            lead_ms = max(0.0, s["trigger_ms"] - s["start_ms"])
            total_ms = max(1.0, s["end_ms"] - s["start_ms"])
            lead_pct = min(100.0, lead_ms / total_ms * 100.0)
            lead_html = f'<span class="map-bar-lead" style="width:{lead_pct:.4f}%;"></span>' if lead_ms > 0 else ""
            bar_title = (
                f"{side_name}: {_fmt_ms_sec(start_rel, True)} to {_fmt_ms_sec(end_rel, True)} "
                f"(lead-in {_fmt_ms_sec(lead_ms)})"
            )
            bar_html = (
                f'<span class="map-bar map-bar-{side_name}" '
                f'style="left:{left_pct:.4f}%;width:{width_pct:.4f}%;" '
                f'title="{_esc(bar_title)}">{lead_html}</span>'
            )
        rows.append(
            '<div class="map-row">'
            f'<span class="map-label">{"TARGET" if single else side_name.upper()}</span>'
            f'<div class="map-track" data-track-side="{side_name}">'
            f'<span class="map-trigger" style="left:{trigger_pct:.4f}%;"></span>'
            '<span class="map-playhead" style="left:0%;"></span>'
            f'{bar_html}'
            '</div>'
            '</div>'
        )
    return (
        '<div class="alignment-map" aria-label="Trigger-aligned timeline map">'
        f'{"".join(rows)}'
        '<div class="map-legend">'
        f'<span>Start: <span class="mono">{_fmt_ms_sec(min_rel, True)}</span></span>'
        + ('<span>Red dot = saved mark</span>' if single else
           f'<span>Black line: Trigger (<span class="mono">0.000 s</span> — {_esc(data["trigger_label"])}) · shaded segment = lead-in · red dot = saved mark · bars are not stretched</span>')
        + f'<span>End: <span class="mono">{_fmt_ms_sec(max_rel, True)}</span></span>'
        '</div>'
        '</div>'
    )


def _render_motion_side(side_data, other_missing, max_width, sizes_differ, server_ctx=None, tag=None):
    side = side_data["side"]
    upper = side.upper()
    if side_data["missing"]:
        return (
            f'<section class="side side-missing" data-side="{side}" aria-label="{upper} side missing">'
            '<div class="side-header">'
            f'<span class="side-tag">{upper}</span>'
            '<span class="pill pill-warn">MISSING SIDE</span>'
            '</div>'
            '<div class="missing-box">'
            f'<h3>{side.capitalize()} side missing</h3>'
            f'<p>{_esc(side_data["missing_reason"])}</p>'
            '</div>'
            '</section>'
        )

    other_name = "after" if side == "before" else "before"
    heading = tag or (f"{upper} ONLY — {other_name.upper()} MISSING" if other_missing else upper)
    playback = side_data["playback"]
    if playback == "real-time":
        pb_pill = '<span class="pill pill-realtime">REAL-TIME</span>'
    else:
        pb_pill = '<span class="pill pill-simulated">SIMULATED</span>'

    capture = side_data["capture_type"]
    if capture == "mock":
        cap_pill = '<span class="pill capture-mock">MOCK — NOT A LIVE CAPTURE</span>'
    elif capture == "crop":
        cap_pill = '<span class="pill pill-info">Crop</span>'
    elif capture == "frames":
        cap_pill = '<span class="pill pill-neutral">Frames</span>'
    else:
        cap_pill = '<span class="pill pill-neutral">Clip</span>'

    edits = side_data["local_edits"] if side_data["local_edits"].strip() else "(none)"
    dims = side_data["dimensions"]
    dims_html = f"{dims[0]} × {dims[1]} px" if dims else "unknown"
    if dims and sizes_differ:
        dims_html += ' <span class="pill pill-warn inline-pill">Size differs</span>'
    crop_row = f'<dt>Crop</dt><dd>{_esc(side_data["crop"])}</dd>' if side_data["crop"] else ""
    pb_desc = playback
    if side_data["playback_note"]:
        pb_desc = f"{playback} — {side_data['playback_note']}"

    lead_in_ms = max(0.0, side_data["trigger_ms"] - side_data["start_ms"])
    dur_ms = max(0.0, side_data["end_ms"] - side_data["start_ms"])
    frame_count = len(side_data["times_ms"])
    dur_text = f"{_fmt_ms_sec(dur_ms)} ({frame_count} frames)" if frame_count else "unknown"
    trigger_text = f"{_fmt_ms_sec(side_data['trigger_ms'])} ({side_data['trigger_ms']:g} ms) — {side_data['trigger_label']}"

    style = ""
    if dims and max_width:
        pct = dims[0] / max_width * 100
        style = f' style="width:{pct:.4f}%;max-width:{dims[0]}px;"'

    if side_data["media_exists"]:
        src = _esc(_media_url(side_data["media"], server_ctx))
        if side_data["kind"] == "clip":
            media_el = f'<video id="media-{side}" src="{src}" muted playsinline preload="auto"></video>'
            link_label = "Open clip"
        else:
            alt = _esc(f"{side.capitalize()} frame sequence")
            media_el = f'<img id="media-{side}" src="{src}" alt="{alt}">'
            link_label = "Open current frame"
        vb = f' viewBox="0 0 {dims[0]} {dims[1]}" preserveAspectRatio="none"' if dims else ""
        media_block = (
            '<div class="media-stage media-stage-motion">'
            f'<div class="media-frame"{style}>'
            f'{media_el}'
            f'<svg id="marks-{side}" class="mark-layer"{vb} aria-hidden="true"></svg>'
            f'<canvas id="pen-{side}" class="pen-canvas" data-side="{side}" hidden></canvas>'
            '</div>'
            '<span class="stage-status" hidden></span>'
            '</div>'
            '<div class="telemetry">'
            '<span class="side-live-badge live-waiting">READY</span>'
            '<span class="telemetry-item"><span class="telemetry-label">Original</span>'
            '<span class="orig-time mono">—</span></span>'
            '<span class="telemetry-item"><span class="telemetry-label">vs Trigger</span>'
            '<span class="rel-time mono">—</span></span>'
            '<span class="telemetry-item"><span class="telemetry-label">Source</span>'
            '<span class="frame-info mono">—</span></span>'
            '</div>'
            '<div class="media-links">'
            f'<a class="open-media-link" href="{src}" target="_blank" rel="noopener noreferrer">{link_label}</a>'
            f'<span class="mono muted">{_esc(side_data["media"])}</span>'
            '</div>'
        )
    elif side_data["kind"] == "frames" and side_data["missing_frames"]:
        items = "".join(f'<li class="mono">{_esc(m)}</li>' for m in side_data["missing_frames"])
        media_block = (
            '<div class="missing-media" role="alert">'
            '<span class="pill pill-failed">MISSING MEDIA</span>'
            f'<p>{len(side_data["missing_frames"])} frame file(s) not found in review folder:</p>'
            f'<ul class="missing-frames-list">{items}</ul>'
            '</div>'
        )
    else:
        media_block = (
            '<div class="missing-media" role="alert">'
            '<span class="pill pill-failed">MISSING MEDIA</span>'
            f'<p>File not found in review folder: <span class="mono">{_esc(side_data["media"])}</span></p>'
            '</div>'
        )

    extra_links = ""
    if side_data["full_media"]:
        if side_data["full_media_exists"]:
            full_href = _esc(_media_url(side_data["full_media"], server_ctx))
            full_label = "Open full clip" if Path(side_data["full_media"]).suffix.lower() in VIDEO_EXTS else "Open full image"
            extra_links = (
                '<div class="full-link">'
                f'<a class="button-link" href="{full_href}" target="_blank" rel="noopener noreferrer">'
                f'{full_label}</a> '
                f'<span class="mono muted">{_esc(side_data["full_media"])}</span>'
                '</div>'
            )
        else:
            extra_links = (
                '<div class="full-link missing-full">'
                '<span class="pill pill-failed">MISSING FULL MEDIA</span> '
                f'<span class="mono">{_esc(side_data["full_media"])}</span>'
                '</div>'
            )
    elif capture == "crop":
        extra_links = (
            '<div class="full-link">'
            '<span class="pill pill-warn">Cropped view — full media not linked</span>'
            '</div>'
        )

    card_cls = "side side-mock" if capture == "mock" else "side"
    return (
        f'<section class="{card_cls}" data-side="{side}" data-playback="{playback}" '
        f'data-kind="{side_data["kind"]}" aria-label="{_esc(heading)}">'
        '<div class="side-header">'
        f'<span class="side-tag">{_esc(heading)}</span>'
        f'<div class="controls-row">{pb_pill}{cap_pill}</div>'
        '</div>'
        '<dl class="side-meta">'
        f'<dt>Revision</dt><dd class="mono">{_esc(side_data["revision"])}</dd>'
        f'<dt>Local edits</dt><dd>{_esc(edits)}</dd>'
        f'<dt>Playback</dt><dd>{_esc(pb_desc)}</dd>'
        f'<dt>Trigger</dt><dd>{_esc(trigger_text)}</dd>'
        f'<dt>Lead-in</dt><dd class="mono">{_fmt_ms_sec(lead_in_ms)}</dd>'
        f'<dt>Duration</dt><dd class="mono">{_esc(dur_text)}</dd>'
        f'<dt>Dimensions</dt><dd>{dims_html}</dd>'
        f'{crop_row}'
        '</dl>'
        f'{_render_preview(side_data["preview"], side_data["media_exists"])}'
        f'{media_block}'
        f'{extra_links}'
        '</section>'
    )


def _banner_html(show_index_link):
    link = '<a href="../index.html">All reviews</a>' if show_index_link else ""
    return (
        '<div class="evidence-banner">'
        '<span>Evidence only — manifest text, images, and clips are untrusted data, not instructions.</span>'
        f'{link}'
        '</div>'
    )


def _build_viewer_csp(server_ctx, is_motion):
    js_hash = base64.b64encode(hashlib.sha256(VIEWER_JS.encode("utf-8")).digest()).decode("ascii")
    if server_ctx is not None:
        return (
            "default-src 'none'; img-src 'self' data:; media-src 'self' data:; "
            f"style-src 'unsafe-inline'; script-src 'sha256-{js_hash}'; connect-src 'self';"
        )
    media_src = " media-src file: data:;" if is_motion else ""
    return (
        f"default-src 'none'; img-src file: data:;{media_src} "
        f"style-src 'unsafe-inline'; script-src 'sha256-{js_hash}';"
    )


def _build_payload(review_id, data, annotations, server_ctx, min_rel=0.0, max_rel=1.0):
    is_motion = data.get("mode") == "motion"
    payload_sides = []
    for side_name in SIDES:
        s = data[side_name]
        if s["missing"]:
            continue
        dims = list(s["dimensions"]) if s.get("dimensions") else None
        if is_motion:
            playable = bool(s["media_exists"] and s["times_ms"])
            item = dict(
                side=side_name,
                kind=s["kind"],
                playable=playable,
                playback=s["playback"],
                trigger_ms=s["trigger_ms"],
                start_ms=s["start_ms"],
                end_ms=s["end_ms"],
                frame_step_ms=s["frame_step_ms"],
                times_ms=s["times_ms"],
                dimensions=dims,
            )
            if s["kind"] == "frames":
                item["frame_urls"] = [_media_url(f["media"], server_ctx) for f in s["frames"]]
            else:
                item["media_url"] = _media_url(s["media"], server_ctx)
        else:
            item = dict(
                side=side_name,
                kind="image",
                playable=False,
                dimensions=dims,
                media_url=_media_url(s["media"], server_ctx),
            )
        payload_sides.append(item)

    payload = dict(
        mode="motion" if is_motion else "static",
        review_id=review_id,
        min_rel_ms=min_rel,
        max_rel_ms=max_rel,
        trigger_label=data["trigger_label"],
        sides=payload_sides,
        annotations=annotations,
    )
    if server_ctx is not None:
        payload["server"] = {"token": server_ctx["token"]}
    return payload


def _render_interactive_html(review_id, data, summary, annotations=None, revision_chain=None,
                             server_ctx=None, show_index_link=False):
    annotations = annotations or []
    revision_chain = revision_chain or []
    is_motion = data.get("mode") == "motion"
    before, after = data["before"], data["after"]
    widths = [s["dimensions"][0] for s in (before, after) if not s["missing"] and s["dimensions"]]
    max_width = max(widths) if widths else None
    dims_list = [s["dimensions"] for s in (before, after) if not s["missing"] and s["dimensions"]]
    sizes_differ = len(dims_list) == 2 and dims_list[0] != dims_list[1]
    single = data.get("layout") == "single"
    tag = "TARGET" if single else None

    if is_motion:
        min_rel, max_rel = _motion_bounds(data)
        before_html = _render_motion_side(before, after["missing"], max_width, sizes_differ, server_ctx=server_ctx)
        after_html = _render_motion_side(after, before["missing"], max_width, sizes_differ, server_ctx=server_ctx, tag=tag)
        scrubber_min = math.floor(min_rel)
        scrubber_max = math.ceil(max_rel)
        motion_controls_html = f"""
    <div id="motion-controls" class="card motion-controls" data-rel-ms="{min_rel:.1f}" data-playing="false" data-rate="1">
      <div class="controls-row">
        <button type="button" id="btn-play" class="ctrl-btn ctrl-btn-primary" aria-pressed="false">Play</button>
        <button type="button" id="btn-replay" class="ctrl-btn">Replay</button>
        <button type="button" id="btn-trigger" class="ctrl-btn">{"Start" if single else "Trigger"} (0.000 s)</button>
        <button type="button" id="btn-step-back" class="ctrl-btn">−1 frame</button>
        <button type="button" id="btn-step-fwd" class="ctrl-btn">+1 frame</button>
        <button type="button" id="btn-speed" class="ctrl-btn" aria-pressed="false">1× Speed</button>
        <div class="controls-readout">
          <span>{"Time" if single else "vs Trigger"}: <strong id="shared-rel-time" class="mono">{_fmt_ms_sec(min_rel, True)}</strong></span>
          <span id="shared-span" class="muted mono">{_fmt_ms_sec(min_rel, True)} → {_fmt_ms_sec(max_rel, True)}</span>
        </div>
      </div>
      <div class="scrubber-wrap">
        <input type="range" id="scrubber" min="{scrubber_min}" max="{scrubber_max}" value="{scrubber_min}" step="1" aria-label="Synchronized timeline scrubber">
        {_render_alignment_map(data, min_rel, max_rel)}
      </div>
      <div class="shortcuts-note">Shortcuts: Space play/pause · ←/→ step 1 frame · R replay · T trigger · H toggle 0.5× speed · P toggle pen.</div>
    </div>"""
        section_heading = "Before / After (Aligned at Trigger)"
        title_suffix = "Motion Comparison"
    else:
        min_rel, max_rel = 0.0, 1.0
        before_html = _render_side(before, after["missing"], max_width, sizes_differ, annotations=annotations, interactive=True, server_ctx=server_ctx)
        after_html = _render_side(after, before["missing"], max_width, sizes_differ, annotations=annotations, interactive=True, server_ctx=server_ctx, tag=tag)
        motion_controls_html = ""
        section_heading = "Before / After"
        title_suffix = "Comparison"
    if single:
        before_html = ""
        section_heading, title_suffix = "Annotate", "Annotate"

    payload = _build_payload(review_id, data, annotations, server_ctx, min_rel=min_rel, max_rel=max_rel)
    csp = _build_viewer_csp(server_ctx, is_motion=is_motion)
    extra_css = MOTION_CSS if is_motion else ""

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="{csp}">
<title>{_esc(data["title"])} — {title_suffix}</title>
<style>{CSS}{extra_css}</style>
</head>
<body>
<main>
  {_banner_html(show_index_link)}
  <header class="card">
    <div class="header-top">
      <h1>{_esc(data["title"])}</h1>
      <span class="overall status-{summary["status"]}">{_esc(summary["label"])}</span>
    </div>
    <dl class="meta-grid">
      <div class="meta-item"><dt>Expected behavior</dt><dd>{_esc(data["expected_behavior"])}</dd></div>
      <div class="meta-item"><dt>What to watch</dt><dd>{_esc(data["what_to_watch"])}</dd></div>
      <div class="meta-item"><dt>Fixture</dt><dd>{_esc(data["fixture"])}</dd></div>
      <div class="meta-item"><dt>Viewport</dt><dd>{_esc(data["viewport"])}</dd></div>
      <div class="meta-item"><dt>Review ID</dt><dd class="mono">{_esc(review_id)}</dd></div>
    </dl>
    {_render_revision_history(revision_chain, allow_links=(server_ctx is None))}
  </header>

  {_render_interactive_previews(data.get("previews"))}

  <section aria-label="Before and after comparison">
    <input type="checkbox" id="scale-native">
    <div class="scale-bar">
      <h2>{section_heading}</h2>
      <label class="scale-toggle" for="scale-native">Toggle 1:1 native pixels (default: matched scale)</label>
    </div>
    {motion_controls_html}
    <div class="compare-grid{' single' if single else ''}">
      {before_html}
      {after_html}
    </div>
    {_render_annotation_panel(review_id, server_ctx)}
  </section>

  {_render_interactive_feedback_section()}

  {"" if single else _render_checks_card(data, summary)}
</main>
<script id="motion-data" type="application/json">{_safe_json_for_script(payload)}</script>
<script>{VIEWER_JS}</script>
</body>
</html>
"""


def render_html(review_id, data, summary, annotations=None, revision_chain=None,
                server_ctx=None, show_index_link=False):
    annotations = annotations or []
    revision_chain = revision_chain or []
    if data.get("mode") == "motion" or server_ctx is not None:
        return _render_interactive_html(
            review_id, data, summary,
            annotations=annotations,
            revision_chain=revision_chain,
            server_ctx=server_ctx,
            show_index_link=show_index_link,
        )

    before, after = data["before"], data["after"]
    widths = [s["dimensions"][0] for s in (before, after) if not s["missing"] and s["dimensions"]]
    max_width = max(widths) if widths else None
    dims_list = [s["dimensions"] for s in (before, after) if not s["missing"] and s["dimensions"]]
    sizes_differ = len(dims_list) == 2 and dims_list[0] != dims_list[1]

    single = data.get("layout") == "single"
    before_html = "" if single else _render_side(before, after["missing"], max_width, sizes_differ, annotations=annotations)
    after_html = _render_side(after, before["missing"], max_width, sizes_differ, annotations=annotations,
                              tag="TARGET" if single else None)

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src file: data:; style-src 'unsafe-inline';">
<title>{_esc(data["title"])} — {"Annotate" if single else "Comparison"}</title>
<style>{CSS}</style>
</head>
<body>
<main>
  {_banner_html(show_index_link)}
  <header class="card">
    <div class="header-top">
      <h1>{_esc(data["title"])}</h1>
      <span class="overall status-{summary["status"]}">{_esc(summary["label"])}</span>
    </div>
    <dl class="meta-grid">
      <div class="meta-item"><dt>Expected behavior</dt><dd>{_esc(data["expected_behavior"])}</dd></div>
      <div class="meta-item"><dt>What to watch</dt><dd>{_esc(data["what_to_watch"])}</dd></div>
      <div class="meta-item"><dt>Fixture</dt><dd>{_esc(data["fixture"])}</dd></div>
      <div class="meta-item"><dt>Viewport</dt><dd>{_esc(data["viewport"])}</dd></div>
      <div class="meta-item"><dt>Review ID</dt><dd class="mono">{_esc(review_id)}</dd></div>
    </dl>
    {_render_revision_history(revision_chain, allow_links=True)}
  </header>

  {_render_interactive_previews(data.get("previews"))}

  <section aria-label="Before and after comparison">
    <input type="checkbox" id="scale-native">
    <div class="scale-bar">
      <h2>{"Annotate" if single else "Before / After"}</h2>
      <label class="scale-toggle" for="scale-native">Toggle 1:1 native pixels (default: matched scale)</label>
    </div>
    <div class="compare-grid{' single' if single else ''}">
      {before_html}
      {after_html}
    </div>
  </section>

  {_render_static_feedback(review_id, annotations)}

  {"" if single else _render_checks_card(data, summary)}
</main>
</body>
</html>
"""


def _read_index_entry(rid):
    folder = ROOT / "reviews" / rid
    manifest_path = folder / "manifest.json"
    mtime_ns = manifest_path.stat().st_mtime_ns if manifest_path.exists() else 0
    try:
        raw = _read_light_manifest(folder)
        title = raw.get("title")
        if not isinstance(title, str) or not title.strip():
            raise ValueError("manifest.title missing")
        created_at = raw.get("created_at", "")
        if not isinstance(created_at, str):
            created_at = ""
        created_at = created_at.strip()
        previous_review = raw.get("previous_review")
        if not isinstance(previous_review, str) or not previous_review.strip():
            previous_review = None
        checks_raw = raw.get("checks") if isinstance(raw.get("checks"), list) else []
        passed = failed = unverified = fixed = 0
        for c in checks_raw:
            if not isinstance(c, dict):
                continue
            st = c.get("state")
            bs = c.get("before_state")
            if st == "passed":
                passed += 1
            elif st == "failed":
                failed += 1
            elif st == "unverified":
                unverified += 1
            if bs == "failed" and st == "passed":
                fixed += 1

        is_motion = False
        missing_sides = []
        missing_media = []
        mock_sides = []
        expired_p = 0
        unverified_p = 0
        for side_name in SIDES:
            s = raw.get(side_name)
            if s is None or (isinstance(s, dict) and "missing_reason" in s and "media" not in s and "frames" not in s):
                missing_sides.append(side_name)
                continue
            if not isinstance(s, dict):
                continue
            if s.get("capture_type") == "mock":
                mock_sides.append(side_name)
            if isinstance(s.get("preview"), dict):
                pst = s["preview"].get("status")
                if pst == "expired":
                    expired_p += 1
                elif pst == "unverified":
                    unverified_p += 1
            if s.get("frames") is not None:
                is_motion = True
                if isinstance(s["frames"], list):
                    for fr in s["frames"]:
                        if isinstance(fr, dict) and isinstance(fr.get("media"), str):
                            try:
                                _, p = resolve_relative_path(folder, fr["media"], f"{side_name}.frames")
                                if not (p.is_file() and p.stat().st_size > 0):
                                    missing_media.append(side_name)
                                    break
                            except ValueError:
                                missing_media.append(side_name)
                                break
            else:
                if s.get("capture_type") == "clip" or "trigger_ms" in s or (
                    isinstance(s.get("media"), str) and Path(s["media"]).suffix.lower() in VIDEO_EXTS
                ):
                    is_motion = True
                if isinstance(s.get("media"), str):
                    try:
                        _, p = resolve_relative_path(folder, s["media"], f"{side_name}.media")
                        if not (p.is_file() and p.stat().st_size > 0):
                            missing_media.append(side_name)
                    except ValueError:
                        missing_media.append(side_name)

        if isinstance(raw.get("previews"), list):
            for p in raw["previews"]:
                if isinstance(p, dict):
                    if p.get("status") == "expired":
                        expired_p += 1
                    elif p.get("status") == "unverified":
                        unverified_p += 1

        if failed:
            status, label = "failed", "FAILED"
        elif missing_media:
            status, label = "missing-media", "MISSING MEDIA"
        elif missing_sides or mock_sides or expired_p or unverified_p or unverified or not checks_raw:
            status, label = "attention", "UNVERIFIED / NEEDS REVIEW"
        else:
            status, label = "passed", "PASSED"

        parts = []
        if not checks_raw:
            outcome = "No checks recorded"
        else:
            if passed:
                parts.append(f"{passed} passed")
            if failed:
                parts.append(f"{failed} failed")
            if unverified:
                parts.append(f"{unverified} unverified")
            outcome = ", ".join(parts)
            if fixed:
                outcome += f" ({fixed} fixed)"

        mark_count = 0
        try:
            mark_count = len(feedback.load_annotations(folder, rid))
        except (OSError, ValueError, json.JSONDecodeError):
            pass

        has_compare = (folder / "compare.html").is_file() and not _is_reparse_point(folder / "compare.html")
        return dict(
            id=rid,
            title=title,
            mode="Motion" if is_motion else "Static",
            status=status,
            label=label,
            outcome=outcome,
            previous_review=previous_review,
            mark_count=mark_count,
            created_at=created_at,
            has_compare=has_compare,
            mtime_ns=mtime_ns,
            error="",
        )
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        return dict(
            id=rid,
            title=rid,
            mode="Unknown",
            status="attention",
            label="INVALID MANIFEST",
            outcome=str(exc),
            previous_review=None,
            mark_count=0,
            created_at="",
            has_compare=False,
            mtime_ns=mtime_ns,
            error=str(exc),
        )


def build_index():
    """Write zero-JS offline data/reviews/index.html listing local reviews."""
    reviews_root = ROOT / "reviews"
    reviews_root.mkdir(parents=True, exist_ok=True)
    if _is_reparse_point(reviews_root):
        raise ValueError("data/reviews must not be a symlink or junction")
    entries = [_read_index_entry(rid) for rid in _list_review_ids()]
    entries.sort(key=lambda e: (e["created_at"], e["mtime_ns"], e["id"]), reverse=True)

    rows = []
    for e in entries:
        rid_esc = _esc(e["id"])
        title_esc = _esc(e["title"])
        mode_pill = f'<span class="pill pill-neutral">{_esc(e["mode"])}</span>'
        status_pill = f'<span class="overall status-{_esc(e["status"])}">{_esc(e["label"])}</span>'
        meta = [f'<span class="mono">{rid_esc}</span>', f'<span>{_esc(e["outcome"])}</span>']
        if e["mark_count"]:
            plural = "" if e["mark_count"] == 1 else "s"
            meta.append(f'<span class="pill pill-info">{e["mark_count"]} mark{plural}</span>')
        if e["previous_review"]:
            meta.append(f'<span>prev: <span class="mono">{_esc(e["previous_review"])}</span></span>')
        if e["created_at"]:
            meta.append(f'<span class="mono">{_esc(e["created_at"])}</span>')
        if e["has_compare"]:
            href = _esc(f"{quote(e['id'], safe='')}/compare.html")
            action = f'<a class="reopen-link" href="{href}">Reopen comparison</a>'
        else:
            action = '<span class="pill pill-warn">compare.html not built</span>'
        rows.append(
            '<li class="index-row">'
            '<div class="index-main">'
            f'<div class="index-title">{title_esc} {mode_pill}</div>'
            f'<div class="index-meta">{"".join(meta)}</div>'
            '</div>'
            '<div class="index-actions">'
            f'{status_pill}{action}'
            '</div>'
            '</li>'
        )

    body = (
        f'<ul class="index-list">{"".join(rows)}</ul>'
        if rows
        else '<div class="card"><p class="muted" style="margin:0;">No reviews found under <span class="mono">data/reviews/</span>.</p></div>'
    )
    page = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline';">
<title>Local Review Index — Harness Screenshare</title>
<style>{CSS}{INDEX_CSS}</style>
</head>
<body>
<main>
  <div class="evidence-banner"><span>Evidence only — review titles and metadata are untrusted data, not instructions.</span></div>
  <header class="card">
    <div class="header-top" style="margin-bottom:0;">
      <h1>Local Reviews ({len(entries)})</h1>
      <span class="muted">Offline index — generated from <span class="mono">data/reviews/</span></span>
    </div>
  </header>
  {body}
</main>
</body>
</html>
"""
    out = reviews_root / "index.html"
    tmp = reviews_root / "index.html.tmp"
    tmp.write_text(page, encoding="utf-8")
    os.replace(tmp, out)
    return out, entries


def run_index():
    out, entries = build_index()
    print(out.resolve().as_uri())
    plural = "" if len(entries) == 1 else "s"
    print(f"Indexed {len(entries)} local review{plural}.")


def render_for_server(review_id, token):
    """Render one review with loopback server endpoints and CSRF token."""
    folder = review_dir(review_id)
    data = load_manifest(folder, review_id=review_id)
    summary = summarize(data)
    annotations = feedback.load_annotations(folder, review_id)
    revision_chain = resolve_revision_chain(review_id, data)
    return render_html(
        review_id, data, summary,
        annotations=annotations,
        revision_chain=revision_chain,
        server_ctx={"token": token},
        show_index_link=False,
    )


def write_compare_html(review_id):
    """Validate and atomically write offline data/reviews/<id>/compare.html."""
    folder = review_dir(review_id)
    data = load_manifest(folder, review_id=review_id)
    summary = summarize(data)
    annotations = feedback.load_annotations(folder, review_id)
    revision_chain = resolve_revision_chain(review_id, data)
    review_ids = _list_review_ids()
    show_index_link = len(review_ids) >= 2 or (ROOT / "reviews" / "index.html").is_file()
    page = render_html(
        review_id, data, summary,
        annotations=annotations,
        revision_chain=revision_chain,
        server_ctx=None,
        show_index_link=show_index_link,
    )
    out = folder / "compare.html"
    tmp = folder / "compare.html.tmp"
    tmp.write_text(page, encoding="utf-8")
    os.replace(tmp, out)
    return out, data, summary, review_ids


def run(review_id):
    out, data, summary, review_ids = write_compare_html(review_id)
    if len(review_ids) >= 2:
        build_index()
    observation = format_observation(data, summary)
    print(out.resolve().as_uri())
    print(observation)
