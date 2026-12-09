"""Bigg Boss news Short, step 2: work/bb.json -> work/short.mp4 (1080x1920, 60-70 s, no voice).

Owner brief 2026-12-10: pictures of the people involved, blurred half background, at least a minute, "it should
hold the audience, never bore them", poll at the end, no on-screen photo/source credits. Timeline:
  HOOK      huge yellow line punches in with a flash + shake + hit, over story 1's picture
  INTRO     "AAJ KI 3 BADI KHABREIN"
  per story KHABAR n/3 title card (headline + who), then its cards: picture slides in (whoosh), slow eased zoom,
            name plates (VS for fights), words pop in one by one with names in yellow
  POLL      question + A/B options + "comment karo" (comments feed the algorithm)
Frames are drawn with Pillow and piped to ffmpeg (no zoompan - it is slow). Audio: CC0 music bed + whoosh per new
picture + hit on the hook, loudness -14 LUFS (measured, then corrected).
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
PX, PY, PW, PH = 40, 230, 1000, 900           # picture panel
TEXT_ZONE = (1200, 1760)                        # the word card is centred in this band
YELLOW, WHITE, RED, BLUE = (255, 214, 0), (255, 255, 255), (230, 30, 60), (30, 110, 255)
MOOD = {"shock": (255, 60, 60), "fight": (255, 90, 20), "sad": (110, 140, 220), "happy": (40, 200, 120),
        "twist": (170, 80, 255)}
HOOK_S, INTRO_S, TITLE_S, POLL_S = 2.2, 1.7, 2.2, 4.2
MIN_TOTAL = 61.0                                # owner: at least a minute


def font(size):
    return ImageFont.truetype(FONT, size)


def ease_out(p):
    return 1 - (1 - min(max(p, 0), 1)) ** 3


def ease_io(p):
    p = min(max(p, 0), 1)
    return 0.5 - 0.5 * math.cos(math.pi * p)


def cover(im, w, h, focus=0.5):
    r = max(w / im.width, h / im.height)
    im = im.resize((math.ceil(im.width * r), math.ceil(im.height * r)), Image.LANCZOS)
    x, y = int((im.width - w) * focus), (im.height - h) // 2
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


def word_layers(text, names, size=100, max_w=930, color=WHITE):
    """Each word as its own image + position, so words can pop in one by one. Words of a contestant's name are
    yellow."""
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
            col = YELLOW if w.lower().strip(".,!?'\"") in name_words else color
            im = Image.new("RGBA", (int(f.getlength(w)) + 16, int(size * 1.6) + 16), (0, 0, 0, 0))
            ImageDraw.Draw(im).text((8, 8), w, font=f, fill=col, stroke_width=5, stroke_fill=(0, 0, 0))
            out.append((im, int(x) - 8, r * lh, k))
            x += f.getlength(w + " ")
            k += 1
    return out, len(rows) * lh


def plates_for(names, mood):
    uniq, seen = [], set()                           # "Gullu", "Gullu" / "Arishfa", "Arishfa Khan" -> one plate
    for n in names:
        k = (n or "").split()[0].lower() if n else ""
        if k and k not in seen:
            seen.add(k)
            uniq.append(n)
    names = uniq[:2]
    if len(names) == 2:
        a, b = pill(names[0].upper(), 54, RED), pill(names[1].upper(), 54, BLUE)
        vs = pill("VS" if mood == "fight" else "&", 50, (20, 20, 20), YELLOW, pad=(22, 12))
        x0 = (W - (a.width + vs.width + b.width + 24)) // 2
        return [(a, x0), (vs, x0 + a.width + 12), (b, x0 + a.width + vs.width + 24)]
    if names:
        a = pill(names[0].upper(), 58, MOOD.get(mood, RED))
        return [(a, (W - a.width) // 2)]
    return []


_pics = {}


def picture(path, crop):
    """Background (blurred, darkened) + a larger-than-panel source for the zoom. crop 0/1/2 = centre/left/right,
    so a picture used twice shows different faces."""
    key = (path, crop)
    if key not in _pics:
        src = Image.open(path).convert("RGB")
        bg = cover(src, W, H).filter(ImageFilter.GaussianBlur(38))
        bg = Image.blend(bg, Image.new("RGB", (W, H), (8, 8, 16)), 0.45).convert("RGBA")
        big = cover(src, int(PW * 1.14), int(PH * 1.14), focus=(0.5, 0.15, 0.85)[crop % 3])
        _pics[key] = (bg, big)
    return _pics[key]


def panel_image(big, t, dur, k):
    p = ease_io(t / dur)
    z = 1.0 + 0.12 * (p if k % 2 == 0 else 1 - p)
    bw, bh = big.size
    cw, ch = int(bw / z / 1.14), int(bh / z / 1.14)
    cx = (bw - cw) / 2 + (bw - cw) / 2 * (0.6 * (p - 0.5) if k % 3 == 2 else 0)
    cy = (bh - ch) / 2
    return big.crop((int(cx), int(cy), int(cx) + cw, int(cy) + ch)).resize((PW, PH), Image.BILINEAR)


def timeline(bb):
    """List of segments: hook, intro, then per story a title + its cards, then the poll. With the owner's voice
    (work/bb_voice.json) each segment lasts as long as its spoken line; without it, durations follow the word count.
    Card durations are then stretched so the whole Short is at least MIN_TOTAL seconds."""
    voice = load(WORK / "bb_voice.json", {})
    segs = []
    first = bb["stories"][0]["cards"][0]
    segs.append({"kind": "hook", "slot": "hook", "dur": HOOK_S, "image": first["image"], "crop": first.get("crop", 0)})
    segs.append({"kind": "intro", "slot": "intro", "dur": INTRO_S, "image": first["image"],
                 "crop": first.get("crop", 0)})
    for si, st in enumerate(bb["stories"]):
        c0 = st["cards"][0]
        segs.append({"kind": "title", "slot": f"title{si + 1}", "dur": TITLE_S, "image": c0["image"],
                     "crop": c0.get("crop", 0), "n": si + 1, "of": len(bb["stories"]), "story": st})
        for ci, c in enumerate(st["cards"]):
            segs.append({"kind": "card", "slot": f"card{si + 1}_{ci + 1}",
                         "dur": min(5.5, max(3.4, 1.8 + 0.32 * len(c["text"].split()))),
                         "image": c["image"], "crop": c.get("crop", 0), "card": c, "n": si + 1})
    last = bb["stories"][0]["cards"][-1]
    segs.append({"kind": "poll", "slot": "poll", "dur": POLL_S, "image": last["image"], "crop": last.get("crop", 0)})
    for s in segs:
        if s["slot"] in voice:                       # the line plus a breath; never shorter than the visuals need
            s["dur"] = max(1.6 if s["kind"] in ("hook", "intro") else 2.4, voice[s["slot"]] + 0.45)
            s["voice"] = WORK / "bb_voice" / f"{s['slot']}.wav"
    if voice and "poll" in voice:
        segs[-1]["dur"] = max(POLL_S, voice["poll"] + 1.5)
    total = sum(s["dur"] for s in segs)
    if total < MIN_TOTAL:
        cards = [s for s in segs if s["kind"] == "card"]
        extra = (MIN_TOTAL - total) / len(cards)
        for s in cards:
            s["dur"] += extra
    t = 0
    for s in segs:
        s["start"] = t
        t += s["dur"]
    return segs, t


def main():
    bb = load(WORK / "bb.json")
    segs, total = timeline(bb)
    for s in segs:                                   # text layers, built once
        if s["kind"] == "card":
            c = s["card"]
            s["words"], s["th"] = word_layers(c["text"], c.get("names") or s.get("names", []) or [])
            s["plates"] = plates_for(c.get("names") or [], c.get("mood"))
            s["mood"] = MOOD.get(c.get("mood"), RED)
        elif s["kind"] == "title":
            st = s["story"]
            s["words"], s["th"] = word_layers(st["headline"].upper(), st.get("names", []), size=118, color=WHITE)
            s["plates"] = plates_for(st.get("names", []), "fight")
            s["badge"] = pill(f"KHABAR {s['n']}/{s['of']}", 62, YELLOW, (0, 0, 0), pad=(40, 16))
    mask = rounded_mask(PW, PH, 34)
    border = Image.new("RGBA", (PW + 12, PH + 12), (0, 0, 0, 0))
    ImageDraw.Draw(border).rounded_rectangle([0, 0, PW + 11, PH + 11], 40, fill=(255, 255, 255, 235))
    top_pill = pill("BIGG BOSS 20  NEWS", 50, RED)
    date = pill(datetime.date.today().strftime("%d %b").upper(), 40, (0, 0, 0, 170), YELLOW, pad=(24, 12))
    brand = font(30)
    intro_w, _ = word_layers("AAJ KI 3 BADI KHABREIN", [], size=128, color=YELLOW)
    poll_q, poll_h = word_layers(bb["poll"]["question"], [], size=84)
    opt_a = pill("A  " + bb["poll"]["a"].upper(), 66, RED, pad=(40, 22))
    opt_b = pill("B  " + bb["poll"]["b"].upper(), 66, BLUE, pad=(40, 22))
    cta = pill("COMMENT KARO: A YA B?", 48, YELLOW, (0, 0, 0))

    proc = subprocess.Popen(["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
                             "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "medium", "-crf", "20",
                             "-pix_fmt", "yuv420p", str(WORK / "bb_video.mp4")], stdin=subprocess.PIPE)
    rnd = random.Random(7)
    whooshes, prev_img = [], None
    for s in segs:                                   # a whoosh wherever a new picture slides in
        if s["kind"] in ("card", "title") and (s["image"], s["crop"]) != prev_img:
            whooshes.append(s["start"])
            s["slide"] = True
        prev_img = (s["image"], s["crop"])
    k_img = 0
    for fi in range(int(total * FPS)):
        t = fi / FPS
        s = next(x for x in reversed(segs) if x["start"] <= t)
        lt = t - s["start"]
        bg, big = picture(s["image"], s["crop"])
        frame = bg.copy()
        k_img = segs.index(s)
        slide = int((1 - ease_out(lt / 0.32)) * (W - PX)) if s.get("slide") else 0
        ph = panel_image(big, lt, s["dur"], k_img).convert("RGBA")
        frame.alpha_composite(border, (PX - 6 + slide, PY - 6))
        frame.paste(ph, (PX + slide, PY), mask)
        frame.alpha_composite(top_pill, ((W - top_pill.width - date.width - 16) // 2, 110))
        frame.alpha_composite(date, ((W + top_pill.width - date.width + 16) // 2, 116))
        d = ImageDraw.Draw(frame)

        def pop_words(words, top, delay=0.25, step=0.07):
            for im, x, y, wi in words:
                p = ease_out((lt - delay - step * wi) / 0.18)
                if p <= 0:
                    continue
                w2 = im if p >= 1 else im.resize((max(1, int(im.width * (0.7 + 0.3 * p))),
                                                  max(1, int(im.height * (0.7 + 0.3 * p)))))
                frame.alpha_composite(w2, (x + (im.width - w2.width) // 2, top + y + (im.height - w2.height) // 2))

        def box(h, y, edge=None, alpha=175):
            b = Image.new("RGBA", (PW, h), (0, 0, 0, 0))
            ImageDraw.Draw(b).rounded_rectangle([0, 0, PW - 1, h - 1], 30, fill=(0, 0, 0, alpha))
            if edge:
                ImageDraw.Draw(b).rectangle([0, 0, 10, h - 1], fill=edge)
            frame.alpha_composite(b, (PX, y))

        if s["kind"] == "hook":
            p = ease_out(lt / 0.25)
            shake = (1 - min(lt / 0.9, 1)) * 14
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
            if lt < 0.12:
                frame.alpha_composite(Image.new("RGBA", (W, H), (255, 255, 255, int(160 * (1 - lt / 0.12)))))
        elif s["kind"] == "intro":
            frame.alpha_composite(Image.new("RGBA", (W, H), (0, 0, 0, 90)))
            pop_words(intro_w, 1340, delay=0.05, step=0.09)
        elif s["kind"] == "title":
            p = ease_out((lt - 0.05) / 0.3)
            b = s["badge"]
            frame.alpha_composite(b, ((W - b.width) // 2 + int((1 - p) * -W), 1230))
            box(s["th"] + 50, 1340)
            pop_words(s["words"], 1365, delay=0.2, step=0.08)
            for j, (im, x) in enumerate(s["plates"]):
                q = ease_out((lt - 0.5 - 0.08 * j) / 0.3)
                if q > 0:
                    frame.alpha_composite(im, (x, PY + PH - im.height // 2 + int((1 - q) * 60)))
        elif s["kind"] == "card":
            for j, (im, x) in enumerate(s["plates"]):
                q = ease_out((lt - 0.18 - 0.08 * j) / 0.3)
                if q > 0:
                    frame.alpha_composite(im, (x, PY + PH - im.height // 2 + int((1 - q) * 60)))
            box_h = s["th"] + 60
            by = (TEXT_ZONE[0] + TEXT_ZONE[1]) // 2 - box_h // 2
            box(box_h, by, edge=s["mood"])
            pop_words(s["words"], by + 30)
            cnt = pill(f"KHABAR {s['n']}", 34, (0, 0, 0, 180), YELLOW, pad=(20, 10))
            frame.alpha_composite(cnt, (PX + PW - cnt.width - 20, PY + 20))
        else:                                        # poll
            frame.alpha_composite(Image.new("RGBA", (W, H), (0, 0, 0, 120)))
            box(poll_h + 60, 1190, alpha=200)
            pop_words(poll_q, 1220, delay=0.0, step=0.05)
            for j, opt in enumerate((opt_a, opt_b)):
                q = ease_out((lt - 0.4 - 0.15 * j) / 0.3)
                if q > 0:
                    x = (W - opt.width) // 2 + int((1 - q) * (-W if j == 0 else W))
                    frame.alpha_composite(opt, (x, 1190 + poll_h + 90 + j * (opt.height + 26)))
            pulse = 1 + 0.06 * math.sin(lt * 9)
            c2 = cta.resize((int(cta.width * pulse), int(cta.height * pulse)))
            frame.alpha_composite(c2, ((W - c2.width) // 2, 1730))

        d = ImageDraw.Draw(frame)
        d.text((W / 2 - brand.getlength("PLAYRIGHT VAULT") / 2, 1835), "PLAYRIGHT VAULT", font=brand,
               fill=(255, 255, 255, 200))
        d.rectangle([0, H - 14, int(W * t / total), H], fill=YELLOW)
        proc.stdin.write(frame.convert("RGB").tobytes())
    proc.stdin.close()
    proc.wait()

    # audio: music bed (looped) + hit on the hook + whoosh on every new picture
    music = ASSETS / "music" / "music-tension-22s.mp3"
    inputs = ["-stream_loop", "-1", "-i", str(music), "-i", str(ASSETS / "sfx" / "impact-soft-1.wav")]
    voiced = [s for s in segs if s.get("voice")]
    music_vol = 0.16 if voiced else 0.55             # music sits under the owner's voice
    mix = [f"[0:a]volume={music_vol},atrim=0:{total:.2f}[m]", "[1:a]volume=0.9[h]"]
    labels = ["[m]", "[h]"]
    n_in = 2
    for i, st in enumerate(whooshes):
        inputs += ["-i", str(ASSETS / "sfx" / "send-whoosh-up.wav")]
        mix.append(f"[{n_in}:a]volume={0.35 if voiced else 0.55},adelay={int(st * 1000)}|{int(st * 1000)}[w{i}]")
        labels.append(f"[w{i}]")
        n_in += 1
    for i, s in enumerate(voiced):
        d = int((s["start"] + 0.15) * 1000)
        inputs += ["-i", str(s["voice"])]
        mix.append(f"[{n_in}:a]aresample=48000,volume=1.0,adelay={d}|{d}[v{i}]")
        labels.append(f"[v{i}]")
        n_in += 1
    graph = ";".join(mix) + ";" + "".join(labels) + \
        f"amix=inputs={len(labels)}:normalize=0,afade=t=out:st={total - 0.8:.2f}:d=0.8[a]"
    subprocess.run(["ffmpeg", "-y", "-v", "error", *inputs, "-filter_complex", graph, "-map", "[a]",
                    "-t", f"{total:.2f}", "-ar", "48000", str(WORK / "bb_mix.wav")], check=True)
    meas = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(WORK / "bb_mix.wav"), "-af",
                           "loudnorm=I=-14:TP=-1.5:LRA=11:print_format=json", "-f", "null", "-"],
                          capture_output=True, text=True).stderr
    m = json.loads(meas[meas.rindex("{"):meas.rindex("}") + 1])
    ln = ("loudnorm=I=-14:TP=-1.5:LRA=11:measured_I={input_i}:measured_TP={input_tp}:measured_LRA={input_lra}:"
          "measured_thresh={input_thresh}:offset={target_offset}:linear=true").format(**m)
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(WORK / "bb_video.mp4"), "-i", str(WORK / "bb_mix.wav"),
                    "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-af", ln, "-c:a", "aac", "-b:a", "160k",
                    "-ar", "48000", "-shortest", "-movflags", "+faststart", str(WORK / "short.mp4")], check=True)
    print(f"rendered work/short.mp4: {total:.1f} s, {len(bb['stories'])} stories, "
          f"{sum(len(st['cards']) for st in bb['stories'])} cards", flush=True)


if __name__ == "__main__":
    main()
