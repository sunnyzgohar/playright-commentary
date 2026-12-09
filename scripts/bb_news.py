"""Bigg Boss news Short, step 1: today's facts -> Hinglish cards -> photos.

Owner decisions 2026-12-10: Star India blocks every Bigg Boss clip, so this format uses NO episode footage and NO
broadcaster photos. Facts come from published sources only:
  - Google News headlines about the show from the last ~36 hours (many outlets: Times of India, NDTV, India Today...)
  - the official channel's latest video TITLES (text only, nothing downloaded)
The AI picks the day's biggest story and writes 5-6 short Hinglish cards. Rumours are worded as rumours.
Photos are Pexels stock of SCENES and OBJECTS (spotlight, trophy, suitcase, broken glass), never a stranger's face:
a stock face next to "Kanika evicted" would wrongly look like Kanika.

    python scripts/bb_news.py            -> work/bb.json (+ work/bb_photos/*.jpg)
Env: GROQ_API_KEY, PEXELS_KEY.
"""
import datetime
import email.utils
import html
import json
import os
import re
import subprocess
import sys
import urllib.parse

from common import ROOT, WORK, chat_json, http, load, save

SHOW = "Bigg Boss 20"
OFFICIAL = {"Colors TV": "UC55IWqFLDH1Xp7iu1_xknRA", "JioHotstar": "UC0PTktRYpZXb6On0_zFKWIg"}
HISTORY = ROOT / "state" / "bb_done.json"          # stories already covered, so we don't repeat ourselves
PHOTOS = WORK / "bb_photos"


def _rss(url, hours):
    raw = http(url, {"User-Agent": "Mozilla/5.0"}, raw=True).decode("utf-8", "replace")
    now = datetime.datetime.now(datetime.timezone.utc)
    out = []
    for it in re.findall(r"<item>(.*?)</item>", raw, re.S):
        title = html.unescape(re.search(r"<title>(.*?)</title>", it, re.S).group(1)).strip()
        d = re.search(r"<description>(.*?)</description>", it, re.S)
        desc = html.unescape(re.sub(r"<[^>]+>", " ", html.unescape(d.group(1)))).strip() if d else ""
        pub = re.search(r"<pubDate>(.*?)</pubDate>", it)
        when = email.utils.parsedate_to_datetime(pub.group(1)) if pub else now
        if when.tzinfo is None:
            when = when.replace(tzinfo=datetime.timezone.utc)
        if (now - when).total_seconds() <= hours * 3600:
            # Google repeats the title as its description; keep only real summaries
            summary = desc if desc and desc[:40].lower() not in title.lower() else ""
            out.append({"t": title + (" — " + summary[:300] if summary else ""), "h": round((now - when).total_seconds() / 3600)})
    return out


def headlines(hours=36):
    """Bing News first (title + a 1-2 sentence summary = enough facts for a story), then Google News headlines
    (more outlets). Duplicates by title are dropped."""
    q = urllib.parse.quote(f'"{SHOW}"')
    items = []
    for url in (f"https://www.bing.com/news/search?q={q}&format=rss&qft=interval%3d%227%22",
                f"https://news.google.com/rss/search?q={q}+when:2d&hl=en-IN&gl=IN&ceid=IN:en"):
        try:
            items += _rss(url, hours)
        except Exception as e:                       # noqa: BLE001 - one feed down is fine
            print(f"  news feed unavailable: {str(e)[:80]}", flush=True)
    seen, out = set(), []
    for it in items:
        k = re.sub(r"[^a-z]", "", it["t"].lower())[:50]
        if k not in seen:
            seen.add(k)
            out.append(it)
    return out[:40]


