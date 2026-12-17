"""Run from the repo root on Windows with the en-US recognizer installed."""
import hashlib
import json
import os
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from fixtures import WORDS, baseline, generate, pixel

ROOT = Path(__file__).resolve().parents[1]


def cli(*args, fail=False, path=None):
    env = dict(os.environ, PYTHONPATH=str(ROOT), PYTHONUTF8="1")
    if path is not None:
        env["PATH"] = path
    result = subprocess.run([sys.executable, "-m", "harness", *args], env=env,
                            capture_output=True, encoding="utf8")
    assert bool(result.returncode) == fail, (args, result.stderr)
    return result.stderr if fail else result.stdout


def review(*args):
    start = time.monotonic()
    md = Path(cli(*args).splitlines()[0])
    folder = md.parent
    text = md.read_text(encoding="utf8")
    manifest = json.loads((folder/"manifest.json").read_text())
    frames = manifest["frames"]
    shown = [f for f in frames if f"]({f['image']})" in text]
    if args[0] == "review":
        assert shown == frames and len(manifest["grids"]) == -(-len(frames)//12) <= 4
    else:
        layout = 4 if "2x2" in args else 12
        assert len(shown) == min(layout, len(frames)) and len(manifest["grids"]) == 1
        assert shown[0] == frames[0] and shown[-1] == frames[-1]
        assert ("Shows every frame" in text) == (shown == frames)
    for name in manifest["grids"]:
        assert f"({name})" in text
        assert max(struct.unpack(">II", (folder/name).read_bytes()[16:24])) <= 2000
    times = [f["time_ms"] for f in frames]
    print(args[0], round(time.monotonic()-start, 2), len(times), times[:12], flush=True)
    assert times == sorted(times)
    for f in frames:
        png = folder/f["image"]
        dims = struct.unpack(">II", png.read_bytes()[16:24])
        assert dims == tuple(f["crop"][2:] if f["crop"] else (f["width"], f["height"]))
    return folder, manifest


def spoken(clip):
    subprocess.run(["powershell.exe", "-NoProfile", "-Command", """
        Add-Type -AssemblyName System.Speech
        $s = [System.Speech.Synthesis.SpeechSynthesizer]::new()
        $s.SetOutputToWaveFile((Join-Path $PWD 'words.wav'))
        $s.Speak('These dots appear too early.')
        $s.Dispose()
    """], check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-i", clip, "-itsoffset", "3.1", "-i",
                    "words.wav", "-c:v", "copy", "-c:a", "aac", "spoken.mp4"], check=True)
    _, m = review("review", "spoken.mp4", "--auto-audio")
    print(m["segments"], flush=True)
    seg = m["segments"][0]
    assert abs(seg["start_ms"]-3100) < 250 and "dots" in seg["text"].lower()
    assert any(f["time_ms"] == 2200 and f["speech_ids"] for f in m["frames"])


def check():
    clip = Path("démo replay.mp4")
    generate(clip)
    baseline(clip)
    before = hashlib.sha256(clip.read_bytes()).digest()
    Path("words.json").write_text(json.dumps(WORDS))
    cli("metrics", "on")
    folder, m = review("review", clip, "--note", "early", "--transcript", "words.json")
    assert m["note"] == "early" and m["segments"][0]["text"] == WORDS[0]["text"]
    images = {f["index"]:folder/f["image"] for f in m["frames"]}
    assert sum(f["reason"] != "even" for f in m["frames"]) <= 12 and m["omitted_ms"]
    assert all(f["speech_ids"] for f in m["frames"] if f["index"] in (131,132,138))
    for i in (131,132,138):
        r,g,b = pixel(images[i], 722,490)
        assert (b-r > 100) == (i == 132)
        assert (pixel(images[i],652,522)[0] > 180) == (i == 138)
    run = folder.name
    request = ("frames", run, "--from", "2.0", "--to", "2.6", "--crop")
    _, extra = review(*request, "601,301,321,201")
    assert [f["index"] for f in extra["frames"]] == list(range(120,156))
    assert "Shows 12 of 36 frames, up to 67 ms apart" in extra["coverage"]
    folder2, _ = review("frames", run, "--from", "2.19", "--to", "2.29", "--crop", "600,400,320,200")
    # A crop that fits its cell keeps every pixel: 4 columns, 2 rows, 8 px gaps, 28 px labels.
    grid = folder2/"grid-1.png"
    assert struct.unpack(">II", grid.read_bytes()[16:24]) == (4*328+8, 2*236+8)
    r, g, b = pixel(grid, 8+122, 8+28+90)
    assert b-r > 100, "The dots must survive in the grid"
    review("frames", run, "--from", "2.0", "--to", "2.6", "--grid", "2x2")
    cli(*request, "1800,900,321,201", fail=True)
    cli("observe", run, "missed-moment")
    report = json.loads(cli("metrics","report"))
    assert report["requests"] == report["repeated"] == 1
    assert report["extra_requests"] == 4
    log = Path("data/usage/events.jsonl")
    assert "early" not in log.read_text() and "replay" not in log.read_text()
    cli("metrics","off")
    assert hashlib.sha256(clip.read_bytes()).digest() == before
    clip.rename("moved.mp4")
    assert "moved" in cli(*request, "0,0,10,10", fail=True)
    cli("delete", run)
    assert not folder.exists() and not list(Path("data/sources").iterdir()) and not log.read_text()
    clip = Path("moved.mp4")
    Path("bad.mp4").write_bytes(b"bad")
    cli("review", "bad.mp4", fail=True)
    cli("review", "missing.mp4", fail=True)
    assert "ffprobe" in cli("review", clip, fail=True, path="")
    assert not list(Path("data/runs").iterdir())
    generate("control.mp4", dots=False)
    _, control = review("review", "control.mp4")
    assert not any(132 <= f["index"] < 137 for f in control["frames"] if f["reason"] != "even")
    assert max(pixel("control.mp4",722,490)[2::3]) < 100
    generate("static.mp4", dots=False, static=True)
    _, static = review("review", "static.mp4", "--audio", "1")
    assert len(static["frames"]) == 12 and "Unavailable" in static["speech_status"]
    assert {f["reason"] for f in static["frames"]} == {"overview", "even"}
    spoken(clip)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="review test ") as tmp:
        os.chdir(tmp)
        try:
            check()
        finally:
            os.chdir(ROOT)
