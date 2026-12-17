"""Synthetic evidence only. Coordinates are exclusive to the tests."""
import random
import subprocess
from pathlib import Path

DOTS = [(720, 488, 7, 7), (755, 488, 7, 7)]
ON, OFF, END = 132, 138, 162  # 2200, 2300, 2700 ms
ARROW = (650, 520, 240, 4)
WORDS = [{"start_ms": 3100, "end_ms": 4500, "text": "These dots appear too early."}]


def generate(path, dots=True, static=False):
    filters = ["drawbox=400:300:800:500:0x222630:t=fill"]
    if dots:
        for x, y, w, h in DOTS:
            filters.append(f"drawbox={x}:{y}:{w}:{h}:0x239aff:t=fill:enable='between(n,{ON},{OFF-1})'")
    if not static:
        for y in [520, 562]:
            for i in range(24):
                filters.append(f"drawbox={650+i*10}:{y}:10:4:white:t=fill:enable='gte(n,{OFF+i})'")
            for i in range(12):
                for sign in [-1, 1]:
                    filters.append(f"drawbox={886-i}:{y+sign*i}:4:4:white:t=fill:enable='gte(n,{END-1})'")
        filters.append("crop=iw:ih")
    graph = "[0:v]" + ",".join(filters) + "[panel]"
    if not static:
        graph += (";color=0x303540:s=352x1440:r=60,drawgrid=w=352:h=48:t=5:c=gray[lines]"
                  ";[panel][lines]overlay=1510:'-mod(n*2,360)':shortest=1[out]")
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i",
                    "color=0x101218:s=1920x1080:r=60:d=12", "-filter_complex", graph,
                    "-map", "[panel]" if static else "[out]", "-c:v", "libx264",
                    "-preset", "veryfast", "-crf", "18", path], check=True)


def pixel(path, x, y):
    return subprocess.check_output(["ffmpeg", "-loglevel", "error", "-i", path,
        "-vf", f"crop=2:2:{x}:{y},format=rgb24,crop=1:1:0:0", "-fps_mode", "passthrough",
        "-f", "rawvideo", "-"])


def baseline(path):
    data = pixel(path, 722, 490)
    blue = [i for i, (r, g, b) in enumerate(zip(*[iter(data)]*3)) if b-r > 100]
    assert blue == list(range(ON, OFF)), blue
    uniform = range(30, 720, 60)
    arrow = pixel(path, 652, 522)[::3]
    assert next(i for i, r in enumerate(arrow) if r > 180) == OFF
    print("Uniform dots", set(blue).intersection(uniform), "arrow frames",
          sum(arrow[i] > 180 for i in uniform))


def lines(path, count, seed=1):
    """Distinct lines of similar density, so scrolled text averages to nearly the same gray."""
    pick = random.Random(seed)
    words = "select frame anchor drift scroll replay window button layout review cursor panel".split()
    Path(path).write_text("\n".join(f"{i:03} " + " ".join(pick.choices(words, k=14))
                                    for i in range(count)), encoding="utf8", newline="\n")


def drifting(path, duration=12, scroll=None, fade=None, flicker=None, size="1280x720", rate=30,
             speed=90):
    """Scroll text, fade a panel slowly and flash two dots, each over its own (start, end) seconds."""
    filters = []
    if scroll:
        lines("lines.txt", 200)
        a, b = scroll
        filters.append("drawtext=fontfile='C\\:/Windows/Fonts/consola.ttf':textfile=lines.txt"
                       ":expansion=none:fontsize=14:line_spacing=6:fontcolor=0x909090:x=40"
                       f":y='20-trunc({speed}*(clip(t,{a},{b})-{a}))'")
    if flicker:
        for x in (1180, 1215):
            filters.append(f"drawbox={x}:600:7:7:0x239aff:t=fill"
                           f":enable='between(t,{flicker[0]},{flicker[1]})'")
    graph = "[0:v]" + ",".join(filters or ["null"]) + "[text]"
    if fade:
        a, b = fade
        graph += (f";color=0xc0c0c0:s=1000x600:r={rate}:d={duration},format=yuva444p"
                  f",fade=in:st={a}:d={b-a}:alpha=1[panel];[text][panel]overlay=60:60[out]")
    subprocess.run(["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i",
                    f"color=0x101218:s={size}:r={rate}:d={duration}", "-filter_complex", graph,
                    "-map", "[out]" if fade else "[text]", "-c:v", "libx264", "-pix_fmt", "yuv420p",
                    "-preset", "veryfast", "-crf", "18", path], check=True)


if __name__ == "__main__":
    import tempfile
    with tempfile.TemporaryDirectory() as folder:
        clip = Path(folder) / "test replay.mp4"
        generate(clip)
        baseline(clip)
