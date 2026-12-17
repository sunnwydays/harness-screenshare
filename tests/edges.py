import os
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from check import ROOT, cli, review

sys.path.insert(0, str(ROOT))
from harness import __main__ as app


def check():
    desktop = dict(index=1, tags={"title": "Desktop Audio"})
    mic = dict(index=3, tags={"title": "Mic/Aux"})
    select = app.video.narration_index
    assert select([desktop, mic]) == 3
    assert select([desktop]) is None
    assert select([mic, dict(index=4, tags={"handler_name": "USB Microphone"})]) is None
    assert select([dict(index=1), dict(index=2)]) is None
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                    "testsrc2=size=160x90:rate=10:d=1", "-vf",
                    "select='eq(n,0)+eq(n,1)+eq(n,4)+eq(n,8)'",
                    "-fps_mode", "vfr", "base.mp4"], check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-display_rotation", "90", "-i", "base.mp4", "-c", "copy",
                    "rotate.mp4"], check=True)
    folder, m = review("review", "rotate.mp4", "--note", "silent gesture", "--auto-audio")
    assert m["speech_status"] == "No audio"
    assert (m["width"], m["height"]) == (90, 160)
    _, extra = review("frames", folder.name, "--from", "0", "--to", "0.9")
    assert [f["time_ms"] for f in extra["frames"]] == [0, 100, 400, 800]
    cli("delete", folder.name)
    subprocess.run(["ffmpeg", "-v", "error", "-i", "base.mp4", "-f", "lavfi",
                    "-i", "anullsrc=d=1", "-c:v", "copy", "silent.mp4"], check=True)
    with patch.object(sys, "argv", ["harness", "review", "silent.mp4", "--audio", "1"]), \
            patch.object(app.speech, "Path", side_effect=FileNotFoundError):
        app.main()
    failed = next(Path("data/runs").iterdir())
    assert "Transcription unavailable" in (failed/"review.md").read_text(encoding="utf8")
    assert (failed/"001.png").exists()
    cli("delete", failed.name)
    with patch.object(sys, "argv", ["harness", "review", "base.mp4"]), \
            patch.object(app.grid, "FONTS", ()):
        app.main()
    plain = next(Path("data/runs").iterdir())
    assert not list(plain.glob("grid-*")) and "(001.png)" in (plain/"review.md").read_text(encoding="utf8")
    cli("delete", plain.name)
    with patch.object(sys, "argv", ["harness", "review", "base.mp4"]):
        with patch.object(app, "write_review", side_effect=KeyboardInterrupt):
            try:
                app.main()
            except KeyboardInterrupt:
                pass
            else:
                raise AssertionError("Expected interruption")
        with patch.object(app, "fingerprint", side_effect=[[1,2], [3,4]]):
            try:
                app.main()
            except ValueError as error:
                assert "changed" in str(error)
            else:
                raise AssertionError("Expected changed source")
    dirs = list(Path("data/runs").iterdir())
    assert len(dirs) == 2 and all(p.suffix == ".incomplete" for p in dirs)
    assert not list(Path("data/sources").iterdir())


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="edge cases ") as tmp:
        os.chdir(tmp)
        try:
            check()
        finally:
            os.chdir(ROOT)
