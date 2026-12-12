"""Long video, last PC step: assemble the 1080p video from the owner's voice lines and the official footage.

    PLAYRIGHT_WORK=<video folder> python scripts/long_render.py [--preview SECONDS] [--placeholder-voice]
Needs WORK/script.json + sources.json (long_research/long_script), WORK/voice/<line id>.wav (the unzipped
voice_lines.zip from the Colab notebook), WORK/footage/<id>.mp4 (local/long_footage.py), WORK/transcripts/.
Writes WORK/render/final.mp4, chapters.txt (paste into the description) and captions.srt (YouTube captions).

The look (owner: official clips + commentary, 2026-12-12):
  - every voice line plays over official footage cut into 1-3.6 s shots (scene cuts detected once and cached;
    the first 2 s and last 7 s of each upload - logos, release-date cards - are never used)
  - a line that QUOTES trailer dialogue is followed by that real moment, with its own sound at full volume
  - each chapter opens with a title card (blurred frame, big title, whoosh); a small chapter label sits top-left
  - the trailer sound stays quietly under the voice; the whole mix is normalised to -14 LUFS (two passes)
  - a 12 s end slate leaves room for YouTube end-screen elements
All segment lengths are whole frames, so picture and sound cannot drift apart over 10 minutes.
"""
import argparse
import difflib
import json
import re
import shutil
import subprocess

import numpy as np
import soundfile as sf
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from audio_clean import debreath
from common import ROOT, WORK, load, save

W, H, FPS, SR = 1920, 1080, 30, 48000
ASSETS = ROOT / "assets"
FONT = str(ASSETS / "fonts" / "Anton-Regular.ttf")
YELLOW = (255, 212, 0)
SHOT_MIN, SHOT_MAX = 1.0, 3.6
HEAD_SKIP, TAIL_SKIP = 2.0, 7.0
GAP, CHAPTER_GAP = 0.22, 0.55
BED = 0.10                                   # trailer sound under the voice
CARD_S, END_S = 2.2, 12.0
WPM = 142


def ff(*args):
    subprocess.run(["ffmpeg", "-y", "-v", "error", *map(str, args)], check=True)


def duration(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                       capture_output=True, text=True)
    return float(r.stdout.strip() or 0)


def frames(seconds):
    return max(1, round(seconds * FPS))