def official_titles(n=8):
    """Latest official upload titles (promos say what happens tonight). yt-dlp on the PC; on GitHub, where YouTube
    refuses yt-dlp, the YouTube Data API is used instead when a token is available."""
    titles = []
    for name, cid in OFFICIAL.items():
        try:
            r = subprocess.run([sys.executable, "-m", "yt_dlp", "--flat-playlist", "-J", "--playlist-end", str(n),
                                f"https://www.youtube.com/channel/{cid}/videos"],
                               capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
            for e in json.loads(r.stdout).get("entries") or []:
                if "bigg boss" in (e.get("title") or "").lower():
                    titles.append(e["title"])
        except Exception as e:                       # noqa: BLE001 - optional source
            print(f"  official titles from {name}: unavailable ({str(e)[:80]})", flush=True)
    return titles[:10]


PROMPT = """You write a daily Bigg Boss 20 NEWS YouTube Short for Indian/Pakistani fans, in HINGLISH (Hindi in
English letters, the way TellyChakkar / Bollywood pe Charcha write; simple, punchy, conversational). The Short is
text cards over photos, no voice.

TODAY'S SOURCES (headlines from news outlets, hours old in brackets):
{heads}

OFFICIAL CHANNEL VIDEO TITLES (latest first):
{official}

ALREADY COVERED (do NOT pick these stories again):
{done}

Pick the ONE biggest, most talked-about story about what is happening IN the show now: evictions, nominations,
Ticket to Finale, the finale, fights, captaincy, twists, Weekend Ka Vaar. Prefer what several outlets report and the
freshest. Interviews of already-evicted contestants or their families come last. Then return JSON:
{{
 "story": "one English line naming the story (for our records)",
 "hook": "2-5 word Hinglish shock line for the first 2 seconds, e.g. 'Gullu Ka Game Over?'",
 "cards": [   // 5 or 6 cards, in order, each ONE idea
   {{"text": "max 12 words Hinglish", "names": ["contestant names mentioned, as fans call them, max 2"],
     "src": [numbers of the source headlines this card states, e.g. 3, 7 - REQUIRED],
     "mood": "shock|fight|sad|happy|twist", "photo": "Pexels search, a SCENE or OBJECT, no single person's face,
     e.g. 'spotlight empty stage', 'packed suitcase door', 'broken glass', 'golden trophy', 'kitchen fire'"}}
 ],
 "poll": {{"question": "max 8 words Hinglish, asks the viewer's opinion", "a": "option 1, max 3 words",
          "b": "option 2, max 3 words"}},
 "title": "YouTube title, max 70 chars, starts with 'Bigg Boss 20:', Hinglish, curiosity, ends with #shorts",
 "hashtags": ["#BiggBoss20", "3-5 more"],
 "sources": ["the outlet names you used, e.g. NDTV, India Today"]
}}
ALL cards tell the SAME single story (one event and its people), in order; the hook is Hinglish too.
RULES: every card states ONLY what its cited headlines say - no extra details, no guessed reasons, no made-up fan
reactions or vote counts. If the headlines don't give enough for 5 cards, use 4. Only facts in the sources. If only one outlet says it or it says 'reportedly', write it as a rumour
('reports ke mutabik', 'khabar hai'). No insults, no claims about anyone's private life beyond the sources.
Card 1 states the news plainly; the middle cards give the why/what happened; the last card teases what's next.
HINGLISH must sound like a real Indian fan page, everyday words only, e.g. "Ghar mein hua bada dhamaka",
"Gullu aur Nakul mein hui zabardast ladai", "Kya Kanika ho gayi beghar?", "Finale se pehle bada twist".
Never invent odd phrases or word-for-word English translations."""

CHECK = """You are a strict fact-checker for a Bigg Boss news Short. Each card cites numbered headlines ("src").
SOURCES (numbered news headlines):
{heads}

DRAFT (JSON):
{draft}

Compare EVERY card ONLY with the headlines it cites, word by word: names, who did/said what to whom, which task,
eliminations, dates. Anything not literally in those headlines (a guessed reason, task name, fan reaction, vote)
must be removed or the card rewritten; if a card cannot be supported, DELETE it. Check the hook and title the same
way; the hook must stay Hinglish. Soften 'reportedly'/single-outlet claims to 'reports ke mutabik'. Keep the same JSON shape and the same Hinglish
style; keep 4-6 cards, each with its "src". Also fix unnatural Hinglish. Return the corrected JSON only, plus a field
"fixes": ["short English note of each change"] (empty list if none)."""


def main():
    WORK.mkdir(exist_ok=True)
    heads = headlines()
    if len(heads) < 3:
        raise SystemExit(f"only {len(heads)} fresh headlines - no news Short today")
    official = official_titles()
    done = load(HISTORY, [])
    print(f"{len(heads)} headlines, {len(official)} official titles, {len(done)} stories already covered", flush=True)
    prompt = PROMPT.format(heads="\n".join(f"- {h['t']} ({h['h']}h)" for h in heads),
                           official="\n".join(f"- {t}" for t in official) or "- (none)",
                           done="\n".join(f"- {d['story']}" for d in done[-15:]) or "- (none)")
    draft = chat_json(prompt, temperature=0.5, max_tokens=2500, effort="low")
    # second pass: the 2026-12-10 preview swapped who said what ("Qazi won't clarify" - it was Uditi)
    bb = chat_json(CHECK.format(heads="\n".join(f"- {h['t']}" for h in heads),
                                draft=json.dumps(draft, ensure_ascii=False)), temperature=0.1, max_tokens=3000,
                   effort="medium")
    for f in bb.pop("fixes", []) or []:
        print("  fact-check fix:", f, flush=True)
    ok = lambda c: c.get("src") and all(isinstance(n, int) and 1 <= n <= len(heads) for n in c["src"])
    dropped = [c["text"] for c in bb.get("cards", []) if not ok(c)]
    bb["cards"] = [c for c in bb.get("cards", []) if ok(c)]
    for t in dropped:
        print("  dropped (no valid source):", t, flush=True)
    if len(bb["cards"]) < 3:
        raise SystemExit("fewer than 3 sourced cards - no news Short today")
    print("story:", bb["story"], "\nhook:", bb["hook"], flush=True)
    for c in bb["cards"]:
        print("  -", c["text"], "|", c.get("names"), "| src", c["src"], "|", c["photo"], flush=True)
        for n in c["src"]:
            print("        ", heads[n - 1]["t"][:110], flush=True)

    key = os.environ.get("PEXELS_KEY", "").strip()
    if not key:
        raise SystemExit("PEXELS_KEY is not set")
    PHOTOS.mkdir(exist_ok=True)
    used = set()
    for i, c in enumerate(bb["cards"]):
        res = http("https://api.pexels.com/v1/search?" + urllib.parse.urlencode(
            {"query": c["photo"], "per_page": 8, "orientation": "landscape"}), {"Authorization": key})
        pick = next((p for p in res.get("photos", []) if p["id"] not in used), None)
        if not pick:                                  # fall back to a generic glam-studio picture
            res = http("https://api.pexels.com/v1/search?" + urllib.parse.urlencode(
                {"query": "stage spotlight dark studio", "per_page": 15, "orientation": "landscape"}),
                {"Authorization": key})
            pick = next(p for p in res["photos"] if p["id"] not in used)
        used.add(pick["id"])
        f = PHOTOS / f"{i}.jpg"
        f.write_bytes(http(pick["src"]["large2x"], raw=True))
        c["image"] = str(f)
        c["credit"] = pick["photographer"]
    save(WORK / "bb.json", bb)
    print("wrote work/bb.json", flush=True)


if __name__ == "__main__":
    main()
