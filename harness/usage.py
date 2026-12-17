"""Local opt-in pilot. Only allowlisted fields reach the log."""
import json
from collections import Counter
from pathlib import Path
from time import monotonic

ROOT = Path("data")
LOG = ROOT/"usage"/"events.jsonl"
OUTCOMES = ("understood", "missed-moment", "wrong-region", "misheard",
            "misunderstood", "new-requirements")


def record(run, action, start, meta, views, error=None, outcome=None):
    if not (LOG.parent/"enabled").exists():
        if outcome:
            raise ValueError("Enable metrics first")
        return
    event = dict(run=run, action=action, selector=2, duration_ms=meta.get("duration_ms"),
                 decoded=len(meta.get("times", [])), selected=len(views),
                 elapsed_ms=round((monotonic()-start)*1000), error=error, outcome=outcome,
                 reasons=Counter(r.split()[0] for r in views.values()))
    with LOG.open("a", encoding="utf8") as file:
        print(json.dumps(event), file=file)


def events():
    return [json.loads(line) for line in LOG.read_text().splitlines()] if LOG.exists() else []


def forget(run):
    if LOG.exists():
        tmp = LOG.with_suffix(".tmp")
        tmp.write_text("".join(json.dumps(e)+"\n" for e in events() if e["run"] != run))
        tmp.replace(LOG)


def metrics(mode):
    LOG.parent.mkdir(parents=True, exist_ok=True)
    flag = LOG.parent/"enabled"
    if mode == "on":
        flag.touch()
    elif mode == "off":
        flag.unlink(missing_ok=True)
    else:
        runs = {}
        extra = 0
        for e in events():
            if e["action"] == "review" and not e["error"] and len(runs) < 10:
                runs[e["run"]] = None
            if e["run"] in runs:
                extra += e["action"] == "frames"
                if e["outcome"]:
                    runs[e["run"]] = e["outcome"]
        print(json.dumps(dict(enabled=flag.exists(), requests=len(runs), extra_requests=extra,
            known=sum(bool(v) for v in runs.values()), unknown=list(runs.values()).count(None),
            repeated=sum(v in OUTCOMES[1:5] for v in runs.values()),
            outcomes=Counter(v for v in runs.values() if v))))
