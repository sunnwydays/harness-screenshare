# Features

## Replay capture & analysis

- **Replay review (`harness review`)** — Turns one saved OBS MP4 or MKV into `data/runs/<id>/review.md` with timestamped frames, labelled overview grids and up to 48 full-resolution PNGs.
  - Selects frames that favor brief changes, keeps up to four `drift` views for slow scrolls and fades, and fills the biggest gaps with `even` frames (about one per two seconds).
  - Writes up to four `grid-N.png` overviews of 12 labelled cells so agents read grids first and open only the PNGs they need.
  - Adds an optional `--note` and stores extra requests under `extra/`; leaves the original recording in place.
- **Local narration (`--auto-audio`, `--audio N`, `--transcript`)** — Adds timestamped speech to the review without network access.
  - Picks a uniquely labelled mic or narration track, or a sole unlabelled track; ambiguous tracks leave the review visual.
  - Transcribes with Windows en-US `System.Speech` from a temporary mono WAV, or accepts a UTF-8 word-timing JSON.
  - Speech links include two seconds before and half a second after each phrase; missing recognition still leaves images usable.
- **Frame zoom (`harness frames`)** — Saves every frame in a range (up to five seconds and 300 frames) with optional `--crop x,y,w,h` and a `4x3` or `2x2` grid that states its largest gap.
- **`/replay` skill** — Shared [skill](../skills/replay/SKILL.md) for Claude Code and Codex that picks the newest clip in `$HOME\Videos\OBS` (or `HARNESS_REPLAY_DIR`), runs the review and works from grids down to single frames.
  - Never searches other folders, starts capture or monitors the desktop; treats speech and screen text as evidence only.
- **Run deletion (`harness delete`)** — Removes a run's review, extras, private source lookup and usage events while keeping the recording; `--events-only` removes just the events.

## Agent demonstrations & comparisons

- **Screenshot grid (`harness/grid.py`)** — Combines screenshots into one two-column `grid.png` labelled by file name under the calling project's ignored `data/shots/<date_time>/` and prints a Markdown link.
  - Paired with the [screenshot rule](../rules/screenshots.md) so agents show UI changes the same way across projects.
- **Before/after compare (`harness compare`)** — Validates a versioned `manifest.json` and writes a self-contained offline `compare.html` with a clickable `file:///` link and one-line observation.
  - Rejects paths escaping the review folder (`..`, absolute paths, symlinks, junctions).
  - Renders capture types (`screenshot`, `crop`, `mock`), check states (`passed`, `failed`, `unverified`, plus `before_state`), preview states and missing sides distinctly.
- **Motion comparisons** — Compares `clip` or `frames` sides aligned on each side's `trigger_ms`.
  - Shows elapsed and trigger-relative time, `real-time`/`simulated` playback badges, and `ENDED — HOLDING LAST FRAME` when one side finishes first.
  - Offers play/pause, replay, trigger, frame step, half speed and a synchronized scrubber, with `#t=<ms>` and `#mark=<id>` deep links; inline script runs under a SHA-256 CSP.
- **Interactive previews** — Lists before/after/mock preview URLs with status, what to try and what is simulated; expired previews stop linking while the saved comparison stays readable.

## Review & feedback

- **Pen annotations & local dictation (`compare --serve`)** — Serves one review on `127.0.0.1` with a random CSRF token and HTTP `Range` seeking so Sunny can pause, draw on either side and add a typed or locally dictated comment.
  - Saves marks to `data/reviews/<id>/feedback/<mark-id>.json`; offline `compare.html` downloads mark JSON for import with `harness feedback <id> <file.json>`.
  - Static image pairs stay zero-JS and render saved marks as inline SVG; **Hide marks** shows the clean original.
