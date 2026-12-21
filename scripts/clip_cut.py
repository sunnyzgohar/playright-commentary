"""PC step 2 - download one picked official clip, subtitle it, and cut its best 18-40 s moment.

  1. download up to 1080p WITH sound (the dialogue is the point; claims are expected and accepted)
  2. Groq Whisper: English clips are transcribed, Hindi clips (Bigg Boss) are translated straight into English.
     Segments that look like music hallucinations (high no_speech_prob / very low confidence) are dropped.
  3. the moment = the window of whole sentences (so it never cuts someone off) with the most speech and motion
Writes into work/: moment.mp4 (1080 wide, sound), subs.json (times relative to the moment), source.json.

    python scripts/clip_cut.py PICK_JSON     (one entry of work/picks.json, as a file)
Needs GROQ_API_KEY in the environment, yt-dlp + node + ffmpeg on PATH.
"""
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORK = ROOT / "work"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124 Safari/537.36"
MIN_LEN, MAX_LEN, EDGE = 18.0, 40.0, 1.5
FPS = 10


def run(cmd, **kw):
    r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", **kw)
    if r.returncode:
        # show the tool's own error (yt-dlp/ffmpeg) - without it a failure says nothing; never echo the proxy login
        err = re.sub(r"https?://[^@\s/]+@", "http://***@", (r.stderr or "").strip())
        print(f"  {Path(cmd[2] if cmd[:2] == [sys.executable, '-m'] else cmd[0]).name} failed: {err[-600:]}", flush=True)
        raise subprocess.CalledProcessError(r.returncode, "command (see the error above)")
    return r


def proxy_args():
    """YouTube refuses downloads from cloud machines (GitHub, the VPS: 'not a bot'), so the GitHub refill goes
    through a residential proxy (owner's choice 2026-12-21, DataImpulse). Secret YTDLP_PROXY = http://user:pass@host:port.
    Paid per GB, so with a proxy only the audio and the chosen moment are downloaded, never whole trailers."""
    global _STICKY
    p = os.environ.get("YTDLP_PROXY", "").strip()
    if not p:
        return []
    host, _, port = p.rpartition(":")
    # US home addresses only (owner's DataImpulse login + "__cr.us"): the mixed pool gave many addresses YouTube
    # had already flagged (2026-12-21: 0 of 6 downloads); a US test landed on a Cox home line
    country = os.environ.get("YTDLP_PROXY_COUNTRY", "us").strip()
    if country and "__cr." not in host and "@" in host:
        cred, _, gw = host.rpartition("@")
        scheme, _, user_pass = cred.rpartition("//")
        user, _, pw = user_pass.partition(":")
        host = f"{scheme}//{user}__cr.{country}:{pw}@{gw}"
    if port == "823":
        # DataImpulse's rotating gateway changes address on every request, but YouTube's download links only work
        # from the address that asked for them: pin one sticky address (ports 10000+); new_address() picks another
        if _STICKY is None:
            import random
            _STICKY = random.randint(10000, 19999)
        port = str(_STICKY)
    return ["--proxy", f"{host}:{port}"]


_STICKY = None


def new_address():
    """Next attempt from a different home address (the old one may be flagged by YouTube)."""
    global _STICKY
    _STICKY = None


def ytdlp_retry(cmd, timeout):
    """Run one yt-dlp command; behind the proxy, retry from up to 3 fresh addresses when YouTube refuses one
    ('not a bot', 403). A refused attempt costs almost no data - it fails before the video arrives."""
    tries = 4 if os.environ.get("YTDLP_PROXY") else 1
    for attempt in range(tries):
        try:
            return run([*cmd[:cmd.index("--proxy")], *proxy_args(), *cmd[cmd.index("--proxy") + 2:]]
                       if "--proxy" in cmd else cmd, timeout=timeout)
        except subprocess.CalledProcessError:
            if attempt == tries - 1:
                raise
            new_address()
            print(f"  trying again from another address ({attempt + 2}/{tries})", flush=True)


