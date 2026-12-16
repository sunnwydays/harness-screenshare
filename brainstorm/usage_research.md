# Does the agent need a second explanation?

Start with ten voluntary, real development requests as a small pilot. Keep test runs separate. Count a request once even if the agent inspects several time ranges.

## What the tool can measure

With local metrics enabled, append a compact event to `data/usage/events.jsonl` for a completed review, failed review or extra frame request. Store a random run ID, selector version, clip duration, decoded and selected frame counts, elapsed time, selection reason counts and coarse error category. Avoid file paths, raw errors, speech, images, window titles and project names.

## What needs observation

A second frame request can mean the agent is being thorough. It does not prove Sunny had to repeat an explanation. During the pilot, the coding agent can record an observed correction against the run ID when it has that context. Distinguish a missed moment, wrong region, misheard speech, misunderstood intent and new requirements. Leave unknown outcomes unknown. No rating prompt.

After ten requests, report counts for known outcomes, unknowns, repeated explanations and extra frame requests. Inspect an example of each failure type locally before changing the selector. Treat this as design feedback, not evidence of a learning improvement.

## User control

Keep measurement opt-in and local. Provide a way to disable it and delete events by run. Remove generated reviews and the source lookup on request without touching the OBS original. Share only anonymized findings in tracked lessons. Do not merge tutor and development histories.
