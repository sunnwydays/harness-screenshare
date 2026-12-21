"""Clip and frame-sequence sides with the synced viewer script."""
from pathlib import Path

from .manifest import SIDES, VIDEO_EXTS, _esc
from .static import _fmt_ms_sec, _media_url, _render_preview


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
  const toolBtns = Array.from(document.querySelectorAll(".tool-btn"));
  const MAX_LABEL_LEN = 80;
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
    tool: "free",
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

  function shapeOf(stroke) {
    const s = stroke && stroke.shape;
    return s === "rect" || s === "arrow" || s === "text" ? s : "free";
  }

  function shapePolylines(shape, pts, headLen) {
    if (shape === "text" || !pts.length) return [];
    const a = pts[0];
    const b = pts[pts.length - 1];
    if (shape === "rect" && pts.length >= 2) {
      return [[a, [b[0], a[1]], b, [a[0], b[1]], a]];
    }
    if (shape === "arrow" && pts.length >= 2) {
      const len = Math.hypot(b[0] - a[0], b[1] - a[1]);
      if (len < 1e-6) return [[a, b]];
      const head = Math.min(headLen, len * 0.6);
      const ang = Math.atan2(b[1] - a[1], b[0] - a[0]);
      const spread = 28 * Math.PI / 180;
      const left = [b[0] - head * Math.cos(ang - spread), b[1] - head * Math.sin(ang - spread)];
      const right = [b[0] - head * Math.cos(ang + spread), b[1] - head * Math.sin(ang + spread)];
      return [[a, b], [left, b, right]];
    }
    return [pts];
  }

  function areaNumbers(strokes) {
    const nums = new Map();
    for (const st of strokes || []) {
      if (shapeOf(st) !== "free") nums.set(st, nums.size + 1);
    }
    return nums;
  }

  function badgeText(num, label) {
    let text = String(num);
    const clean = String(label || "").split(/\s+/).filter(Boolean).join(" ");
    if (clean) text += " " + (clean.length > 40 ? clean.slice(0, 37) + "..." : clean);
    return text;
  }

  function badgeAnchor(shape, pts, fontPx) {
    if (shape === "rect" && pts.length >= 2) {
      const x = Math.min(pts[0][0], pts[pts.length - 1][0]);
      const top = Math.min(pts[0][1], pts[pts.length - 1][1]);
      const y = top - fontPx * 0.35 - fontPx < 0 ? top + fontPx * 1.1 : top - fontPx * 0.35;
      return { x, y, anchor: "start" };
    }
    return { x: pts[0][0], y: pts[0][1] + fontPx * 0.35, anchor: "middle" };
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
      const nums = areaNumbers(ann.strokes);
      const scale = Math.max(1, Math.max(targetW, targetH) / 960);
      const fontPx = Math.max(12, Math.max(targetW, targetH) / 60);
      for (const stroke of ann.strokes || []) {
        const pts = stroke.points || [];
        if (!pts.length) continue;
        const color = stroke.color || "#ff3b30";
        const widthPx = Number(stroke.width_px) || 3;
        const shape = shapeOf(stroke);
        if (shape !== "free") {
          const xy = pts.map((p) => [
            p.nx !== undefined ? p.nx * targetW : p.x,
            p.ny !== undefined ? p.ny * targetH : p.y,
          ]);
          for (const line of shapePolylines(shape, xy, Math.max(10, widthPx * 3.5) * scale)) {
            const pl = document.createElementNS(SVG_NS, "polyline");
            pl.setAttribute("data-mark-id", ann.id);
            pl.setAttribute("points", line.map((q) => q[0].toFixed(2) + "," + q[1].toFixed(2)).join(" "));
            pl.setAttribute("fill", "none");
            pl.setAttribute("stroke", color);
            pl.setAttribute("stroke-width", widthPx.toFixed(2));
            pl.setAttribute("stroke-linecap", "round");
            pl.setAttribute("stroke-linejoin", "round");
            pl.setAttribute("vector-effect", "non-scaling-stroke");
            if (isActive) pl.setAttribute("class", "mark-active");
            svg.appendChild(pl);
          }
          const pos = badgeAnchor(shape, xy, fontPx);
          const t = document.createElementNS(SVG_NS, "text");
          t.setAttribute("data-mark-id", ann.id);
          t.setAttribute("x", pos.x.toFixed(2));
          t.setAttribute("y", pos.y.toFixed(2));
          t.setAttribute("text-anchor", pos.anchor);
          t.setAttribute("font-size", fontPx.toFixed(1));
          t.setAttribute("font-family", "system-ui, sans-serif");
          t.setAttribute("font-weight", "700");
          t.setAttribute("fill", color);
          t.setAttribute("stroke", "#111827");
          t.setAttribute("stroke-width", (fontPx / 6).toFixed(2));
          t.setAttribute("paint-order", "stroke");
          t.textContent = badgeText(nums.get(stroke), stroke.label).toUpperCase();
          svg.appendChild(t);
          continue;
        }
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
    const nums = areaNumbers(state.draft.strokes);
    for (const stroke of state.draft.strokes) {
      const pts = stroke.points;
      if (!pts.length) continue;
      ctx.strokeStyle = stroke.color;
      ctx.fillStyle = stroke.color;
      ctx.lineWidth = stroke.width_px;
      ctx.lineCap = "round";
      ctx.lineJoin = "round";
      const shape = shapeOf(stroke);
      if (shape !== "free") {
        const xy = pts.map((p) => [p.nx * rect.width, p.ny * rect.height]);
        for (const line of shapePolylines(shape, xy, Math.max(10, stroke.width_px * 3.5))) {
          ctx.beginPath();
          ctx.moveTo(line[0][0], line[0][1]);
          for (let i = 1; i < line.length; i++) ctx.lineTo(line[i][0], line[i][1]);
          ctx.stroke();
        }
        const fontPx = 13;
        const pos = badgeAnchor(shape, xy, fontPx);
        ctx.font = "700 " + fontPx + "px system-ui, sans-serif";
        ctx.textAlign = pos.anchor === "middle" ? "center" : "left";
        ctx.lineWidth = 3;
        ctx.strokeStyle = "#111827";
        const text = badgeText(nums.get(stroke), stroke.label).toUpperCase();
        ctx.strokeText(text, pos.x, pos.y);
        ctx.fillText(text, pos.x, pos.y);
        ctx.textAlign = "left";
        continue;
      }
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
      const toolHint = {
        free: "draw freehand",
        rect: "drag a box around an area, then label it",
        arrow: "drag an arrow from the tail to the target",
        text: "click where a text label belongs",
      }[state.tool];
      annDraftInfo.textContent = state.penActive
        ? "Pen active — " + toolHint + " (video stays paused)."
        : "Enable Pen (P) and draw directly on the media. Tools: F free, B box, A arrow, L label.";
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
    const areaCount = areaNumbers(state.draft.strokes).size;
    if (areaCount) parts.push(areaCount + " numbered area" + (areaCount === 1 ? "" : "s"));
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

  function askLabel(message) {
    const raw = window.prompt(message, "");
    if (raw === null) return "";
    return raw.split(/\s+/).filter(Boolean).join(" ").slice(0, MAX_LABEL_LEN);
  }

  function setTool(tool) {
    if (!["free", "rect", "arrow", "text"].includes(tool)) return;
    state.tool = tool;
    for (const btn of toolBtns) {
      btn.setAttribute("aria-pressed", btn.getAttribute("data-tool") === tool ? "true" : "false");
    }
    if (!state.penActive) setPenMode(true);
    updateDraftUI();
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
      const tool = state.tool;
      let label = "";
      if (tool === "text") {
        label = askLabel("Label text for this spot:");
        if (!label) return;
      }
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
      if (tool !== "free") stroke.shape = tool;
      if (tool === "rect" || tool === "arrow") stroke.points.push({ x: pt.x, y: pt.y, nx: pt.nx, ny: pt.ny });
      if (label) stroke.label = label;
      state.draft.strokes.push(stroke);
      if (tool === "text") {
        sizeAndDrawDraft(sideObj);
        updateDraftUI();
        return;
      }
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
      if (state.currentStroke.shape) {
        pts[1] = { x: pt.x, y: pt.y, nx: pt.nx, ny: pt.ny };
        sizeAndDrawDraft(sideObj);
        return;
      }
      const prev = pts[pts.length - 1];
      if (Math.hypot(pt.x - prev.x, pt.y - prev.y) < 0.5) return;
      pts.push({ x: pt.x, y: pt.y, nx: pt.nx, ny: pt.ny });
      sizeAndDrawDraft(sideObj);
    });
    function finishStroke(ev) {
      if (!state.drawing) return;
      const done = state.currentStroke;
      state.drawing = false;
      state.currentStroke = null;
      try { canvas.releasePointerCapture(ev.pointerId); } catch (_) {}
      if (done && done.shape) {
        const a = done.points[0];
        const b = done.points[1];
        if (Math.hypot(b.x - a.x, b.y - a.y) < 4) {
          state.draft.strokes.pop();
          if (!state.draft.strokes.length) {
            clearDraft();
            return;
          }
        } else {
          const label = askLabel(done.shape === "rect" ? "Label this area (optional):" : "Label this arrow (optional):");
          if (label) done.label = label;
        }
      }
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
  for (const btn of toolBtns) {
    btn.addEventListener("click", () => setTool(btn.getAttribute("data-tool")));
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
    const toolKeys = { f: "free", b: "rect", a: "arrow", l: "text" };
    const toolKey = toolKeys[String(e.key).toLowerCase()];
    if (toolKey && !e.ctrlKey && !e.metaKey && !e.altKey) {
      e.preventDefault();
      setTool(toolKey);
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
