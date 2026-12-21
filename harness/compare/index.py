"""Revision history links and the local data/reviews/index.html."""
import json
import os
from pathlib import Path
from urllib.parse import quote

from .. import feedback
from ..usage import ROOT
from .manifest import (
    SIDES,
    VIDEO_EXTS,
    _esc,
    _is_reparse_point,
    resolve_relative_path,
    validate_review_id,
)
from .static import CSS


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
