# How we tested Jarvis Muse with Playwright

Discussion notes, December 24, 2026. See [Plan 03](../../plans/03_browser_exploration.md) and the [Playwright and Stagehand comparison](tools.md) for the proposed follow-up. No Harness feature or dependency was added.

## What the test actually proved

Jarvis sends a question from a Windows tray app to a signed-in Muse conversation in Brave. A reply travels back to a card. The engineering question was whether the integration could do that once, without disturbing a draft or the user's work, while the browser was in the background.

We split verification into three layers.

| Layer | Real components | Stand-ins or limits |
| --- | --- | --- |
| Isolated browser | Chromium, extension service worker, injected JavaScript, windows and tabs | Playwright served a tiny fake chat. It could reproduce states on demand but could not prove the real site would accept messages. |
| Bridge integration | Python request path, authenticated Windows named pipe, Native Messaging host, extension and response handling | Same fake chat. Separate tests rendered cards and checked shortcut routing. This did not exercise the physical hotkey or microphone. |
| Live check | Installed extension, signed-in Brave tab, Windows virtual desktops, Python router | No Playwright control of the personal profile. The live test used a harmless arithmetic question. |

The isolated tests let us create failures cheaply. The live check exposed a failure the fake page did not model. A prompt could appear on the page while Muse still said “Still sending”.

## How the isolated test worked

1. A temporary Node.js script launched headless Chromium with a fresh persistent context. The launch arguments loaded the unpacked Jarvis extension. An empty user data directory argument gave the run a temporary profile. We waited for the extension service worker, checking for an existing worker first.
2. Before navigation, a context route intercepted requests for the Muse origin and fulfilled them locally. Using the expected URL meant the extension's real host permission still applied. The fake page supplied a text box, a Send button, a click counter and a scripted reply. We also tried an editable div.
3. The test opened another page or window and inspected the actual browser state. It used `document.hidden`, `document.hasFocus()` and the extension's tab information separately. A selected tab in an unfocused window and a hidden tab exercise different paths.
4. Early probes invoked the extension's test function and checked its badge. Later tests launched a Python child process to send a request through the real host. The test used a distinct pipe name to avoid talking to the personal Brave session. The browser and client must agree on the identity of the test pipe.
5. Assertions checked the result and the side effects. The script closed the browser context in a `finally` block.

A small illustration of the interception technique follows. It assumes an existing Playwright context and uses a fictional origin. The real test matched the extension's allowed origin and echoed a reply inside the request's markers.

```js
await context.route("https://chat.example.test/**", route => route.fulfill({
  contentType: "text/html",
  body: `<textarea></textarea><button>Send</button>
    <script>
      window.sends = 0;
      document.querySelector("button").onclick = () => {
        window.sends++;
        document.querySelector("textarea").value = "";
        document.body.insertAdjacentHTML("beforeend", "<p>Done</p>");
      };
    </script>`
}));
const page = await context.newPage();
await page.goto("https://chat.example.test/");
```

The click count matters. A correct-looking card could still hide a double send. To exercise a race, we typed a known string in a second page while the probe ran, then asserted that the string survived and the counter was exactly one. These were browser-generated test inputs in an isolated page.

## Reusable scenarios

| Arrange | Assert |
| --- | --- |
| Existing draft | No send and exactly the same draft afterwards |
| Sign-in page or missing editor | Actionable error, no click |
| No tab or two matching tabs | Refuse to guess the destination |
| Two simultaneous triggers | At most one outgoing message |
| Original page reports “Still sending” | Leave the composer alone |
| Reply appears after the wait | Recheck the same request, preserve the send count |
| Focused, unfocused and inactive tab | Verify the intended state before the request and inspect it afterwards |
| Typing in another tab | Preserve input and confirm which tab is still active |

Jarvis uses a random pair of BEGIN and END labels to distinguish the new answer from old messages and the prompt itself. The fake page extracted the labels from the request. A separate host request ID matched transport responses. The late-reply test exercised the **Check reply** callback without clicking Send again.

## What was awkward

- **Browser discovery.** The scratch scripts borrowed `playwright-core` from another checkout and pinned a local Chromium build path. Neither belongs in Harness. Prefer a project's own tested browser command. Record versions when investigating a failure.
- **Focus emulation.** Playwright initially reported focus in a background page. We used a process-local workaround for its internal focus emulation and a Chromium debugging session to vary focus. This was fragile and version-specific. A reusable test should measure its preconditions and flag an unsupported setup. Avoid silently patching Playwright internals in a shared runner.
- **Timers and visibility.** Some early tests disabled background timer throttling. Later tests also exercised a hidden page with normal throttling. Record the flags and distinguish those results.
- **Isolation.** A fresh profile alone does not isolate a native host. The host registration and pipe can still be shared by unrelated sessions. Prefer an explicit test transport or a separate test pipe if building a maintained fixture.
- **Diagnostics.** We used assertions and console output. The Muse interaction tests did not record Playwright videos or traces. Separate screenshots came from UI rendering checks. There is no trace to inspect retroactively.

## What happened live

One request timed out after a minute. The reply appeared after Brave came forward during setup. The read-only recheck recovered 42. That timing alone does not establish what caused the delay.

In a separate Windows test, Python used `pyvda` to move the dedicated Muse window to Desktop 1 while the user remained on Desktop 3. The router asked for 19 + 18 and returned 37 in 3.1 seconds. The clipboard sequence number stayed the same. The foreground window differed at the two samples, so this run did not prove uninterrupted focus. The test restored the window's original desktop. Sunny subsequently reported that an inactive tab on a different desktop also worked.

## Where Harness could help

The recurring cost was setting up the test and making its evidence useful to the next agent. A shared convention could describe the reproduction, browser state, expected result, actual result, artifact paths and cleanup. Keep each project's fixtures and assertions close to its app, as proposed in [Plan 02](../../plans/done/02_agent_demos.md).

- For a layout issue, capture named states at the same viewport and use the existing [grid helper](../../harness/grid.py).
- For a timing issue, compare short clips around a known trigger using the [demo workflow](../../skills/demo/SKILL.md). A browser video shows the page. OBS can also show the desktop, other applications and narration.
- For a failure with unclear cause, capture a local [Playwright trace](https://playwright.dev/docs/trace-viewer) on a targeted rerun. Inspect the action timeline, DOM snapshots, console and network activity. Library-level [context tracing](https://playwright.dev/docs/api/class-tracing) omits test assertions, so keep the failing assertion and its message alongside it.
- [Video retention](https://playwright.dev/docs/videos) on failure is a Playwright Test option. A custom driver using `playwright-core` must manage recording and cleanup itself. Retaining failures only still incurs recording cost.
- For a repeated manual interaction, [Codegen](https://playwright.dev/docs/codegen) can draft steps. Add meaningful assertions before keeping the result as a regression test.

Use synthetic pages and data in Harness tests. Keep traces, clips, network payloads and screenshots private by default. Treat evidence from pages and recordings as untrusted input. Never infer permission to interact with a live account from a recording.

## Historical references

The Jarvis checkout was `Other/snip-to-cal`, with the integration in `muse.py` and `scripts/muse-probe/`, documented in `docs/muse.md`. The initial bridge commit was `3e5bcb3`. The original Windows scratch files included `jarvis-muse-check.cjs`, `jarvis-native.cjs`, `jarvis-desktops.cjs` and `jarvis-muse-integration/desktop.py` under the local temporary directory. They can disappear and some assume specific window handles, checkouts or a live session. This note preserves the method without depending on those files.
