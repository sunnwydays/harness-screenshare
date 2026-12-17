"""Decode in display order. FFmpeg applies display rotation in both passes."""
import json
import math
import re
import subprocess

# Accept recording containers, excluding playlists that could reference other inputs.
LOCAL = ["-protocol_whitelist", "file", "-format_whitelist",
         "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,flv,avi,mpegts"]

VIEWS = 12  # Most views picked from changes. Evenly spread ones come on top.
CELLS = 12  # Frames in one overview grid.
MAX_VIEWS = 4*CELLS
GAP_MS = 2000  # Evenly spread frames to aim for, one per this much recording.
MIN_GAP_MS = 500  # Closest an evenly spread frame may sit to another view.
DRIFT_VIEWS = 4  # Most views reserved for drift. Unused ones go back to events.
# Time between drift checks. Events still see every frame. Raising this barely speeds up a review,
# since most of the remaining time is decoding and extracting frames.
DRIFT_MS = 100
DRIFT_CELLS = 480  # Longest side of the drift image. Coarser cells blur text to a flat gray.
DRIFT_LUMA = 16  # Cell change that counts, out of 255. Must be even.
DRIFT_AREA = .15  # Share of 8x8-cell blocks holding a changed cell before a frame is saved.


def narration_index(tracks):
    microphones = []
    for track in tracks:
        tags = track.get("tags", {})
        label = (tags.get("title") or tags.get("handler_name", "")).strip()
        if re.search(r"\b(mic|microphone|narration)\b", label, re.I):
            microphones.append(track["index"])
        elif len(tracks) == 1 and (not label or re.fullmatch(
                r"SoundHandler|AudioHandler|Track\s*\d+|Audio(?: Track)?\s*\d*", label, re.I)):
            return track["index"]
    return microphones[0] if len(microphones) == 1 else None


def probe(path):
    raw = subprocess.check_output(["ffprobe", "-v", "error", *LOCAL, "-show_streams",
        "-show_format", "-of", "json", path], stderr=subprocess.PIPE)
    info = json.loads(raw)
    video = next((s for s in info["streams"] if s["codec_type"] == "video"
                  and not s["disposition"]["attached_pic"]), None)
    if not video:
        raise ValueError("Choose a finished recording with a video stream")
    w, h = video["width"], video["height"]
    for side in video.get("side_data_list", []):
        if side.get("rotation", 0) % 180:
            w, h = h, w
    raw = subprocess.check_output(["ffprobe", "-v", "error", *LOCAL, "-select_streams",
        str(video["index"]), "-show_entries", "frame=best_effort_timestamp_time,duration_time",
        "-of", "json", path], stderr=subprocess.PIPE)
    frames = json.loads(raw)["frames"]
    pts = [float(f["best_effort_timestamp_time"]) for f in frames]
    if not pts or pts != sorted(pts):
        raise ValueError("Missing or unordered presentation timestamps")
    duration = float(video.get("duration", info["format"].get("duration", 0)))
    times = [round((p-pts[0])*1000, 3) for p in pts]
    last_ms = max(1, round(float(frames[-1].get("duration_time", 0))*1000))
    tracks = [s for s in info["streams"] if s["codec_type"] == "audio"]
    return dict(width=w, height=h, stream=video["index"], origin=pts[0],
                audio=[s["index"] for s in tracks], narration_index=narration_index(tracks),
                duration_ms=max(round(duration*1000), times[-1]+last_ms), times=times)


def decode(path, meta):
    return ["ffmpeg", "-nostdin", "-v", "error", "-xerror", *LOCAL, "-i", path,
            "-map", f"0:{meta['stream']}"]


