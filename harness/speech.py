import json
import subprocess
import tempfile
from pathlib import Path

from .video import LOCAL


def speech(args, meta):
    index = meta["narration_index"] if args.auto_audio else args.audio
    if args.transcript:
        segments = json.loads(args.transcript.read_text(encoding="utf-8-sig"))
        status = "Provided transcript"
    elif args.auto_audio and meta["audio"] and index is None:
        return [], f"No clear microphone. Choose --audio from {meta['audio']}"
    elif index is None:
        return [], "No audio" if not meta["audio"] else f"Transcription off. Available stream indices {meta['audio']}"
    else:
        if index not in meta["audio"]:
            return [], f"Unavailable audio stream. Choose from {meta['audio']}"
        try:
            with tempfile.TemporaryDirectory() as tmp:
                wave = Path(tmp)/"voice.wav"
                # Preserve PTS and pad/trim relative to the first presented video frame.
                subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-copyts", *LOCAL, "-i",
                    args.source.resolve(), "-map", f"0:{index}", "-af",
                    f"asetpts=PTS-({meta['origin']})/TB,aresample=16000:first_pts=0",
                    "-ac", "1", wave], check=True)
                output = subprocess.check_output(["powershell.exe", "-NoProfile", "-NonInteractive",
                    "-File", Path(__file__).with_name("recognize.ps1"),
                    wave], stderr=subprocess.PIPE, timeout=120)
                segments = json.loads(output)
                status = "Windows en-US dictation" if segments else "No speech recognized"
        except (OSError, subprocess.SubprocessError, ValueError):
            return [], "Transcription unavailable. Check Windows PowerShell and en-US speech recognition"
    for i, seg in enumerate(segments):
        if not (0 <= seg["start_ms"] <= seg["end_ms"] and isinstance(seg["text"], str)):
            raise ValueError("Invalid speech segment")
        seg["id"] = i+1
    return segments, status


def link(frames, segments):
    for seg in segments:
        for frame in frames:
            if seg["start_ms"]-2000 <= frame["time_ms"] <= seg["end_ms"]+500:
                frame["speech_ids"].append(seg["id"])
