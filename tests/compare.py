"""Run with `python tests/compare.py`. Needs only Python (no tutor or FFmpeg)."""
import json
import os
import struct
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path
from urllib.parse import unquote, urlparse
from urllib.request import url2pathname

ROOT = Path(__file__).resolve().parents[1]


def write_png(path, width, height, bg_rgb=(26, 29, 36), dot_rgb=None):
    """Write a small RGB PNG using only the Python standard library."""
    rows = []
    for y in range(height):
        row = bytearray([0])  # filter type 0
        for x in range(width):
            color = bg_rgb
            if dot_rgb and ((x - width // 2) ** 2 + (y - height // 2) ** 2) <= 100:
                color = dot_rgb
            row.extend(color)
        rows.append(bytes(row))
    raw = b"".join(rows)

    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(png)


def cli(*args, fail=False):
    env = dict(os.environ, PYTHONPATH=str(ROOT), PYTHONUTF8="1")
    result = subprocess.run([sys.executable, "-m", "harness", *args], env=env,
                            capture_output=True, encoding="utf-8")
    assert bool(result.returncode) == fail, (args, result.stdout, result.stderr)
    return result.stderr if fail else result.stdout


def make_review(review_id, manifest):
    folder = Path("data") / "reviews" / review_id
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return folder


def base_manifest(**overrides):
    data = {
        "version": 1,
        "title": "Remove stray blue dots",
        "expected_behavior": "Panel stays dark until arrows begin.",
        "what_to_watch": "Center region of the dark panel before the beat.",
        "fixture": "blue-dot-panel",
        "viewport": {"width": 1280, "height": 720},
        "before": {
            "revision": "abc1234",
            "local_edits": "none",
            "media": "before view.png",
            "capture_type": "crop",
            "crop": [40, 20, 320, 180],
            "full_media": "before full.png",
            "preview": {
                "url": "http://127.0.0.1:4173/before",
                "status": "verified",
                "verified_at": "2026-12-19 10:00",
            },
        },
        "after": {
            "revision": "def5678",
            "local_edits": "Removed early dot draw call",
            "media": "after view.png",
            "capture_type": "screenshot",
        },
        "checks": [
            {
                "name": "No early blue dots",
                "scope": "visual regression",
                "before_state": "failed",
                "state": "passed",
                "detail": "Clean dark panel at t=2.20s.",
            },
            {
                "name": "Arrows complete",
                "scope": "timing",
                "state": "passed",
            },
        ],
    }
    data.update(overrides)
    return data


def test_happy_path_spaces_and_regression():
    review_id = "blue-dot fix"
    manifest = base_manifest()
    folder = make_review(review_id, manifest)
    write_png(folder / "before view.png", 320, 180, dot_rgb=(40, 120, 255))
    write_png(folder / "before full.png", 640, 360, dot_rgb=(40, 120, 255))
    write_png(folder / "after view.png", 320, 180)

    lines = cli("compare", review_id).strip().splitlines()
    assert len(lines) == 2, lines
    uri, obs = lines
    assert uri.startswith("file:///") and "%20" in uri, uri
    resolved = Path(url2pathname(unquote(urlparse(uri).path)))
    assert resolved.resolve() == (folder / "compare.html").resolve()
    assert "Remove stray blue dots" in obs
    assert "2 passed" in obs and "1 failed before, passed after" in obs

    html = (folder / "compare.html").read_text(encoding="utf-8")
    assert 'class="overall status-passed"' in html
    assert "before%20view.png" in html
    assert "before%20full.png" in html
    assert "after%20view.png" in html
    assert "state-failed" in html and "Before: ✕ Failed" in html
    assert "state-passed" in html and "After: ✓ Passed" in html
    assert "width:100.0000%;max-width:320px;" in html
    assert "Open full image" in html
    assert "1280 × 720" in html


def test_matching_scale_differing_dimensions():
    review_id = "scale-diff"
    folder = make_review(review_id, base_manifest(
        before={"revision": "a", "local_edits": "", "media": "before.png", "capture_type": "screenshot"},
        after={"revision": "b", "local_edits": "", "media": "after.png", "capture_type": "screenshot"},
    ))
    write_png(folder / "before.png", 600, 300)
    write_png(folder / "after.png", 300, 300)

    cli("compare", review_id)
    html = (folder / "compare.html").read_text(encoding="utf-8")
    assert "width:100.0000%;max-width:600px;" in html
    assert "width:50.0000%;max-width:300px;" in html
    assert "Size differs" in html


def test_path_escapes_rejected():
    outside_dir = Path("outside_secret").resolve()
    outside_dir.mkdir(exist_ok=True)
    outside_png = outside_dir / "secret.png"
    write_png(outside_png, 80, 60)

    # 1. Parent traversal in media
    f1 = make_review("esc-parent", base_manifest(
        before={"revision": "a", "local_edits": "", "media": "../secret.png", "capture_type": "screenshot"},
        after=None,
    ))
    cli("compare", "esc-parent", fail=True)
    assert not (f1 / "compare.html").exists()

    # 2. Parent traversal in full_media
    f2 = make_review("esc-full", base_manifest(
        before={
            "revision": "a", "local_edits": "", "media": "ok.png",
            "full_media": "../../outside_secret/secret.png", "capture_type": "crop",
        },
        after=None,
    ))
    write_png(f2 / "ok.png", 80, 60)
    cli("compare", "esc-full", fail=True)
    assert not (f2 / "compare.html").exists()

    # 3. Absolute path
    f3 = make_review("esc-abs", base_manifest(
        before={"revision": "a", "local_edits": "", "media": str(outside_png), "capture_type": "screenshot"},
        after=None,
    ))
    cli("compare", "esc-abs", fail=True)
    assert not (f3 / "compare.html").exists()

    # 4. POSIX root & UNC path
    for rid, bad in (("esc-posix", "/etc/passwd"), ("esc-unc", r"\\server\share\img.png")):
        f = make_review(rid, base_manifest(
            before={"revision": "a", "local_edits": "", "media": bad, "capture_type": "screenshot"},
            after=None,
        ))
        cli("compare", rid, fail=True)
        assert not (f / "compare.html").exists()

    # 5. NTFS junction (Windows unprivileged directory escape)
    f5 = make_review("esc-junction", base_manifest(
        before={"revision": "a", "local_edits": "", "media": "escape_dir/secret.png", "capture_type": "screenshot"},
        after=None,
    ))
    junction = f5 / "escape_dir"
    if os.name == "nt":
        subprocess.run(["cmd", "/c", "mklink", "/J", str(junction), str(outside_dir)],
                       check=True, capture_output=True)
        try:
            err = cli("compare", "esc-junction", fail=True)
            assert "escapes review folder" in err
            assert not (f5 / "compare.html").exists()
        finally:
            os.rmdir(junction)

    # 6. Symlink (when OS permits creating symlinks)
    f6 = make_review("esc-symlink", base_manifest(
        before={"revision": "a", "local_edits": "", "media": "link.png", "capture_type": "screenshot"},
        after=None,
    ))
    link = f6 / "link.png"
    try:
        os.symlink(outside_png, link)
    except OSError:
        pass
    else:
        err = cli("compare", "esc-symlink", fail=True)
        assert "escapes review folder" in err
        assert not (f6 / "compare.html").exists()

    # 7. Review ID escapes
    for bad_id in ("../outside_secret", "a/b", r"a\b", ".."):
        cli("compare", bad_id, fail=True)

    # 8. Disallowed preview URL schemes
    for bad_url in ("javascript:alert(1)", "file:///C:/Windows/win.ini"):
        rid = f"esc-url-{abs(hash(bad_url))}"
        f = make_review(rid, base_manifest(
            before={
                "revision": "a", "local_edits": "", "media": "ok.png",
                "capture_type": "screenshot", "preview": {"url": bad_url, "status": "verified"},
            },
            after=None,
        ))
        write_png(f / "ok.png", 80, 60)
        cli("compare", rid, fail=True)
        assert not (f / "compare.html").exists()


def test_missing_side_and_mock():
    # Missing side via null + top-level reason
    f1 = make_review("missing-before", base_manifest(
        before=None,
        before_missing_reason="Baseline screenshot was not saved before the refactor.",
        after={"revision": "after1", "local_edits": "New layout", "media": "after.png", "capture_type": "screenshot"},
    ))
    write_png(f1 / "after.png", 200, 120)
    _, obs = cli("compare", "missing-before").strip().splitlines()
    html = (f1 / "compare.html").read_text(encoding="utf-8")
    assert "AFTER ONLY — BEFORE MISSING" in html
    assert "Baseline screenshot was not saved before the refactor." in html
    assert 'class="overall status-passed"' not in html
    assert "before side missing" in obs

    # Missing side via object missing_reason + mock after side
    f2 = make_review("mock-side", base_manifest(
        before={"missing_reason": "No baseline captured."},
        after={"revision": "mock1", "local_edits": "Simulated preview", "media": "mock.png", "capture_type": "mock"},
    ))
    write_png(f2 / "mock.png", 200, 120)
    _, obs2 = cli("compare", "mock-side").strip().splitlines()
    html2 = (f2 / "compare.html").read_text(encoding="utf-8")
    assert "capture-mock" in html2 and "MOCK — NOT A LIVE CAPTURE" in html2
    assert "No baseline captured." in html2
    assert 'class="overall status-passed"' not in html2
    assert "mock capture on after" in obs2


def test_missing_media():
    folder = make_review("missing-media", base_manifest(
        before={"revision": "a", "local_edits": "none", "media": "not-on-disk.png", "capture_type": "screenshot"},
        after={"revision": "b", "local_edits": "none", "media": "after.png", "capture_type": "screenshot"},
    ))
    write_png(folder / "after.png", 200, 120)

    _, obs = cli("compare", "missing-media").strip().splitlines()
    html = (folder / "compare.html").read_text(encoding="utf-8")
    assert 'class="overall status-missing-media"' in html
    assert 'class="overall status-passed"' not in html
    assert 'class="missing-media"' in html and "not-on-disk.png" in html
    assert "missing media on before" in obs


def test_unverified_vs_passed_and_expired_preview():
    folder = make_review("unverified-expired", base_manifest(
        before={
            "revision": "a", "local_edits": "none", "media": "before.png", "capture_type": "screenshot",
            "preview": {"url": "http://127.0.0.1:4173/demo", "status": "expired"},
        },
        after={"revision": "b", "local_edits": "none", "media": "after.png", "capture_type": "screenshot"},
        checks=[
            {"name": "Layout renders", "scope": "smoke", "state": "passed"},
            {"name": "Screen reader labels", "scope": "accessibility", "state": "unverified"},
        ],
    ))
    write_png(folder / "before.png", 200, 120)
    write_png(folder / "after.png", 200, 120)

    _, obs = cli("compare", "unverified-expired").strip().splitlines()
    html = (folder / "compare.html").read_text(encoding="utf-8")
    assert 'class="overall status-attention"' in html and 'class="overall status-passed"' not in html
    assert 'class="badge state-passed"' in html and 'class="badge state-unverified"' in html
    assert 'class="preview preview-expired"' in html and "PREVIEW EXPIRED" in html
    assert '<a href="http://127.0.0.1:4173/demo"' not in html
    assert "1 passed, 1 unverified" in obs and "expired preview on before" in obs


def test_html_escaping():
    payload = '<script>alert("x")</script><img src=x onerror=alert(1)>\'"&<>'
    folder = make_review("escape-html", {
        "version": 1,
        "title": f"Title {payload}",
        "expected_behavior": f"Expected {payload}",
        "what_to_watch": f"Watch {payload}",
        "fixture": f"Fixture {payload}",
        "viewport": f"1280x720 {payload}",
        "before": {"missing_reason": f"Reason {payload}"},
        "after": {
            "revision": f"rev {payload}",
            "local_edits": f"edits {payload}",
            "media": "after.png",
            "capture_type": "screenshot",
        },
        "checks": [
            {"name": f"Check {payload}", "scope": f"Scope {payload}", "state": "unverified", "detail": payload}
        ],
    })
    write_png(folder / "after.png", 160, 100)

    cli("compare", "escape-html")
    html = (folder / "compare.html").read_text(encoding="utf-8")
    assert "<script>" not in html
    assert "<img src=x onerror=alert(1)>" not in html
    assert "onerror=alert(1)" not in html.replace("&lt;img src=x onerror=alert(1)&gt;", "")
    assert "&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt;" in html


def test_invalid_schema():
    for rid, bad in (
        ("bad-ver", base_manifest(version=2)),
        ("no-ver", {k: v for k, v in base_manifest().items() if k != "version"}),
        ("bad-state", base_manifest(checks=[{"name": "x", "scope": "y", "state": "ok"}])),
        ("bad-cap", base_manifest(
            before={"revision": "a", "local_edits": "", "media": "a.png", "capture_type": "video"},
            after=None,
        )),
    ):
        make_review(rid, bad)
        cli("compare", rid, fail=True)


def check():
    test_happy_path_spaces_and_regression()
    test_matching_scale_differing_dimensions()
    test_path_escapes_rejected()
    test_missing_side_and_mock()
    test_missing_media()
    test_unverified_vs_passed_and_expired_preview()
    test_html_escaping()
    test_invalid_schema()
    print("compare ok")


if __name__ == "__main__":
    home = os.getcwd()
    with tempfile.TemporaryDirectory(prefix="compare test ") as tmp:
        os.chdir(tmp)
        try:
            check()
        finally:
            os.chdir(home)
