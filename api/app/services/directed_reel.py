"""Compose owner footage in portrait, with editorial framing at actual cuts."""
import re

import resvg_py

from app.services.dna_colors import contrast
from app.services.reel_finish import FONTS, _label, _lines, _clean


def palette(colors):
    def color(key, fallback):
        raw = (colors or {}).get(key)
        return raw if re.fullmatch(r"#[\da-fA-F]{6}", str(raw), re.ASCII) else fallback
    ink = color("ink", "#19243a")
    if contrast(ink, "#ffffff") < 5:
        ink = "#182028"
    accent = color("accent", "#ffc4b8")
    return ink, accent if contrast(accent, ink) >= 3 else "#ffffff"


def _heading(text, baseline, size, tint, style, accent):
    if style == "block":
        fill = "#ffffff" if contrast(accent, "#ffffff") >= 4.5 else "#111111"
        return (f'<rect x="58" y="{baseline-size*.84}" width="550" height="{size}" fill="{accent}"/>'
                + _label(text, baseline-size*.1, size*.84, fill, 516, style))
    label = _label(text, baseline, size, tint, 530, style)
    return f'<g transform="rotate(-3 333 {baseline})">{label}</g>' if style == "cutout" else label


def _title(title, brand, accent, interview, style, index):
    lines = _lines(_clean(title))
    svg = []
    if interview:
        # Keep chapter labels above the interview and speech below it.
        svg.append(_label(_clean(brand)[:40], 124, 30, accent, 550))
        for i in range(3):
            tone = accent if i == index else "#ffffff44"
            svg.append(f'<rect x="{149+i*144}" y="151" width="134" height="5" fill="{tone}"/>')
        baseline = 258 if len(lines) == 1 else 224
    else:
        svg.append('''<defs><linearGradient id="scrim" x2="0" y2="1">
          <stop offset="0" stop-opacity="0"/><stop offset=".68" stop-opacity=".76"/>
          <stop offset="1" stop-opacity=".82"/></linearGradient></defs>
          <rect y="636" width="720" height="644" fill="url(#scrim)"/>''')
        svg.append(_label(_clean(brand)[:40], 830, 30, "#ffffff", 490))
        baseline = 948 if len(lines) == 1 else 911
    for i, text in enumerate(lines):
        tint = accent if not interview and (index == 1 or i) and contrast(accent, "#333333") >= 4 else "#ffffff"
        svg.append(_heading(text, baseline+i*(58 if interview else 79), 56 if interview else 80,
                            tint, style, accent))
    return "".join(svg)


def _wide_title(title, brand, accent, cta, style):
    lines = _lines(_clean(title))
    baseline = 304 if len(lines) == 1 else 246
    svg = [_heading(line, baseline+i*80, 81, accent, style, accent) for i,line in enumerate(lines)]
    if cta:
        svg.append(_label(_clean(cta)[:60], 966, 46, "#ffffff", 530))
    svg.append(_label(_clean(brand)[:40], 1029 if cta else 969, 32, accent, 490))
    return "".join(svg)


def layers(command, root, duration, edit, titles, colors, brand, style):
    ink, accent = palette(colors)
    shots = edit["shots"]
    spoken = bool(edit["subtitles"])
    # Use a tight crop only when safe. Preserve native vertical framing.
    center = ".5"
    wide = []
    from app.services.campaign_video import probe
    _, width, source_height = probe(root / "source.mp4")
    is_landscape = width / source_height >= 1.4
    stop = duration
    for shot in reversed(shots):
        at = float(shot["at"])
        center = f"if(lt(t,{stop}),{int(shot['focus_x'])/100},{center})"
        if shot["wide"] and is_landscape:
            wide.append(f"gte(t,{at})*lt(t,{stop})")
        stop = at
    height = 576 if spoken else 1280
    # Frame the original before fps conversion, so crop and shot boundaries agree.
    filters = ["[0:v]setpts=PTS-STARTPTS,split=2[a][b]",
               f"[a]crop=w='min(iw,ih*720/{height})':h=ih:x='clip(iw*({center})-ow/2,0,iw-ow)':y=0,"
               f"scale=720:{height}:force_original_aspect_ratio=decrease:force_divisible_by=2,"
               f"pad=720:1280:(ow-iw)/2:(oh-ih)/2:{ink},setsar=1[portrait]",
               f"[b]scale=720:{height}:force_original_aspect_ratio=decrease:force_divisible_by=2,"
               f"pad=720:1280:(ow-iw)/2:(oh-ih)/2:{ink},setsar=1[wide]",
               f"[portrait][wide]overlay=enable='{'+'.join(wide) or '0'}',fps=24[base]"]
    last, index = "base", 1

    def add(svg, start, end, condition="1"):
        nonlocal last, index
        path = root / f"art{index}.png"
        path.write_bytes(resvg_py.svg_to_bytes(svg_string=(
            '<svg xmlns="http://www.w3.org/2000/svg" width="720" height="1280">'
            + svg + '</svg>'), font_files=FONTS))
        command.extend(["-i", str(path)])
        filters.append(f"[{last}][{index}:v]overlay=enable='gte(t,{float(start)})*lt(t,{float(end)})*({condition})'[v{index}]")
        last = f"v{index}"
        index += 1

    stops = [0, *edit["beats"], duration]
    for i, title in enumerate(titles):
        wide_when = "+".join(wide) if wide and not spoken else ""
        if wide_when:
            add(_wide_title(title, brand, accent, edit.get("cta"), style), *stops[i:i+2], wide_when)
        add(_title(title, brand, accent, spoken, style, i), *stops[i:i+2],
            condition=f"not({wide_when})" if wide_when else "1")
    for segment in edit["subtitles"]:
        lines = _lines(_clean(segment["text"]))
        add("".join(_label(line, (1026 if len(lines) == 1 else 998)+54*i, 43, "#ffffff", 548)
                    for i, line in enumerate(lines)), segment["start"], segment["end"])
    return filters, last, index
