"""Voiced hook, step 1 (per queue item): the hook LINE and the LEAD-IN footage.

Owner 2026-12-21: every Short opens with a 3-5 s line in the owner's cloned voice (style A, brisk and steady) - it
turns a copied trailer clip into commentary (YouTube's duplicate filter hid the hottest trailers; reused content is
also what the monetisation review rejects). The hook plays over the seconds BEFORE the chosen moment, so no line of
the moment's dialogue is covered.

    python scripts/hook_prep.py ITEM_DIR      (a queue item: moment.mp4, subs.json, source.json)
Writes ITEM_DIR/hook.json {"line": ...} and ITEM_DIR/leadin.mp4 (up to 6 s before the moment, same look as the cut).
Env: GROQ_API_KEY, YTDLP_PROXY (cloud) - the lead-in is a small section download through the proxy.
"""
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from clip_cut import bars, run, ytdlp  # noqa: E402
from common import chat_json  # noqa: E402

HOOK = """You write the opening hook of a YouTube Short for PLAYRIGHT VAULT, spoken by the channel owner in a brisk,
friendly YouTuber voice, BEFORE an official clip plays.

Clip: {title!r} from {channel}.
What is said in the clip: {said}

Write 5 DIFFERENT candidate lines, 6 to 13 words each, that make people stay to watch the clip.
Use these openers, one each: {styles}

THE RULE THAT MATTERS: every line must hang on ONE concrete detail from the clip - a character's name, an object, a
place, a situation, or a short phrase (max 4 words) actually said above. A line that would fit any other trailer if you
swapped the title is a FAIL. Point the viewer at what to watch for, or open a question the clip answers.
Good: "Watch what Bhairav does the second she says his name in MYSAA"
Good: "Three questions in, and Lucia finally says it - GTA VI"
Bad: "This line shocks!" / "The most emotional moment ever" / "Can you handle this scene?" (vague hype, no detail)

Talk like a person, not a narrator. Name the film or show. Never start with "Okay" or "So". Never use these words:
{banned}. Only claim what the title and the lines above support - no invented plot facts, no spoilers beyond the clip.
No hashtags, no emojis, no quote marks.
Return JSON: {{"lines": ["...", "...", "...", "...", "..."]}}"""

JUDGE = """Pick the best opening hook for a YouTube Short of {title!r}. What is said in the clip: {said}

Candidates:
{cands}

Best = most SPECIFIC (hangs on a real name, object or line from this clip, so it could not fit another trailer), makes
a viewer curious about the next 20 seconds, sounds natural said out loud in under 5 seconds, and claims nothing the clip
does not support. Return JSON: {{"best": <number>, "why": "..."}}"""

# owner 2026-12-21: every hook opening "Okay, this..." gets stale - each clip gets a different kind of opener
STYLES = [
    "a direct question to the viewer",
    "an instant reaction",
    "a tease to wait for a specific beat ('Watch his face when...')",
    "a bold opinion about a specific detail",
    "a quick setup naming who/what is on screen",
    "a challenge to the viewer",
]
# owner 2026-12-22: "fix the weak hook lines" - first batch had "this line shocks!", "most emotional ... ever",
# "Can you handle ...": vague hype that fits any trailer. Lines with these words are thrown out.
BANNED = ["shock", "shocks", "shocking", "insane", "crazy", "epic", "wild", "intense", "emotional", "ever",
          "mind", "blow", "handle", "unbelievable", "jaw", "dropping", "must-see", "amazing", "incredible", "goosebumps"]
VERSION = 2                                            # hook.json older than this gets a new line (and a new voice)


def write_line(src, said):
    import random
    import re
    styles = random.sample(STYLES, 5)
    cands = chat_json(HOOK.format(title=src["title"], channel=src["channel"], said=said,
                                  styles="; ".join(styles), banned=", ".join(BANNED)),
                      temperature=0.9, max_tokens=2500, effort="low").get("lines") or []
    ok = []
    for c in cands:
        c = str(c).strip().strip('"').strip()
        words = re.findall(r"[a-z'-]+", c.lower())
        if not 5 <= len(c.split()) <= 15 or any(w in BANNED for w in words) or words[:1] in (["okay"], ["so"]):
            print(f"  dropped: {c!r}", flush=True)
            continue
        ok.append(c)
    if not ok:
        raise SystemExit(f"hook line unusable: all candidates weak {cands!r}")
    if len(ok) == 1:
        return ok[0]
    pick = chat_json(JUDGE.format(title=src["title"], said=said,
                                  cands="\n".join(f"{i}. {c}" for i, c in enumerate(ok))),
                     temperature=0, max_tokens=1500, effort="low")
    try:
        best = ok[int(pick.get("best"))]
    except (TypeError, ValueError, IndexError):
        best = ok[0]
    print(f"  picked from {len(ok)}: {str(pick.get('why', ''))[:120]}", flush=True)
    return best

LEAD = 6.0