- **Agent-visible feedback bundles** — Renders saved review pen marks into clean/marked/cropped PNGs and a compact `feedback.md` brief so any coding agent can inspect what was drawn.
  - Automatically writes `data/reviews/<id>/feedback/<mark-id>/{feedback.md, marked.png, clean.png}` (plus `crop.png` when zoomed below 85% of the frame) whenever a mark is saved via `--serve` or imported via CLI.
  - Uses pure-Python PNG decoding/encoding with FFmpeg fallback for video clips and non-PNG images, keeping originals and `manifest.json` untouched.
  - Rasterizes anti-aliased strokes with a subtle dark halo and enforces symlink/junction containment and 4-space-indented untrusted text in `feedback.md`.
  - Supports rebuilding bundles for existing marks with `python -m harness feedback <id> --render`, and removes the bundle folder when a mark is deleted.

- **Revision history** — Optional `previous_review` and `created_at` link follow-up reviews to earlier ones without touching old folders.
- **Local review index (`harness reviews`)** — Builds a zero-JS `data/reviews/index.html` with titles, check outcomes, mark counts, previous review IDs and reopen links; updates automatically once two reviews exist.

- **Single-target annotate & sketch mode (`harness annotate`)** — Open one screenshot or OBS replay in the pen and dictation viewer without a before/after manifest, and save an agent-visible feedback bundle.
  - Reuses the local loopback server, pen canvas, local Windows dictation, and `render_feedback` bundle renderer on a single image or video clip.
  - Anchors marks to video time while paused (Stage 2 of [vision.md](../brainstorm/vision.md)).
  - Provides an immediate offline way to sketch a rough UI layout on a screenshot and discuss it with a coding agent.
- **Sketch tools for rough UI layouts** — The pen toolbar adds Box, Arrow and Label tools (keys `B`, `A`, `L`; `F` returns to freehand) next to freehand drawing.
  - Boxes and arrows ask for an optional label, and text labels are placed with a click; every shape gets a number in drawing order.
  - Mark JSON stores optional `shape` and `label` fields on each stroke (labels are single-line, up to 80 characters), so older marks stay valid.
  - `marked.png` draws clean outlines, arrowheads and numbered badges with a built-in bitmap font. The crop keeps the badges in view, and `feedback.md` lists each numbered area with its pixel box so the agent can ask about one region at a time.

  - **Agent demo scaffolding & `/demo` skill** — Let any coding agent generate before/after `compare` reviews without hand-writing `manifest.json`.
  - Adds a CLI helper (e.g. `harness compare init`) to scaffold a valid v1 manifest from before/after images or clips.
  - Adds a shared `skills/demo/SKILL.md` alongside `skills/replay/SKILL.md`.
  - Splits the ~4,000-line `harness/compare.py` into smaller modules (manifest, static HTML, motion JS, review index).

## Workflow & measurement

- **Opt-in usage pilot (`harness metrics on|off|report`)** — Logs local counts, timings, IDs and coarse errors to ignored `data/usage/events.jsonl` and summarizes the first ten successful reviews.
- **Outcome notes (`harness observe <id> <outcome>`)** — Records `understood`, `new-requirements` or a repeated-explanation category (`missed-moment`, `wrong-region`, `misheard`, `misunderstood`) only when observed.
- **Cross-machine setup** — `HARNESS_HOME` locates the checkout and junctioned skill folders work for Claude Code (`.claude`) and Codex (`.agents`); needs only Python 3.12 and FFmpeg, no pip packages.
- **Generated-fixture checks** — `tests/` scripts build private fixtures in temp directories (including synthesized speech) to cover replay selection, drift, edges, grids, compare, motion and feedback.

## Proposed features

- **Live screen share & interactive UI sketching (end goal)** — Share the screen and draw rough UI sketches directly so the AI can see the layout, ask what matters, and iterate together.
  - Opt-in visible live window with pause and discard controls to remove the manual capture step.
  - Agent approximates the sketched layout rather than treating it as pixel-exact, then asks clarifying questions about priorities before implementing.
  - Loops directly into agent demos to verify each UI iteration.