def download(src):
    out = WORK / "source.mp4"
    for f in WORK.glob("source.*"):
        if f.suffix != ".json":
            f.unlink()
    cmd = [sys.executable, "-m", "yt_dlp", "--js-runtimes", "node", "--remote-components", "ejs:github",
           "--socket-timeout", "30", "--retries", "5", "--fragment-retries", "5", *proxy_args(),
           "-f", "bv*[height<=1080]+ba/b[height<=1080]", "--merge-output-format", "mp4", "--no-playlist",
           "-o", str(out), src["url"]]
    ytdlp_retry(cmd, timeout=900)
    return out


def groq_audio(path, translate):
    """Multipart POST to Groq's Whisper endpoint (urllib only, no extra packages)."""
    key = os.environ.get("GROQ_API_KEY", "").lstrip("﻿").strip()
    if not key:
        raise SystemExit("GROQ_API_KEY is not set")
    url = "https://api.groq.com/openai/v1/audio/" + ("translations" if translate else "transcriptions")
    fields = [("model", "whisper-large-v3" if translate else "whisper-large-v3-turbo"),
              ("response_format", "verbose_json"), ("temperature", "0")]
    if not translate:
        # per-word times: segment boundaries alone stretch over music (a 7-word line was given 19 s in testing)
        fields += [("language", "en"), ("timestamp_granularities[]", "word"),
                   ("timestamp_granularities[]", "segment")]
    b = uuid.uuid4().hex
    body = b""
    for k, v in fields:
        body += f"--{b}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode()
    body += (f"--{b}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"audio.mp3\"\r\n"
             "Content-Type: audio/mpeg\r\n\r\n").encode() + Path(path).read_bytes() + f"\r\n--{b}--\r\n".encode()
    for attempt in range(4):
        req = urllib.request.Request(url, data=body, headers={"Authorization": "Bearer " + key, "User-Agent": UA,
                                                              "Content-Type": f"multipart/form-data; boundary={b}"})
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            print(f"  whisper HTTP {e.code}: {e.read().decode(errors='replace')[:200]}", flush=True)
            if e.code not in (429, 500, 502, 503) or attempt == 3:
                raise
            time.sleep(30 if e.code == 429 else 5)


def speech(media, lang, kbps=48):
    mp3 = WORK / "audio.mp3"          # Groq's free tier takes files up to 25 MB: 66 min at 32 kbps is ~16 MB
    run(["ffmpeg", "-y", "-v", "error", "-i", str(media), "-vn", "-ac", "1", "-ar", "16000", "-b:a", f"{kbps}k",
         str(mp3)])
    res = groq_audio(mp3, translate=(lang != "en"))
    words = [w for w in res.get("words") or [] if w.get("word", "").strip()]
    segs = []
    for s in res.get("segments", []):
        text = re.sub(r"\s+", " ", s.get("text", "")).strip()
        if not text or s.get("no_speech_prob", 0) > 0.6 or s.get("avg_logprob", 0) < -1.2:
            continue
        if re.fullmatch(r"(?i)(thank you\.?|thanks for watching\.?|you|\.+|music|\[music\])", text):
            continue                                  # classic Whisper hallucinations on music beds
        seg = {"start": round(s["start"], 2), "end": round(s["end"], 2), "text": text}
        ws = [w for w in words if s["start"] - 0.05 <= w["start"] < s["end"] + 0.05]
        if ws:
            # tighten to the words actually spoken; a single word never "lasts" more than 1.2 s
            seg["words"] = [{"w": w["word"].strip(), "start": round(w["start"], 2),
                             "end": round(min(w["end"], w["start"] + 1.2), 2)} for w in ws]
            seg["start"], seg["end"] = seg["words"][0]["start"], seg["words"][-1]["end"]
        segs.append(seg)
    return segs


def talk_time(segs):
    return sum(sum(w["end"] - w["start"] for w in s["words"]) if s.get("words") else s["end"] - s["start"]
               for s in segs)


