"""Run with `python tests/compare_motion.py`. Needs Python, FFmpeg, and Chrome/Edge (no tutor)."""
import argparse
import base64
import hashlib
import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.request
import zlib
from pathlib import Path
from urllib.parse import unquote, urlparse
from urllib.request import url2pathname

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tests import fixtures  # noqa: E402


def find_browser():
    candidates = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ]
    for name in ("chrome", "google-chrome", "chromium", "msedge"):
        found = shutil.which(name)
        if found:
            candidates.insert(0, found)
    for path in candidates:
        if path and Path(path).is_file():
            return path
    raise RuntimeError("No Chrome or Edge binary found for headless motion verification")


class _WSClient:
    """Minimal stdlib RFC 6455 WebSocket client for Chrome DevTools Protocol."""

    def __init__(self, ws_url, timeout=15):
        parsed = urlparse(ws_url)
        host = parsed.hostname or "127.0.0.1"
        port = parsed.port or 80
        path = parsed.path + (f"?{parsed.query}" if parsed.query else "")
        self.sock = socket.create_connection((host, port), timeout=timeout)
        self.sock.settimeout(timeout)
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        req = (
            f"GET {path} HTTP/1.1\r\n"
            f"Host: {host}:{port}\r\n"
            "Upgrade: websocket\r\n"
            "Connection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n"
        )
        self.sock.sendall(req.encode("ascii"))
        self.buf = b""
        while b"\r\n\r\n" not in self.buf:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise RuntimeError("WebSocket handshake closed early")
            self.buf += chunk
        header, self.buf = self.buf.split(b"\r\n\r\n", 1)
        if b"101" not in header.splitlines()[0]:
            raise RuntimeError(f"WebSocket handshake failed: {header!r}")
        expected = base64.b64encode(
            hashlib.sha1((key + "258EAFA5-E914-47DA-95CA-C5AB0DC85B11").encode("ascii")).digest()
        ).decode("ascii")
        if expected.encode("ascii") not in header:
            raise RuntimeError("Invalid Sec-WebSocket-Accept header")

    def _recv_exact(self, n):
        while len(self.buf) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise RuntimeError("WebSocket connection closed unexpectedly")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def send_text(self, text):
        payload = text.encode("utf-8")
        mask = os.urandom(4)
        header = bytearray([0x81])
        length = len(payload)
        if length < 126:
            header.append(0x80 | length)
        elif length < 65536:
            header.append(0x80 | 126)
            header.extend(struct.pack(">H", length))
        else:
            header.append(0x80 | 127)
            header.extend(struct.pack(">Q", length))
        header.extend(mask)
        masked = bytes(b ^ mask[i & 3] for i, b in enumerate(payload))
        self.sock.sendall(bytes(header) + masked)

    def _send_pong(self, payload):
        mask = os.urandom(4)
        header = bytearray([0x8A, 0x80 | len(payload)]) + mask
        masked = bytes(b ^ mask[i & 3] for i, b in enumerate(payload))
        self.sock.sendall(bytes(header) + masked)

    def recv_text(self):
        chunks = []
        while True:
            b0, b1 = self._recv_exact(2)
            fin = bool(b0 & 0x80)
            opcode = b0 & 0x0F
            masked = bool(b1 & 0x80)
            length = b1 & 0x7F
            if length == 126:
                length = struct.unpack(">H", self._recv_exact(2))[0]
            elif length == 127:
                length = struct.unpack(">Q", self._recv_exact(8))[0]
            mask = self._recv_exact(4) if masked else None
            payload = self._recv_exact(length)
            if mask:
                payload = bytes(b ^ mask[i & 3] for i, b in enumerate(payload))
            if opcode == 0x8:
                raise RuntimeError("WebSocket closed by browser")
            if opcode == 0x9:
                self._send_pong(payload)
                continue
            if opcode == 0xA:
                continue
            chunks.append(payload)
            if fin:
                return b"".join(chunks).decode("utf-8")

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


