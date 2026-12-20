# A cheap model that keeps watching (lessons from OpenAI Skydive)

Researched Dec 20, 2026, six days after Skydive launched. Most coverage is secondary. OpenAI has not published its architecture, so the blueprint below is part reported fact and part inference. Facts carry a source and inferences are labelled.

## What Skydive is

- A voice-and-text computer-use mode in the ChatGPT desktop app for macOS, released Dec 14, 2026 ([CNBC](https://www.cnbc.com/2026/12/14/openai-rolls-out-skydive-lets-users-control-computer-by-talking-to-it.html), [Axios](https://www.axios.com/2026/12/14/openai-skydive-speech-computing)). Windows is "soon".
- The model is **GPT-6.1 Terra**, modified for continuous streaming. It's an interface built on a modified model rather than a new model ([AgentsPulse](https://agentspulse.github.io/tutorials/openai-skydive/), [Latent Space](https://latent.space/p/ainews-template-substack-style-6ccd999f58f86e89/)). It is not sold on the API, and Skydive offers no model picker.
- Speed claims: 17× (Default) and 26× (Fastest) faster *reaction* than the old screenshot-based computer use. OSWorld 2.1 tasks drop from ~11 to ~2 min at "comparable accuracy", with no pass rate published. Clicks peak around 300/min, one every 0.2 s ([Oil Book](https://book.oiloil.org/en/blog/openai-skydive-review)).
- Cost: roughly $4.6/h Default and $43/h Fastest (AgentsPulse's derivation). Pro $100 gets ~5 h/week. Listening while silent still burns quota ([Engadget](https://www.engadget.com/2345641/chatgpt-can-now-use-your-computer-while-you-tell-it-what-to-do/), [Scaler](https://www.scaler.com/topics/open-ai-skydive-explained/)). That's cheap for an always-on assistant (a human helper costs several times more). The limit is the weekly quota, not the price.
- Privacy: OpenAI says it saves no screen video or mic audio. Flagged sessions keep a *text* transcript, a text summary of the screen and an action log.

## How it works (build-from-scratch view)

Reported: video and audio stream in continuously over a persistent connection (WebRTC, per a tweet quoted by Latent Space). Audio goes straight to tokens with no separate STT. The model streams actions back, and the client runs each one as it arrives. Ari Weinstein (OpenAI) said it can "receive new video, think, receive audio" at the same time.

The old loop vs the new one:

```
old:  screenshot → upload → think → one action → screenshot → …   (each turn a cold request; seconds per step)
new:  [screen video + mic audio] ══stream══▶ model (state stays warm) ══stream══▶ [actions, overlay marks, text]
                                     ▲  safety probes read activations live
```

What you'd need to build it, in order of how much each matters (inferred):

1. **Persistent session state.** The KV cache stays resident between frames, so each new frame costs only its own tokens and nothing is re-read. That's the main source of the speedup. Screenshot loops pay the full prompt and a network round trip every step.
2. **Cheap frame encoding.** Screens barely change between frames, so send or encode only the changed regions, low-res for context and high-res where change happens. Research does this with codec motion vectors ([CodecSight](https://arxiv.org/pdf/2604.06036)) and token clustering ([V-Rex](https://arxiv.org/abs/2512.12284)).
3. **Bounded memory.** Keep a few "sink" tokens, a recent window of frames and a running text summary, and evict the rest ([StreamingVLM, ICLR 2026](https://proceedings.iclr.cc/paper_files/paper/2026/file/6445dd88ebb9a6a3afa0b126ad87fe41-Paper-Conference.pdf), [LiveVLM](https://arxiv.org/pdf/2505.15269)). Without this, cost grows with session length.
4. **A learned "stay silent" decision.** At each step the model can emit nothing, as with VideoLLM-online's streaming EOS ([paper](https://arxiv.org/html/2406.11816v1)) or MMDuet2's per-frame "NO REPLY" ([paper](https://arxiv.org/html/2512.06810v1)). Silence is the default output.
5. **Perception decoupled from reaction.** [Dispider](https://arxiv.org/html/2501.03218v1) runs perceive, decide and react as parallel asynchronous modules, so watching never pauses while the model talks. Testers found Skydive *does* slow down when you talk mid-task ([MindStudio](https://www.mindstudio.ai/blog/skydive-hands-on-first-impressions)), which suggests it hasn't fully solved this.
6. **Implicit verification.** No separate verifier step. The model watches the live feed and waits for the UI to settle.
7. **Out-of-band safety.** Tier 1 probes on activations run in real time and escalate to a Tier 2 reasoning monitor. Sensitive actions such as sending or deleting pause for confirmation.
8. **Overlay output.** Circles, arrows and callouts drawn over native windows, so it can *point* rather than act ([Forgeeks](https://forgeeks.me/openai-skydive-macos-setup-architecture-guide/)).
9. **Interrupts.** Speech interrupts mid-click. Moving the mouse pauses it, and Esc twice kills it. Queued actions can still fire after a pause, which is a design flaw to avoid.

Known failures: misheard app names cause wrong clicks and quota-burning retries. Fast 3D games outrun it. It once froze for ~3 min. It offers no spoken replies.

## What we can get without OpenAI's stack

| Option | Streams in? | Cost (approx.) | Fit |
|---|---|---|---|
| **Claude Haiku 5.5** (`claude-haiku-5-5`) | No. Request/response, but prompt caching, message threads and ~0.6 s to first token with thinking off | $0.10 in / $0.50 out per MTok, cache reads $0.01. Price doubles past 100K prompt tokens | Best cheap *judge* of small, change-triggered payloads. |
| **Gemini Live** (`gemini-live-1`) | Yes, WebRTC/WebSocket, but video is capped at **1 fps JPEG under 48 KiB** | ~$0.015/min for 1 fps video, ~$0.105/min with duplex audio ([pricing](https://aistudio.google.com/docs/pricing), [examples](https://github.com/google-gemini/gemini-live-api-examples)) | Closest public match to Skydive's transport. At 1 fps it misses sub-second motion bugs |
| **OpenAI Realtime** (`gpt-realtime`) | Audio yes. Images are discrete inserts, not a feed ([docs](https://developers.openai.com/api/docs/models/gpt-realtime)). LiveKit samples 1 fps while you speak, 1/3 fps otherwise | Audio-priced | Voice front-end only |
| Local VLM (StreamingVLM-style 7B) | Yes | GPU time | Matches local-first, but needs a model download and a GPU. Not justified yet |

Haiku frame math (Claude images ≈ width×height/750 tokens; a 1280×720 frame ≈ 1.2K tokens ≈ $0.00012):

- Sending a full frame every second for an hour ≈ 4.4M input tokens ≈ $0.44/h in fresh tokens. Keeping a growing history *cached* adds a cache read of the whole context on every call. At a 60K context and 1 call/s that's ≈ $2.2/h. So **bound the context** (recent window plus text summary) and **call on change, not on a clock**.
- With change-triggered calls of crop plus thumbnail (~1K tokens) at a few per minute, a working hour costs **cents**.
- Even the brute-force version (a frame every second) costs about $2/h, which is cheaper than Skydive and far cheaper than a person. So **cost is not the constraint. Latency and judging when to stay quiet are.** Pick change-triggered calls because a small request returns faster and gives Haiku less noise to judge, not to save money.

**Key takeaway:** the speed comes from keeping state warm and never re-sending what didn't change. The cheap model only makes it affordable. We can't keep a model's KV cache warm through Claude's API, but we can get most of the effect by doing the "what changed" work locally for free, which the harness [already does](../harness/video.py), and sending the cheap model only deltas against a cached prefix.

## Proposed architecture

Three tiers, the same idea as Dispider:

```
1. Perceive (local, free, every frame)   pixel diff      → change events with bounds + time
2. Decide   (Haiku, on change only)      "anything worth noting?" → usually silent; else 1-line timestamped note
3. React    (Sonnet/Opus, on request)    reads the note log + only the frames it names
```

Tier 2 writes a **running text log**, and Tier 3 reads that log first. This copies Skydive's own retention design, which keeps a text summary of the screen and an action log rather than video, and it's the same "read grids first, open PNGs only when needed" lesson the harness already learned ([lessons](../docs/lessons/2026-12-17-grids.md)).

### Harness Screenshare: a live watcher (vision stage 4, then stage 5)

- **Capture:** `ffmpeg -f gdigrab` on a *user-selected window* at 5–10 fps, shown with a visible "watching" indicator plus pause and discard controls (per CLAUDE.md, no silent desktop monitoring). Keep only a rolling buffer on disk, e.g. 60 s, as a ring of PNGs or a segmenting MKV.
- **Perceive:** reuse `drifted()`/`select()` logic from `harness/video.py` incrementally. Each change event gets a time, a bounding box and a reason (`brief`/`drift`).
- **Decide:** batch the events from the last ~1–2 s into one Haiku 5.5 call (thinking at `low` or disabled): thumbnail + crop of the changed box + the last N log lines, with a cached system prompt. The output is a structured note, e.g. `{"t": 12.3, "box": [...], "note": "blue dots appear before arrows start", "salient": true}`, or nothing. Mark "UI still settling" frames rather than noting them.
- **Hand-off:** when Sunny presses the replay hotkey or says "this", the harness writes the normal `review.md`, but now with the Haiku log interleaved on the timeline and its salient moments as forced picks for the grids. The coding agent no longer has to find the moment because the watcher already flagged it. This reuses the existing review format and doesn't need a new one.
- **Voice:** System.Speech is the weak link, the same as Skydive's misheard app names. Gemini Live audio or a local Whisper are candidates, each needing a justified dependency. Even a transcript with exact timestamps helps the Decide tier link "this" to the change event just before it.
- **Stage 5 (sketching):** Skydive's overlay idea turned around. Sunny draws on a transparent overlay. Each finished stroke group is a change event, and Haiku answers "I read this as: a sidebar on the left with 3 items" by drawing its interpretation (boxes and labels) back on the overlay. Sunny corrects by voice or pen, and Opus implements from the confirmed sketch plus the conversation log. The cheap model handles the fast back-and-forth and the expensive model builds.

What to measure (fits [usage research](usage_research.md)): does the watcher's log let the coding agent skip `frames` re-requests and "show me again"? Compare against the plain replay hotkey on the same ten bugs, along with the cost per hour.

## First experiments (cheapest first)

1. **Offline, no new capture:** run the Decide prompt with Haiku over frames from an existing harness review. Score whether its notes find the moment Sunny meant, and record latency and cost. This needs API spend, so get approval and a budget first.
2. **Live watcher spike:** gdigrab on a test window → local diff → Haiku log, behind a visible indicator. Check the monitor, an interrupted write and a silent stretch, per CLAUDE.md.
3. Only if 1–2 pay off, compare against Gemini Live's true streaming at 1 fps.

## Sources

[DataCamp](https://www.datacamp.com/blog/openai-skydive) · [CNBC](https://www.cnbc.com/2026/12/14/openai-rolls-out-skydive-lets-users-control-computer-by-talking-to-it.html) · [Axios](https://www.axios.com/2026/12/14/openai-skydive-speech-computing) · [Engadget](https://www.engadget.com/2345641/chatgpt-can-now-use-your-computer-while-you-tell-it-what-to-do/) · [AgentsPulse](https://agentspulse.github.io/tutorials/openai-skydive/) · [Latent Space](https://latent.space/p/ainews-template-substack-style-6ccd999f58f86e89/) · [Oil Book](https://book.oiloil.org/en/blog/openai-skydive-review) · [Forgeeks](https://forgeeks.me/openai-skydive-macos-setup-architecture-guide/) · [Scaler](https://www.scaler.com/topics/open-ai-skydive-explained/) · [Karo Zieminski](https://karozieminski.substack.com/p/openai-skydive-for-mac-review) · [MindStudio](https://www.mindstudio.ai/blog/skydive-hands-on-first-impressions) · [Damex](https://damex.digital/blog/openai-skydive-review/) · [Digital Trends](https://digitaltrends.com/computing/chatgpt-skydive-is-watching-your-whole-screen-live-leaving-zero-room-for-private-tabs) · [StreamingVLM](https://proceedings.iclr.cc/paper_files/paper/2026/file/6445dd88ebb9a6a3afa0b126ad87fe41-Paper-Conference.pdf) · [LiveVLM](https://arxiv.org/pdf/2505.15269) · [V-Rex](https://arxiv.org/abs/2512.12284) · [CodecSight](https://arxiv.org/pdf/2604.06036) · [VideoLLM-online](https://arxiv.org/html/2406.11816v1) · [Dispider](https://arxiv.org/html/2501.03218v1) · [MMDuet2](https://arxiv.org/html/2512.06810v1) · [Gemini pricing](https://aistudio.google.com/docs/pricing) · [Gemini Live examples](https://github.com/google-gemini/gemini-live-api-examples) · [gpt-realtime](https://developers.openai.com/api/docs/models/gpt-realtime) · [LiveKit + Realtime](https://docs.livekit.io/agents/models/realtime/openai/)