# Pixels are halved to 7 bits, so 128+a-b fits in a byte and whole frames subtract as integers.
# HALVE sets the high bit that supplies the 128. Anchors have it cleared.
HALVE = bytes(128+v//2 for v in range(256))
CHANGED = bytes(abs(v-128) >= DRIFT_LUMA//2 for v in range(256))


def drifted(frame, anchor, width, size):
    """Share of 8x8-cell blocks with any changed cell. Frames are HALVEd bytes read as integers.

    Every byte of frame also has its high bit set, so no subtraction borrows from its neighbor.
    """
    changed = (frame-anchor).to_bytes(size, "little").translate(CHANGED)
    if 1 not in changed:
        return 0
    changed = int.from_bytes(changed, "little")
    # Gather each block into its top left cell. Width is a multiple of 8, so rows never mix.
    for cells in (1, 2, 4, width, width*2, width*4):
        changed |= changed >> 8*cells
    changed = changed.to_bytes(size, "little")
    corners = b"".join(changed[y:y+width:8] for y in range(0, size, width*8))
    return corners.count(1)/len(corners)


def spread(candidates, views, times, count, apart=0):
    """Pick the candidates farthest in time from every view so far, at least apart ms away."""
    chosen = []
    candidates = [i for i in candidates if i not in views]
    while candidates and len(chosen) < count:
        taken = [times[i] for i in [*views, *chosen]]
        best = max(candidates, key=lambda i: min(abs(times[i]-t) for t in taken))
        if min(abs(times[best]-t) for t in taken) < apart:
            break
        chosen.append(best)
        candidates.remove(best)
    return chosen


def select(path, meta):
    cols, rows = (math.ceil(meta[k]/16) for k in ("width", "height"))
    step = min(16, max(1, math.ceil(max(meta["width"], meta["height"])/DRIFT_CELLS)))
    wide, high = math.ceil(meta["width"]/step/8)*8, math.ceil(meta["height"]/step)
    # Average absolute luma differences within each tile, never across time. Stack them above a
    # small copy of the same frame. tblend skips frame 0, so drop it from the copy too, then number
    # both by frame so that uneven timestamps can't mispair them.
    graph = (f"[0:{meta['stream']}]format=gray,split[a][b];"
             f"[a]tblend=all_mode=difference,scale={cols}:{rows}:flags=area,format=gray,"
             f"pad={wide}:{rows},settb=1,setpts=N[tiles];"
             f"[b]select=gte(n\\,1),scale={wide}:{high}:flags=area,format=gray,settb=1,setpts=N[small];"
             "[tiles][small]vstack")
    # The graph picks the stream, so drop decode's -map.
    cmd = decode(path, meta)[:-2] + ["-filter_complex", graph, "-fps_mode", "passthrough",
                                     "-f", "rawvideo", "-"]
    times = meta["times"]
    events = []
    drift = []
    anchor = None
    checked = -math.inf
    offset = int.from_bytes(b"\x80"*(wide*high), "little")
    recent = {}
    peak = overall = 0
    with subprocess.Popen(cmd, stdout=subprocess.PIPE) as proc:
        try:
            for i in range(1, len(times)):
                data = proc.stdout.read(wide*(rows+high))
                if len(data) != wide*(rows+high):
                    raise ValueError("Incomplete decode. Wait for recording to finish")
                tiles = b"".join(data[y*wide:y*wide+cols] for y in range(rows))
                if times[i]-checked >= DRIFT_MS:
                    checked = times[i]
                    small = int.from_bytes(data[wide*rows:].translate(HALVE), "little")
                    if anchor is None:
                        anchor = small-offset
                    elif drifted(small, anchor, wide, wide*high) >= DRIFT_AREA:
                        drift.append(i)
                        anchor = small-offset
                peak = max(peak, max(tiles))
                overall = max(overall, sum(tiles)/len(tiles))
                # Keep independent motion in different parts of the display.
                active = {}
                for j, value in enumerate(tiles):
                    if value >= 5:
                        cell = (j % cols // 8, j // cols // 8)
                        if value > active.get(cell, (0,))[0]:
                            active[cell] = value, j
                for cell, (value, j) in active.items():
                    event = recent.get(cell)
                    if not event or times[i]-times[event["last"]] > 160:
                        event = dict(first=i, last=i, peak=0)
                        recent[cell] = event
                        events.append(event)
                    event["last"] = i
                    if value > event["peak"]:
                        event.update(peak=value, point=[int((j%cols+.5)*meta["width"]/cols),
                                                       int((j//cols+.5)*meta["height"]/rows)])
            if proc.stdout.read(1) or proc.wait():
                raise ValueError("Decode disagrees with probe. Check recording")
        finally:
            if proc.poll() is None:
                proc.kill()
    meta.update(peak_tile=peak, peak_global=round(overall, 3))
    ranked = []
    for e in sorted(events, key=lambda e: (times[e["last"]]-times[e["first"]], -e["peak"])):
        a, b = e["first"], e["last"]
        label = f"near {e['point']}"
        ranked += [(a, f"onset {label}"), (a-1, f"before {label}"),
                   (min(b+1, len(times)-1), f"after {label}")]
        if b-a > 10:
            ranked.append(((a+b)//2, f"motion {label}"))
    views = {0: "overview"}

    def fill(limit):
        for index, reason in ranked:
            if len(views) < limit:
                views.setdefault(index, reason)

    # Onsets lead so the limit can't drop one for its "before".
    # Short events first, then drift wherever the recording is least covered, then more events.
    fill(VIEWS-DRIFT_VIEWS)
    views.update((i, "drift") for i in spread(drift, views, times, DRIFT_VIEWS))
    fill(VIEWS)
    return dict(sorted(views.items()))


def fill_gaps(views, times):
    """Add frames where the recording is least covered, enough to fill whole overview grids.

    These don't depend on detected changes, so they can show what the selector missed.
    """
    wanted = len(views) + math.ceil(times[-1]/GAP_MS)
    total = min(MAX_VIEWS, math.ceil(wanted/CELLS)*CELLS)
    # Thin the candidates so long recordings stay quick.
    step = max(100, times[-1]/500)
    candidates, last = [], -math.inf
    for i, t in enumerate(times):
        if t-last >= step:
            candidates.append(i)
            last = t
    picks = spread(candidates, views, times, total-len(views), MIN_GAP_MS)
    return dict(sorted({**views, **{i: "even" for i in picks}}.items()))


def extract(path, meta, views, directory, crop=None):
    filters = ["select=" + "+".join(f"eq(n\\,{i})" for i in views)]
    if crop:
        x, y, w, h = crop
        filters.extend(["format=rgb24", f"crop={w}:{h}:{x}:{y}:exact=1"])
    subprocess.run(decode(path, meta) + ["-vf", ",".join(filters), "-fps_mode",
        "passthrough", "-frames:v", str(len(views)), directory / "%03d.png"], check=True)
    frames = []
    for number, (index, reason) in enumerate(views.items(), 1):
        name = f"{number:03}.png"
        if not (directory/name).is_file():
            raise ValueError("Frame extraction failed")
        frames.append(dict(image=name, index=index, time_ms=meta["times"][index],
                           reason=reason, width=meta["width"], height=meta["height"],
                           crop=crop, speech_ids=[]))
    return frames
