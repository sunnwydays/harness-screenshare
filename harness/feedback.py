"""Local pen annotations, optional local dictation, and single-review loopback server."""
import hmac
import json
import math
import mimetypes
import os
import re
import secrets
import subprocess
import tempfile
import threading
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote, unquote, urlsplit

from . import render_feedback, sketch
from .usage import ROOT

VALID_ANNOTATION_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,95}$")
VALID_COMMENT_SOURCES = ("typed", "dictated", "none")
VALID_HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")
MAX_STROKES = 200
MAX_POINTS_PER_STROKE = 5000
MAX_COMMENT_LEN = 4000
MAX_ANNOTATION_BODY = 2 * 1024 * 1024
MAX_DICTATE_BODY = 10 * 1024 * 1024
EPS = 1e-3

MIME_MAP = {
    ".mp4": "video/mp4",
    ".m4v": "video/mp4",
    ".webm": "video/webm",
    ".mkv": "video/x-matroska",
    ".mov": "video/quicktime",
    ".avi": "video/x-msvideo",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
}

ALLOWED_AUDIO_SUFFIXES = (".webm", ".wav", ".ogg", ".mp4", ".m4a")


def _is_reparse_point(path):
    return path.is_symlink() or (hasattr(os.path, "isjunction") and os.path.isjunction(path))


def _has_control_chars(value):
    return any(ord(ch) < 32 for ch in value)


def _is_finite_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _is_positive_int(value):
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _clamp(value, lo, hi):
    return max(lo, min(hi, value))


def _utc_now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _new_annotation_id():
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    return f"mark-{stamp}-{secrets.token_hex(3)}"


def validate_annotation_id(ann_id):
    if not isinstance(ann_id, str) or not ann_id or _has_control_chars(ann_id):
        raise ValueError("Annotation ID must be a non-empty string")
    if ann_id in (".", "..") or "/" in ann_id or "\\" in ann_id or ":" in ann_id:
        raise ValueError("Annotation ID must not contain path separators or colons")
    if not VALID_ANNOTATION_ID.match(ann_id):
        raise ValueError("Annotation ID contains invalid characters")
    return ann_id


def feedback_dir(folder):
    fb = folder / "feedback"
    if fb.exists() or _is_reparse_point(fb):
        if _is_reparse_point(fb):
            raise ValueError("Feedback folder must not be a symlink or junction")
        if not fb.is_dir():
            raise ValueError("Feedback path exists and is not a directory")
        if fb.resolve().parent != folder.resolve():
            raise ValueError("Feedback folder escapes review folder")
    return fb


def _frame_index_at(times_ms, target_ms):
    if not times_ms:
        return 0
    lo, hi, ans = 0, len(times_ms) - 1, 0
    while lo <= hi:
        mid = (lo + hi) >> 1
        if times_ms[mid] <= target_ms + 0.05:
            ans = mid
            lo = mid + 1
        else:
            hi = mid - 1
    return ans


def _parse_media_size(raw, side_data):
    dims = side_data.get("dimensions")
    if dims and len(dims) == 2 and _is_positive_int(dims[0]) and _is_positive_int(dims[1]):
        return {"width": int(dims[0]), "height": int(dims[1])}
    ms = raw.get("media_size")
    if isinstance(ms, dict) and _is_positive_int(ms.get("width")) and _is_positive_int(ms.get("height")):
        return {"width": int(ms["width"]), "height": int(ms["height"])}
    raise ValueError("Cannot determine original media dimensions for annotation")


