# 01 — Review a narrated OBS replay locally

**Status** — Complete. Verified on Windows with `python tests/check.py` and `python tests/edges.py`. See the [comparison](../../docs/lessons/2026-12-16-replay.md).

## Outcome

Given one saved recording, produce a small review a coding agent can open directly. A silent replay with a typed description must work too. Preserve frame timing and enough context to distinguish a defect from normal motion.

Proposed interface, shown in PowerShell from the repository root:

```powershell
python -m harness review "$HOME\Videos\OBS\example replay.mp4" --note "The dots appear early"
python -m harness frames <run-id> --from 2.0 --to 2.6 --crop 600,300,320,200
```

Use Python's standard library with FFmpeg and ffprobe as the initial candidate. These tools already handle video decoding and timestamps on Windows. Add a local speech engine behind a small adapter after measuring the visual baseline. Defer a viewer, background watcher, agent server and live capture.

## Build order

### 1. Establish a baseline before tuning

- Generate a deterministic 12-second, 1080p60 clip of a dark panel. At 2.20 s, show two small blue dots for six frames. At 2.30 s draw arrows over 400 ms. Include a separate scrolling region. Save the expected times and pixel bounds in a test fixture.
- Add a matching control without the dots, a static clip and a synthetic timestamped sentence at 3.1 s referring to the earlier dots. Keep the expected locations out of the selector.
- Compare against 12 evenly spaced frames, one at each half-second. Record which events a reviewer can see with the same image budget. Use decoded pixels in the known test region to verify the fixture survived encoding.

### 2. Produce the first review

- Accept one explicit file. Probe streams, duration, dimensions and actual presentation timestamps. Handle spaces and non-ASCII paths, rotation, variable frame rate, missing audio, and a file still being written. Return actionable errors for a failed probe or missing binary.
- Generate a random run ID. Stream decoded frames through memory and retain candidate times. Extract selected images at source resolution in a second pass. Never modify or duplicate the original video.
- Write `data/runs/<id>/` with `review.md`, `manifest.json` and relative PNG paths. Publish after successful writes. Distinguish incomplete runs. Keep the local source path in a private lookup outside the shareable review.
- For each selection include source time in milliseconds, selection reason, full frame dimensions, optional crop rectangle in source pixels and linked speech segment IDs. Include an overview frame for orientation. Keep the review usable without a specific model or plugin.

### 3. Catch small changes cheaply

- Compare small tiles at native resolution on adjacent frames. Keep a coarse overall change score separately. A tiny change can disappear when averaged across the screen. Measure codec noise using the control.
- Group consecutive changes in the same area into events. Reserve before, onset and after views for short events. Collapse repeated idle frames and limit long scrolling sequences. Deduplicate similar views while protecting distinct moments in a flagged region.
- Start with a soft budget of 12 images including crops. Report omitted time ranges. Let the agent retrieve nearby frames at native cadence using the second command, with bounded time and crop coordinates. Report if the source has moved.
- Measure runtime, peak memory and selected image count. Compare the event coverage with step 1 before adding any model-based selection.

### 4. Align speech

- Support an optional typed note and timestamped transcript fixture first. Trial local transcription such as faster-whisper with a documented model download. Keep inference local. Make track selection explicit when microphone and desktop audio are separate.
- Link each sentence to nearby visual events, including events just before the words. Test a late “these dots” and a silent gesture. Preserve the original wording and timestamps. Flag unavailable transcription without losing the visual review.
- Verify timing with a generated spoken test clip as well as the deterministic transcript fixture. Check for drift when audio and video start at different times.

### 5. Learn from repeated use

Implement the [local measurement pilot](../../brainstorm/usage_research.md). Show how to open a review in Claude Code or Codex, request extra frames and delete a run. Document installation, tested versions, offline behavior and the real commands in the README.

## Done when

Keep the source timestamps and crop coordinates available for [later paired reviews](../02_agent_demos.md). Building that viewer is outside this milestone.

- A repeatable Windows test generates the fixtures, runs the CLI and validates the review links, ordered timestamps and crop bounds. The dot example shows a clean frame, a dots-only frame and an arrow frame within the initial budget. The control has no false dot event.
- The static fixture yields one visual view. Silent, narrated and late-reference cases produce usable reviews. A speech failure leaves the image output usable and explains what happened.
- Extra frames can be retrieved from the original. Missing or malformed inputs leave no completed review. Input hashes are unchanged. Private outputs are ignored by Git.
- Document the measured comparison with uniform sampling, including any misses and the test machine. Report the actual checks run. Real-world feedback can continue after this plan closes.
