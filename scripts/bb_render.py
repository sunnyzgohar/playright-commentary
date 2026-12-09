"""Bigg Boss news Short, step 2: work/bb.json -> work/short.mp4 (1080x1920, ~25-35 s, no voice).

Owner brief 2026-12-10: real photos, blurred half background, "it should hold the audience, never bore them".
So something moves all the time:
  0.0 s  HOOK   - huge yellow line punches in with a shake + hit sound over the first photo
  cards  every 3-5 s a new photo slides in (whoosh), slow eased zoom inside a framed panel, contestant name plates
         (VS layout for fights), the card's words pop in one by one with names in yellow
  end    POLL   - "A ya B? comment karo" with two coloured options (comments feed the algorithm)
  always progress bar, card counter, "BIGG BOSS 20 NEWS" pill
Frames are drawn with Pillow and piped to ffmpeg (no zoompan - it is slow on long renders).
Audio: CC0 music bed + whoosh per card, loudness -14 LUFS (measured, then corrected).
"""
import datetime
import json
import math
import random
import subprocess

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from common import ROOT, WORK, load

ASSETS = ROOT / "assets"
FONT = str(ASSETS / "fonts" / "Anton-Regular.ttf")
W, H, FPS = 1080, 1920, 30
PX, PY, PW, PH = 40, 230, 1000, 900           # photo panel
TEXT_ZONE = (1200, 1760)                        # the word card is centred in this band
YELLOW, WHITE, RED, BLUE = (255, 214, 0), (255, 255, 255), (230, 30, 60), (30, 110, 255)
MOOD = {"shock": (255, 60, 60), "fight": (255, 90, 20), "sad": (110, 140, 220), "happy": (40, 200, 120),
        "twist": (170, 80, 255)}
HOOK_S, POLL_S = 2.2, 3.8


def font(size):
    return ImageFont.truetype(FONT, size)


def ease_out(p):
    return 1 - (1 - min(max(p, 0), 1)) ** 3


def ease_io(p):
    p = min(max(p, 0), 1)
    return 0.5 - 0.5 * math.cos(math.pi * p)


def cover(im, w, h):
    r = max(w / im.width, h / im.height)
    im = im.resize((math.ceil(im.width * r), math.ceil(im.height * r)), Image.LANCZOS)
    x, y = (im.width - w) // 2, (im.height - h) // 2
    return im.crop((x, y, x + w, y + h))


def rounded_mask(w, h, r):
    m = Image.new("L", (w, h), 0)
    ImageDraw.Draw(m).rounded_rectangle([0, 0, w - 1, h - 1], r, fill=255)
    return m