# ---------------------------------------------------------------- footage: shots per upload
class Footage:
    def __init__(self, folder, cache):
        self.files = {p.stem: p for p in folder.glob("*.mp4")}
        self.shots, self.cursor = {}, {}
        cache.mkdir(exist_ok=True)
        for fid, p in self.files.items():
            self.shots[fid] = self._shots(p, cache / f"{fid}.json")
            self.cursor[fid] = 0
        self.files = {k: v for k, v in self.files.items() if self.shots[k]}

    @staticmethod
    def _shots(path, cache):
        if cache.exists():
            return load(cache)
        r = subprocess.run(["ffmpeg", "-v", "info", "-i", str(path), "-vf",
                            "scale=320:-2,select='gt(scene,0.32)',showinfo", "-an", "-f", "null", "-"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        cuts = sorted(float(t) for t in re.findall(r"pts_time:([0-9.]+)", r.stderr))
        dur = duration(path)
        pts = [0.0] + cuts + [dur]
        shots = []
        for a, b in zip(pts, pts[1:]):
            a, b = max(a + 0.08, HEAD_SKIP), min(b - 0.08, dur - TAIL_SKIP)
            while b - a >= SHOT_MIN:
                piece = min(b - a, SHOT_MAX if b - a - SHOT_MAX >= SHOT_MIN else b - a)
                shots.append([round(a, 3), round(a + piece, 3)])
                a += piece
        save(cache, shots)
        return shots

    def take(self, fid, need):
        """Consecutive shots from one upload covering `need` seconds -> [(fid, start, seconds)]."""
        out, shots = [], self.shots[fid]
        while need > 0.02:
            a, b = shots[self.cursor[fid] % len(shots)]
            self.cursor[fid] += 1
            length = b - a
            if length >= need:
                d = need
            elif need - length < SHOT_MIN and need - SHOT_MIN >= SHOT_MIN:
                d = need - SHOT_MIN                   # leave a proper shot for the rest, not a flash
            else:
                d = length
            out.append((fid, a, d))
            need -= d
        return out


# ---------------------------------------------------------------- pictures
def font(size):
    return ImageFont.truetype(FONT, size)


def wrap(text, f, max_w):
    rows, row = [], ""
    for w in text.split():
        t = (row + " " + w).strip()
        if f.getlength(t) > max_w and row:
            rows.append(row)
            row = w
        else:
            row = t
    return rows + [row]


def frame_jpg(path, t, out):
    ff("-ss", f"{t:.2f}", "-i", path, "-frames:v", "1", "-q:v", "3", out)
    return out


def card_png(bg_jpg, title, number, out):
    img = Image.open(bg_jpg).convert("RGB").resize((W, H)).filter(ImageFilter.GaussianBlur(16))
    img = Image.blend(img, Image.new("RGB", (W, H), (0, 0, 0)), 0.55)
    d = ImageDraw.Draw(img)
    f_small, f_big = font(54), font(124)
    if number:
        tag = f"CHAPTER {number}"
        d.text(((W - f_small.getlength(tag)) / 2, 330), tag, font=f_small, fill=YELLOW)
    rows = wrap(title.upper(), f_big, 1500)
    y = 420
    for r in rows:
        d.text(((W - f_big.getlength(r)) / 2, y), r, font=f_big, fill=(255, 255, 255), stroke_width=5,
               stroke_fill=(0, 0, 0))
        y += 140
    img.save(out)
    return out


def label_png(text, out):
    f = font(40)
    tw = int(f.getlength(text.upper()))
    img = Image.new("RGBA", (tw + 56, 76), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, tw + 55, 75], radius=16, fill=(0, 0, 0, 150))
    d.rectangle([0, 0, 8, 75], fill=YELLOW + (255,))
    d.text((30, 10), text.upper(), font=f, fill=(255, 255, 255))
    img.save(out)
    return out


# ---------------------------------------------------------------- trailer moments quoted by the script
def norm(t):
    return re.sub(r"[^a-z0-9 ]+", "", t.lower()).strip()


def find_moment(say, transcripts, have):
    for q in re.findall(r"[\"“]([^\"”]{6,})[\"”]", say):
        best = (0, None)
        for fid, tr in transcripts.items():
            if fid not in have:
                continue
            for s in tr["segments"]:
                a, b = norm(q), norm(s["text"])
                score = 1.0 if a and (a in b or b in a and len(b) > 8) else difflib.SequenceMatcher(None, a, b).ratio()
                if score > best[0]:
                    best = (score, (fid, s["start"], s["end"]))
        if best[0] >= 0.72:
            fid, a, b = best[1]
            return fid, max(0.0, a - 0.15), min(b + 0.35, a + 6.0)
    return None


# ---------------------------------------------------------------- audio helpers
def read_audio(path, start=None, seconds=None):
    args = ["ffmpeg", "-v", "error"]
    if start is not None:
        args += ["-ss", f"{start:.3f}", "-t", f"{seconds:.3f}"]
    args += ["-i", str(path), "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"]
    raw = subprocess.run(args, capture_output=True).stdout
    return np.frombuffer(raw, dtype=np.float32).copy()


def place(buf, audio, at_s, gain=1.0, fade_s=0.015):
    if not len(audio):
        return
    a = audio * gain
    f = min(len(a) // 2, int(fade_s * SR))
    if f:
        a[:f] *= np.linspace(0, 1, f)
        a[-f:] *= np.linspace(1, 0, f)
    i = int(round(at_s * SR))
    j = min(len(buf), i + len(a))
    buf[i:j] += a[:j - i]


def loudnorm(src, dst, target=-14.0):
    r = subprocess.run(["ffmpeg", "-v", "info", "-i", str(src), "-af",
                        f"loudnorm=I={target}:TP=-1.5:LRA=11:print_format=json", "-f", "null", "-"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    m = json.loads(r.stderr[r.stderr.rindex("{"):r.stderr.rindex("}") + 1])
    ff("-i", src, "-af", f"loudnorm=I={target}:TP=-1.5:LRA=11:measured_I={m['input_i']}:measured_TP={m['input_tp']}:"
       f"measured_LRA={m['input_lra']}:measured_thresh={m['input_thresh']}:offset={m['target_offset']}:linear=true",
       "-ar", SR, dst)


def srt_time(t):
    h, rem = divmod(t, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h):02d}:{int(m):02d}:{int(s):02d},{int(round((s % 1) * 1000)):03d}"


def stamp(t):
    m, s = divmod(int(t), 60)
    return f"{m}:{s:02d}"


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--preview", type=float, help="render only about this many seconds (quick check)")
    ap.add_argument("--placeholder-voice", action="store_true",
                    help="silence of the estimated length where a voice line is missing (test the picture early)")
    a = ap.parse_args()
    script, pack = load(WORK / "script.json"), load(WORK / "sources.json")
    by_n = {s["n"]: s for s in pack["sources"]}
    out_dir = WORK / "render"
    tmp = out_dir / "tmp"
    shutil.rmtree(tmp, ignore_errors=True)
    tmp.mkdir(parents=True)
    foot = Footage(WORK / "footage", WORK / "scenes")
    if not foot.files:
        raise SystemExit("no footage - run local/long_footage.py first")
    by_views = sorted(foot.files, key=lambda f: -max([s.get("views", 0) for s in pack["sources"]
                                                      if s.get("id") == f] or [0]))
    transcripts = {p.stem: load(p) for p in (WORK / "transcripts").glob("*.json")}
    voice_dir, v48 = WORK / "voice", tmp / "v48"
    v48.mkdir()

    # 1) timeline: whole frames everywhere
    segs, voices, cues, chapters, t = [], [], [], [], 0.0
    rr, used_moments = 0, set()
    for ci, ch in enumerate(script["chapters"]):
        label = label_png(ch["title"], tmp / f"label_{ci}.png") if ch["title"] else None
        if ch["title"]:
            fid = by_views[0]
            a0 = foot.shots[fid][(ci * 7) % len(foot.shots[fid])][0]
            bg = frame_jpg(foot.files[fid], a0 + 0.3, tmp / f"card_{ci}.jpg")
            number = sum(1 for c in script["chapters"][:ci + 1] if c["title"])
            card = card_png(bg, ch["title"], number, tmp / f"card_{ci}.png")
            nf = frames(CARD_S)
            chapters.append((t, ch["title"]))
            segs.append({"kind": "card", "png": card, "nf": nf, "t": t})
            t += nf / FPS
        last_fid = None
        for li, ln in enumerate(ch["lines"]):
            lid = f"c{ci:02d}_l{li:02d}"
            wav = voice_dir / f"{lid}.wav"
            if wav.exists():
                ff("-i", wav, "-ac", 1, "-ar", SR, v48 / f"{lid}.wav")
                audio, _ = sf.read(v48 / f"{lid}.wav", dtype="float32")
                audio = debreath(audio, SR)
            elif a.placeholder_voice:
                audio = np.zeros(int(len(ln["say"].split()) / (WPM / 60) * SR), np.float32)
            else:
                raise SystemExit(f"missing voice line {wav.name} - unzip voice_lines.zip into {voice_dir}")
            gap = CHAPTER_GAP if li == len(ch["lines"]) - 1 else GAP
            nf = frames(len(audio) / SR + gap)
            voices.append((t, audio))
            cues.append((t, t + len(audio) / SR, ln["say"]))
            show = by_n.get(ln.get("show") or -1, {}).get("id")
            fid = show if show in foot.files else (last_fid or by_views[rr % len(by_views)])
            if not (show in foot.files) and not last_fid:
                rr += 1
            last_fid = fid
            cum, placed = 0.0, 0
            for f_id, s0, d in foot.take(fid, nf / FPS):
                f0, cum = round(cum * FPS), cum + d
                k = min(nf, round(cum * FPS)) - f0    # cumulative rounding: the pieces add up exactly
                if k <= 0:
                    continue
                segs.append({"kind": "shot", "fid": f_id, "start": s0, "nf": k, "t": t + f0 / FPS,
                             "label": label, "audio": BED})
                placed = f0 + k
            if placed < nf:                            # rounding leftovers go on the last shot
                segs[-1]["nf"] += nf - placed
            t += nf / FPS
            moment = find_moment(ln["say"], transcripts, foot.files)
            if moment and moment in used_moments:
                moment = None
            if moment:                                 # the real line, with its own sound
                used_moments.add(moment)
                f_id, m0, m1 = moment
                nfm = frames(m1 - m0)
                segs.append({"kind": "shot", "fid": f_id, "start": m0, "nf": nfm, "t": t, "label": label,
                             "audio": 1.0})
                t += nfm / FPS
                print(f"  trailer moment after {lid}: {f_id} {m0:.1f}-{m1:.1f}s", flush=True)
            if a.preview and t >= a.preview:
                break
        if a.preview and t >= a.preview:
            break
    # end slate
    fid = by_views[0]
    end_bg = frame_jpg(foot.files[fid], foot.shots[fid][len(foot.shots[fid]) // 2][0], tmp / "end.jpg")
    end_png = card_png(end_bg, "Thanks for watching", None, tmp / "end.png")
    segs.append({"kind": "card", "png": end_png, "nf": frames(END_S), "t": t, "end": True})
    t += frames(END_S) / FPS
    total = t
    print(f"timeline: {len(segs)} segments, {stamp(total)} long", flush=True)

    # 2) picture: one small file per segment, then a lossless concat
    lst = []
    for k, s in enumerate(segs):
        out = tmp / f"seg_{k:04d}.mp4"
        enc = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-g", "60", "-pix_fmt", "yuv420p",
               "-frames:v", s["nf"], "-an", out]
        if s["kind"] == "card":
            ff("-loop", 1, "-framerate", FPS, "-i", s["png"], "-vf", f"scale={W}:{H},fps={FPS}", *enc)
        else:
            vf = (f"scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:black,"
                  f"setsar=1,fps={FPS}")
            inputs = ["-ss", f"{s['start']:.3f}", "-i", foot.files[s["fid"]]]
            if s.get("label"):
                ff(*inputs, "-i", s["label"], "-filter_complex", f"[0:v]{vf}[b];[b][1:v]overlay=48:40[v]",
                   "-map", "[v]", *enc)
            else:
                ff(*inputs, "-vf", vf, *enc)
        lst.append(f"file '{out.as_posix()}'")
        if k % 25 == 0:
            print(f"  picture {k}/{len(segs)}", flush=True)
    (tmp / "list.txt").write_text("\n".join(lst), encoding="utf-8")
    ff("-f", "concat", "-safe", 0, "-i", tmp / "list.txt", "-c", "copy", tmp / "video.mp4")

    # 3) sound: voice + quiet trailer bed + full-volume moments + whooshes, then -14 LUFS
    buf = np.zeros(int(total * SR) + SR, np.float32)
    for at, audio in voices:
        place(buf, audio, at)
    whoosh = read_audio(ASSETS / "sfx" / "send-whoosh-up.wav")
    for s in segs:
        if s["kind"] == "shot":
            place(buf, read_audio(foot.files[s["fid"]], s["start"], s["nf"] / FPS), s["t"], s["audio"])
        elif s.get("end"):
            music = read_audio(ASSETS / "music" / "music-tension-soft.mp3")[:int(END_S * SR)]
            if len(music):
                music *= np.linspace(1, 0, len(music)) ** 0.5
                place(buf, music, s["t"], 0.35)
        else:
            place(buf, whoosh, s["t"], 0.6)
    peak = float(np.max(np.abs(buf)) or 1)
    sf.write(tmp / "mix.wav", buf / max(1.0, peak), SR, subtype="FLOAT")
    loudnorm(tmp / "mix.wav", tmp / "mix_norm.wav")
    final = out_dir / ("preview.mp4" if a.preview else "final.mp4")
    ff("-i", tmp / "video.mp4", "-i", tmp / "mix_norm.wav", "-map", "0:v", "-map", "1:a", "-c:v", "copy",
       "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", "-shortest", final)

    # 4) chapters for the description, captions for YouTube
    lines = ["0:00 Intro"] + [f"{stamp(c[0])} {c[1]}" for c in chapters if c[0] >= 10]
    (out_dir / "chapters.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    srt = []
    for k, (a0, a1, text) in enumerate(cues, 1):
        srt += [str(k), f"{srt_time(a0)} --> {srt_time(a1)}", text, ""]
    (out_dir / "captions.srt").write_text("\n".join(srt), encoding="utf-8")
    shutil.rmtree(tmp, ignore_errors=True)
    print(f"DONE: {final} ({stamp(total)}); chapters.txt and captions.srt next to it", flush=True)


if __name__ == "__main__":
    main()
