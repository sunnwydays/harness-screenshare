"""Run with `python tests/compare_init.py`. Needs Python and FFmpeg."""
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from harness import compare  # noqa: E402


def cli(*args, fail=False):
    env = dict(os.environ, PYTHONPATH=str(ROOT), PYTHONUTF8="1")
    result = subprocess.run([sys.executable, "-m", "harness", *args], env=env,
                            capture_output=True, encoding="utf-8")
    assert bool(result.returncode) == fail, (args, result.stdout, result.stderr)
    return result.stderr if fail else result.stdout


def manifest(review_id):
    return json.loads((Path("data/reviews") / review_id / "manifest.json").read_text(encoding="utf-8"))


def main():
    home = Path.cwd()
    with tempfile.TemporaryDirectory() as raw:
        tmp = Path(raw) / "with space"
        tmp.mkdir()
        os.chdir(tmp)
        try:
            ff = ["ffmpeg", "-v", "error", "-f", "lavfi"]
            for name, color in (("before shot.png", "red"), ("after shot.png", "blue")):
                subprocess.run([*ff, "-i", f"color={color}:size=320x200", "-frames:v", "1", name], check=True)
            for name in ("before clip.mp4", "after clip.mp4"):
                subprocess.run([*ff, "-i", "testsrc=size=320x240:rate=10", "-t", "2",
                                "-pix_fmt", "yuv420p", name], check=True)
            original = Path("before shot.png").read_bytes()

            out = cli("compare", "init", "dots-fix", "--before", "before shot.png", "--after", "after shot.png",
                      "--title", "Remove stray dots", "--before-rev", "abc1234", "--after-rev", "def5678",
                      "--after-edits", "Dropped early draw", "--check", "No early dots=failed->passed",
                      "--check", "Arrows finish=unverified")
            assert out.startswith("Review dots-fix") and "file:///" in out, out
            data = manifest("dots-fix")
            assert data["viewport"] == {"width": 320, "height": 200}, data
            assert data["before"]["media"] == "before.png" and data["after"]["capture_type"] == "screenshot"
            assert data["checks"][0] == {"name": "No early dots", "scope": "change",
                                         "state": "passed", "before_state": "failed"}, data["checks"]
            html = (Path("data/reviews/dots-fix") / "compare.html").read_text(encoding="utf-8")
            assert "Remove stray dots" in html and "def5678" in html
            assert Path("before shot.png").read_bytes() == original

            out = cli("compare", "init", "--before", "before clip.mp4", "--after", "after clip.mp4",
                      "--after-trigger-ms", "500", "--playback", "simulated", "--previous", "dots-fix")
            clip_id = out.split()[1]
            assert clip_id.startswith("demo-"), out
            data = manifest(clip_id)
            assert data["after"]["trigger_ms"] == 500 and data["after"]["playback"] == "simulated", data
            assert data["previous_review"] == "dots-fix"
            assert compare.load_manifest(Path("data/reviews") / clip_id)["mode"] == "motion"

            out = cli("compare", "init", "after-only", "--after", "after shot.png",
                      "--before-missing", "No baseline capture")
            assert manifest("after-only")["before"] is None
            assert manifest("after-only")["before_missing_reason"] == "No baseline capture"

            assert "already exists" in cli("compare", "init", "dots-fix", "--after", "after shot.png", fail=True)
            assert "not one of each" in cli("compare", "init", "--before", "before shot.png",
                                            "--after", "after clip.mp4", fail=True)
            assert "Pass --before" in cli("compare", "init", "nothing", fail=True)
            assert "NAME=STATE" in cli("compare", "init", "--after", "after shot.png",
                                       "--check", "No dots=done", fail=True)
            assert "not an existing file" in cli("compare", "init", "--after", "missing.png", fail=True)
            assert "path separators" in cli("compare", "init", "a/b", "--after", "after shot.png", fail=True)
            leftovers = [p.name for p in Path("data/reviews").iterdir()
                         if p.name.endswith(".incomplete") or p.name.startswith("demo-") and p.name != clip_id]
            assert not leftovers, leftovers
        finally:
            os.chdir(home)
    print("compare_init ok")


if __name__ == "__main__":
    main()
