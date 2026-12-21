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
from clip_cut import bars, proxy_args, run  # noqa: E402
from common import chat_json  # noqa: E402

HOOK = """You write the opening hook of a YouTube Short for PLAYRIGHT VAULT, spoken by the channel owner in a brisk,
friendly YouTuber voice, BEFORE an official clip plays.

Clip: {title!r} from {channel}.
What is said in the clip: {said}

Write ONE line of 6 to 13 words that makes people stay to watch the clip. Style for THIS one: {style}
Talk like a person, not a narrator. Name the film or show. Never start with "Okay" or "So". Only claim what the title
and the lines above support - no invented plot facts, no spoilers beyond the clip. No hashtags, no emojis, no quotes.
Return JSON: {{"line": "..."}}"""

# owner 2026-12-21: every hook opening "Okay, this..." gets stale - each clip gets a different kind of opener
STYLES = [
    "a direct question to the viewer (e.g. 'Would you trust this guy after that?')",
    "an instant reaction (e.g. 'I did not see that line coming in ...')",
    "a tease to wait (e.g. 'Watch his face when ... in the new ... trailer')",
    "a bold opinion (e.g. 'This might be the best scene in ...')",
    "a quick setup (e.g. 'The new ... trailer just dropped, and this moment...')",
    "a challenge (e.g. 'Tell me this scene from ... isn't wild')",
]

LEAD = 6.0


def main():
    item = Path(sys.argv[1])
    src = json.loads((item / "source.json").read_text(encoding="utf-8"))
    subs = json.loads((item / "subs.json").read_text(encoding="utf-8")) if (item / "subs.json").exists() else []
    said = " / ".join(s["text"] for s in subs)[:600] or "(no dialogue - music and action)"
    import random
    line = (chat_json(HOOK.format(title=src["title"], channel=src["channel"], said=said, style=random.choice(STYLES)),
                      temperature=0.8, max_tokens=1500, effort="low").get("line") or "").strip().strip('"')
    if not 4 <= len(line.split()) <= 16:
        raise SystemExit(f"hook line unusable: {line!r}")
    (item / "hook.json").write_text(json.dumps({"line": line}, ensure_ascii=False), encoding="utf-8")
    print(f"hook: {line}", flush=True)

    start = float(src.get("moment_start", 0))
    a = max(0.0, start - LEAD)
    if start - a < 2.0:                               # the moment opens the upload: nothing before it
        print("  no lead-in footage (moment starts the upload); the hook will play over a frozen first frame",
              flush=True)
        return
    raw = item / "_leadin_raw.mp4"
    run([sys.executable, "-m", "yt_dlp", "--js-runtimes", "node", "--remote-components", "ejs:github",
         "--socket-timeout", "30", "--retries", "5", "--no-playlist", *proxy_args(),
         "-f", "bv*[height<=1080]+ba/b[height<=1080]", "--merge-output-format", "mp4",
         "--download-sections", f"*{a:.2f}-{start:.2f}", "--force-keyframes-at-cuts", "-o", str(raw), src["url"]],
        timeout=600)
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
