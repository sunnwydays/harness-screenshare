"""Decode in display order. FFmpeg applies display rotation in both passes."""
import json
import math
import re
import subprocess

# Accept recording containers, excluding playlists that could reference other inputs.
LOCAL = ["-protocol_whitelist", "file", "-format_whitelist",
         "mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,flv,avi,mpegts"]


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


def select(path, meta):
    cols, rows = (math.ceil(meta[k]/16) for k in ("width", "height"))
    # Average absolute luma differences within each tile, never across time.
    graph = f"format=gray,tblend=all_mode=difference,scale={cols}:{rows}:flags=area,format=gray"
    cmd = decode(path, meta) + ["-vf", graph, "-fps_mode", "passthrough", "-f", "rawvideo", "-"]
    times = meta["times"]
    events = []
    recent = {}
    peak = overall = 0
    with subprocess.Popen(cmd, stdout=subprocess.PIPE) as proc:
        try:
            for i in range(1, len(times)):
                tiles = proc.stdout.read(cols*rows)
                if len(tiles) != cols*rows:
                    raise ValueError("Incomplete decode. Wait for recording to finish")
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
    views = {0: "overview"}
    for e in sorted(events, key=lambda e: (times[e["last"]]-times[e["first"]], -e["peak"])):
        a, b = e["first"], e["last"]
        label = f"near {e['point']}"
        candidates = [(a-1, "before"), (a, "onset"), (min(b+1,len(times)-1), "after")]
        if b-a > 10:
            candidates.append(((a+b)//2, "motion"))
        for index, reason in candidates:
            if len(views) < 12:
                views.setdefault(index, f"{reason} {label}")
    return dict(sorted(views.items()))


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
