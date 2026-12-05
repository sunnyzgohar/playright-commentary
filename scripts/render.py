"""Step 6 - render the vertical commentary Short from stills.

  +------------------+
  |  SCREEN TEXT     |  2-4 words, whole Short, over a dark band
  |  +------------+  |
  |  |  picture   |  |  a new picture every ~2.8 s with slow eased zoom or pan; landscape stills sit on a
  |  +------------+  |  blurred copy of themselves, portrait stock fills the frame
  |  captions        |  4 words at a time, coloured by the line's mood
  |  PLAYRIGHT VAULT |
  +==================+  progress bar
Audio: the owner's voice lines in order + a quiet CC0 music bed, loudness -14 LUFS (measured, then corrected).
Two encodes: picture segments (fast, near-lossless), then one final pass with text and sound.
"""
import json
import math
import re
import subprocess

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from common import ROOT, WORK, load

ASSETS = ROOT / "assets"
FONT = str(ASSETS / "fonts" / "Anton-Regular.ttf")
W, H, FPS = 1080, 1920, 30
SEG = 2.8                                   # seconds per picture
LEAD = 0.3                                  # silence before the first word
MOOD_RGB = {"calm": (60, 140, 255), "excited": (255, 196, 0), "curious": (0, 210, 190), "intense": (255, 70, 30),
            "sad": (120, 130, 170), "suspense": (150, 60, 220)}
CAPS = WORK / "caps"
SEGS = WORK / "segs"
SCALE = 1.5                                 # cards are drawn bigger than the frame so zoompan has pixels to spare


def ff(*args):
    subprocess.run(["ffmpeg", "-y", "-v", "error", *args], check=True)


def cover(im, w, h):
    r = max(w / im.width, h / im.height)
    im = im.resize((math.ceil(im.width * r), math.ceil(im.height * r)), Image.LANCZOS)
    x, y = (im.width - w) // 2, (im.height - h) // 2
    return im.crop((x, y, x + w, y + h))


