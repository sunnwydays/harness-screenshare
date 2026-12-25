# 03 — Explore Playwright and Stagehand for browser testing

**Status** — Proposed for discussion on December 24, 2026. No experiment has run under this plan. Start with [the handoff](../brainstorm/playwright/HANDOFF.md), [tool notes](../brainstorm/playwright/tools.md) and [the Muse walkthrough](../brainstorm/playwright/muse-testing.md).

**Decision** — What should Harness standardize so a second coding agent can reproduce a web bug, verify a fix and show Sunny the evidence without rebuilding the setup? Where does Stagehand improve the outcome enough to justify model access and cost?

## 1. Walk through one failure together

Use a small local page with synthetic course data. “Load assignments” gets an error and leaves the spinner running. The corrected variant clears the spinner and offers a retry. Use the same input, viewport and mocked response in both variants.

Sketch the path from a timestamp in an OBS review to a browser check and then a local comparison. Identify what the project already provides and what the agent has to invent. Discuss this before building anything. Leave the [replay skill](../skills/replay/SKILL.md) on demand.

## 2. Establish a Playwright baseline

- Run the existing project command if available. Otherwise use a disposable fixture and document the exact setup and cleanup, including Windows paths with spaces. Keep the Harness installation independent of any other checkout.
- Use a fresh browser context. Generate a first pass with Codegen or write a short role-based test. Assert that the error appears, the spinner clears and only one request was sent. Verify failure before the fix and success afterwards.
- Compare headless runs with a headed run if visibility or focus matters. Record the actual tab and window state. Mark unsupported conditions explicitly.
- Capture a labelled screenshot pair. On targeted reruns, add a trace and then video separately. Which artifact explains the failure? Which only increases runtime or storage?
- Use the existing [comparison workflow](done/02_agent_demos.md) to show the result. Keep the assertion and trace path beside the comparison. No new viewer is assumed.

## 3. Give Stagehand one difficult step

Use the same synthetic course site with past papers and answer keys. Keep a known correct file ID for each solvable case. Inspect links locally without touching a live school account.

| Case | What to compare |
| --- | --- |
| Stable layout | Playwright role locator and Stagehand action on a cold run, then a warm run |
| Reordered links | Whether both still choose the correct file when its position changes |
| Renamed section | Whether Stagehand can suggest a valid target after a fixed locator fails |
| Two plausible exams | Whether the workflow asks for clarification instead of guessing |
| Changed content at the same URL | Whether replay validates the current course and term after a cache hit |

Start with a proposed action from `observe`. Validate it independently before trying `act` on the synthetic page. Try `extract` only if it adds useful information. Keep the original Playwright assertion fixed. A model-assisted workaround must never convert a real regression into a passing test.

Record the exact versions, provider, browser location and any page information sent off the machine. Use synthetic content only. No real profiles, saved sessions, recordings or credentials in artifacts. If the model comparison cannot run, document why and which decision remains open.

## 4. Measure the value of sharing setup

Repeat each runnable case three times after the cold run. Use the same fixture and record failures individually. Treat these as pilot observations.

| Approach | Setup steps | Time to first reproduction | Repeat time | Correct / wrong / abstained | Model calls and cost | Artifact size |
| --- | --- | --- | --- | --- | --- | --- |
| Project Playwright check | | | | | | |
| Same check with diagnostic capture | | | | | | |
| Stagehand cold and warm runs | | | | | | |

Give a fresh agent the command, fixture, expected outcome and evidence paths. Can it reproduce the issue without asking Sunny to repeat the demonstration? List missing information. Compare a short skill, an artifact convention and a standalone helper. Keep project-specific setup and assertions in the project.

## Done when

- A reader can reproduce the failed and fixed states and inspect a local comparison.
- The findings identify what screenshots, traces and video each contributed, including the overhead.
- The Stagehand results distinguish cold runs, cached runs, stale targets and ambiguity. Mark untested cases explicitly and leave any dependent decision open.
- A short decision note recommends what to adopt, what to leave project-specific and what to defer. Include one concrete next change or explain why no change is worthwhile.

This exploration does not authorize a rollout, background monitoring or changes to other projects. Decide separately whether learned personal workflows belong in Jarvis. The testing question here is whether an agent can produce trustworthy evidence efficiently.
