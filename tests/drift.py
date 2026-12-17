"""Long scrolls and slow fades get frames from their middle without losing brief changes."""
import os
import subprocess
import sys
import tempfile
from unittest.mock import patch

from check import ROOT, review
from fixtures import drifting, lines

sys.path.insert(0, str(ROOT))
from harness import video


def views(clip):
    meta = video.probe(clip)
    chosen = video.select(clip, meta)
    assert len(chosen) <= video.VIEWS
    result = [(meta["times"][i]/1000, reason.split()[0]) for i, reason in chosen.items()]
    print(clip, round(meta["peak_tile"]), result, flush=True)
    return result, meta


def drifts(result, start, end):
    return [t for t, reason in result if reason == "drift" and start < t < end]


def uniform_text():
    """Muted 14 px text replaced by other text. It averages to the same gray in 16 px cells."""
    for name, seed in (("one", 1), ("two", 2)):
        lines(name+".txt", 40, seed)
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=0x101218:s=1280x720",
                        "-vf", "drawtext=fontfile='C\\:/Windows/Fonts/consola.ttf':expansion=none"
                        f":textfile={name}.txt:fontsize=14:line_spacing=6:fontcolor=0x909090:x=40:y=20",
                        "-frames:v", "1", name+".png"], check=True)

    def share(step):
        wide, high = -(-1280//step//8)*8, -(-720//step)
        frames = [int.from_bytes(subprocess.check_output(
            ["ffmpeg", "-v", "error", "-i", name+".png", "-vf",
             f"format=gray,scale={wide}:{high}:flags=area,format=gray", "-f", "rawvideo", "-"])
            .translate(video.HALVE), "little") for name in ("one", "two")]
        offset = int.from_bytes(b"\x80"*(wide*high), "little")
        return video.drifted(frames[0], frames[1]-offset, wide, wide*high)

    # The same cell size select() uses at this width, then one too coarse for the text.
    fine, coarse = share(max(1, -(-1280//video.DRIFT_CELLS))), share(16)
    print("text changed", round(fine, 3), "with 16 px cells", round(coarse, 3), flush=True)
    assert fine >= video.DRIFT_AREA*2 and coarse < video.DRIFT_AREA


def check():
    uniform_text()
    drifting("scroll.mp4", 14, scroll=(2, 12))
    result, _ = views("scroll.mp4")
    assert len(drifts(result, 2, 12)) >= 3
    inside = [2, *(t for t, _ in result if 2 < t < 12), 12]
    assert max(b-a for a, b in zip(inside, inside[1:])) <= 3, inside

    drifting("fade.mp4", 14, fade=(2, 12))
    result, meta = views("fade.mp4")
    assert meta["peak_tile"] < 5, "The fade must be too slow for events"
    assert drifts(result, 2, 12)

    drifting("mixed.mp4", 24, scroll=(2, 14), fade=(15, 23), flicker=(8, 8.1))
    result, meta = views("mixed.mp4")
    assert any(abs(t-8) < .001 and reason == "onset" for t, reason in result)
    assert drifts(result, 2, 14) and drifts(result, 15, 23)
    with patch.object(video, "DRIFT_AREA", 2):
        plain, _ = views("mixed.mp4")
    assert not any(reason == "drift" for _, reason in plain)

    # Spread across the clip, skipping frames already chosen. No candidates means no drift.
    times = [i*100 for i in range(101)]
    picks = video.spread(range(1, 101), {0: "overview", 100: "after"}, times, 4)
    assert len(picks) == 4 and min(picks) < 30 and max(picks) > 70
    assert video.spread([5], {0: "overview", 5: "onset"}, times, 4) == []

    # Evenly spread frames fill whole grids, keep their distance and stop at four grids.
    for seconds, start, total in ((19, range(12), 24), (12, [0], 12), (600, range(12), 48), (1, [0], 2)):
        times = [i*1000/60 for i in range(seconds*60)]
        filled = video.fill_gaps({i: "onset" for i in start}, times)
        assert len(filled) == total and list(filled) == sorted(filled), (seconds, len(filled))
        even = [i for i, reason in filled.items() if reason == "even"]
        assert all(abs(times[i]-times[j]) >= video.MIN_GAP_MS for i in even for j in filled if i != j)

    folder, manifest = review("review", "scroll.mp4")
    assert any(f["reason"] == "drift" for f in manifest["frames"])
    assert " s — drift" in (folder/"review.md").read_text(encoding="utf8")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="drift test ") as tmp:
        os.chdir(tmp)
        try:
            check()
        finally:
            os.chdir(ROOT)