def main():
    item = Path(sys.argv[1])
    src = json.loads((item / "source.json").read_text(encoding="utf-8"))
    subs = json.loads((item / "subs.json").read_text(encoding="utf-8")) if (item / "subs.json").exists() else []
    said = " / ".join(s["text"] for s in subs)[:600] or "(no dialogue - music and action)"
    hj = item / "hook.json"
    old = json.loads(hj.read_text(encoding="utf-8")) if hj.exists() else None
    if old and old.get("v", 1) >= VERSION:
        return                                         # already has a current line
    line = write_line(src, said)
    hj.write_text(json.dumps({"line": line, "v": VERSION}, ensure_ascii=False), encoding="utf-8")
    print(f"hook: {line}", flush=True)
    if old:                                            # older weak line: new words, so the old voice goes too;
        print(f"  replaced old line: {old.get('line')!r}", flush=True)   # the lead-in footage is kept
        (item / "hook.wav").unlink(missing_ok=True)
        return

    start = float(src.get("moment_start", 0))
    a = max(0.0, start - LEAD)
    if start - a < 2.0:                               # the moment opens the upload: nothing before it
        print("  no lead-in footage (moment starts the upload); the hook will play over a frozen first frame",
              flush=True)
        return
    raw = item / "_leadin_raw.mp4"
    ytdlp(["-f", "bv*[height<=1080]+ba/b[height<=1080]", "--merge-output-format", "mp4",
           "--download-sections", f"*{a:.2f}-{start:.2f}", "--force-keyframes-at-cuts", "-o", str(raw), src["url"]],
          timeout=600)                                # retries from fresh addresses behind the proxy
    dur = float(run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                     str(raw)]).stdout.strip() or 0)
    crop = bars(raw, 0, dur)
    run(["ffmpeg", "-y", "-v", "error", "-i", str(raw), "-vf",
         f"{crop}scale=1080:-2:flags=lanczos,fps=30,format=yuv420p,setsar=1", "-c:v", "libx264", "-preset", "medium",
         "-crf", "21", "-c:a", "aac", "-b:a", "160k", "-ar", "48000", str(item / "leadin.mp4")])
    raw.unlink(missing_ok=True)
    if is_card(item / "leadin.mp4", dur):
        # sample 2 (2026-12-21) showed a Zee5 logo under the hook: a held first frame of the moment looks better
        (item / "leadin.mp4").unlink()
        print("  lead-in is a logo/text card - the hook will play over the moment's first frame instead", flush=True)
        return
    print(f"  lead-in: {dur:.1f} s before the moment", flush=True)


def is_card(video, dur):
    """Groq vision on two frames from the part the hook uses (the last ~5 s): logo, title card or text on a plain
    background? Optional: if the check can't run, the lead-in is kept."""
    import base64
    import os
    from PIL import Image
    from common import http
    key = os.environ.get("GROQ_API_KEY", "").strip()
    try:
        served = [m["id"] for m in http("https://api.groq.com/openai/v1/models",
                                        {"Authorization": "Bearer " + key})["data"]]
        model = next((m for m in ("qwen/qwen3.8-27b", "meta-models/muse-spark-open") if m in served), None) or \
            next((m for m in sorted(served) if any(h in m.lower() for h in ("vision", "-vl-", "multimodal"))), None)
        if not model:
            return False
        tiles = []
        for k, t in enumerate((max(0.2, dur - 4.0), max(0.2, dur - 1.5))):
            p = video.parent / f"_card{k}.jpg"
            run(["ffmpeg", "-y", "-v", "error", "-ss", f"{t:.2f}", "-i", str(video), "-frames:v", "1", "-vf",
                 "scale=480:-2", str(p)])
            tiles.append(Image.open(p).convert("RGB"))
            p.unlink()
        grid = Image.new("RGB", (sum(i.width for i in tiles), max(i.height for i in tiles)))
        x = 0
        for i in tiles:
            grid.paste(i, (x, 0))
            x += i.width
        g = video.parent / "_cards.jpg"
        grid.save(g, quality=80)
        b64 = base64.b64encode(g.read_bytes()).decode()
        g.unlink()
        r = http("https://api.groq.com/openai/v1/chat/completions", {"Authorization": "Bearer " + key},
                 {"model": model, "temperature": 0, "response_format": {"type": "json_object"},
                  "messages": [{"role": "user", "content": [
                      {"type": "text", "text": "Two frames from a trailer. Is EITHER a logo, studio or streaming "
                                               "card, title card, rating card or text on a plain/dark background "
                                               "(not a live-action scene)? Return JSON {\"card\": true/false}."},
                      {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}}]}]}, timeout=90)
        txt = r["choices"][0]["message"]["content"]
        return bool(json.loads(txt[txt.index("{"):txt.rindex("}") + 1]).get("card"))
    except Exception as e:                            # noqa: BLE001 - the check is optional
        print(f"  card check skipped: {str(e)[:80]}", flush=True)
        return False


if __name__ == "__main__":
    main()