def card(src, out):
    """One full 9:16 picture card at SCALE x the frame size."""
    cw, ch = int(W * SCALE), int(H * SCALE)
    im = Image.open(src).convert("RGB")
    if im.height / im.width >= 1.3:                 # portrait: fill the frame
        cover(im, cw, ch).save(out, quality=94)
        return
    bg = cover(im, cw, ch).filter(ImageFilter.GaussianBlur(40))
    bg = Image.blend(bg, Image.new("RGB", bg.size, (0, 0, 0)), 0.55)
    fw = cw
    fh = int(im.height * fw / im.width)
    if fh > int(ch * 0.62):
        fh = int(ch * 0.62)
        fw = int(im.width * fh / im.height)
    fg = im.resize((fw, fh), Image.LANCZOS)
    bg.paste(fg, ((cw - fw) // 2, int(ch * 0.47) - fh // 2))
    bg.save(out, quality=94)


def motion(i, frames):
    """zoompan expressions for segment i: eased zoom in / out / pan, alternating."""
    p = f"(on/{max(frames - 1, 1)})"
    ease = f"(0.5-0.5*cos(PI*{p}))"
    kind = i % 4
    if kind == 0:
        z = f"1+0.10*{ease}"
        x, y = "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"
    elif kind == 1:
        z = f"1.10-0.10*{ease}"
        x, y = "iw/2-(iw/zoom/2)", "ih/2-(ih/zoom/2)"
    elif kind == 2:
        z = "1.08"
        x, y = f"(iw-iw/zoom)*{ease}", "ih/2-(ih/zoom/2)"
    else:
        z = "1.08"
        x, y = f"(iw-iw/zoom)*(1-{ease})", "ih/2-(ih/zoom/2)"
    return f"zoompan=z='{z}':x='{x}':y='{y}':d={frames}:s={W}x{H}:fps={FPS}"


def text_png(text, size, fill, stroke, name, accent=None, max_w=960):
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
    lh = int(size * 1.12)
    img = Image.new("RGBA", (W, lh * len(rows) + 50), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    for i, r in enumerate(rows):
        d.text(((W - font.getlength(r)) / 2, 10 + i * lh), r, font=font, fill=fill, stroke_width=stroke,
               stroke_fill=(0, 0, 0))
    if accent:
        bw = min(300, int(font.getlength(rows[-1])))
        d.rectangle([(W - bw) / 2, img.height - 22, (W + bw) / 2, img.height - 12], fill=accent)
    box = img.getbbox()
    img = img.crop((0, box[1], W, box[3]))
    p = CAPS / f"{name}.png"
    img.save(p)
    return p, img.height


def chunks(text, max_words=4, max_chars=22):
    out, cur = [], []
    for w in text.split():
        if cur and (len(cur) >= max_words or len(" ".join(cur + [w])) > max_chars):
            out.append(" ".join(cur))
            cur = []
        cur.append(w)
    if cur:
        out.append(" ".join(cur))
    return out


def order_images(imgs):
    """Hook gets the best official still; then official and stock alternate so it never looks like a slideshow
    of one kind."""
    off = [i for i in imgs if i["source"] in ("TMDB", "Wikipedia")]
    stock = [i for i in imgs if i["source"] == "Pexels"]
    out = []
    while off or stock:
        if off:
            out.append(off.pop(0))
        if off:
            out.append(off.pop(0))
        if stock:
            out.append(stock.pop(0))
    return out


def main():
    for d in (CAPS, SEGS):
        d.mkdir(parents=True, exist_ok=True)
        for f in d.glob("*"):
            f.unlink()
    script = load(WORK / "script.json")
    voice = load(WORK / "voice.json")
    imgs = order_images(load(WORK / "images.json"))
    lines = voice["lines"]
    total = round(LEAD + voice["total"] + 0.9, 2)

    # 1. picture segments
    n = max(1, math.ceil(total / SEG))
    seg_len = total / n
    listing = []
    for i in range(n):
        im = imgs[i % len(imgs)]
        c = SEGS / f"card{i:02d}.jpg"
        card(WORK / "images" / im["file"], c)
        frames = int(round(seg_len * FPS))
        out = SEGS / f"seg{i:02d}.mp4"
        ff("-i", str(c), "-vf", motion(i, frames) + ",format=yuv420p,setsar=1", "-frames:v", str(frames),
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "16", str(out))
        listing.append(f"file '{out.name}'")
    (SEGS / "list.txt").write_text("\n".join(listing), encoding="utf-8")
    ff("-f", "concat", "-safe", "0", "-i", str(SEGS / "list.txt"), "-c", "copy", str(WORK / "slides.mp4"))

    # 2. text layer + audio, one final encode
    accent = MOOD_RGB.get(lines[0]["mood"], (255, 196, 0))
    band = Image.new("RGBA", (W, 560), (0, 0, 0, 0))
    bd = ImageDraw.Draw(band)
    for y in range(560):                                   # dark fade behind the label
        bd.line([(0, y), (W, y)], fill=(0, 0, 0, int(200 * (1 - y / 560))))
    band.save(CAPS / "band.png")
    lab, _ = text_png(script["screen_text"].upper(), 124, (255, 225, 40), 10, "label", max_w=980)
    tag, _ = text_png("PLAYRIGHT VAULT", 44, (225, 225, 235), 4, "tag")
    inputs = ["-i", str(WORK / "slides.mp4"), "-i", str(CAPS / "band.png"), "-i", str(lab), "-i", str(tag)]
    fc = ["[0:v]fps=30,format=yuv420p,setsar=1[s0]", "[s0][1:v]overlay=0:0[s1]", "[s1][2:v]overlay=0:150[s2]",
          f"[s2][3:v]overlay=0:{H - 150}[s3]"]
    last, k = "s3", 4
    cap_top = 1400
    for li, ln in enumerate(lines):
        parts = chunks(re.sub(r"\[[a-z-]+\]\s*", "", ln["text"]))
        weights = [len(c) + 2 for c in parts]
        t = LEAD + ln["start"]
        for ci, c in enumerate(parts):
            dur = ln["dur"] * (len(c) + 2) / sum(weights)
            p, _ = text_png(c.upper(), 100, (255, 255, 255), 9, f"c{li:02d}_{ci:02d}",
                            accent=MOOD_RGB.get(ln["mood"], accent))
            inputs += ["-i", str(p)]
            fc.append(f"[{last}][{k}:v]overlay=0:{cap_top}:enable='between(t,{t:.3f},{t + dur:.3f})'[o{k}]")
            last, k, t = f"o{k}", k + 1, t + dur
    r, g, b = accent
    fc.append(f"color=c=0x{r:02x}{g:02x}{b:02x}:s={W}x14:r=30:d={total:.2f}[bar]")
    fc.append(f"[{last}][bar]overlay=x='-w+w*t/{total:.2f}':y=H-14:shortest=1[vout]")
    inputs += ["-i", str(WORK / "voice.wav"),
               "-stream_loop", "-1", "-i", str(ASSETS / "music" / "music-tension-soft.mp3")]
    ms = int(LEAD * 1000)
    fc.append(f"[{k}:a]aresample=48000,adelay={ms}|{ms},apad[vo]")
    fc.append(f"[{k + 1}:a]aresample=48000,volume=0.10,atrim=0:{total:.2f},"
              f"afade=t=out:st={total - 1.5:.2f}:d=1.5[bed]")
    fc.append(f"[bed][vo]amix=inputs=2:duration=first:normalize=0,atrim=0:{total:.2f},"
              "loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000[aout]")
    (WORK / "filter.txt").write_text(";\n".join(fc), encoding="utf-8")
    out = WORK / "short.mp4"
    ff(*inputs, "-/filter_complex", str(WORK / "filter.txt"), "-map", "[vout]", "-map", "[aout]",
       "-t", f"{total:.2f}", "-c:v", "libx264", "-preset", "medium", "-crf", "19", "-pix_fmt", "yuv420p",
       "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(out))

    # loudness: one-pass loudnorm lands a little low on short mixes; measure and correct once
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
    print(f"wrote work/short.mp4 ({total:.1f}s, {n} pictures)", flush=True)


if __name__ == "__main__":
    main()
