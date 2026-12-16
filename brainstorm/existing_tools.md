# Existing tools

These are research leads from a documentation review. No installations or benchmarks yet.

| Tool | Idea to test | Limitation for this workflow |
| --- | --- | --- |
| [Clipy Local](https://github.com/clipy-recorder/clipy) | A readable document with screenshots and interaction times | An imported [OBS recording](https://github.com/clipy-recorder/video-to-markdown) lacks the recorder's original click events. Compare its evenly spaced samples with local change detection. |
| [VideoLearn](https://github.com/sasyevadam01/videolearn) | Local transcription, cursor estimates and fetching frames on demand | A [speech midpoint](https://github.com/sasyevadam01/videolearn/blob/main/videolearn/core.py) can miss a brief glitch or a silent demonstration. |
| [Vidmatic](https://www.vidmatic.ai/docs/what-your-agent-receives) | Tie a mark to a sentence, frame and timestamp | The [recording workflow](https://www.vidmatic.ai/docs/quickstart) uses browser annotation and a hosted handoff. We want to mark an existing local replay. |

Before adopting a dependency, compare it on the same generated silent, narrated and short-glitch clips. Check license, Windows support, setup time and what leaves the machine.
