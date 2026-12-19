# 02 — Let an agent demonstrate a fix

**Status** — Complete follow-up to [local replay processing](01_video_processing.md). §1 ("Show one change"), §2 ("Demonstrate motion"), and §3 ("Let Sunny try it and respond") are complete and verified with `python tests/compare.py`, `python tests/compare_motion.py`, and `python tests/compare_feedback.py`.

## The review loop

Sunny shows a problem. The coding agent reproduces it in an isolated test, captures the original, makes the change and repeats the test. Sunny opens one local review, sees what changed and can mark anything still wrong. The agent can repeat the same case without asking Sunny to reconstruct it.

Each project owns its fixtures, browser and assertions. The harness reads a local comparison folder. It needs no access to the user's desktop, project server or study data. The tutor's browser runner is the first candidate producer. Use synthetic files to develop the viewer independently.

## Now: screenshots at the end of a chat

The tutor already does a small version of this (added 2026-12-16). After a visible UI change, its agent captures each affected screen with `npm run test:browser -- --check shot --route <page> --keep` and ends the reply with a link to one labelled grid, plus the plan if it worked from one. PNGs are kept in its ignored `data/shots/<date_time>/`. Wrapping up requires no look at them, so they add no fixed token cost. The agent can still view screenshots while working.

For every other project (added 2026-12-17), the [screenshot rule](../../rules/screenshots.md) goes in each agent's global instructions, and `harness/grid.py` tiles whatever the project captured. Still to try after real uses:

- A skill next to `/replay`, if the rule alone gets skipped. `/replay` is Sunny showing the agent; this is the agent showing Sunny.
- Before and after in one grid, with a line saying what to check.
- The viewer below reading the same folders.

## 1. Show one change (done)

Implemented in `harness/compare.py` (`python -m harness compare <id>`) and verified with `python tests/compare.py`. Writes an offline, static `compare.html` under `data/reviews/<id>/` with path containment, HTML escaping, matched-scale display, crop/full-image links, explicit missing/mock/expired/unverified states, and regression check history.

- Define a small versioned manifest under `data/reviews/<id>/`. Include a title, expected behavior, what to watch, fixture and viewport, plus the result and scope of each check. Use explicit passed, failed and unverified states. Keep the original result visible when a regression check fails before the fix and passes afterward.
- Give each side a revision, description of any local edits, relative media path, capture type and optional verified preview URL. Validate paths against the review folder. Render descriptions as plain text. Keep media local, bind any viewer server to loopback and serve only the selected review.
- Show labeled before and after images at matching scale. Preserve access to the full image when showing a crop. If the baseline is missing, label the available side and explain the gap. Never substitute a recreated mock without labeling it.
- Return one clickable local URL or file link with a short observation. Keep the saved comparison readable after a temporary preview shuts down.

## 2. Demonstrate motion (done)

Extended `harness/compare.py` (`python -m harness compare <id>`) and verified with `python tests/compare_motion.py` in headless Chrome using the blue-dot fixture. Keeps static v1 image pairs zero-JS while rendering offline `file://` motion comparisons with SHA-256 CSP, trigger-aligned timelines, lead-in and original elapsed readouts, `REAL-TIME` / `SIMULATED` badges, synchronized play/pause/replay/scrub/step/0.5× controls, `#t=<ms>` reopen hashes, ended-side last-frame holding without stretching, missing-frame reporting, path-escape rejection, and XSS checks.

- Have the producer capture its own test page twice with identical inputs. Store the time of the triggering action in each clip or frame sequence. Label real-time and simulated playback. Keep the lead-in and original elapsed times.
- Align the two timelines at the trigger. Provide play, pause, replay, synchronized scrubbing, frame stepping and half speed. When one side ends, mark it ended and hold its last frame. Avoid stretching one clip to fit the other.
- Use the blue-dot fixture from plan 01. Show the unwanted dots before the beat on one side and a clean region on the other. Confirm both arrows finish. Include a deliberate delay in one test pair to catch synchronization that hides latency.

## 3. Let Sunny try it and respond (done)

Implemented in `harness/feedback.py`, `harness/compare.py`, and `harness/__main__.py`, and verified with `python tests/compare_feedback.py` in headless Chrome. Supports interactive previews with `before`/`after`/`mock` labels, try-it actions, simulated disclosures, and expired-URL offline fallback; single-review loopback server (`compare <id> --serve`) with CSRF token, exact media allowlisting, HTTP `Range` seeking, pen annotations saved under `data/reviews/<id>/feedback/`, local Windows dictation, clean original toggle, CLI `feedback` import, zero-JS static SVG mark rendering, revision history via `previous_review`, and zero-JS local review index (`reviews` CLI / `data/reviews/index.html`).

- Offer an interactive link when behavior is easier to judge by trying it. Label before, after or mock, include the action to try and say what is simulated. Keep the comparison available if a preview URL expires.
- Reuse the single-clip annotation controls. Pausing and drawing should save the review ID, side, source timestamp, coordinates relative to the original media and optional dictated or typed comment. Preserve clean originals. Let Sunny explicitly share a local feedback path with the agent.
- Link each revision to its previous review so follow-ups retain context. Once several reviews accumulate, add a local list with titles, check outcomes and links to reopen each comparison.

## Acceptance checks (done)

- [x] A generated image pair opens without the tutor installed. Missing media, an expired preview and an unverified check are visibly distinguishable from success. Paths outside the review folder are rejected. (`tests/compare.py`)
- [x] Clips with different lead-ins align at the triggering action. After seeking, stepping or replaying, both sides display the expected frames within one source frame. A deliberate delay remains visible. (`tests/compare_motion.py`)
- [x] A mark on the after side reopens on that side at the correct time and location after resizing. A second review preserves the first. Sharing is explicit. (`tests/compare_feedback.py`)
- [x] Document how to produce and reopen a review. During the [usage pilot](../../brainstorm/usage_research.md), distinguish a missed defect from a new design preference. Track whether the agent could act on the saved evidence without asking Sunny to repeat the demonstration. (`README.md`)
