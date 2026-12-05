"""Render a movie/TV clip Short in the BLURRED-FILL layout (owner's choice 2026-12-06). No voice-over.

  +--------------------+
  |~~~ blurred clip ~~~|
  |   SCREEN TEXT      |  2-5 word hook, whole Short
  |  Show / film name  |
  |+------------------+|
  ||  16:9 CLIP       ||  sharp, whole frame, only ever scaled down
  |+------------------+|
  |  dialogue          |  what the characters say (translated to English for Hindi shows), word-timed
  |  subtitles         |
  |~~~~~~~~~~~~~~~~~~~~|
  | Official clip: X   |  credit + channel name
  |  PLAYRIGHT VAULT   |
  +====================+  progress bar
Sound: the clip's own audio, loudness -14 LUFS (measured, then corrected).
Reads work/moment.mp4, work/subs.json, work/source.json, work/title.json. Writes work/short.mp4.
"""
import json
import re
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import ROOT, WORK, load  # noqa: E402

FONT = str(ROOT / "assets" / "fonts" / "Anton-Regular.ttf")
W, H = 1080, 1920
MID = 864                            # vertical centre of the clip (a 16:9 clip spans y 560-1168)
CAPS = WORK / "caps"
ACCENT = (255, 205, 40)


def ff(*args):
    subprocess.run(["ffmpeg", "-y", "-v", "error", *args], check=True)


