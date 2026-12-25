# Handoff — Explore Playwright and Stagehand

**Next conversation.** Start with [Plan 03](../../plans/03_browser_exploration.md). The aim is to decide how much browser-testing infrastructure agents need. Discuss the experiment before implementing it. Leave the current notes uncommitted.

## Copy into a new chat

```text
In Harness Screenshare, read plans/03_browser_exploration.md and the linked
tool notes and Muse case study. Walk me through the stuck-spinner example
from an OBS review to a reproducible Playwright check and a before/after demo.
Then show me where Stagehand might help on the changed course page and how
we would catch a wrong selection or stale cache hit.

Compare a shared skill, a project-owned runner with a standard output format
and a standalone helper. Recommend the smallest experiment. Let's discuss
first. Don't install tools, run live sites, edit files or commit yet.
```

## Starting point on December 24, 2026

- Worktree: `C:\Users\iF3LL\Documents\code grind\harness-screenshare`
- Branch: `main`, HEAD `8112618d61242ea8d429aa5921488e8b2f92988e`. It was one commit ahead of origin with a clean index before these notes.
- Uncommitted material includes [the Muse walkthrough](muse-testing.md), [tool notes](tools.md), this handoff, Plan 03 and its [roadmap entry](../../plans/roadmap.md). Recheck the working tree before starting.
- Scope so far is documentation only. No changes to skills, dependencies or runners. No private recordings or executable scripts copied here.
- The browser results in the walkthrough are historical. The proposed comparison has no results yet.

## What already exists

[Replay](../../skills/replay/SKILL.md) reviews a selected OBS recording, narration and timestamped frames. [Demo](../../skills/demo/SKILL.md) helps an agent show a before-and-after comparison. [Plan 02](../../plans/done/02_agent_demos.md) gives projects ownership of fixtures, browser launch and assertions. Harness already renders local evidence. See the [README](../../README.md) and [roadmap](../../plans/roadmap.md) before proposing another command.

One existing web project already has a headless browser command with named scenarios, warm server reuse, page errors, failure screenshots and labelled grids. A generic runner could duplicate that work. The Muse experiment exposed the other extreme, where an agent wrote several disposable scripts to get the environment right.

## Decision for the next discussion

**Suggested first step:** walk through one synthetic bug, such as a loading indicator stuck after a failed request. Map the journey from an OBS timestamp to a reproducible browser assertion, then to the existing local comparison viewer. Identify which steps the agent really had to invent.

| Option | What gets shared | Main trade-off |
| --- | --- | --- |
| Add a short browser-testing guide or skill | How to find the project's test command, reproduce the bug and report evidence | Low setup cost. Agents still write some glue. |
| Agree on a project output convention | Before/after media, trigger time, assertion, logs and optional local trace path | Reuses current tools. Each project needs a small integration. |
| Build a standalone helper | Launch, capture, trace and cleanup for projects without a runner | Useful if the same setup recurs. Adds browser installation and version maintenance. |

A reasonable default to debate is keeping `/replay` focused on the user's evidence, using a browser check for reproduction, and passing before/after states to `/demo`. A replay should never automatically start a browser session or change code.

## Questions worth settling

1. Would a second agent reproduce the same failure from a short Markdown report and a project command alone? What additional evidence would it need?
2. Which cases need screenshots, traces, browser video or the original OBS clip? What should we retain locally after success?
3. Should this work without Node or a browser install until a web project requests it? How do we keep the existing Python and FFmpeg path intact?
4. How should agents report an environment mismatch, such as a headless test that cannot establish real foreground focus?
5. Could a project command and the existing comparison manifest cover the whole handoff? What would justify a new format?

Compare one run today with the proposed approach. Count setup steps, time to reproduce, time to locate the failure, total runtime and artifact size. Have a second agent try to reproduce it using the saved evidence. If the shared guide is enough, stop there.

Keep learned personal workflows separate from the testing decision. A useful Stagehand suggestion can save exploration time while a failed assertion still correctly reports a bug.
