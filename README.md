# Harness Screenshare

Show a coding agent a bug by saving an OBS replay and talking through it. The first version will turn one local clip into a short, timestamped walkthrough that Claude Code or Codex can read from disk.

**Status** — Planning only. There is no recorder, processor or telemetry running here.

Start with the [stage-one plan](plans/01_video_processing.md). The first deliverable is a repeatable test with a tiny visual change that uniform sampling misses.

## What the agent should see

Suppose you say “those dots appear too early” after an arrow starts drawing. The walkthrough should show the clean frame, the dots and the moving arrow, each with its time. The agent can inspect more frames from the original if needed.

OBS owns recording and replay hotkeys. The harness will read a selected file, write a review under `data/`, and leave the original in place. A coding agent sees the review when you direct it there. Sharing it with a hosted model can send the selected content off the machine.

## Project map

- [Workflow and stages](brainstorm/vision.md)
- [Plan 02 — Let an agent demonstrate a fix](plans/02_agent_demos.md)
- [Existing tools and tradeoffs](brainstorm/existing_tools.md)
- [What to measure](brainstorm/usage_research.md)
- [Experiments for AI Study Tutor](brainstorm/tutor_crossover.md)
- [Development guide](CLAUDE.md) and [lessons](docs/lessons/README.md)