def _parse_point(pt, width, height, ctx):
    if not isinstance(pt, dict):
        raise ValueError(f"{ctx} must be an object")
    has_px = "x" in pt and "y" in pt and pt["x"] is not None and pt["y"] is not None
    has_norm = "nx" in pt and "ny" in pt and pt["nx"] is not None and pt["ny"] is not None
    if not has_px and not has_norm:
        raise ValueError(f"{ctx} must provide (x, y) or (nx, ny)")

    if has_px:
        x_raw, y_raw = pt["x"], pt["y"]
        if not _is_finite_number(x_raw) or not _is_finite_number(y_raw):
            raise ValueError(f"{ctx} coordinates must be finite numbers")
        if x_raw < -EPS or x_raw > width + EPS or y_raw < -EPS or y_raw > height + EPS:
            raise ValueError(f"{ctx} pixel coordinates out of media bounds")
        x = _clamp(float(x_raw), 0.0, float(width))
        y = _clamp(float(y_raw), 0.0, float(height))
    else:
        x = y = None

    if has_norm:
        nx_raw, ny_raw = pt["nx"], pt["ny"]
        if not _is_finite_number(nx_raw) or not _is_finite_number(ny_raw):
            raise ValueError(f"{ctx} normalized coordinates must be finite numbers")
        if nx_raw < -EPS or nx_raw > 1.0 + EPS or ny_raw < -EPS or ny_raw > 1.0 + EPS:
            raise ValueError(f"{ctx} normalized coordinates out of bounds")
        nx = _clamp(float(nx_raw), 0.0, 1.0)
        ny = _clamp(float(ny_raw), 0.0, 1.0)
    else:
        nx = x / float(width)
        ny = y / float(height)

    if x is None:
        x = nx * float(width)
        y = ny * float(height)

    return {
        "x": round(x, 2),
        "y": round(y, 2),
        "nx": round(nx, 6),
        "ny": round(ny, 6),
    }


def _parse_strokes(raw_strokes, width, height):
    if not isinstance(raw_strokes, list) or not (1 <= len(raw_strokes) <= MAX_STROKES):
        raise ValueError(f"strokes must be a list of 1 to {MAX_STROKES} strokes")
    strokes = []
    all_xs = []
    all_ys = []
    for s_idx, item in enumerate(raw_strokes):
        ctx = f"strokes[{s_idx}]"
        if not isinstance(item, dict):
            raise ValueError(f"{ctx} must be an object")
        color = item.get("color", "#ff3b30")
        if not isinstance(color, str) or not VALID_HEX_COLOR.match(color):
            raise ValueError(f"{ctx}.color must be a #RRGGBB hex color")
        width_px = item.get("width_px", 3)
        if not _is_finite_number(width_px) or float(width_px) <= 0 or float(width_px) > 100:
            raise ValueError(f"{ctx}.width_px must be a finite number in (0, 100]")
        raw_pts = item.get("points")
        if not isinstance(raw_pts, list) or not (1 <= len(raw_pts) <= MAX_POINTS_PER_STROKE):
            raise ValueError(f"{ctx}.points must contain 1 to {MAX_POINTS_PER_STROKE} points")
        pts = [_parse_point(pt, width, height, f"{ctx}.points[{p_idx}]") for p_idx, pt in enumerate(raw_pts)]
        shape = item.get("shape") or "free"
        if shape not in sketch.SHAPES:
            raise ValueError(f"{ctx}.shape must be one of {', '.join(sketch.SHAPES)}")
        label = item.get("label")
        if label is None:
            label = ""
        if not isinstance(label, str) or _has_control_chars(label):
            raise ValueError(f"{ctx}.label must be a single-line string")
        label = " ".join(label.split())
        if len(label) > sketch.MAX_LABEL_LEN:
            raise ValueError(f"{ctx}.label exceeds {sketch.MAX_LABEL_LEN} characters")
        if shape in ("rect", "arrow") and len(pts) != 2:
            raise ValueError(f"{ctx} {shape} needs exactly 2 points")
        if shape == "text" and (len(pts) != 1 or not label):
            raise ValueError(f"{ctx} text needs exactly 1 point and a label")
        if shape == "free" and label:
            raise ValueError(f"{ctx} freehand strokes cannot carry a label")
        for pt in pts:
            all_xs.append(pt["x"])
            all_ys.append(pt["y"])
        stroke = {
            "color": color.lower(),
            "width_px": round(float(width_px), 2),
            "points": pts,
        }
        if shape != "free":
            stroke["shape"] = shape
            if label:
                stroke["label"] = label
        strokes.append(stroke)

    min_x, max_x = min(all_xs), max(all_xs)
    min_y, max_y = min(all_ys), max(all_ys)
    bw = max_x - min_x
    bh = max_y - min_y
    bounds = {
        "x": round(min_x, 2),
        "y": round(min_y, 2),
        "width": round(bw, 2),
        "height": round(bh, 2),
        "nx": round(min_x / float(width), 6),
        "ny": round(min_y / float(height), 6),
        "nw": round(bw / float(width), 6),
        "nh": round(bh / float(height), 6),
    }
    return strokes, bounds