def pill(text, size, bg, fg=WHITE, pad=(34, 14)):
    f = font(size)
    tw = int(f.getlength(text))
    bb = f.getbbox(text)
    th = bb[3] - bb[1]
    im = Image.new("RGBA", (tw + pad[0] * 2, th + pad[1] * 2), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle([0, 0, im.width - 1, im.height - 1], im.height // 2, fill=bg)
    d.text((pad[0], pad[1] - bb[1]), text, font=f, fill=fg)
    return im


def wrap_words(words, f, max_w):
    rows, row = [], []
    for w in words:
        if row and f.getlength(" ".join(row + [w])) > max_w:
            rows.append(row)
            row = []
        row.append(w)
    rows.append(row)
    return rows


def word_layers(text, names, size=88, max_w=930, top=0):
    """Each word as its own image + position, so words can pop in one by one. Words of a contestant's name are
    yellow, the rest white."""
    f = font(size)
    words = text.split()
    while True:
        rows = wrap_words(words, f, max_w)
        if len(rows) <= 3 or size <= 60:
            break
        size -= 6
        f = font(size)
    name_words = {w.lower().strip(".,!?'\"") for n in names for w in n.split()}
    lh = int(size * 1.18)
    out, k = [], 0
    for r, row in enumerate(rows):
        x = (W - f.getlength(" ".join(row))) / 2
        for w in row:
            col = YELLOW if w.lower().strip(".,!?'\"") in name_words else WHITE
            bb = f.getbbox(w)
            im = Image.new("RGBA", (int(f.getlength(w)) + 16, int(size * 1.6) + 16), (0, 0, 0, 0))
            ImageDraw.Draw(im).text((8, 8), w, font=f, fill=col, stroke_width=5, stroke_fill=(0, 0, 0))
            out.append((im, int(x) - 8, top + r * lh, k))
            x += f.getlength(w + " ")
            k += 1
    return out, len(rows) * lh


def prepare(bb):
    """Everything that does not change per frame: backgrounds, panel sources, text layers, name plates."""
    cards = []
    for i, c in enumerate(bb["cards"]):
        src = Image.open(c["image"]).convert("RGB")
        bg = cover(src, W, H).filter(ImageFilter.GaussianBlur(38))
        bg = Image.blend(bg, Image.new("RGB", (W, H), (8, 8, 16)), 0.45)
        big = cover(src, int(PW * 1.14), int(PH * 1.14))
        words, th = word_layers(c["text"], c.get("names") or [], size=100, top=0)
        plates = []
        names = [n for n in (c.get("names") or []) if n][:2]
        if len(names) == 2:
            a, b = pill(names[0].upper(), 54, RED), pill(names[1].upper(), 54, BLUE)
            vs = pill("VS" if c.get("mood") == "fight" else "&", 50, (20, 20, 20), YELLOW, pad=(22, 12))
            total = a.width + vs.width + b.width + 24
            x0 = (W - total) // 2
            plates = [(a, x0), (vs, x0 + a.width + 12), (b, x0 + a.width + vs.width + 24)]
        elif names:
            a = pill(names[0].upper(), 58, MOOD.get(c.get("mood"), RED))
            plates = [(a, (W - a.width) // 2)]
        dur = min(5.2, max(3.0, 1.6 + 0.3 * len(c["text"].split())))
        cards.append({"bg": bg, "big": big, "words": words, "th": th, "plates": plates, "dur": dur,
                      "mood": MOOD.get(c.get("mood"), RED)})
    return cards


def panel_image(card, t, dur, k):
    """The photo inside the panel at time t: slow eased zoom, direction alternating per card."""
    p = ease_io(t / dur)
    z = 1.0 + 0.12 * (p if k % 2 == 0 else 1 - p)
    bw, bh = card["big"].size
    cw, ch = int(bw / z / 1.14 * 1.0), int(bh / z / 1.14)
    cx = (bw - cw) / 2 + (bw - cw) / 2 * (0.6 * (p - 0.5) if k % 3 == 2 else 0)
    cy = (bh - ch) / 2
    im = card["big"].crop((int(cx), int(cy), int(cx) + cw, int(cy) + ch)).resize((PW, PH), Image.BILINEAR)
    return im


def main():
    bb = load(WORK / "bb.json")
    cards = prepare(bb)
    mask = rounded_mask(PW, PH, 34)
    border = Image.new("RGBA", (PW + 12, PH + 12), (0, 0, 0, 0))
    ImageDraw.Draw(border).rounded_rectangle([0, 0, PW + 11, PH + 11], 40, fill=(255, 255, 255, 235))
    top_pill = pill("BIGG BOSS 20  NEWS", 50, RED)
    date = pill(datetime.date.today().strftime("%d %b").upper(), 40, (0, 0, 0, 170), YELLOW, pad=(24, 12))
    brand = font(30)
    hook_f = font(150)
    sources = ", ".join(bb.get("sources", [])[:3])
    foot = f"Photos: Pexels (representational)   Source: {sources}" if sources else "Photos: Pexels (representational)"

    # timeline
    starts, t = [], HOOK_S
    for c in cards:
        starts.append(t)
        t += c["dur"]
    poll_start, total = t, t + POLL_S
    n_frames = int(total * FPS)

    hook_rows = wrap_words(bb["hook"].upper().split(), hook_f, 960)
    poll_q, _ = word_layers(bb["poll"]["question"], [], size=84, top=0)
    opt_a = pill("A  " + bb["poll"]["a"].upper(), 66, RED, pad=(40, 22))
    opt_b = pill("B  " + bb["poll"]["b"].upper(), 66, BLUE, pad=(40, 22))
    cta = pill("COMMENT KARO: A YA B?", 48, YELLOW, (0, 0, 0))

    proc = subprocess.Popen(["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                             "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "medium", "-crf", "20",
                             "-pix_fmt", "yuv420p", str(WORK / "bb_video.mp4")], stdin=subprocess.PIPE)
    rnd = random.Random(7)
    for fi in range(n_frames):
        t = fi / FPS
        if t < HOOK_S:                                  # HOOK over the first card's photo
            c, k, lt = cards[0], 0, t
        elif t < poll_start:
            k = max(i for i, s in enumerate(starts) if s <= t)
            c, lt = cards[k], t - starts[k]
        else:
            c, k, lt = cards[-1], len(cards) - 1, t - starts[-1]
        frame = c["bg"].copy().convert("RGBA")

        # photo panel, sliding in from the right at each new card
        slide = 0 if t < HOOK_S or t >= poll_start else int((1 - ease_out(lt / 0.32)) * (W - PX))
        ph = panel_image(c, lt, c["dur"] + (HOOK_S if k == 0 else 0), k).convert("RGBA")
        frame.alpha_composite(border, (PX - 6 + slide, PY - 6))
        frame.paste(ph, (PX + slide, PY), mask)

        frame.alpha_composite(top_pill, ((W - top_pill.width - date.width - 16) // 2, 110))
        frame.alpha_composite(date, ((W + top_pill.width - date.width + 16) // 2, 116))
        d = ImageDraw.Draw(frame)

        if t < HOOK_S:
            # hook: punch-in scale + decaying shake
            p = ease_out(t / 0.25)
            shake = (1 - min(t / 0.9, 1)) * 14
            dx, dy = rnd.uniform(-shake, shake), rnd.uniform(-shake, shake)
            size = int(150 * (1.35 - 0.35 * p))
            f = font(size)
            rows = wrap_words(bb["hook"].upper().split(), f, 980)
            y = 1470 - len(rows) * size * 0.55
            for r in rows:
                line = " ".join(r)
                d.text(((W - f.getlength(line)) / 2 + dx, y + dy), line, font=f, fill=YELLOW, stroke_width=8,
                       stroke_fill=(0, 0, 0))
                y += size * 1.1
            if t < 0.12:                                  # white flash on the hit
                frame.alpha_composite(Image.new("RGBA", (W, H), (255, 255, 255, int(160 * (1 - t / 0.12)))))
        elif t < poll_start:
            # name plates bounce in over the bottom edge of the panel
            for j, (im, x) in enumerate(c["plates"]):
                p = ease_out((lt - 0.18 - 0.08 * j) / 0.3)
                if p > 0:
                    y = PY + PH - im.height // 2 + int((1 - p) * 60)
                    frame.alpha_composite(im, (x, y))
            # dark card behind the words
            box_h = c["th"] + 60
            box = Image.new("RGBA", (PW, box_h), (0, 0, 0, 0))
            ImageDraw.Draw(box).rounded_rectangle([0, 0, PW - 1, box_h - 1], 30, fill=(0, 0, 0, 175))
            ImageDraw.Draw(box).rectangle([0, 0, 10, box_h - 1], fill=c["mood"])
            by = (TEXT_ZONE[0] + TEXT_ZONE[1]) // 2 - box_h // 2
            frame.alpha_composite(box, (PX, by))
            for im, x, y, wi in c["words"]:              # words pop in one by one
                p = ease_out((lt - 0.25 - 0.07 * wi) / 0.18)
                if p <= 0:
                    continue
                w2 = im if p >= 1 else im.resize((max(1, int(im.width * (0.7 + 0.3 * p))),
                                                  max(1, int(im.height * (0.7 + 0.3 * p)))))
                frame.alpha_composite(w2, (x + (im.width - w2.width) // 2, by + 30 + y + (im.height - w2.height) // 2))
            cnt = pill(f"{k + 1}/{len(cards)}", 36, (0, 0, 0, 180), WHITE, pad=(20, 10))
            frame.alpha_composite(cnt, (PX + PW - cnt.width - 20, PY + 20))
        else:
            # POLL
            lt2 = t - poll_start
            frame.alpha_composite(Image.new("RGBA", (W, H), (0, 0, 0, 120)))
            qh = max(y for _, _, y, _ in poll_q) + 110
            qbox = Image.new("RGBA", (PW, qh + 40), (0, 0, 0, 0))
            ImageDraw.Draw(qbox).rounded_rectangle([0, 0, PW - 1, qh + 39], 30, fill=(0, 0, 0, 200))
            frame.alpha_composite(qbox, (PX, 1190))
            for im, x, y, wi in poll_q:
                if lt2 >= 0.05 * wi:
                    frame.alpha_composite(im, (x, 1215 + y))
            for j, opt in enumerate((opt_a, opt_b)):
                p = ease_out((lt2 - 0.4 - 0.15 * j) / 0.3)
                if p > 0:
                    x = (W - opt.width) // 2 + int((1 - p) * (-W if j == 0 else W))
                    frame.alpha_composite(opt, (x, 1240 + qh + 20 + j * (opt.height + 26)))
            pulse = 1 + 0.06 * math.sin(lt2 * 9)
            c2 = cta.resize((int(cta.width * pulse), int(cta.height * pulse)))
            frame.alpha_composite(c2, ((W - c2.width) // 2, 1700))

        d = ImageDraw.Draw(frame)
        d.text((W / 2 - brand.getlength("PLAYRIGHT VAULT") / 2, 1795), "PLAYRIGHT VAULT", font=brand,
               fill=(255, 255, 255, 200))
        f_small = font(24)
        d.text(((W - f_small.getlength(foot)) / 2, 1840), foot, font=f_small, fill=(200, 200, 200, 190))
        d.rectangle([0, H - 14, int(W * t / total), H], fill=YELLOW)
        proc.stdin.write(frame.convert("RGB").tobytes())
    proc.stdin.close()
    proc.wait()

    # audio: music bed + hit on the hook + whoosh on every new card
    music = ASSETS / "music" / "music-tension-22s.mp3"
    inputs = ["-stream_loop", "-1", "-i", str(music), "-i", str(ASSETS / "sfx" / "impact-soft-1.wav")]
    mix = ["[0:a]volume=0.55,atrim=0:{:.2f}[m]".format(total), "[1:a]volume=0.9[h]"]
    labels = ["[m]", "[h]"]
    for i, s in enumerate(starts + [poll_start]):
        inputs += ["-i", str(ASSETS / "sfx" / "send-whoosh-up.wav")]
        mix.append(f"[{i + 2}:a]volume=0.6,adelay={int(s * 1000)}|{int(s * 1000)}[w{i}]")
        labels.append(f"[w{i}]")
    graph = ";".join(mix) + ";" + "".join(labels) + f"amix=inputs={len(labels)}:normalize=0,afade=t=out:st={total - 0.8:.2f}:d=0.8[a]"
    subprocess.run(["ffmpeg", "-y", "-v", "error", *inputs, "-filter_complex", graph, "-map", "[a]", "-t", f"{total:.2f}",
                    "-ar", "48000", str(WORK / "bb_mix.wav")], check=True)
    meas = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(WORK / "bb_mix.wav"), "-af",
                           "loudnorm=I=-14:TP=-1.5:LRA=11:print_format=json", "-f", "null", "-"],
                          capture_output=True, text=True).stderr
    m = json.loads(meas[meas.rindex("{"):meas.rindex("}") + 1])
    ln = ("loudnorm=I=-14:TP=-1.5:LRA=11:measured_I={input_i}:measured_TP={input_tp}:measured_LRA={input_lra}:"
          "measured_thresh={input_thresh}:offset={target_offset}:linear=true").format(**m)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(WORK / "bb_video.mp4"), "-i", str(WORK / "bb_mix.wav"),
                    "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-af", ln, "-c:a", "aac", "-b:a", "160k", "-ar", "48000",
                    "-shortest", "-movflags", "+faststart", str(WORK / "short.mp4")], check=True)
    print(f"rendered work/short.mp4: {total:.1f} s, {len(cards)} cards", flush=True)


if __name__ == "__main__":
    main()
