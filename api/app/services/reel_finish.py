"""Locally composited campaign titles and original instrumental loops.

Only escaped text and hex colours enter SVG. FFmpeg gets local files and numbers.
"""
import io
from html import escape
from pathlib import Path
import re
import subprocess
import unicodedata

import resvg_py
from PIL import Image, ImageFont

from app.services.dna_colors import contrast

ASSETS = Path(__file__).resolve().parents[1] / "reel_assets"
FONT = ASSETS / "Heebo.ttf"
FONTS = [str(FONT), str(ASSETS / "SecularOne.ttf")]
TRACKS = ("pulse", "minimal", "bright", "warm")


def _clean(text):
    return " ".join("".join(c for c in text if not unicodedata.category(c).startswith("C")).split())


def _lines(title):
    # Balance the phrase at a real word boundary. No reversal of numbers or RTL runs.
    font = ImageFont.truetype(str(FONT), 64)
    def width(text):
        return max(font.getlength(text), len(text) * 33)
    if width(title) <= 475:
        return [title]
    options = [[title[:i], title[i+1:]] for i, c in enumerate(title) if c == " "]
    return min(options, key=lambda pair: max(map(width, pair)), default=[title])


def _label(text, y, size, color, max_width, style="clean"):
    # Use the renderer's shaped bounds for mixed-script strings, including Arabic.
    family = "Secular One,Heebo" if style in {"block", "cutout"} else "Heebo,DejaVu Sans,Arial"
    weight = 400 if style == "editorial" else 800
    if re.search(r"[\u0600-\u06ff\u0400-\u04ff]", text):
        family = "DejaVu Sans,Arial,Heebo"
    if next((unicodedata.bidirectional(c) for c in text if unicodedata.bidirectional(c) in {"L","R","AL"}), "L") != "L":
        text = "\u202b" + text + "\u202c"
    body = f'<text x="0" y="85" font-family="{family}" font-weight="{weight}" font-size="{size}" fill="{color}">{escape(text)}</text>'
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" width="3600" height="120">{body}</svg>'
    png = resvg_py.svg_to_bytes(svg_string=svg, font_files=FONTS)
    with Image.open(io.BytesIO(png)) as img:
        bounds = img.getbbox()
    if not bounds:
        raise ValueError("Title has no visible glyphs")
    left, _, right, _ = bounds
    scale = min(1, max_width / (right-left))
    x = 333-(right+left)*scale/2
    if style == "editorial":
        x = 594-right*scale if text.startswith("\u202b") else 65-left*scale
    return f'<g transform="translate({x} {y-85*scale}) scale({scale})">{body}</g>'


def plate(title, brand, colors, closing, style):
    colors = colors if isinstance(colors, dict) else {}
    def color(role, default):
        value = colors.get(role)
        return value if re.fullmatch(r"#[0-9a-fA-F]{6}", str(value)) else default
    ink = color("ink", "#19243a")
    accent = color("accent", "#ffb58d")
    paper = color("paper", "#fffaf0")
    dark = min((ink, "#202020"), key=lambda c: contrast(c, "#000000"))
    on_accent = max((dark, "#ffffff"), key=lambda c: contrast(c, accent))
    light = paper if contrast(paper, "#292929") >= 6 else "#ffffff"
    lines = _lines(_clean(title))
    elements = ['''<svg xmlns="http://www.w3.org/2000/svg" width="720" height="1280">
      <defs><linearGradient id="shade" x1="0" x2="0" y1="0" y2="1">
      <stop offset="0" stop-opacity="0"/><stop offset=".64" stop-opacity=".74"/>
      <stop offset="1" stop-opacity=".85"/></linearGradient></defs>
      <rect x="0" y="580" width="720" height="700" fill="url(#shade)"/>''']
    if style == "cutout":
        elements.append('<g transform="rotate(-3 330 900)">')
    if brand and _clean(brand):
        if style == "block":
            elements.append(f'<rect x="70" y="762" width="526" height="54" fill="{dark}"/>')
        elements.append(_label(_clean(brand)[:42], 798, 29, light, 390, style))
        if style == "editorial":
            elements.append(f'<path d="M65 825H594" stroke="{light}" stroke-width="2"/>')
    for i, line in enumerate(lines):
        y = 897 + i*80 if len(lines) == 2 else 935
        final = i == len(lines)-1
        if style == "block" or (style == "cutout" and final) or (style == "clean" and closing and final):
            radius = 12 if style == "clean" else 0
            elements.append(f'<rect x="70" y="{y-66}" width="526" height="81" rx="{radius}" fill="{accent}"/>')
            elements.append(_label(line, y-6, 55, on_accent, 490, style))
        else:
            tint = accent if style == "clean" and final and contrast(accent, "#343434") >= 4.5 else light
            elements.append(_label(line, y, 58 if style == "editorial" else 68, tint, 528, style))
    if style == "cutout":
        elements.append("</g>")
    return resvg_py.svg_to_bytes(svg_string="".join(elements) + "</svg>", font_files=FONTS)


def compose(command, root, scale, duration, titles, music, colors, brand, overlay, audio_index, mute, title_style, edit=None):
    filters = [f"[0:v]{scale}[base]"]
    last = "base"
    index = 1
    if overlay:
        filters.append("[base][1:v]overlay=0:0:format=auto[manual]")
        last = "manual"
        index += 1
    if audio_index:
        index += 1
    if edit and titles and not overlay and not audio_index:
        from app.services.directed_reel import layers
        filters, last, index = layers(command, root, duration, edit, titles, colors, brand, title_style)
    elif titles:
        stops = (0, duration*.3125, duration*.625, duration)
        fade = min(.15, duration*.04)
        for i, title in enumerate(titles):
            path = root / f"title{i}.png"
            path.write_bytes(plate(title, brand, colors, i == 2, title_style))
            # Bound each loop at the input too. An output-only -t can leave
            # FFmpeg waiting on the other overlays when mixing short clips.
            command += ["-loop", "1", "-framerate", "24", "-t", str(duration), "-i", str(path)]
            begin, end = stops[i:i+2]
            alpha = f"fade=t=in:st={begin}:d={fade}:alpha=1," if i else ""
            if i < 2:
                alpha += f"fade=t=out:st={end-fade}:d={fade}:alpha=1,"
            filters += [f"[{index}:v]format=rgba,{alpha}setsar=1[h{i}]",
                        f"[{last}][h{i}]overlay=0:'14*pow(clip(1-(t-{begin})/.24,0,1),3)':shortest=1[v{i}]"]
            last = f"v{i}"
            index += 1
    audio_map = [] if mute else ["-map", f"{audio_index}:a:0?"]
    if music in TRACKS and not mute:
        command += ["-stream_loop", "-1", "-t", str(duration), "-i", str(ASSETS / (music + ".m4a"))]
        source = root / ("audio-source.mp4" if audio_index else "source.mp4")
        audio = subprocess.run(["ffprobe", "-v", "error", "-protocol_whitelist", "file,pipe",
                                "-select_streams", "a:0", "-show_entries", "stream=index", "-of", "csv=p=0",
                                str(source)], capture_output=True, check=True, timeout=15).stdout.strip()
        mix = f"[{index}:a]volume=0.85"
        if audio:
            mix += f"[bed];[bed][{audio_index}:a:0]amix=inputs=2:duration=first:normalize=0"
        filters.append(mix + f",alimiter=limit=0.91:level=false:latency=true,afade=t=out:st={duration-.25}:d=0.25[mix]")
        audio_map = ["-map", "[mix]"]
    command += ["-filter_complex", ";".join(filters), "-map", f"[{last}]", *audio_map]
