# Playwright and Stagehand for agent testing

These are candidates for [Plan 03](../../plans/03_browser_exploration.md). Harness has no new browser command or model requirement. The [Muse case study](muse-testing.md) describes the earlier Playwright experiment. It did not use Stagehand.

## Which tool answers which question?

| Question | Starting point | Evidence to keep |
| --- | --- | --- |
| What did Sunny see and say? | [Replay](../../skills/replay/SKILL.md) with the selected OBS clip | Timestamp, narration and a crop of the first visible problem |
| Can an agent make it happen again? | A project-owned Playwright check with a fixed input and expected outcome | Command, fixture, failing assertion and screenshot |
| What happened between the click and the failure? | Playwright tracing on a targeted run | Action, DOM state, console error and relevant network response |
| Can we find the right control after a layout change? | Try a stable role or label first. Compare Stagehand on the same changed page. | Candidate action, validation result, timing and model calls |
| Did the fix work? | Rerun the same check and pass matched artifacts to [Demo](../../skills/demo/SKILL.md) | Before and after at the same viewport and trigger |

## Playwright for repeatable checks

Start with the project's existing browser command. Check its flags, fixtures and artifact paths. A project using `playwright-core` may have its own runner. Playwright Test configuration and CLI examples assume a different entry point.

[Codegen](https://playwright.dev/docs/codegen) records interactions and can generate locator and assertion code. A developer still decides which actions matter, which values vary and how to tell whether the task succeeded. Two recordings alone do not establish a general rule.

For example, a click that leaves a loading indicator spinning can still count as a successful click. In a project using Playwright Test, a stronger check might look like this after a synthetic request failure.

```ts
await page.getByRole("button", { name: "Load assignments" }).click();
await expect(page.getByRole("alert")).toContainText("Could not load assignments");
await expect(page.getByRole("progressbar")).toHaveCount(0);
```

Use a screenshot for a stable layout, a short [video](https://playwright.dev/docs/videos) for motion and a [trace](https://playwright.dev/docs/trace-viewer) for a sequence of browser events. Retaining only failed videos saves storage but still records successful runs. Library-level [context tracing](https://playwright.dev/docs/api/class-tracing) omits test assertions. Preserve the failure message separately. OBS remains useful for speech, other apps and real window focus.

## Stagehand for a bounded decision

The [Stagehand quickstart](https://docs.stagehand.dev/v3/first-steps/quickstart) describes three operations. Use `observe` to propose actions, `act` to perform an instructed action, and `extract` to return structured information. Try them separately so we know which one helped.

For a synthetic course page, give `observe` the task of locating the past exam questions. Compare the suggested link with the expected course, year and document type. Reject mismatches or ask when both choices are plausible. The independent check stays in code. If the app under test lost an accessible label, keep that regression visible even when Stagehand finds another way through.

[Local action caching](https://docs.stagehand.dev/v3/best-practices/caching) can replay matching actions without another model inference. A cached action is a way to interact with a page. It does not prove the page still contains the right data. Read the result again, record actual model calls and check what happens after the page changes. Keep caches separate from the baseline.

A local browser can still call a remote model. For the experiment, use synthetic inputs, record the model and browser location, and keep keys, trace archives, screenshots and caches out of Git. If the model is unavailable, report the missing comparison and keep the Playwright findings.

## What belongs in Harness?

[Plan 02](../../plans/done/02_agent_demos.md) already separates project-owned tests from Harness comparisons. Start by sharing a short procedure and artifact conventions. A helper is worth maintaining if the same launch, capture or cleanup work keeps appearing across projects. An agent can use Stagehand to explore optional paths without making ordinary reviews depend on it.