def sub_lines(segs, a, b, max_words=7):
    """Subtitles relative to the moment: from word times in chunks of <= max_words (ending at punctuation where
    possible), or whole segments when the transcript has no word times (translated Hindi)."""
    filler = re.compile(r"(?i)^(uh+|um+|hmm+|mm+|ah+|oh+|er+)[,.!?]*$")
    inside = [s for s in segs if s["end"] > a and s["start"] < b]
    out = []
    if inside and all(s.get("words") for s in inside):
        words = [w for s in inside for w in s["words"] if a - 0.1 <= w["start"] < b and not filler.match(w["w"])]
        cur = []
        for k, w in enumerate(words):
            cur.append(w)
            gap = words[k + 1]["start"] - w["end"] if k + 1 < len(words) else 9
            # break at sentence ends, after max_words, or at a pause - never leave a 1-2 word scrap behind
            if (w["w"][-1:] in ".!?" and len(cur) >= 2) or len(cur) >= max_words or gap > 0.7:
                out.append(cur)
                cur = []
        if cur:
            out.append(cur)
        merged = []
        for c in out:
            if merged and len(c) <= 2 and len(merged[-1]) + len(c) <= max_words + 3 and \
                    c[0]["start"] - merged[-1][-1]["end"] < 0.7:
                merged[-1] = merged[-1] + c
            else:
                merged.append(c)
        out = [{"start": c[0]["start"], "end": c[-1]["end"], "text": " ".join(x["w"] for x in c)} for c in merged]
    else:
        # no word times (translated speech): split each line into ~max_words chunks, timed by share of letters
        out = []
        for s in inside:
            parts = []
            for sentence in re.split(r"(?<=[.!?])\s+", s["text"]):     # sentences first, then balanced chunks
                ws = sentence.split()
                if not ws:
                    continue
                n = max(1, -(-len(ws) // (max_words + 1)))
                size = -(-len(ws) // n)
                parts += [" ".join(ws[k:k + size]) for k in range(0, len(ws), size)]
            parts = parts or [s["text"]]
            weight = sum(len(p) + 3 for p in parts)
            t = s["start"]
            for p in parts:
                d = (s["end"] - s["start"]) * (len(p) + 3) / weight
                out.append({"start": t, "end": t + d, "text": p})
                t += d
    length = b - a
    res = []
    for i, o in enumerate(out):
        st = max(0.0, o["start"] - a)
        en = min(length, o["end"] - a + 0.3)                     # hold each line a moment longer...
        if i + 1 < len(out):
            en = min(en, out[i + 1]["start"] - a)                 # ...but never over the next line
        if en > st:
            res.append({"start": round(st, 2), "end": round(en, 2), "text": o["text"]})
    return res


def motion(video):
    r = subprocess.run(["ffmpeg", "-hide_banner", "-i", str(video), "-an", "-vf",
                        f"fps={FPS},scale=160:-2,tblend=all_mode=difference,signalstats,"
                        "metadata=print:key=lavfi.signalstats.YAVG", "-f", "null", "-"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    return [float(m) for m in re.findall(r"lavfi\.signalstats\.YAVG=([\d.]+)", r.stderr)]


def best_window(segs, curve, total):
    """Whole-sentence windows MIN..MAX long; score = speech share + motion (normalised)."""
    def mot(a, b):
        w = curve[int(a * FPS):int(b * FPS)]
        return sum(w) / len(w) if w else 0.0
    peak = max(curve) if curve else 1.0
    best = None
    for i, s in enumerate(segs):
        if s["start"] < EDGE:
            continue
        for j in range(i, len(segs)):
            a, b = s["start"] - 0.25, segs[j]["end"] + 0.4
            if b - a > MAX_LEN or b > total - 0.5:
                break
            if b - a < MIN_LEN:
                continue
            talk = talk_time(segs[i:j + 1]) / (b - a)
            score = 0.65 * min(talk, 1.0) + 0.35 * (mot(a, b) / peak if peak else 0)
            if best is None or score > best[0]:
                best = (score, a, b)
    if best:
        return best[1], best[2], round(best[0], 3)
    # no usable dialogue (a music-only teaser): fall back to the most active 25 s
    n = int(25 * FPS)
    i = max(range(int(EDGE * FPS), max(int(EDGE * FPS) + 1, len(curve) - n)),
            key=lambda k: sum(curve[k:k + n]), default=0)
    return i / FPS, min(total, i / FPS + 25), 0.0


def bars(video, start, length):
    """ffmpeg cropdetect over the moment; returns a 'crop=w:h:x:y,' filter, or '' when there are no real bars."""
    r = subprocess.run(["ffmpeg", "-hide_banner", "-ss", f"{start:.2f}", "-t", f"{length:.2f}", "-i", str(video),
                        "-vf", "fps=2,cropdetect=limit=24:round=2:reset=0", "-an", "-f", "null", "-"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    found = re.findall(r"crop=(\d+):(\d+):(\d+):(\d+)", r.stderr)
    dims = re.search(r"(\d{3,4})x(\d{3,4})", r.stderr[r.stderr.find("Stream"):] if "Stream" in r.stderr else "")
    if not found or not dims:
        return ""
    w, h, x, y = (int(v) for v in found[-1])          # reset=0: the last value covers the whole moment
    fw, fh = int(dims.group(1)), int(dims.group(2))
    if h >= fh * 0.95 and w >= fw * 0.95:             # no bars worth removing
        return ""
    if h < fh * 0.5 or w < fw * 0.6:                  # a dark scene fooled the detector: leave it alone
        return ""
    return f"crop={w}:{h}:{x}:{y},"


LONG = 600     # longer than this (Bigg Boss full episodes): audio first, then only the chosen section


def ytdlp(args, timeout=1800):
    return ytdlp_retry([sys.executable, "-m", "yt_dlp", "--js-runtimes", "node", "--remote-components", "ejs:github",
                        "--socket-timeout", "30", "--retries", "5", "--fragment-retries", "5", "--no-playlist",
                        *proxy_args(), *args], timeout=timeout)


PICK = """Below is the English subtitle track (translated if needed) of an official upload titled:
{title!r}

Choose the single most entertaining moment for a YouTube Short: a dramatic exchange, fight, confrontation, big
reveal or funny bit that makes sense on its own. If the title names a moment (e.g. "X hits Y"), prefer that one.
It must be ONE contiguous run of lines lasting {lo:.0f} to {hi:.0f} seconds, starting at the beginning of a line and
ending at the end of a line. Never pick ads, sponsor reads, recaps or the host's long introductions.

LINES (index, start-end seconds, text):
{lines}

Reply with JSON only: {{"first": <index>, "last": <index>, "why": "..."}}"""


STOP = {"bigg", "boss", "full", "episode", "with", "over", "from", "into", "that", "this", "their", "they", "when",
         "what", "after", "about", "never", "ending", "official", "colors", "jiohotstar"}


def regions(segs, title, budget=7000, span=150.0):
    """A 66-min transcript is ~17k tokens; Groq's free tier allows 8k a minute. So send only the parts most likely to
    hold the moment: around lines that share words with the episode title (it names the big moment), then the
    busiest stretches of talk, up to ~budget characters."""
    keys = [w for w in re.findall(r"[a-z]{4,}", title.lower()) if w not in STOP]
    hits = [s["start"] for s in segs if any(k in s["text"].lower() for k in keys)]
    total = segs[-1]["end"] if segs else 0
    starts = [max(0.0, h - span / 3) for h in hits]
    # fill with the densest windows of talk (lines per span) for episodes whose title words never come up
    dens = sorted(((sum(1 for s in segs if t <= s["start"] < t + span), t) for t in range(0, int(total), 60)),
                  reverse=True)
    starts += [float(t) for _, t in dens[:6]]
    chosen, used_chars, picked = [], 0, set()
    for st in starts:
        idx = [i for i, s in enumerate(segs) if st <= s["start"] < st + span and i not in picked]
        text = "\n".join(f"{i}. {segs[i]['text']}" for i in idx)
        if not idx or used_chars + len(text) > budget:
            continue
        chosen += idx
        picked.update(idx)
        used_chars += len(text)
    return sorted(chosen), keys


def llm_window(segs, title):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from common import chat_json
    idx, keys = regions(segs, title)
    print(f"  sending {len(idx)} of {len(segs)} lines to the moment picker (title words: {keys})", flush=True)
    lines = "\n".join(f"{i}. {segs[i]['start']:.0f}-{segs[i]['end']:.0f} {segs[i]['text']}" for i in idx)
    r = chat_json(PICK.format(title=title, lo=MIN_LEN, hi=MAX_LEN, lines=lines), temperature=0.0, max_tokens=2000,
                  effort="low")
    i, j = int(r.get("first", -1)), int(r.get("last", -1))
    if not (0 <= i <= j < len(segs)):
        return None
    # repair the length if the model missed the range: extend or trim whole lines
    while j + 1 < len(segs) and segs[j]["end"] - segs[i]["start"] < MIN_LEN:
        j += 1
    while j > i and segs[j]["end"] - segs[i]["start"] > MAX_LEN:
        j -= 1
    print(f"  picked lines {i}-{j}: {r.get('why', '')[:120]}", flush=True)
    return segs[i]["start"] - 0.25, segs[j]["end"] + 0.4


def main():
    src = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    WORK.mkdir(exist_ok=True)
    if src["duration"] > LONG or proxy_args():
        # audio only (~15 MB instead of ~1.5 GB of video), subtitles, the AI picks the moment, then download just it
        # (always so behind the paid proxy: a trailer's audio is ~2 MB and the moment ~10 MB)
        total = float(src["duration"])
        cache = WORK / f"speech_{src['id']}.json"     # a retry must not re-download and re-translate an hour
        if cache.exists():
            segs = json.loads(cache.read_text(encoding="utf-8"))
        else:
            # the lowest-bitrate audio (~25 MB for an hour) is plenty for speech recognition
            ytdlp(["-f", "ba[abr<=70]/ba", "-o", str(WORK / "episode.%(ext)s"), src["url"]])
            segs = speech(next(WORK.glob("episode.*")), src["lang"], kbps=32)
            cache.write_text(json.dumps(segs, ensure_ascii=False), encoding="utf-8")
        win = llm_window(segs, src["title"]) if segs else None
        if not win:
            raise SystemExit("no usable moment found in the episode")
        a, b = max(0.0, win[0]), min(total, win[1])
        ytdlp(["-f", "bv*[height<=1080]+ba/b[height<=1080]", "--merge-output-format", "mp4",
               "--download-sections", f"*{a:.2f}-{b:.2f}", "--force-keyframes-at-cuts",
               "-o", str(WORK / "section.mp4"), src["url"]])
        video, offset, score = WORK / "section.mp4", a, None
    else:
        video = download(src)
        total = float(run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                           str(video)]).stdout.strip())
        segs = speech(video, src["lang"])
        a, b, score = best_window(segs, motion(video), total)
        offset = 0.0
    length = round(b - a, 2)
    subs = sub_lines(segs, a, b)
    print(f"{src['title'][:50]}: {total:.0f}s clip, {len(segs)} speech segments -> moment {length:.1f}s "
          f"from {a:.1f}s, {len(subs)} subtitle lines, score {score}", flush=True)
    # trailers are usually 2.39:1 inside a 16:9 frame: crop the baked-in black bars so the picture sits on the blur
    crop = bars(video, a - offset, length)
    run(["ffmpeg", "-y", "-v", "error", "-ss", f"{a - offset:.2f}", "-t", f"{length:.2f}", "-i", str(video),
         "-vf", f"{crop}scale=1080:-2:flags=lanczos,fps=30,format=yuv420p,setsar=1", "-c:v", "libx264", "-preset",
         "medium", "-crf", "21", "-c:a", "aac", "-b:a", "160k", "-ar", "48000", str(WORK / "moment.mp4")])
    (WORK / "subs.json").write_text(json.dumps(subs, ensure_ascii=False, indent=1), encoding="utf-8")
    src.update(moment_start=round(a, 2), moment_len=length, window_score=score,
               translated=src["lang"] != "en", full_transcript=" ".join(s["text"] for s in segs)[:3000])
    (WORK / "source.json").write_text(json.dumps(src, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
