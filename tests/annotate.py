"""Run with `python tests/annotate.py`. Needs Python and FFmpeg."""
import json
import os
import subprocess
import sys
import tempfile
import threading
import urllib.request
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from harness import compare, feedback  # noqa: E402


def cli(*args, fail=False):
    env = dict(os.environ, PYTHONPATH=str(ROOT), PYTHONUTF8="1")
    result = subprocess.run([sys.executable, "-m", "harness", *args], env=env,
                            capture_output=True, encoding="utf-8")
    assert bool(result.returncode) == fail, (args, result.stdout, result.stderr)
    return result.stderr if fail else result.stdout


def post_mark(review_id, extra):
    server, info = feedback.create_review_server(review_id, port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        page = urllib.request.urlopen(info["url"]).read().decode("utf-8")
        assert "compare-grid single" in page and ">TARGET<" in page, page[:200]
        assert "MISSING SIDE" not in page and "Checks (" not in page
        u = urlparse(info["url"])
        body = json.dumps({"side": "after", **extra, "comment": "Move this left", "strokes": [
            {"color": "#ff3b30", "width_px": 4, "points": [{"x": 40, "y": 40}, {"x": 120, "y": 90}]}]})
        req = urllib.request.Request(f"{u.scheme}://{u.netloc}/api/annotations", data=body.encode(),
                                     method="POST", headers={"Content-Type": "application/json",
                                                             "X-Harness-Token": info["token"]})
        return json.loads(urllib.request.urlopen(req).read())
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def main():
    home = Path.cwd()
    with tempfile.TemporaryDirectory() as raw:
        tmp = Path(raw) / "with space"
        tmp.mkdir()
        os.chdir(tmp)
        try:
            ff = ["ffmpeg", "-v", "error", "-f", "lavfi"]
            subprocess.run([*ff, "-i", "testsrc=size=320x240", "-frames:v", "1", "shot one.png"], check=True)
            subprocess.run([*ff, "-i", "testsrc=size=320x240:rate=10", "-t", "2",
                            "-pix_fmt", "yuv420p", "clip one.mp4"], check=True)
            original = Path("shot one.png").read_bytes()

            out = cli("annotate", "shot one.png", "--note", "Tighten the header", "--no-serve")
            image_id = out.split()[1]
            assert "single target for annotation" in out, out
            folder = Path("data/reviews") / image_id
            offline = (folder / "compare.html").read_text(encoding="utf-8")
            assert "compare-grid single" in offline and "Tighten the header" in offline
            assert Path("shot one.png").read_bytes() == original
            assert compare.load_manifest(folder)["layout"] == "single"

            out = cli("annotate", "clip one.mp4", "--no-serve")
            clip_id = out.split()[1]
            assert "real-time playback" in out, out

            assert "Choose an existing" in cli("annotate", "missing.png", fail=True)
            Path("notes.txt").write_text("x")
            assert "Choose an image" in cli("annotate", "notes.txt", fail=True)
            assert not list(Path("data/reviews").glob("*.incomplete"))

            for rid, extra in ((image_id, {}), (clip_id, {"source_ms": 1200})):
                saved = post_mark(rid, extra)
                bundle = Path(saved["bundle_path"])
                text = bundle.read_text(encoding="utf-8")
                assert "**Side:** `target`" in text, text
                assert {"marked.png", "clean.png"} <= {p.name for p in bundle.parent.iterdir()}
                if extra:
                    assert "1200 ms" in text and "vs Start" in text, text

            # A both-sides manifest cannot claim the single layout.
            manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
            manifest["before"] = dict(manifest["after"])
            (folder / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            assert "layout 'single'" in cli("compare", image_id, fail=True)
        finally:
            os.chdir(home)
    print("annotate ok")


if __name__ == "__main__":
    main()