def normalize_annotation(raw, review_id, manifest_data, ann_id=None):
    """Validate and normalize an annotation dict against its review manifest."""
    if not isinstance(raw, dict):
        raise ValueError("Annotation must be a JSON object")
    if "version" in raw:
        version = raw["version"]
        if isinstance(version, bool) or version != 1:
            raise ValueError("annotation.version must be 1")
    if "review_id" in raw and raw["review_id"] is not None and raw["review_id"] != review_id:
        raise ValueError("annotation.review_id does not match target review")

    side = raw.get("side")
    if side not in ("before", "after"):
        raise ValueError("annotation.side must be 'before' or 'after'")
    side_data = manifest_data[side]
    if side_data["missing"]:
        raise ValueError(f"Cannot annotate missing {side} side")

    media_size = _parse_media_size(raw, side_data)
    strokes, bounds = _parse_strokes(raw.get("strokes"), media_size["width"], media_size["height"])

    if manifest_data["mode"] == "motion":
        source_ms = raw.get("source_ms")
        if not _is_finite_number(source_ms) or float(source_ms) < 0:
            raise ValueError("annotation.source_ms must be a non-negative finite number for motion reviews")
        source_ms = float(source_ms)
        times_ms = side_data.get("times_ms") or []
        if times_ms:
            start_ms = float(side_data["start_ms"])
            end_ms = float(side_data["end_ms"])
            if source_ms < start_ms - 1.0 or source_ms > end_ms + 1.0:
                raise ValueError(
                    f"annotation.source_ms ({source_ms:g}) outside [{start_ms:g}, {end_ms:g}] ms"
                )
        trigger_ms = float(side_data["trigger_ms"])
        rel_ms = round(source_ms - trigger_ms, 3)
        frame_index = _frame_index_at(times_ms, source_ms) if times_ms else 0
        if side_data["kind"] == "frames" and side_data.get("frames"):
            media = side_data["frames"][frame_index]["media"]
        else:
            media = side_data["media"]
        source_ms = round(source_ms, 3)
    else:
        source_ms = None
        rel_ms = None
        frame_index = None
        media = side_data["media"]

    comment = raw.get("comment", "")
    if comment is None:
        comment = ""
    if not isinstance(comment, str):
        raise ValueError("annotation.comment must be a string")
    if len(comment) > MAX_COMMENT_LEN:
        raise ValueError(f"annotation.comment exceeds {MAX_COMMENT_LEN} characters")

    comment_source = raw.get("comment_source")
    if comment_source is None:
        comment_source = "typed" if comment.strip() else "none"
    if comment_source not in VALID_COMMENT_SOURCES:
        raise ValueError(f"annotation.comment_source must be one of {', '.join(VALID_COMMENT_SOURCES)}")

    chosen_id = ann_id if ann_id is not None else raw.get("id")
    final_id = validate_annotation_id(chosen_id) if chosen_id else _new_annotation_id()

    created_at = raw.get("created_at")
    if created_at is None or (isinstance(created_at, str) and not created_at.strip()):
        created_at = _utc_now()
    elif not isinstance(created_at, str) or _has_control_chars(created_at):
        raise ValueError("annotation.created_at must be a string without control characters")

    return {
        "version": 1,
        "id": final_id,
        "review_id": review_id,
        "side": side,
        "created_at": created_at,
        "source_ms": source_ms,
        "rel_ms": rel_ms,
        "frame_index": frame_index,
        "media": media,
        "media_size": media_size,
        "strokes": strokes,
        "bounds": bounds,
        "comment": comment,
        "comment_source": comment_source,
    }


def _display_path_for(review_id, filename):
    return f"data/reviews/{review_id}/feedback/{filename}"


def _attach_paths(ann, review_id, path):
    out = dict(ann)
    out["feedback_path"] = _display_path_for(review_id, path.name)
    out["feedback_abs_path"] = str(path.resolve())
    bundle_dir = path.parent / ann["id"]
    if bundle_dir.exists() or _is_reparse_point(bundle_dir):
        if _is_reparse_point(bundle_dir):
            raise ValueError(f"Feedback bundle folder must not be a symlink or junction: {ann['id']}")
        bundle_md = bundle_dir / "feedback.md"
        if bundle_md.exists() or _is_reparse_point(bundle_md):
            if _is_reparse_point(bundle_md):
                raise ValueError(f"Feedback bundle file must not be a symlink or junction: {ann['id']}/feedback.md")
            if bundle_md.is_file():
                out["bundle_path"] = f"data/reviews/{review_id}/feedback/{ann['id']}/feedback.md"
                out["bundle_abs_path"] = str(bundle_md.resolve())
    return out


