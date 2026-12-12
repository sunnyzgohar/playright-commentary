"""Long video thumbnail: one official frame + 2-4 big words (1280x720 JPG, under 2 MB).

Competitor study 2026-11-24: winners win on thumbnails - one clear face/subject, few huge words, strong contrast.
The text complements the title instead of repeating it.

    PLAYRIGHT_WORK=<video folder> python scripts/long_thumb.py <video id> <seconds> "LINE ONE|LINE TWO" \
        --yellow WORD --side right --out thumb_a.jpg [--zoom 1.15 --focus 0.4,0.5]
"""
import argparse
import subprocess

from PIL import Image, ImageDraw, ImageEnhance, ImageFont

from common import ROOT, WORK

FONT = str(ROOT / "assets" / "fonts" / "Anton-Regular.ttf")
TW, TH = 1280, 720
YELLOW = (255, 212, 0)


def trim_bars(img, level=14):
    """Trailers are often letterboxed (2.39:1 inside 16:9): cut the near-black rows/columns at the edges."""
    g = img.convert("L")
    w, h = g.size
    px = g.load()
    def row_dark(y):
        return max(px[x, y] for x in range(0, w, 8)) < level
    def col_dark(x):
        return max(px[x, y] for y in range(0, h, 8)) < level
    top = next((y for y in range(h // 3) if not row_dark(y)), 0)
    bottom = next((y for y in range(h - 1, h * 2 // 3, -1) if not row_dark(y)), h - 1)
    left = next((x for x in range(w // 3) if not col_dark(x)), 0)
    right = next((x for x in range(w - 1, w * 2 // 3, -1) if not col_dark(x)), w - 1)
    return img.crop((left, top, right + 1, bottom + 1))


def make(frame_path, lines, yellow, side, out, zoom=1.0, focus=(0.5, 0.5), bright=1.0):
    img = trim_bars(Image.open(frame_path).convert("RGB"))
    w, h = img.size
    # fill 16:9 after the bars are gone: crop to 16:9 around the focus, then apply the zoom
    if w / h > TW / TH:
        w2 = h * TW / TH
        x = min(max(focus[0] * w - w2 / 2, 0), w - w2)
        img = img.crop((int(x), 0, int(x + w2), h))
        focus = ((focus[0] * w - x) / w2, focus[1])
        w, h = img.size
    cw, ch = w / zoom, h / zoom                       # zoom in around the focus point
    x0 = min(max(focus[0] * w - cw / 2, 0), w - cw)
    y0 = min(max(focus[1] * h - ch / 2, 0), h - ch)
    img = img.crop((int(x0), int(y0), int(x0 + cw), int(y0 + ch))).resize((TW, TH), Image.LANCZOS)
    img = ImageEnhance.Contrast(ImageEnhance.Color(img).enhance(1.25)).enhance(1.12)
    if bright != 1.0:
        img = ImageEnhance.Brightness(img).enhance(bright)
    # dark gradient behind the text side
    grad = Image.new("L", (TW, TH))
    gd = ImageDraw.Draw(grad)
    for x in range(TW):
        frac = (x / TW) if side == "right" else (1 - x / TW)
        gd.line([(x, 0), (x, TH)], fill=int(235 * max(0.0, (frac - 0.35) / 0.65) ** 1.3))
    img = Image.composite(Image.new("RGB", (TW, TH), (0, 0, 0)), img, grad)
    d = ImageDraw.Draw(img)
    size = 150
    f = ImageFont.truetype(FONT, size)
    while max(f.getlength(t) for t in lines) > TW * 0.5 and size > 70:
        size -= 6
        f = ImageFont.truetype(FONT, size)
    total_h = len(lines) * int(size * 1.05)
    y = (TH - total_h) // 2
    for t in lines:
        tw = f.getlength(t)
        x = TW - tw - 60 if side == "right" else 60
        fill = YELLOW if yellow and yellow.upper() in t.upper() else (255, 255, 255)
        d.text((x, y), t, font=f, fill=fill, stroke_width=8, stroke_fill=(0, 0, 0))
        y += int(size * 1.05)
    img.save(out, quality=92)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video_id")
    ap.add_argument("seconds", type=float)
    ap.add_argument("text", help="lines separated by |")
    ap.add_argument("--yellow", default="")
    ap.add_argument("--side", default="right", choices=["left", "right"])
    ap.add_argument("--zoom", type=float, default=1.0)
    ap.add_argument("--focus", default="0.5,0.5")
    ap.add_argument("--bright", type=float, default=1.0)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    frame = WORK / "thumbs" / f"src_{a.video_id}_{a.seconds:.1f}.png"
    frame.parent.mkdir(exist_ok=True)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{a.seconds:.2f}", "-i",
                    str(WORK / "footage" / f"{a.video_id}.mp4"), "-frames:v", "1", str(frame)], check=True)
    fx, fy = (float(v) for v in a.focus.split(","))
    print(make(frame, [t.strip().upper() for t in a.text.split("|")], a.yellow, a.side, WORK / "thumbs" / a.out,
               a.zoom, (fx, fy), a.bright))


if __name__ == "__main__":
    main()
