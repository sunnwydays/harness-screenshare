"""Run with `python tests/sketch.py [--save-shots DIR]`. Needs Python, FFmpeg and Chrome or Edge."""
import argparse
import json
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from harness import feedback, render_feedback  # noqa: E402
from tests import compare_motion as cm  # noqa: E402
from tests.compare_feedback import cli, make_review, mouse_stroke, media_css_point  # noqa: E402

RED = (0xFF, 0x3B, 0x30)
CYAN = (0x00, 0xB4, 0xD8)


def pixel(rgb, width, x, y):
    o = (y * width + x) * 3
    return rgb[o], rgb[o + 1], rgb[o + 2]


def near(a, b, tol=40):
    return all(abs(p - q) <= tol for p, q in zip(a, b))


def count_color(rgb, width, box, color):
    x0, y0, w, h = box
    return sum(near(pixel(rgb, width, x, y), color) for y in range(y0, y0 + h) for x in range(x0, x0 + w))


SKETCH = {
    "side": "after",
    "strokes": [
        {"color": "#ff3b30", "width_px": 4, "shape": "rect", "label": "  Header    bar ",
         "points": [{"x": 100, "y": 80}, {"x": 500, "y": 160}]},
        {"color": "#00b4d8", "width_px": 4, "shape": "arrow", "label": "Too wide",
         "points": [{"x": 560, "y": 300}, {"x": 420, "y": 200}]},
        {"color": "#ffb000", "width_px": 4, "shape": "text", "label": "Save `button`",
         "points": [{"x": 200, "y": 300}]},
        {"color": "#ff3b30", "width_px": 4, "points": [{"x": 20, "y": 340}, {"x": 60, "y": 330}]},
    ],
    "comment": "Rough layout",
}


def test_import_and_render():
    folder = make_review("sketch-1", {
        "version": 1, "title": "Sketch", "expected_behavior": "Header fits.", "what_to_watch": "Header.", "fixture": "sketch", "viewport": {"width": 640, "height": 360},
        "before": None,
        "after": {"revision": "r1", "local_edits": "none", "media": "after.png", "capture_type": "screenshot"},
        "checks": [],
    })
    cm.write_png(folder / "after.png", 640, 360)
    Path("sketch.json").write_text(json.dumps({"id": "mark-sketch", **SKETCH}), encoding="utf-8")
    cli("feedback", "sketch-1", "sketch.json")

    saved = json.loads((folder / "feedback" / "mark-sketch.json").read_text(encoding="utf-8"))
    shapes = [s.get("shape") for s in saved["strokes"]]
    assert shapes == ["rect", "arrow", "text", None], shapes
    assert saved["strokes"][0]["label"] == "Header bar", saved["strokes"][0]
    assert "label" not in saved["strokes"][3]

    bundle = folder / "feedback" / "mark-sketch"
    clean, w, h = render_feedback.decode_png_rgb(bundle / "clean.png")
    marked, _, _ = render_feedback.decode_png_rgb(bundle / "marked.png")
    # Rect outline on all four edges, interior untouched.
    for x, y in ((300, 80), (300, 160), (100, 120), (500, 120)):
        assert near(pixel(marked, w, x, y), RED), (x, y, pixel(marked, w, x, y))
    assert pixel(marked, w, 300, 120) == pixel(clean, w, 300, 120)
    # Arrow shaft midpoint and head near its tip.
    assert near(pixel(marked, w, 490, 250), CYAN), pixel(marked, w, 490, 250)
    assert count_color(marked, w, (405, 190, 30, 30), CYAN) > 20
    # Badges: "1 HEADER BAR" above the rect, "3 SAVE 'BUTTON'" centred on its anchor.
    assert count_color(marked, w, (100, 55, 60, 22), RED) > 80
    assert count_color(clean, w, (100, 55, 60, 22), RED) == 0
    assert count_color(marked, w, (170, 290, 60, 20), (0xFF, 0xB0, 0x00)) > 80

    md = (bundle / "feedback.md").read_text(encoding="utf-8")
    assert "## Sketch areas" in md, md
    assert "1. box `x=100, y=80, w=400, h=80 px`" in md and "`Header bar`" in md, md
    assert "2. arrow from `(560, 300)` to `(420, 200) px` — `Too wide`" in md, md
    assert "3. text at `(200, 300) px` — `Save 'button'`" in md, md
    assert md.index("## Sketch areas") < md.index("## Images")
    assert not (bundle / "crop.png").exists(), "sketch spans most of the frame"

    html = (folder / "compare.html").read_text(encoding="utf-8")
    assert "<script>" not in html
    assert ">1 HEADER BAR</text>" in html and ">3 SAVE `BUTTON`</text>" in html, html