def load_annotations(folder, review_id):
    """Load validated annotations from data/reviews/<id>/feedback/*.json."""
    fb = feedback_dir(folder)
    if not fb.exists():
        return []
    fb_resolved = fb.resolve()
    results = []
    for path in sorted(fb.iterdir(), key=lambda p: p.name):
        if _is_reparse_point(path):
            raise ValueError(f"Feedback entry must not be a symlink or junction: {path.name}")
        if not path.is_file() or path.suffix.lower() != ".json":
            continue
        if path.resolve().parent != fb_resolved:
            raise ValueError(f"Feedback file escapes review folder: {path.name}")
        raw = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError(f"Invalid annotation JSON in {path.name}")
        version = raw.get("version")
        if isinstance(version, bool) or version != 1:
            raise ValueError(f"Annotation {path.name} must have version 1")
        if raw.get("review_id") != review_id:
            raise ValueError(f"Annotation {path.name} belongs to another review")
        validate_annotation_id(raw.get("id"))
        results.append(_attach_paths(raw, review_id, path))
    results.sort(key=lambda a: (a.get("created_at") or "", a["id"]))
    return results


def save_annotation(folder, review_id, manifest_data, raw, ann_id=None):
    """Validate and atomically write one annotation without touching originals or manifest."""
    ann = normalize_annotation(raw, review_id, manifest_data, ann_id=ann_id)
    fb = feedback_dir(folder)
    fb.mkdir(parents=True, exist_ok=True)
    if _is_reparse_point(fb):
        raise ValueError("Feedback folder must not be a symlink or junction")
    fb_resolved = fb.resolve()
    target = fb / f"{ann['id']}.json"
    if _is_reparse_point(target):
        raise ValueError("Target annotation path must not be a symlink or junction")
    if target.resolve(strict=False).parent != fb_resolved:
        raise ValueError("Target annotation path escapes feedback folder")
    tmp = fb / f"{ann['id']}.json.tmp"
    if _is_reparse_point(tmp):
        raise ValueError("Temporary annotation path must not be a symlink or junction")
    tmp.write_text(json.dumps(ann, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(tmp, target)
    render_feedback.render_annotation_bundle(folder, review_id, manifest_data, ann)
    return ann, target


def delete_annotation(folder, ann_id):
    valid_id = validate_annotation_id(ann_id)
    fb = feedback_dir(folder)
    if not fb.exists():
        raise ValueError(f"Unknown annotation: {valid_id}")
    target = fb / f"{valid_id}.json"
    if _is_reparse_point(target):
        raise ValueError("Annotation path must not be a symlink or junction")
    if not target.is_file():
        raise ValueError(f"Unknown annotation: {valid_id}")
    if target.resolve().parent != fb.resolve():
        raise ValueError("Annotation path escapes feedback folder")
    target.unlink()
    render_feedback.remove_annotation_bundle(folder, valid_id)
    return valid_id


def run_import(review_id, file_path):
    """CLI handler: validate and import an annotation JSON file into data/reviews/<id>/feedback/."""
    from . import compare

    folder = compare.review_dir(review_id)
    manifest_data = compare.load_manifest(folder)
    src = Path(file_path)
    if not src.is_file():
        raise ValueError(f"Feedback file not found: {src}")
    raw = json.loads(src.read_text(encoding="utf-8-sig"))
    ann, target = save_annotation(folder, review_id, manifest_data, raw)
    compare.write_compare_html(review_id)
    bundle_md = folder / "feedback" / ann["id"] / "feedback.md"
    print((bundle_md if bundle_md.is_file() else target).resolve())
    print(f"Saved mark {ann['id']} on {ann['side']} for review {review_id}.")


def run_render(review_id):
    """CLI handler: render agent-visible feedback bundles for all saved marks in a review."""
    from . import compare

    folder = compare.review_dir(review_id)
    manifest_data = compare.load_manifest(folder, review_id=review_id)
    annotations = load_annotations(folder, review_id)
    rendered = []
    for ann in annotations:
        info = render_feedback.render_annotation_bundle(folder, review_id, manifest_data, ann)
        rendered.append(info["bundle_abs_path"])
    compare.write_compare_html(review_id)
    for path in rendered:
        print(path)
    plural = "" if len(rendered) == 1 else "s"
    print(f"Rendered {len(rendered)} feedback bundle{plural} for review {review_id}.")


def dictate_audio(audio_bytes, suffix=".webm"):
    """Transcribe a short audio clip locally via FFmpeg + Windows System.Speech."""
    if not audio_bytes:
        return {"ok": False, "error": "No audio captured."}
    ext = suffix.lower() if suffix.lower() in ALLOWED_AUDIO_SUFFIXES else ".webm"
    script = Path(__file__).with_name("recognize.ps1")
    if not script.is_file():
        return {"ok": False, "error": "Local speech script is missing."}
    try:
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / f"note{ext}"
            wave = Path(tmp) / "voice.wav"
            src.write_bytes(audio_bytes)
            subprocess.run(
                ["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(src), "-ar", "16000", "-ac", "1", str(wave)],
                check=True,
                capture_output=True,
                timeout=30,
            )
            output = subprocess.check_output(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-File", str(script), str(wave)],
                stderr=subprocess.PIPE,
                timeout=60,
            )
            segments = json.loads(output.decode("utf-8", errors="replace") or "[]")
            text = " ".join(
                seg.get("text", "").strip() for seg in segments if isinstance(seg, dict) and seg.get("text", "").strip()
            ).strip()
            if not text:
                return {"ok": False, "error": "No speech recognized. Try again or type the comment."}
            return {"ok": True, "text": text}
    except (OSError, subprocess.SubprocessError, ValueError):
        return {
            "ok": False,
            "error": "Local dictation unavailable. Check FFmpeg, PowerShell, and en-US speech recognition, or type/use Win+H.",
        }


def _collect_allowed_media(folder, manifest_data):
    """Build an exact allowlist mapping normalized POSIX relpaths to resolved Paths."""
    allowed = {}
    folder_resolved = folder.resolve()

    def add(rel):
        if not rel:
            return
        candidate = folder / Path(*rel.split("/"))
        if _is_reparse_point(candidate):
            return
        resolved = candidate.resolve(strict=False)
        if not resolved.is_file() or not resolved.is_relative_to(folder_resolved):
            return
        allowed[rel] = resolved

    for side_name in ("before", "after"):
        s = manifest_data[side_name]
        if s["missing"]:
            continue
        if s["kind"] == "frames":
            for frame in s.get("frames", []):
                add(frame["media"])
        else:
            add(s["media"])
        if s.get("full_media"):
            add(s["full_media"])
    return allowed


def _guess_mime(path):
    ext = path.suffix.lower()
    if ext in MIME_MAP:
        return MIME_MAP[ext]
    guessed, _ = mimetypes.guess_type(path.name)
    return guessed or "application/octet-stream"


def _parse_range(range_header, total_size):
    if not range_header or not range_header.startswith("bytes="):
        return None
    spec = range_header[6:].strip()
    if "," in spec:
        return None
    if "-" not in spec:
        return "invalid"
    start_s, end_s = spec.split("-", 1)
    try:
        if start_s == "":
            suffix_len = int(end_s)
            if suffix_len <= 0:
                return "invalid"
            start = max(0, total_size - suffix_len)
            end = total_size - 1
        else:
            start = int(start_s)
            end = int(end_s) if end_s else total_size - 1
            if start < 0 or end < start or start >= total_size:
                return "invalid"
            end = min(end, total_size - 1)
    except ValueError:
        return "invalid"
    return (start, end)


def _reopen_hash(ann):
    if ann["rel_ms"] is not None:
        return f"#t={ann['rel_ms']:g}&mark={quote(ann['id'], safe='')}"
    return f"#mark={quote(ann['id'], safe='')}"


def create_review_server(review_id, port=0):
    """Create a loopback-only HTTP server serving one validated review."""
    from . import compare

    folder = compare.review_dir(review_id)
    manifest_data = compare.load_manifest(folder)
    allowed_media = _collect_allowed_media(folder, manifest_data)
    token = secrets.token_urlsafe(24)
    lock = threading.Lock()

    class ReviewHandler(BaseHTTPRequestHandler):
        server_version = "HarnessReview/1"

        def log_message(self, format, *args):  # noqa: A002
            return

        def _send_bytes(self, status, body, content_type, extra_headers=None, send_body=True):
            try:
                self.send_response(status)
                self.send_header("Content-Type", content_type)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                if extra_headers:
                    for key, value in extra_headers.items():
                        self.send_header(key, value)
                self.end_headers()
                if send_body and body:
                    self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                return

        def _send_json(self, status, payload):
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self._send_bytes(status, data, "application/json; charset=utf-8")

        def _drain_small_body(self):
            length_raw = self.headers.get("Content-Length")
            try:
                length = int(length_raw) if length_raw is not None else 0
            except ValueError:
                length = 0
            if 0 < length <= 65536:
                try:
                    self.rfile.read(length)
                except OSError:
                    pass
            self.close_connection = True

        def _check_host(self):
            """Reject DNS-rebound hostnames, which could otherwise read the token from the page."""
            if self.headers.get("Host") == f"127.0.0.1:{self.server.server_address[1]}":
                return True
            self._drain_small_body()
            self._send_bytes(
                HTTPStatus.FORBIDDEN, b"Invalid host", "text/plain; charset=utf-8",
                send_body=self.command != "HEAD",
            )
            return False

        def _check_write_auth(self):
            if not self._check_host():
                return False
            actual_port = self.server.server_address[1]
            expected_origin = f"http://127.0.0.1:{actual_port}"
            origin = self.headers.get("Origin")
            if origin is not None and origin != expected_origin:
                self._drain_small_body()
                self._send_json(HTTPStatus.FORBIDDEN, {"error": "Invalid origin"})
                return False
            supplied = self.headers.get("X-Harness-Token", "")
            if not supplied or not hmac.compare_digest(supplied, token):
                self._drain_small_body()
                self._send_json(HTTPStatus.FORBIDDEN, {"error": "Missing or invalid token"})
                return False
            return True

        def _read_body(self, max_bytes):
            length_raw = self.headers.get("Content-Length")
            if length_raw is None:
                self._send_json(HTTPStatus.LENGTH_REQUIRED, {"error": "Content-Length required"})
                return None
            try:
                length = int(length_raw)
            except ValueError:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Invalid Content-Length"})
                return None
            if length < 0 or length > max_bytes:
                self._send_json(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, {"error": "Request body too large"})
                return None
            return self.rfile.read(length)

        def _serve_media(self, raw_rel, head_only=False):
            rel = unquote(raw_rel)
            if rel not in allowed_media:
                self._send_bytes(HTTPStatus.NOT_FOUND, b"Not found", "text/plain; charset=utf-8", send_body=not head_only)
                return
            path = allowed_media[rel]
            try:
                stat = path.stat()
                total = stat.st_size
            except OSError:
                self._send_bytes(HTTPStatus.NOT_FOUND, b"Not found", "text/plain; charset=utf-8", send_body=not head_only)
                return

            mime = _guess_mime(path)
            byte_range = _parse_range(self.headers.get("Range"), total)
            if byte_range == "invalid":
                self._send_bytes(
                    HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE,
                    b"",
                    mime,
                    extra_headers={"Accept-Ranges": "bytes", "Content-Range": f"bytes */{total}"},
                    send_body=False,
                )
                return

            if byte_range is not None:
                start, end = byte_range
                status = HTTPStatus.PARTIAL_CONTENT
                length = end - start + 1
                extra = {
                    "Accept-Ranges": "bytes",
                    "Content-Range": f"bytes {start}-{end}/{total}",
                }
            else:
                start, end = 0, total - 1
                status = HTTPStatus.OK
                length = total
                extra = {"Accept-Ranges": "bytes"}

            try:
                self.send_response(status)
                self.send_header("Content-Type", mime)
                self.send_header("Content-Length", str(length))
                self.send_header("X-Content-Type-Options", "nosniff")
                for key, value in extra.items():
                    self.send_header(key, value)
                self.end_headers()
                if head_only or length <= 0:
                    return
                with path.open("rb") as fh:
                    fh.seek(start)
                    remaining = length
                    while remaining > 0:
                        chunk = fh.read(min(65536, remaining))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        remaining -= len(chunk)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                return

        def _handle_get(self, head_only=False):
            if not self._check_host():
                return
            path = urlsplit(self.path).path
            if path in ("/", "/compare.html"):
                with lock:
                    page = compare.render_for_server(review_id, token)
                self._send_bytes(
                    HTTPStatus.OK,
                    page.encode("utf-8"),
                    "text/html; charset=utf-8",
                    send_body=not head_only,
                )
                return
            if path == "/favicon.ico":
                self._send_bytes(HTTPStatus.NO_CONTENT, b"", "image/x-icon", send_body=False)
                return
            if path.startswith("/media/"):
                self._serve_media(path[len("/media/"):], head_only=head_only)
                return
            if path == "/api/annotations":
                with lock:
                    items = load_annotations(folder, review_id)
                data = json.dumps({"annotations": items}, ensure_ascii=False).encode("utf-8")
                self._send_bytes(HTTPStatus.OK, data, "application/json; charset=utf-8", send_body=not head_only)
                return
            self._send_bytes(HTTPStatus.NOT_FOUND, b"Not found", "text/plain; charset=utf-8", send_body=not head_only)

        def do_GET(self):  # noqa: N802
            self._handle_get(head_only=False)

        def do_HEAD(self):  # noqa: N802
            self._handle_get(head_only=True)

        def do_POST(self):  # noqa: N802
            path = urlsplit(self.path).path
            if not self._check_write_auth():
                return
            if path == "/api/annotations":
                body = self._read_body(MAX_ANNOTATION_BODY)
                if body is None:
                    return
                try:
                    raw = json.loads(body.decode("utf-8"))
                    with lock:
                        ann, target = save_annotation(folder, review_id, manifest_data, raw)
                        compare.write_compare_html(review_id)
                except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return
                saved = _attach_paths(ann, review_id, target)
                fb_rel = saved["feedback_path"]
                fb_abs = saved["feedback_abs_path"]
                payload = {
                    "annotation": saved,
                    "feedback_path": fb_rel,
                    "feedback_abs_path": fb_abs,
                    "reopen_hash": _reopen_hash(ann),
                }
                if "bundle_path" in saved:
                    payload["bundle_path"] = saved["bundle_path"]
                    payload["bundle_abs_path"] = saved["bundle_abs_path"]
                self._send_json(HTTPStatus.CREATED, payload)
                return
            if path == "/api/dictate":
                body = self._read_body(MAX_DICTATE_BODY)
                if body is None:
                    return
                ctype = (self.headers.get("Content-Type") or "").lower()
                if "wav" in ctype:
                    suffix = ".wav"
                elif "ogg" in ctype:
                    suffix = ".ogg"
                elif "mp4" in ctype or "m4a" in ctype:
                    suffix = ".mp4"
                else:
                    suffix = ".webm"
                result = dictate_audio(body, suffix=suffix)
                self._send_json(HTTPStatus.OK, result)
                return
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

        def do_DELETE(self):  # noqa: N802
            path = urlsplit(self.path).path
            if not self._check_write_auth():
                return
            prefix = "/api/annotations/"
            if path.startswith(prefix):
                ann_id = unquote(path[len(prefix):])
                try:
                    with lock:
                        deleted_id = delete_annotation(folder, ann_id)
                        compare.write_compare_html(review_id)
                except ValueError as exc:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
                    return
                self._send_json(HTTPStatus.OK, {"deleted": deleted_id})
                return
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Not found"})

    server = ThreadingHTTPServer(("127.0.0.1", port), ReviewHandler)
    actual_port = server.server_address[1]
    url = f"http://127.0.0.1:{actual_port}/"
    info = {
        "review_id": review_id,
        "host": "127.0.0.1",
        "port": actual_port,
        "url": url,
        "token": token,
        "allowed_media": tuple(sorted(allowed_media)),
    }
    return server, info


def serve_review(review_id, port=0):
    """Build offline compare.html and serve one review locally on 127.0.0.1."""
    from . import compare

    compare.write_compare_html(review_id)
    server, info = create_review_server(review_id, port=port)
    print(info["url"], flush=True)
    print(f"Serving review '{review_id}' locally on 127.0.0.1 only. Press Ctrl+C to stop.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
