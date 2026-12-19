"""Run with `python tests/grid.py`. Needs only Python and FFmpeg."""
import os
import struct
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import unquote, urlparse
from urllib.request import url2pathname

SCRIPT = Path(__file__).resolve().parents[1] / "harness" / "grid.py"


def run(*args, fail=False, env=None):
    result = subprocess.run([sys.executable, str(SCRIPT), *args], env=env,
                            capture_output=True, encoding="utf8")
    assert bool(result.returncode) == fail, (args, result.stderr)
    return result.stderr if fail else result.stdout.strip()


def dims(path):
    return struct.unpack(">II", path.read_bytes()[16:24])


def parse_link(link):
    assert link.startswith("[Screenshots](file:///") and link.endswith(")"), link
    uri = link.removeprefix("[Screenshots](").removesuffix(")")
    return uri, Path(url2pathname(unquote(urlparse(uri).path)))


def check():
    for name, size in (("home.png", "300x200"), ("dev 'ui' 100%.png", "200x400"), ("grid.png", "300x100")):
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"color=red:s={size}",
                        "-frames:v", "1", name], check=True)
    uri, out = parse_link(run("home.png", "dev 'ui' 100%.png", "grid.png"))
    assert "%20" in uri, uri
    # Two columns of the widest shot, a second row below, 24 px gaps and 48 px labels.
    assert dims(out) == (24 + 2 * 324, 24 + (48 + 400 + 24) + (48 + 100 + 24)), dims(out)
    assert {p.name for p in out.parent.iterdir()} == {"grid.png", "home.png", "dev 'ui' 100%.png", "2-grid.png"}
    assert Path("data/shots/.gitignore").read_text() == "*\n"
    uri2, out2 = parse_link(run("home.png", "--out", "one shot"))
    assert "%20" in uri2 and "one%20shot" in uri2, uri2
    assert dims(out2) == (348, 296)
    assert "Missing screenshots" in run("absent.png", fail=True)
    assert "ffmpeg" in run("home.png", fail=True, env=dict(os.environ, PATH=""))
    Path("bad.png").write_bytes(b"bad")
    before = set(Path("data/shots").iterdir())
    run("bad.png", fail=True)
    assert set(Path("data/shots").iterdir()) == before
    print("grid ok")


if __name__ == "__main__":
    home = os.getcwd()
    with tempfile.TemporaryDirectory(prefix="grid test ") as tmp:
        os.chdir(tmp)
        try:
            check()
        finally:
            os.chdir(home)
