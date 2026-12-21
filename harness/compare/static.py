"""Static compare.html pieces: image sides, previews, checks, feedback and CSS."""
from urllib.parse import quote

from .. import sketch
from .manifest import _esc, _rel_url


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
    scale = max(1.0, max(w, h) / 960.0)
    font_px = max(12.0, max(w, h) / 60.0)
    for ann in side_marks:
        ann_id = _esc(ann["id"])
        numbers = {id(s): n for n, s in sketch.sketch_areas(ann.get("strokes", []))}
        for stroke in ann.get("strokes", []):
            color = _esc(stroke.get("color", "#ff3b30"))
            width_px = float(stroke.get("width_px", 3))
            pts = stroke.get("points", [])
            shape = sketch.shape_of(stroke)
            if shape != "free" and pts:
                xy = [(float(p["x"]), float(p["y"])) for p in pts]
                for line in sketch.shape_polylines(shape, xy, sketch.arrow_head_len(width_px, scale)):
                    coord_str = " ".join(f"{x:.2f},{y:.2f}" for x, y in line)
                    elems.append(
                        f'<polyline data-mark-id="{ann_id}" points="{coord_str}" '
                        f'fill="none" stroke="{color}" stroke-width="{width_px:.2f}" '
                        'stroke-linecap="round" stroke-linejoin="round" vector-effect="non-scaling-stroke" />'
                    )
                text = _esc(sketch.badge_text(numbers[id(stroke)], stroke.get("label")))
                if shape == "rect":
                    tx, ty, anchor = min(xy[0][0], xy[-1][0]), min(xy[0][1], xy[-1][1]) - font_px * 0.35, "start"
                    if ty - font_px < 0:
                        ty = min(xy[0][1], xy[-1][1]) + font_px * 1.1
                else:
                    tx, ty, anchor = xy[0][0], xy[0][1] + font_px * 0.35, "middle"
                elems.append(
                    f'<text data-mark-id="{ann_id}" x="{tx:.2f}" y="{ty:.2f}" text-anchor="{anchor}" '
                    f'font-size="{font_px:.1f}" font-family="system-ui, sans-serif" font-weight="700" '
                    f'fill="{color}" stroke="#111827" stroke-width="{font_px / 6:.2f}" paint-order="stroke">{text}</text>'
                )
                continue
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
        '<div class="tool-group" role="group" aria-label="Sketch tool">'
        '<button type="button" class="ctrl-btn ctrl-btn-sm tool-btn" data-tool="free" aria-pressed="true" title="Freehand (F)">Free</button>'
        '<button type="button" class="ctrl-btn ctrl-btn-sm tool-btn" data-tool="rect" aria-pressed="false" title="Labeled box (B)">Box</button>'
        '<button type="button" class="ctrl-btn ctrl-btn-sm tool-btn" data-tool="arrow" aria-pressed="false" title="Arrow (A)">Arrow</button>'
        '<button type="button" class="ctrl-btn ctrl-btn-sm tool-btn" data-tool="text" aria-pressed="false" title="Text label (L)">Label</button>'
        '</div>'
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
        '<span id="ann-draft-info" class="muted mono">Enable Pen (P) and draw directly on the media. Tools: F free, B box, A arrow, L label.</span>'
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
.tool-group { display: inline-flex; align-items: center; gap: 3px; }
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


def _fmt_ms_sec(ms, signed=False):
    sec = ms / 1000.0
    if signed and sec > 0:
        return f"+{sec:.3f} s"
    return f"{sec:.3f} s"
