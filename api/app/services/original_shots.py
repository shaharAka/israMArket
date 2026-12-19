"""Timecodes are relative to the owner's excerpt. Never use model-supplied filter expressions."""
import math
from pathlib import Path
import re
import subprocess

import httpx
from fastapi import HTTPException

from app.config import get_settings


def extract(path: Path, start, duration, args):
    return subprocess.run(["ffmpeg", "-nostdin", "-hide_banner", "-protocol_whitelist", "file,pipe",
                           "-ss", str(start), "-t", str(duration), "-i", str(path), *args],
                          timeout=30, check=True, capture_output=True)


def cuts(path, start, duration):
    # Avoid a jump in framing inside one continuous shot. Coalesce flashes and
    # sample long unbroken takes at more than one point for the writer.
    log = extract(path, start, duration, ["-an", "-vf", "scale=240:-2,select='gt(scene,0.14)',showinfo",
                                         "-f", "null", "-"]).stderr
    times = [0.]
    for value in re.findall(rb"pts_time:([\d.]+)", log):
        offset = float(value)
        if times[-1] + .42 <= offset <= duration - .36 and len(times) < 10:
            times.append(offset)
    return times


def subtitles(words, duration):
    if not isinstance(words, list) or len(words) > 200:
        raise ValueError()
    chunks, line = [], ""
    end = 0
    for word in words:
        t, stop = float(word["start"]), float(word["end"])
        text = " ".join(word["word"].split())
        if not 0 <= t <= stop <= duration + .5 or not text or len(text) > 45:
            raise ValueError()
        if line and (len(line) + len(text) >= 36 or t - begin >= 2.6 or t - end > .5):
            chunks.append(dict(start=begin, end=min(t, end+.22), text=line))
            line = ""
        if not line:
            begin = t
        line = (line + " " + text).strip()
        end = stop
    if line:
        chunks.append(dict(start=begin, end=min(duration, end+.35), text=line))
    if not chunks or len(chunks) > 30 or any(c["end"] <= c["start"] for c in chunks):
        raise ValueError()
    return chunks


def transcribe(path, start, duration):
    """Explicit opt-in only. Use the selected audio, never the video file or a brief."""
    key = get_settings().openai_api_key
    try:
        if not key or not math.isfinite(duration) or not .5 <= duration <= 30:
            raise ValueError()
        audio = extract(path, start, duration, ["-vn", "-map", "0:a:0", "-ac", "1", "-ar", "16000",
                                                 "-f", "wav", "pipe:1"]).stdout
        from app.services import model_usage
        with model_usage.metered("whisper-1", audio_seconds=duration) as receipt:
            response = httpx.post("https://api.openai.com/v1/audio/transcriptions",
                                  headers={"Authorization": "Bearer " + key}, timeout=45,
                                  files={"file": ("excerpt.wav", audio, "audio/wav")},
                                  data={"model": "whisper-1", "response_format": "verbose_json",
                                        "timestamp_granularities[]": "word"})
            response.raise_for_status()
            receipt["audio"] = True
        return subtitles(response.json()["words"], duration)
    except (httpx.HTTPError, subprocess.SubprocessError, ValueError, TypeError, KeyError, AttributeError):
        raise HTTPException(422, "לא הצלחנו לתמלל את הקטע. בדקו ששומעים דיבור או נסו שוב בלי כתוביות.") from None


def plan(result, cuts, speech, duration):
    beats = result.beats
    if len(beats) != 2 or not (duration*.12 <= beats[0] < beats[1] <= duration*.89
                               and beats[1]-beats[0] >= duration*.12):
        beats = [duration / 3, duration * 2 / 3]
    if not result.framing and not speech:
        return None
    frames = result.framing
    shots = [dict(at=at, **(frames[i].model_dump() if len(frames) == len(cuts)
                            else dict(focus_x=50, wide=True))) for i, at in enumerate(cuts)]
    if speech and len(result.subtitles) == len(speech):
        from difflib import SequenceMatcher
        # Keep timing and speech provenance. Reject substantial rewrites.
        for segment, text in zip(speech, result.subtitles):
            if text.strip() and SequenceMatcher(None, segment["text"], text).ratio() >= .62:
                segment["text"] = text.strip()
    return dict(shots=shots, beats=beats, subtitles=speech)