class ChromeSession:
    def __init__(self, width=1400, height=1100):
        self.browser = find_browser()
        self.profile = Path(tempfile.mkdtemp(prefix="cdp_profile_"))
        self.proc = subprocess.Popen(
            [
                self.browser,
                "--headless=new",
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-background-timer-throttling",
                "--disable-renderer-backgrounding",
                "--remote-debugging-port=0",
                f"--user-data-dir={self.profile}",
                "about:blank",
            ],
            stderr=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            text=True,
        )
        ws_url = None
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            line = self.proc.stderr.readline()
            if not line:
                break
            if "DevTools listening on ws://" in line:
                ws_url = line.split("DevTools listening on ", 1)[1].strip()
                break
        if not ws_url:
            self.close()
            raise RuntimeError("Could not obtain DevTools WebSocket URL")
        port = urlparse(ws_url).port
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=10) as resp:
            targets = json.loads(resp.read().decode("utf-8"))
        page = next(t for t in targets if t.get("type") == "page")
        self.ws = _WSClient(page["webSocketDebuggerUrl"], timeout=20)
        self._id = 0
        self.console_errors = []
        self.exceptions = []
        self.send("Page.enable")
        self.send("Runtime.enable")
        self.send("Log.enable")
        self.send(
            "Emulation.setDeviceMetricsOverride",
            width=width,
            height=height,
            deviceScaleFactor=1,
            mobile=False,
        )

    def _record_event(self, msg):
        method = msg.get("method")
        params = msg.get("params", {})
        if method == "Runtime.exceptionThrown":
            self.exceptions.append(params.get("exceptionDetails", {}).get("text", "exception"))
        elif method == "Runtime.consoleAPICalled" and params.get("type") == "error":
            args = [a.get("value", a.get("description", "")) for a in params.get("args", [])]
            self.console_errors.append(" ".join(map(str, args)))
        elif method == "Log.entryAdded":
            entry = params.get("entry", {})
            if entry.get("level") == "error":
                self.console_errors.append(f"{entry.get('source')}: {entry.get('text')}")

    def send(self, method, **params):
        self._id += 1
        req_id = self._id
        self.ws.send_text(json.dumps({"id": req_id, "method": method, "params": params}))
        while True:
            msg = json.loads(self.ws.recv_text())
            if msg.get("id") == req_id:
                if "error" in msg:
                    raise RuntimeError(f"CDP {method} error: {msg['error']}")
                return msg.get("result", {})
            self._record_event(msg)

    def clear_errors(self):
        self.console_errors.clear()
        self.exceptions.clear()

    def navigate(self, url):
        self.clear_errors()
        self.send("Page.navigate", url=url)
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            ready = self.eval_js("document.readyState")
            if ready == "complete":
                break
            time.sleep(0.05)
        self.eval_js("new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))")

    def eval_js(self, expr):
        res = self.send(
            "Runtime.evaluate",
            expression=expr,
            returnByValue=True,
            awaitPromise=True,
        )
        if "exceptionDetails" in res:
            raise RuntimeError(f"JS exception: {res['exceptionDetails']}")
        return res.get("result", {}).get("value")

    def wait_media_ready(self):
        self.eval_js(
            """(async () => {
              const vids = Array.from(document.querySelectorAll('video'));
              await Promise.all(vids.map(v => new Promise(res => {
                if (v.readyState >= 2) return res();
                v.addEventListener('loadeddata', res, { once: true });
                v.addEventListener('error', res, { once: true });
                setTimeout(res, 5000);
              })));
              const imgs = Array.from(document.querySelectorAll('img'));
              await Promise.all(imgs.map(i => i.complete ? null : new Promise(res => {
                i.addEventListener('load', res, { once: true });
                i.addEventListener('error', res, { once: true });
                setTimeout(res, 5000);
              })));
              await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
            })()"""
        )

    def wait_seeked(self):
        self.eval_js(
            """(async () => {
              const vids = Array.from(document.querySelectorAll('video'));
              await Promise.all(vids.map(v => new Promise(res => {
                if (!v.seeking) return res();
                v.addEventListener('seeked', res, { once: true });
                setTimeout(res, 3000);
              })));
              await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
            })()"""
        )

    def screenshot_png(self, path=None):
        data = self.send("Page.captureScreenshot", format="png")["data"]
        raw = base64.b64decode(data)
        if path is not None:
            Path(path).write_bytes(raw)
        return raw

    def close(self):
        if hasattr(self, "ws"):
            self.ws.close()
        if hasattr(self, "proc") and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        shutil.rmtree(self.profile, ignore_errors=True)

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def decode_png_rgb(png_bytes):
    """Decode PNG bytes into (width, height, raw_rgb24_bytes) using FFmpeg."""
    with tempfile.TemporaryDirectory() as tmp:
        p = Path(tmp) / "shot.png"
        p.write_bytes(png_bytes)
        info = json.loads(
            subprocess.check_output(
                ["ffprobe", "-v", "error", "-select_streams", "v:0",
                 "-show_entries", "stream=width,height", "-of", "json", str(p)],
                text=True,
            )
        )["streams"][0]
        w, h = info["width"], info["height"]
        raw = subprocess.check_output(
            ["ffmpeg", "-loglevel", "error", "-i", str(p), "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
        )
        return w, h, raw


def rgb_at(decoded, x, y):
    w, h, raw = decoded
    cx = max(0, min(w - 1, int(round(x))))
    cy = max(0, min(h - 1, int(round(y))))
    i = (cy * w + cx) * 3
    return raw[i], raw[i + 1], raw[i + 2]


def rgb_max_near(decoded, x, y, radius=1):
    w, h, raw = decoded
    best = (0, 0, 0)
    best_sum = -1
    for dy in range(-radius, radius + 1):
        for dx in range(-radius, radius + 1):
            cx = max(0, min(w - 1, int(round(x)) + dx))
            cy = max(0, min(h - 1, int(round(y)) + dy))
            i = (cy * w + cx) * 3
            rgb = (raw[i], raw[i + 1], raw[i + 2])
            if sum(rgb) > best_sum:
                best_sum = sum(rgb)
                best = rgb
    return best


def mapped_point(session, side, sx, sy, src_w, src_h):
    rect = session.eval_js(
        f"""(() => {{
          const el = document.getElementById('media-{side}');
          const r = el.getBoundingClientRect();
          return {{left: r.left, top: r.top, width: r.width, height: r.height, dpr: window.devicePixelRatio || 1}};
        }})()"""
    )
    px = (rect["left"] + sx * (rect["width"] / src_w)) * rect["dpr"]
    py = (rect["top"] + sy * (rect["height"] / src_h)) * rect["dpr"]
    return px, py


def write_png(path, width, height, bg_rgb=(26, 29, 36), dot_rgb=None, dot_pos=None):
    rows = []
    cx, cy = dot_pos if dot_pos else (width // 2, height // 2)
    for y in range(height):
        row = bytearray([0])
        for x in range(width):
            color = bg_rgb
            if dot_rgb and ((x - cx) ** 2 + (y - cy) ** 2) <= 144:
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


def trim_clip(src, dst, start_frame, end_frame):
    subprocess.run(
        [
            "ffmpeg", "-loglevel", "error", "-y", "-i", str(src),
            "-vf", f"trim=start_frame={start_frame}:end_frame={end_frame},setpts=PTS-STARTPTS",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-preset", "veryfast", "-crf", "18",
            str(dst),
        ],
        check=True,
    )


def cli(*args, fail=False):
    env = dict(os.environ, PYTHONPATH=str(ROOT), PYTHONUTF8="1")
    result = subprocess.run(
        [sys.executable, "-m", "harness", *args],
        env=env,
        capture_output=True,
        encoding="utf-8",
    )
    assert bool(result.returncode) == fail, (args, result.stdout, result.stderr)
    return result.stderr if fail else result.stdout


def make_review(review_id, manifest):
    folder = Path("data") / "reviews" / review_id
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return folder


def read_side_state(session, side):
    return session.eval_js(
        f"""(() => {{
          const card = document.querySelector('[data-side="{side}"]');
          const media = document.getElementById('media-{side}');
          const isVideo = media && media.tagName === 'VIDEO';
          return {{
            state: card.getAttribute('data-side-state'),
            frameIndex: Number(card.getAttribute('data-frame-index')),
            origMs: Number(card.getAttribute('data-orig-ms')),
            relMs: Number(card.getAttribute('data-rel-ms')),
            badge: card.querySelector('.side-live-badge').textContent,
            origText: card.querySelector('.orig-time').textContent,
            relText: card.querySelector('.rel-time').textContent,
            videoTimeMs: isVideo ? media.currentTime * 1000 : null,
            videoPaused: isVideo ? media.paused : null,
          }};
        }})()"""
    )


def set_scrub(session, rel_ms):
    session.eval_js(
        f"""(() => {{
          const s = document.getElementById('scrubber');
          s.value = String({rel_ms});
          s.dispatchEvent(new Event('input', {{ bubbles: true }}));
        }})()"""
    )
    session.wait_seeked()


def test_blue_dot_clips_different_leadins_and_controls(session, before_full, after_full, shot_dir=None):
    review_id = "blue-dot motion"
    folder = Path("data") / "reviews" / review_id
    folder.mkdir(parents=True, exist_ok=True)
    # before: source frames 60..209 (150 frames, 2.5s), trigger at local frame 60 (1000 ms, 1.0s lead-in)
    # dots at source 132..137 -> local 72..77 -> rel +200..+283.3 ms
    # arrows start source 138 -> local 78 -> rel +300 ms, finish source 161 -> local 101 -> rel +683.3 ms
    trim_clip(before_full, folder / "before clip.mp4", 60, 210)
    # after: source frames 90..209 (120 frames, 2.0s), trigger at local frame 30 (500 ms, 0.5s lead-in)
    trim_clip(after_full, folder / "after clip.mp4", 90, 210)

    manifest = {
        "version": 1,
        "title": "Blue-dot timing fix (motion)",
        "expected_behavior": "No blue dots appear before the beat; both arrows finish cleanly.",
        "what_to_watch": "Panel region (722, 490) between +200 ms and +283 ms after the trigger.",
        "fixture": "blue-dot-panel",
        "viewport": {"width": 1920, "height": 1080},
        "trigger_label": "Beat cue",
        "before": {
            "revision": "abc1234",
            "local_edits": "none",
            "media": "before clip.mp4",
            "capture_type": "clip",
            "playback": "real-time",
            "trigger_ms": 1000,
        },
        "after": {
            "revision": "def5678",
            "local_edits": "Removed early dot draw call",
            "media": "after clip.mp4",
            "capture_type": "clip",
            "playback": "real-time",
            "trigger_ms": 500,
        },
        "checks": [
            {
                "name": "No early blue dots before beat",
                "scope": "motion regression",
                "before_state": "failed",
                "state": "passed",
                "detail": "Clean dark panel at +210 ms after trigger.",
            },
            {
                "name": "Both arrows finish",
                "scope": "timing",
                "state": "passed",
            },
        ],
    }
    make_review(review_id, manifest)
    lines = cli("compare", review_id).strip().splitlines()
    assert len(lines) == 2, lines
    uri, obs = lines
    assert uri.startswith("file:///") and "%20" in uri, uri
    assert Path(url2pathname(unquote(urlparse(uri).path))).resolve() == (folder / "compare.html").resolve()
    assert "real-time playback" in obs, obs

    session.navigate(uri)
    session.wait_media_ready()
    session.wait_seeked()
    assert not session.console_errors and not session.exceptions, (session.console_errors, session.exceptions)

    # Playback badge check
    badges = session.eval_js(
        "({b: document.querySelector('[data-side=before] .pill-realtime').textContent,"
        " a: document.querySelector('[data-side=after] .pill-realtime').textContent})"
    )
    assert badges == {"b": "REAL-TIME", "a": "REAL-TIME"}, badges

    # Initial state at min_rel = -1000 ms: before is lead-in, after is waiting (shorter lead-in)
    b0 = read_side_state(session, "before")
    a0 = read_side_state(session, "after")
    assert b0["state"] == "active" and b0["frameIndex"] == 0, b0
    assert a0["state"] == "waiting" and a0["frameIndex"] == 0, a0
    assert "WAITING" in a0["badge"], a0

    # Jump to trigger (0 ms): before at 1.000 s (frame 60), after at 0.500 s (frame 30)
    session.eval_js("document.getElementById('btn-trigger').click()")
    session.wait_seeked()
    bt = read_side_state(session, "before")
    at = read_side_state(session, "after")
    assert abs(bt["frameIndex"] - 60) <= 1 and abs(bt["videoTimeMs"] - 1000) <= 17, bt
    assert abs(at["frameIndex"] - 30) <= 1 and abs(at["videoTimeMs"] - 500) <= 17, at

    # Scrub to +210 ms (inside blue-dot window): before shows dots, after is clean
    set_scrub(session, 210)
    bd = read_side_state(session, "before")
    ad = read_side_state(session, "after")
    assert abs(bd["frameIndex"] - 72) <= 1 and abs(bd["videoTimeMs"] - 1210) <= 17, bd
    assert abs(ad["frameIndex"] - 42) <= 1 and abs(ad["videoTimeMs"] - 710) <= 17, ad

    shot_dots = shot_dir / "01-blue-dot-before-beat.png" if shot_dir else None
    decoded_dots = decode_png_rgb(session.screenshot_png(shot_dots))
    b_dot_xy = mapped_point(session, "before", 722, 490, 1920, 1080)
    a_dot_xy = mapped_point(session, "after", 722, 490, 1920, 1080)
    br, bg, bb = rgb_at(decoded_dots, *b_dot_xy)
    ar, ag, ab = rgb_at(decoded_dots, *a_dot_xy)
    assert bb - br > 80, f"Expected blue dot on before at +210ms, got {(br, bg, bb)}"
    assert ab - ar < 40, f"Expected clean panel on after at +210ms, got {(ar, ag, ab)}"

    # Frame stepping: +6 forward, -2 back
    start_b, start_a = bd["frameIndex"], ad["frameIndex"]
    for _ in range(6):
        session.eval_js("document.getElementById('btn-step-fwd').click()")
    session.wait_seeked()
    b_fwd = read_side_state(session, "before")
    a_fwd = read_side_state(session, "after")
    assert abs(b_fwd["frameIndex"] - (start_b + 6)) <= 1, (start_b, b_fwd)
    assert abs(a_fwd["frameIndex"] - (start_a + 6)) <= 1, (start_a, a_fwd)

    for _ in range(2):
        session.eval_js("document.getElementById('btn-step-back').click()")
    session.wait_seeked()
    b_back = read_side_state(session, "before")
    a_back = read_side_state(session, "after")
    assert abs(b_back["frameIndex"] - (start_b + 4)) <= 1, (start_b, b_back)
    assert abs(a_back["frameIndex"] - (start_a + 4)) <= 1, (start_a, a_back)

    # Scrub to +800 ms: confirm both arrows finish on both sides
    set_scrub(session, 800)
    decoded_end = decode_png_rgb(session.screenshot_png())
    for side in ("before", "after"):
        for sx, sy in ((652, 522), (884, 522), (652, 564), (884, 564)):
            px, py = mapped_point(session, side, sx, sy, 1920, 1080)
            r, g, b = rgb_max_near(decoded_end, px, py)
            assert min(r, g, b) > 150, f"Expected white arrow pixel on {side} at {(sx, sy)}, got {(r, g, b)}"

    # Toggle 0.5x half speed, replay, play briefly, pause, confirm alignment
    session.eval_js("document.getElementById('btn-speed').click()")
    rate = session.eval_js("document.getElementById('motion-controls').getAttribute('data-rate')")
    assert rate == "0.5", rate

    session.eval_js("document.getElementById('btn-replay').click()")
    time.sleep(0.35)
    session.eval_js("document.getElementById('btn-play').click()")
    session.wait_seeked()
    rel_after_play = float(session.eval_js("document.getElementById('motion-controls').getAttribute('data-rel-ms')"))
    assert -950 < rel_after_play < -400, f"Expected 0.5x replay advance from -1000ms, got {rel_after_play}"
    bp = read_side_state(session, "before")
    assert abs(bp["videoTimeMs"] - (1000 + rel_after_play)) <= 18, (rel_after_play, bp)
    assert not session.console_errors and not session.exceptions, (session.console_errors, session.exceptions)


def test_deliberate_delay_and_ended_hold(session, before_full, after_full, shot_dir=None):
    review_id = "delayed-pair"
    folder = Path("data") / "reviews" / review_id
    folder.mkdir(parents=True, exist_ok=True)
    # before: frames 60..209 (2.5s), trigger_ms=1000 -> arrows start at rel +300ms, ends at rel +1500ms
    trim_clip(before_full, folder / "before.mp4", 60, 210)
    # after_delayed: frames 42..209 (2.8s), trigger_ms=1000 -> arrows start at source 138 = local 96 = 1600ms = rel +600ms (300ms delayed!)
    # and ends at rel +1800ms
    trim_clip(after_full, folder / "after-delayed.mp4", 42, 210)

    make_review(review_id, {
        "version": 1,
        "title": "Deliberate 300 ms latency check",
        "expected_behavior": "Sync must keep the 300 ms delay visible and hold before's last frame.",
        "what_to_watch": "Arrow onset at +400 ms and ended hold state at +1650 ms.",
        "fixture": "blue-dot-panel",
        "viewport": {"width": 1920, "height": 1080},
        "before": {
            "revision": "rev-before",
            "local_edits": "none",
            "media": "before.mp4",
            "capture_type": "clip",
            "playback": "real-time",
            "trigger_ms": 1000,
        },
        "after": {
            "revision": "rev-delayed",
            "local_edits": "Simulated 300 ms delay",
            "media": "after-delayed.mp4",
            "capture_type": "clip",
            "playback": "simulated",
            "playback_note": "Deterministic replay with +300 ms delay",
            "trigger_ms": 1000,
        },
        "checks": [
            {"name": "Delay stays visible", "scope": "timing", "state": "passed"},
        ],
    })
    uri, obs = cli("compare", review_id).strip().splitlines()
    assert "before real-time, after simulated" in obs, obs

    session.navigate(uri)
    session.wait_media_ready()
    session.wait_seeked()

    # Check distinct REAL-TIME vs SIMULATED badges
    assert session.eval_js("document.querySelector('[data-side=before] .pill-realtime').textContent") == "REAL-TIME"
    assert session.eval_js("document.querySelector('[data-side=after] .pill-simulated').textContent") == "SIMULATED"

    # At rel = +400 ms: before already drew arrow start (rel +300 ms), after is still dark (rel +600 ms)
    set_scrub(session, 400)
    decoded_delay = decode_png_rgb(session.screenshot_png())
    b_xy = mapped_point(session, "before", 652, 522, 1920, 1080)
    a_xy = mapped_point(session, "after", 652, 522, 1920, 1080)
    br, bg, bb = rgb_max_near(decoded_delay, *b_xy)
    ar, ag, ab = rgb_max_near(decoded_delay, *a_xy)
    assert min(br, bg, bb) > 150, f"Expected arrow started on before at +400ms, got {(br, bg, bb)}"
    assert max(ar, ag, ab) < 90, f"Expected delayed after still dark at +400ms, got {(ar, ag, ab)}"

    # At rel = +1650 ms: before has ENDED and holds frame 149 (arrows finished); after is still ACTIVE
    set_scrub(session, 1650)
    be = read_side_state(session, "before")
    ae = read_side_state(session, "after")
    assert be["state"] == "ended" and be["frameIndex"] == 149 and be["videoPaused"] is True, be
    assert "ENDED — HOLDING LAST FRAME" in be["badge"], be
    assert ae["state"] == "active" and abs(ae["origMs"] - 2650) <= 1, ae

    shot_ended = shot_dir / "02-delayed-and-ended-hold.png" if shot_dir else None
    decoded_ended = decode_png_rgb(session.screenshot_png(shot_ended))
    b_end_xy = mapped_point(session, "before", 884, 522, 1920, 1080)
    r, g, b = rgb_max_near(decoded_ended, *b_end_xy)
    assert min(r, g, b) > 150, f"Expected before to hold finished arrow frame while ended, got {(r, g, b)}"
    assert not session.console_errors and not session.exceptions, (session.console_errors, session.exceptions)


def test_frame_sequence_sync_and_missing_frames(session):
    review_id = "frames-sync"
    folder = Path("data") / "reviews" / review_id
    # before: 6 frames at 100ms, trigger_ms=200 (lead-in 200ms), blue dot at rel +100ms (frame 3)
    # after:  4 frames at 100ms, trigger_ms=100 (lead-in 100ms), clean at rel +100ms (frame 2), ends 100ms earlier
    for i in range(6):
        dot = (40, 120, 255) if i == 3 else None
        write_png(folder / "before" / f"f{i}.png", 200, 120, dot_rgb=dot)
    for i in range(4):
        write_png(folder / "after" / f"f{i}.png", 200, 120, bg_rgb=(26, 29, 36))

    make_review(review_id, {
        "version": 1,
        "title": "Frame sequence sync",
        "expected_behavior": "PNG frame sequences align at trigger and shorter side holds last frame.",
        "what_to_watch": "Frame 3 on before (+100 ms) vs Frame 2 on after (+100 ms).",
        "fixture": "synthetic-frames",
        "viewport": "200x120",
        "playback": "simulated",
        "before": {
            "revision": "f-before",
            "local_edits": "none",
            "capture_type": "frames",
            "trigger_ms": 200,
            "frames": [{"media": f"before/f{i}.png", "time_ms": i * 100} for i in range(6)],
        },
        "after": {
            "revision": "f-after",
            "local_edits": "removed dot",
            "capture_type": "frames",
            "trigger_ms": 100,
            "frames": [{"media": f"after/f{i}.png", "time_ms": i * 100} for i in range(4)],
        },
        "checks": [
            {"name": "Frames align", "scope": "motion", "state": "passed"},
        ],
    })
    uri, obs = cli("compare", review_id).strip().splitlines()
    assert "simulated playback" in obs, obs

    session.navigate(uri)
    session.wait_media_ready()
    assert session.eval_js("document.querySelector('[data-side=before] .pill-simulated').textContent") == "SIMULATED"

    # Initial min_rel = -200ms: before at frame 0 (lead-in), after waiting at frame 0
    assert read_side_state(session, "before")["frameIndex"] == 0
    assert read_side_state(session, "after")["state"] == "waiting"

    # Trigger = 0ms: before frame 2, after frame 1
    session.eval_js("document.getElementById('btn-trigger').click()")
    assert read_side_state(session, "before")["frameIndex"] == 2
    assert read_side_state(session, "after")["frameIndex"] == 1

    # Step +1 -> rel +100ms: before shows blue dot (frame 3), after is clean (frame 2)
    session.eval_js("document.getElementById('btn-step-fwd').click()")
    session.wait_media_ready()
    assert read_side_state(session, "before")["frameIndex"] == 3
    assert read_side_state(session, "after")["frameIndex"] == 2
    decoded = decode_png_rgb(session.screenshot_png())
    br, bg, bb = rgb_at(decoded, *mapped_point(session, "before", 100, 60, 200, 120))
    ar, ag, ab = rgb_at(decoded, *mapped_point(session, "after", 100, 60, 200, 120))
    assert bb - br > 100, (br, bg, bb)
    assert ab - ar < 30, (ar, ag, ab)

    # At rel +350ms: before is active (frame 5), after is ended (holding frame 3)
    set_scrub(session, 350)
    assert read_side_state(session, "before")["state"] == "active"
    assert read_side_state(session, "before")["frameIndex"] == 5
    ae = read_side_state(session, "after")
    assert ae["state"] == "ended" and ae["frameIndex"] == 3, ae
    assert not session.console_errors and not session.exceptions, (session.console_errors, session.exceptions)

    # Missing frame file -> MISSING MEDIA
    miss_id = "frames-missing"
    miss_dir = Path("data") / "reviews" / miss_id
    write_png(miss_dir / "f0.png", 100, 60)
    make_review(miss_id, {
        "version": 1,
        "title": "Missing frame check",
        "expected_behavior": "Missing frame reported clearly.",
        "what_to_watch": "Missing media banner.",
        "fixture": "synthetic-frames",
        "viewport": "100x60",
        "before": {
            "revision": "a",
            "local_edits": "none",
            "capture_type": "frames",
            "playback": "simulated",
            "trigger_ms": 0,
            "frames": [
                {"media": "f0.png", "time_ms": 0},
                {"media": "f1-gone.png", "time_ms": 100},
            ],
        },
        "after": None,
        "checks": [{"name": "ok", "scope": "s", "state": "passed"}],
    })
    _, obs_miss = cli("compare", miss_id).strip().splitlines()
    html_miss = (miss_dir / "compare.html").read_text(encoding="utf-8")
    assert 'class="overall status-missing-media"' in html_miss
    assert "f1-gone.png" in html_miss and "missing media on before" in obs_miss


def test_motion_security_validation_and_xss(session, sample_clip):
    outside = Path("outside_motion").resolve()
    outside.mkdir(exist_ok=True)
    outside_clip = outside / "secret.mp4"
    outside_png = outside / "secret.png"
    shutil.copyfile(sample_clip, outside_clip)
    write_png(outside_png, 80, 60)

    def base_motion(before, after=None):
        return {
            "version": 1,
            "title": "Motion validation test",
            "expected_behavior": "Reject invalid inputs.",
            "what_to_watch": "Errors.",
            "fixture": "test",
            "viewport": "100x60",
            "before": before,
            "after": after,
            "checks": [],
        }

    # Path escapes in clip media, clip full_media, and frames[i].media
    bad_cases = [
        ("m-esc-clip-parent", base_motion({
            "revision": "a", "local_edits": "", "media": "../secret.mp4",
            "capture_type": "clip", "playback": "real-time", "trigger_ms": 0,
        })),
        ("m-esc-clip-abs", base_motion({
            "revision": "a", "local_edits": "", "media": str(outside_clip),
            "capture_type": "clip", "playback": "real-time", "trigger_ms": 0,
        })),
        ("m-esc-clip-unc", base_motion({
            "revision": "a", "local_edits": "", "media": r"\\server\share\x.mp4",
            "capture_type": "clip", "playback": "real-time", "trigger_ms": 0,
        })),
        ("m-esc-clip-full", base_motion({
            "revision": "a", "local_edits": "", "media": "ok.mp4",
            "full_media": "../../outside_motion/secret.mp4",
            "capture_type": "clip", "playback": "real-time", "trigger_ms": 0,
        })),
        ("m-esc-frame-parent", base_motion({
            "revision": "a", "local_edits": "", "capture_type": "frames",
            "playback": "simulated", "trigger_ms": 0,
            "frames": [{"media": "../secret.png", "time_ms": 0}],
        })),
        # Schema validation errors
        ("m-no-trigger", base_motion({
            "revision": "a", "local_edits": "", "media": "ok.mp4",
            "capture_type": "clip", "playback": "real-time",
        })),
        ("m-neg-trigger", base_motion({
            "revision": "a", "local_edits": "", "media": "ok.mp4",
            "capture_type": "clip", "playback": "real-time", "trigger_ms": -5,
        })),
        ("m-oob-trigger", base_motion({
            "revision": "a", "local_edits": "", "media": "ok.mp4",
            "capture_type": "clip", "playback": "real-time", "trigger_ms": 999999,
        })),
        ("m-no-playback", base_motion({
            "revision": "a", "local_edits": "", "media": "ok.mp4",
            "capture_type": "clip", "trigger_ms": 0,
        })),
        ("m-bad-playback", base_motion({
            "revision": "a", "local_edits": "", "media": "ok.mp4",
            "capture_type": "clip", "playback": "fake", "trigger_ms": 0,
        })),
        ("m-empty-frames", base_motion({
            "revision": "a", "local_edits": "", "capture_type": "frames",
            "playback": "simulated", "trigger_ms": 0, "frames": [],
        })),
        ("m-unsorted-frames", base_motion({
            "revision": "a", "local_edits": "", "capture_type": "frames",
            "playback": "simulated", "trigger_ms": 0,
            "frames": [{"media": "a.png", "time_ms": 100}, {"media": "b.png", "time_ms": 100}],
        })),
        ("m-both-media-frames", base_motion({
            "revision": "a", "local_edits": "", "media": "ok.mp4",
            "capture_type": "frames", "playback": "simulated", "trigger_ms": 0,
            "frames": [{"media": "a.png", "time_ms": 0}],
        })),
        ("m-mixed-static-motion", base_motion(
            {"revision": "a", "local_edits": "", "media": "a.png", "capture_type": "screenshot"},
            {"revision": "b", "local_edits": "", "media": "ok.mp4", "capture_type": "clip", "playback": "real-time", "trigger_ms": 0},
        )),
        ("m-bad-capture-motion", base_motion({
            "revision": "a", "local_edits": "", "media": "ok.mp4",
            "capture_type": "screenshot", "playback": "real-time", "trigger_ms": 0,
        })),
    ]
    for rid, manifest in bad_cases:
        f = make_review(rid, manifest)
        if rid in ("m-esc-clip-full", "m-no-trigger", "m-neg-trigger", "m-oob-trigger",
                   "m-no-playback", "m-bad-playback", "m-both-media-frames",
                   "m-mixed-static-motion", "m-bad-capture-motion"):
            shutil.copyfile(sample_clip, f / "ok.mp4")
        cli("compare", rid, fail=True)
        assert not (f / "compare.html").exists(), rid

    # NTFS junction escape on Windows
    if os.name == "nt":
        fj = make_review("m-esc-junction", base_motion({
            "revision": "a", "local_edits": "", "media": "jdir/secret.mp4",
            "capture_type": "clip", "playback": "real-time", "trigger_ms": 0,
        }))
        jdir = fj / "jdir"
        subprocess.run(["cmd", "/c", "mklink", "/J", str(jdir), str(outside)], check=True, capture_output=True)
        try:
            err = cli("compare", "m-esc-junction", fail=True)
            assert "escapes review folder" in err
        finally:
            os.rmdir(jdir)

    # Symlink escape when OS permits
    fs = make_review("m-esc-symlink", base_motion({
        "revision": "a", "local_edits": "", "media": "link.mp4",
        "capture_type": "clip", "playback": "real-time", "trigger_ms": 0,
    }))
    try:
        os.symlink(outside_clip, fs / "link.mp4")
    except OSError:
        pass
    else:
        err = cli("compare", "m-esc-symlink", fail=True)
        assert "escapes review folder" in err

    # XSS safety in Chrome with strict SHA-256 CSP
    payload = '</script><script>window.__xss=1</script><img src=x onerror=alert(1)>\'"&<>'
    fx = make_review("m-xss", {
        "version": 1,
        "title": f"Title {payload}",
        "expected_behavior": f"Exp {payload}",
        "what_to_watch": f"Watch {payload}",
        "fixture": f"Fix {payload}",
        "viewport": f"100x60 {payload}",
        "trigger_label": f"Trig {payload}",
        "playback": "simulated",
        "playback_note": f"Note {payload}",
        "before": {
            "revision": f"rev {payload}",
            "local_edits": f"edits {payload}",
            "capture_type": "frames",
            "trigger_ms": 0,
            "frames": [{"media": "f0.png", "time_ms": 0}],
        },
        "after": {"missing_reason": f"Reason {payload}"},
        "checks": [{"name": f"Chk {payload}", "scope": f"Scp {payload}", "state": "unverified", "detail": payload}],
    })
    write_png(fx / "f0.png", 120, 80)
    uri, _ = cli("compare", "m-xss").strip().splitlines()
    html_text = (fx / "compare.html").read_text(encoding="utf-8")
    assert "</script><script>window.__xss=1</script>" not in html_text
    assert "<img src=x onerror=alert(1)>" not in html_text

    session.navigate(uri)
    session.wait_media_ready()
    assert session.eval_js("window.__xss") is None
    assert not session.console_errors and not session.exceptions, (session.console_errors, session.exceptions)


def check(shot_dir=None):
    src_dir = Path("fixtures_src")
    src_dir.mkdir(exist_ok=True)
    before_full = src_dir / "before_full.mp4"
    after_full = src_dir / "after_full.mp4"
    fixtures.generate(before_full, dots=True)
    fixtures.generate(after_full, dots=False)

    with ChromeSession() as session:
        test_blue_dot_clips_different_leadins_and_controls(session, before_full, after_full, shot_dir)
        test_deliberate_delay_and_ended_hold(session, before_full, after_full, shot_dir)
        test_frame_sequence_sync_and_missing_frames(session)
        sample_clip = Path("data") / "reviews" / "delayed-pair" / "before.mp4"
        test_motion_security_validation_and_xss(session, sample_clip)
    print("compare_motion ok")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--save-shots", type=Path, default=None)
    args = parser.parse_args()
    shot_dir = args.save_shots.resolve() if args.save_shots else None
    if shot_dir:
        shot_dir.mkdir(parents=True, exist_ok=True)

    home = os.getcwd()
    with tempfile.TemporaryDirectory(prefix="compare motion ") as tmp:
        os.chdir(tmp)
        try:
            check(shot_dir)
        finally:
            os.chdir(home)
