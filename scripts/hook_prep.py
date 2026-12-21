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

Write ONE line of 6 to 13 words that makes people stay to watch the clip: curiosity, a reaction, or why this scene
matters. Talk like a person ("Okay, this scene...", "Wait for it...", "Nobody's talking about this..."), not like a
narrator. Name the film or show. Only claim what the title and the lines above support - no invented plot facts, no
spoilers beyond the clip. No hashtags, no emojis, no quotes.
Return JSON: {{"line": "..."}}"""

LEAD = 6.0


def main():
    item = Path(sys.argv[1])
    src = json.loads((item / "source.json").read_text(encoding="utf-8"))
    subs = json.loads((item / "subs.json").read_text(encoding="utf-8")) if (item / "subs.json").exists() else []
    said = " / ".join(s["text"] for s in subs)[:600] or "(no dialogue - music and action)"
    line = (chat_json(HOOK.format(title=src["title"], channel=src["channel"], said=said), temperature=0.7,
                      max_tokens=1500, effort="low").get("line") or "").strip().strip('"')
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
    print(f"  lead-in: {dur:.1f} s before the moment", flush=True)


if __name__ == "__main__":
    main()