def test_validation():
    folder = make_review("sketch-bad", {
        "version": 1, "title": "Bad", "expected_behavior": "x", "what_to_watch": "x", "fixture": "bad", "viewport": {"width": 640, "height": 360},
        "before": None,
        "after": {"revision": "r1", "local_edits": "none", "media": "after.png", "capture_type": "screenshot"},
        "checks": [],
    })
    cm.write_png(folder / "after.png", 640, 360)
    p = {"x": 10, "y": 10}
    q = {"x": 50, "y": 50}
    bad = [
        ({"shape": "circle", "points": [p, q]}, "shape must be one of"),
        ({"shape": "rect", "points": [p, q, p]}, "exactly 2 points"),
        ({"shape": "arrow", "points": [p]}, "exactly 2 points"),
        ({"shape": "text", "points": [p]}, "1 point and a label"),
        ({"shape": "text", "label": "   ", "points": [p]}, "1 point and a label"),
        ({"points": [p, q], "label": "free"}, "cannot carry a label"),
        ({"shape": "rect", "label": "a\nb", "points": [p, q]}, "single-line"),
        ({"shape": "rect", "label": "x" * 81, "points": [p, q]}, "exceeds 80"),
        ({"shape": "rect", "label": 5, "points": [p, q]}, "single-line"),
    ]
    for i, (stroke, msg) in enumerate(bad):
        path = Path(f"bad{i}.json")
        path.write_text(json.dumps({"side": "after", "strokes": [{"color": "#ff3b30", **stroke}]}), encoding="utf-8")
        err = cli("feedback", "sketch-bad", str(path), fail=True)
        assert msg in err, (stroke, err)
    assert not (folder / "feedback").exists() or not list((folder / "feedback").glob("*.json"))


def test_browser_draw(session, shot_dir):
    out = cli("annotate", "shot one.png", "--no-serve")
    rid = out.split()[1]
    server, info = feedback.create_review_server(rid, port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        session.clear_errors()
        session.navigate(info["url"])
        session.eval_js("window.__labels = ['Nav area', 'Bigger']; window.prompt = () => window.__labels.shift() || '';")
        session.send("Input.dispatchKeyEvent", type="keyDown", key="b", text="b")
        session.send("Input.dispatchKeyEvent", type="keyUp", key="b")
        pressed = session.eval_js("document.querySelector('.tool-btn[data-tool=rect]').getAttribute('aria-pressed')")
        assert pressed == "true", pressed
        side = "after"
        a = media_css_point(session, side, 40, 30, 640, 360)
        b = media_css_point(session, side, 300, 120, 640, 360)
        mouse_stroke(session, [a, ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2), b])
        session.eval_js("document.querySelector('.tool-btn[data-tool=arrow]').click()")
        c = media_css_point(session, side, 500, 300, 640, 360)
        d = media_css_point(session, side, 320, 140, 640, 360)
        mouse_stroke(session, [c, d])
        info_text = session.eval_js("document.getElementById('ann-draft-info').textContent")
        assert "2 numbered areas" in info_text, info_text
        if shot_dir:
            session.screenshot_png(shot_dir / "sketch-draft.png")
        session.eval_js("document.getElementById('btn-save-mark').click()")
        deadline = time.monotonic() + 10
        files = []
        while time.monotonic() < deadline and not files:
            files = list((Path("data/reviews") / rid / "feedback").glob("*.json"))
            time.sleep(0.1)
        assert files, "mark was not saved"
        time.sleep(0.5)
        ann = json.loads(files[0].read_text(encoding="utf-8"))
        assert [(s["shape"], s["label"]) for s in ann["strokes"]] == [("rect", "Nav area"), ("arrow", "Bigger")], ann
        texts = session.eval_js("Array.from(document.querySelectorAll('#marks-after text')).map(t => t.textContent)")
        assert texts == ["1 NAV AREA", "2 BIGGER"], texts
        if shot_dir:
            session.screenshot_png(shot_dir / "sketch-saved.png")
            bundle = files[0].with_suffix("")
            (shot_dir / "sketch-marked.png").write_bytes((bundle / "marked.png").read_bytes())
        assert not session.exceptions, session.exceptions
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def main(shot_dir):
    test_import_and_render()
    test_validation()
    cm.write_png(Path("shot one.png"), 640, 360, dot_rgb=(40, 120, 255))
    with cm.ChromeSession() as session:
        test_browser_draw(session, shot_dir)
    print("sketch ok")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--save-shots", type=Path, default=None)
    args = parser.parse_args()
    shots = args.save_shots.resolve() if args.save_shots else None
    if shots:
        shots.mkdir(parents=True, exist_ok=True)
    home = os.getcwd()
    with tempfile.TemporaryDirectory(prefix="sketch tools ") as tmp:
        os.chdir(tmp)
        try:
            main(shots)
        finally:
            os.chdir(home)