def text_png(text, size, fill, stroke, name, max_w=980, max_rows=3, box=False):
    font = ImageFont.truetype(FONT, size)
    rows, row = [], ""
    for w in text.split():
        test = (row + " " + w).strip()
        if font.getlength(test) > max_w and row:
            rows.append(row)
            row = w
        else:
            row = test
    rows.append(row)
    if len(rows) == 2:
        # balance two lines (no single word left alone on the second line)
        ws = text.split()
        best = min(range(1, len(ws)), key=lambda k: max(font.getlength(" ".join(ws[:k])),
                                                        font.getlength(" ".join(ws[k:]))))
        a, b = " ".join(ws[:best]), " ".join(ws[best:])
        if max(font.getlength(a), font.getlength(b)) <= max_w:
            rows = [a, b]
    while len(rows) > max_rows:                       # too long: shrink rather than spill off the layout
        size = int(size * 0.88)
        return text_png(text, size, fill, stroke, name, max_w, max_rows, box)
    lh = int(size * 1.15)
    img = Image.new("RGBA", (W, lh * len(rows) + 40), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    if box:
        bw = max(font.getlength(r) for r in rows) + 60
        d.rounded_rectangle([(W - bw) / 2, 0, (W + bw) / 2, lh * len(rows) + 30], radius=22, fill=(0, 0, 0, 150))
    for i, r in enumerate(rows):
        d.text(((W - font.getlength(r)) / 2, 12 + i * lh), r, font=font, fill=fill, stroke_width=stroke,
               stroke_fill=(0, 0, 0))
    bb = img.getbbox()
    img = img.crop((0, bb[1], W, bb[3]))
    p = CAPS / f"{name}.png"
    img.save(p)
    return p, img.height


def main():
    CAPS.mkdir(parents=True, exist_ok=True)
    for f in CAPS.glob("*.png"):
        f.unlink()
    src = load(WORK / "source.json")
    subs = load(WORK / "subs.json", [])
    t = load(WORK / "title.json")
    total = float(src["moment_len"])
    # the cut is 1080 wide with any baked-in black bars already cropped: lay the page out around its real height
    wh = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                         "-of", "csv=p=0", str(WORK / "moment.mp4")], capture_output=True, text=True).stdout
    vw, vh = (int(x) for x in wh.strip().split(",")[:2])
    clip_h = min(1080, int(round(W * vh / vw / 2)) * 2)
    clip_y = int(MID - clip_h / 2)
    sub_y = clip_y + clip_h + 56

    head, hh = text_png(t["screen_text"].upper(), 112, ACCENT, 9, "head", max_rows=2)
    show, sh = text_png(t.get("show") or "", 54, (240, 240, 245), 5, "show", max_rows=1)
    credit, _ = text_png(f"Official clip: {src['channel']}", 36, (200, 200, 210), 3, "credit", max_rows=1)
    tag, _ = text_png("PLAYRIGHT VAULT", 46, (235, 235, 240), 4, "tag", max_rows=1)
    head_y = max(110, clip_y - 40 - sh - 18 - hh)
    inputs = ["-i", str(WORK / "moment.mp4"), "-i", str(head), "-i", str(show), "-i", str(credit), "-i", str(tag)]
    fc = [
        # background: the same clip, zoomed to cover the frame, heavily blurred and darkened
        f"[0:v]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},boxblur=28:3,"
        "eq=brightness=-0.18:saturation=1.15,setsar=1[bg]",
        f"[0:v]scale={W}:{clip_h}:force_original_aspect_ratio=decrease,pad={W}:{clip_h}:(ow-iw)/2:(oh-ih)/2:black,"
        "setsar=1[fg]",
        f"[bg][fg]overlay=0:{clip_y}[v0]",
        f"[v0][1:v]overlay=0:{head_y}[v1]",
        f"[v1][2:v]overlay=0:{head_y + hh + 18}[v2]",
        f"[v2][3:v]overlay=0:{H - 210}[v3]",
        f"[v3][4:v]overlay=0:{H - 150}[v4]",
    ]
    last, k = "v4", 5
    for i, s in enumerate(subs):
        p, _ = text_png(s["text"], 76, (255, 255, 255), 6, f"s{i:03d}", max_w=960, max_rows=3, box=True)
        inputs += ["-i", str(p)]
        fc.append(f"[{last}][{k}:v]overlay=0:{sub_y}:enable='between(t,{s['start']:.3f},{s['end']:.3f})'[o{k}]")
        last, k = f"o{k}", k + 1
    r, g, b = ACCENT
    fc.append(f"color=c=0x{r:02x}{g:02x}{b:02x}:s={W}x12:r=30:d={total:.2f}[bar]")
    fc.append(f"[{last}][bar]overlay=x='-w+w*t/{total:.2f}':y=H-12:shortest=1,fps=30,format=yuv420p[vout]")
    fc.append(f"[0:a]aresample=48000,afade=t=in:d=0.15,afade=t=out:st={max(0, total - 0.4):.2f}:d=0.4,"
              "loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000[aout]")
    (WORK / "filter.txt").write_text(";\n".join(fc), encoding="utf-8")
    out = WORK / "short.mp4"
    ff(*inputs, "-/filter_complex", str(WORK / "filter.txt"), "-map", "[vout]", "-map", "[aout]",
       "-t", f"{total:.2f}", "-c:v", "libx264", "-preset", "medium", "-crf", "19", "-c:a", "aac", "-b:a", "192k",
       "-movflags", "+faststart", str(out))
    res = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(out), "-af", "ebur128", "-f", "null", "-"],
                         capture_output=True, text=True, encoding="utf-8", errors="replace")
    m = re.findall(r"I:\s+(-?[\d.]+) LUFS", res.stderr)
    if m and abs(float(m[-1]) + 14) > 0.7:
        gain = -14 - float(m[-1])
        fixed = WORK / "short_fixed.mp4"
        ff("-i", str(out), "-c:v", "copy", "-af", f"volume={gain:.2f}dB,alimiter=limit=0.85", "-c:a", "aac",
           "-b:a", "192k", "-movflags", "+faststart", str(fixed))
        fixed.replace(out)
        print(f"loudness {float(m[-1]):.1f} -> corrected by {gain:+.1f} dB", flush=True)
    print(f"wrote work/short.mp4 ({total:.1f}s, {len(subs)} subtitle lines)", flush=True)


if __name__ == "__main__":
    main()
