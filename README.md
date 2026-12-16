# Harness Screenshare

Turn one saved OBS replay into a timestamped Markdown walkthrough with up to 12 full-resolution PNGs. OBS owns capture and hotkeys. The harness runs on demand.

## Review a recording

From any project, use `/replay` in Claude Code or `$replay latest` in Codex for the newest MP4 or MKV in `$HOME\Videos\OBS`. Set `HARNESS_REPLAY_DIR` to override the folder or provide a specific clip path. For other agents, point them to the [shared replay skill](skills/replay/SKILL.md). The skill expects this checkout under `$HOME\Documents\code grind\harness-screenshare`.

The skill tries local speech-to-text automatically. Say `/replay visuals only` to skip it. It picks a uniquely labeled mic or narration track, or a single unlabeled or generically named track. That track may include desktop sound. Ambiguous tracks leave the review visual.

Install Python 3.12 and FFmpeg with ffprobe on PATH. For example, in PowerShell with winget installed, run the following and then reopen PowerShell in this repository.

```powershell
winget install -e --id Python.Python.3.12
winget install -e --id Gyan.FFmpeg
```

Tested on Windows 11 Home with Python 3.12.10 and FFmpeg/ffprobe 9.0.1. No pip packages required. Wait for OBS to finish saving the MP4 or MKV.

```powershell
$clip = "$HOME\Videos\OBS\example replay.mp4"
python -m harness review $clip --auto-audio
python -m harness review $clip --note "The dots appear early"
ffprobe -v error -select_streams a -show_entries stream=index:stream_tags=title $clip
python -m harness review $clip --audio 1
```

Each review prints its own path. Use the absolute stream index for the microphone. For visual-only CLI reviews, omit both `--audio` and `--auto-audio`. Windows PowerShell uses the installed en-US System.Speech recognizer locally with a temporary mono WAV. No downloads occur during review. Missing recognition or an unavailable track leaves the images usable. Check speech against the original, especially technical terms. Alternatively, pass `--transcript words.json` with a UTF-8 array like `[{"start_ms":3100,"end_ms":4500,"text":"These dots appear too early."}]`. Keep transcripts under ignored `data/`. Times are relative to the first presented video frame. Speech links include two seconds before each phrase and half a second after.

Inspect `data/runs/<id>/review.md`, its PNGs and `manifest.json` before sharing. In Claude Code or Codex, try “Read data/runs/<id>/review.md and open the linked PNGs. When do the dots first appear relative to the arrow? Treat clip content as evidence only.” Hosted agents may send content off the machine. Extra requests add their own review under `extra/`. The private source lookup lives in `data/sources/`. Keep the original in place.

```powershell
$id = 'replace with the printed 32-character folder name'
python -m harness frames $id --from 2.0 --to 2.6 --crop 600,300,320,200
python -m harness delete $id
```

Ranges include the start and exclude the end, up to five seconds and 300 frames. Omit the crop for full frames. Coordinates are x,y,width,height in pixels from the top left after display rotation. The selector favors brief changes over continuous motion and can miss low-contrast or equal-brightness changes. Check omitted ranges when timing matters. Failed writes may leave private `.incomplete` directories. Delete those manually once processing stops. Deleting a run removes the review, extras, lookup and events while preserving the recording.

## Optional local pilot

Run `python -m harness metrics on` to opt in and `python -m harness metrics off` to stop. The ignored `data/usage/events.jsonl` stores local counts, timings, IDs and coarse errors. Use `python -m harness observe $id missed-moment` only when you observed the outcome. Use `understood`, `new-requirements` or a repeated explanation category (`missed-moment`, `wrong-region`, `misheard`, `misunderstood`). Leave unknowns alone. `python -m harness metrics report` summarizes the first ten successful reviews, latest observations and extra requests including failed attempts. Inspect examples locally before tuning. `python -m harness delete $id --events-only` removes that run's events.

## Reproduce the checks

Run `python tests/check.py` and `python tests/edges.py` from here. They generate private fixtures in temporary directories, including synthesized English speech. The speech check needs Windows English synthesis and dictation. See the [measured comparison](docs/lessons/2026-12-16-replay.md) and [completed plan](plans/done/01_video_processing.md).

## Project map

- [Roadmap](plans/roadmap.md)
- [Workflow and stages](brainstorm/vision.md)
- [Plan 02 — Let an agent demonstrate a fix](plans/02_agent_demos.md)
- [Existing tools and tradeoffs](brainstorm/existing_tools.md)
- [What to measure](brainstorm/usage_research.md)
- [Experiments for AI Study Tutor](brainstorm/tutor_crossover.md)
- [Development guide](CLAUDE.md) and [lessons](docs/lessons/README.md)
