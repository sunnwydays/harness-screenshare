"""Tile screenshots into one labelled PNG. Run from the project that owns the screenshots:

python <harness>/harness/grid.py home.png settings.png

Standalone on purpose, so it works from any folder without installing anything.
"""
import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

GAP, LABEL, BACKGROUND = 24, 48, "0x3f3f46"
FONTS = ("C:/Windows/Fonts/segoeuib.ttf", "C:/Windows/Fonts/arialbd.ttf",
         "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
         "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")


def size(path):
    raw = subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=width,height", "-of", "json", path], stderr=subprocess.PIPE)
    stream = json.loads(raw)["streams"][0]
    return stream["width"], stream["height"]


def grid(files, out, labels=None, columns=2, box=None, gap=GAP, strip=LABEL, font_size=28,
         originals=None):
    """Tile in rows, labelled by file name. Shrinks to fit a (width, height) box but never enlarges."""
    labels = labels or [f.stem for f in files]
    originals = originals or [size(f) for f in files]
    sizes = originals
    if box:
        scales = [min(1, box[0]/w, box[1]/h) for w, h in originals]
        sizes = [(max(1, round(w*s)), max(1, round(h*s))) for (w, h), s in zip(originals, scales)]
    columns = min(columns, len(files))
    cell = max(w for w, _ in sizes)
    font = next((f for f in FONTS if Path(f).is_file()), None)
    if not font:
        raise ValueError("No label font found. Add a .ttf path to FONTS in grid.py")
    with tempfile.TemporaryDirectory() as tmp:
        # Relative names inside a scratch folder avoid escaping paths in the filter.
        shutil.copyfile(font, Path(tmp, "font.ttf"))
        inputs, filters, rows = [], [], []
        for start in range(0, len(files), columns):
            row = range(start, min(start + columns, len(files)))
            height = strip + max(sizes[i][1] for i in row) + gap
            for i in row:
                Path(tmp, f"{i}.txt").write_text(labels[i], encoding="utf8")
                inputs += ["-i", str(files[i].resolve())]
                scale = "" if sizes[i] == originals[i] else "scale={}:{}:flags=area,".format(*sizes[i])
                filters.append(
                    f"[{i}:v]{scale}format=rgba,pad={cell + gap}:{height}:0:{strip}:{BACKGROUND},"
                    f"drawtext=fontfile=font.ttf:textfile={i}.txt:expansion=none:"
                    f"fontcolor=white:fontsize={font_size}:x=0:y={(strip - font_size)//2}[c{i}]")
            cells = "".join(f"[c{i}]" for i in row)
            join = f"hstack=inputs={len(row)}," if len(row) > 1 else ""
            filters.append(f"{cells}{join}pad={columns * (cell + gap)}:ih:0:0:{BACKGROUND}[r{len(rows)}]")
            rows.append(f"[r{len(rows)}]")
        join = f"vstack=inputs={len(rows)}," if len(rows) > 1 else ""
        filters.append(f"{''.join(rows)}{join}pad=iw+{gap}:ih+{gap}:{gap}:{gap}:{BACKGROUND},format=rgb24")
        subprocess.run(["ffmpeg", "-v", "error", *inputs, "-filter_complex", ";".join(filters),
                        "-frames:v", "1", "-y", str(out.resolve())],
                       cwd=tmp, check=True, capture_output=True)


def main():
    parser = argparse.ArgumentParser(description="Tile screenshots into one labelled PNG")
    parser.add_argument("files", nargs="+", type=Path, help="screenshots, labelled by file name")
    parser.add_argument("--out", type=Path, default=Path("data/shots"), help="folder to keep them in")
    args = parser.parse_args()
    missing = [str(f) for f in args.files if not f.is_file()]
    if missing:
        parser.error(f"Missing screenshots: {', '.join(missing)}")
    folder = args.out / datetime.now().strftime("%Y-%m-%d_%H%M%S_%f")
    folder.mkdir(parents=True)
    # Keeps screenshots out of Git in projects that don't already ignore the folder.
    ignore = args.out / ".gitignore"
    if not ignore.exists():
        ignore.write_text("*\n")
    try:
        grid(args.files, folder / "grid.png")
    except BaseException:
        shutil.rmtree(folder)
        raise
    for index, file in enumerate(args.files):
        # Same-named files from different folders must not overwrite each other or the grid.
        taken = (folder / file.name).exists() or file.name.lower() == "grid.png"
        shutil.copyfile(file, folder / (f"{index}-{file.name}" if taken else file.name))
    link = (folder / "grid.png").as_posix().replace(" ", "%20")
    print(f"[Screenshots]({link})")


if __name__ == "__main__":
    try:
        main()
    except subprocess.CalledProcessError as exc:
        sys.exit(f"{exc.cmd[0]} failed: {exc.stderr.decode(errors='replace').strip()}")
    except FileNotFoundError as exc:
        sys.exit(f"Missing file or tool ({exc}). Install ffmpeg and ffprobe on PATH")
    except (ValueError, OSError) as exc:
        sys.exit(f"Grid error: {exc}")
