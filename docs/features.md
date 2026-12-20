# Features

Existing features from Plans 01–02 are still to be backfilled under their category headers below.

## Replay capture & analysis

_To be populated from existing codebase._

## Agent demonstrations & comparisons

_To be populated from existing codebase._

## Review & feedback

- **Agent-visible feedback bundles** — Renders saved review pen marks into clean/marked/cropped PNGs and a compact `feedback.md` brief so any coding agent can inspect what was drawn.
  - Automatically writes `data/reviews/<id>/feedback/<mark-id>/{feedback.md, marked.png, clean.png}` (plus `crop.png` when zoomed below 85% of the frame) whenever a mark is saved via `--serve` or imported via CLI.
  - Uses pure-Python PNG decoding/encoding with FFmpeg fallback for video clips and non-PNG images, keeping originals and `manifest.json` untouched.
  - Rasterizes anti-aliased strokes with a subtle dark halo and enforces symlink/junction containment and 4-space-indented untrusted text in `feedback.md`.
  - Supports rebuilding bundles for existing marks with `python -m harness feedback <id> --render`, and removes the bundle folder when a mark is deleted.

## Workflow & measurement

_To be populated from existing codebase._

## Proposed features

- **Single-target annotate & sketch mode (`harness annotate`)** — Open one screenshot or OBS replay in the pen and dictation viewer without a before/after manifest, and save an agent-visible feedback bundle.
  - Reuses the local loopback server, pen canvas, local Windows dictation, and `render_feedback` bundle renderer on a single image or video clip.
  - Anchors marks to video time while paused (Stage 2 of [vision.md](../brainstorm/vision.md)).
  - Provides an immediate offline way to sketch a rough UI layout on a screenshot and discuss it with a coding agent.

- **Agent demo scaffolding & `/demo` skill** — Let any coding agent generate before/after `compare` reviews without hand-writing `manifest.json`.
  - Adds a CLI helper (e.g. `harness compare init`) to scaffold a valid v1 manifest from before/after images or clips.
  - Adds a shared `skills/demo/SKILL.md` alongside `skills/replay/SKILL.md`.
  - Splits the ~4,000-line `harness/compare.py` into smaller modules (manifest, static HTML, motion JS, review index).

- **Sketch tools for rough UI layouts** — Extend the pen toolbar beyond freehand strokes so rough layout wireframes are easier to draw and read.
  - Adds rectangle, arrow, and text-label tools alongside freehand drawing.
  - Stores structured shapes in mark JSON and renders them cleanly into `marked.png`.
  - Supports multiple labeled areas in one sketch so the agent can ask focused questions about each region.

- **Live screen share & interactive UI sketching (end goal)** — Share the screen and draw rough UI sketches directly so the AI can see the layout, ask what matters, and iterate together.
  - Opt-in visible live window with pause and discard controls to remove the manual capture step.
  - Agent approximates the sketched layout rather than treating it as pixel-exact, then asks clarifying questions about priorities before implementing.
  - Loops directly into agent demos to verify each UI iteration.
