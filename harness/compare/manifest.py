"""Validate a v1 review manifest and summarize its checks."""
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

from .. import video
from ..usage import ROOT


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
