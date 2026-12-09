"""Bigg Boss news Short, step 1: today's top 3 stories -> Hinglish cards -> pictures.

Owner decisions 2026-12-10 (Star India blocks every Bigg Boss CLIP, so: no moving footage, no episode audio):
  - format: "Aaj ki 3 badi khabrein" - the day's top 3 stories, ~60-70 s, poll at the end, no on-screen credits
  - facts only from published sources, numbered, every card cites its source; a fact-check pass drops the rest:
      * the official Colors TV / JioHotstar Bigg Boss uploads: titles + their detailed episode descriptions
      * Bing News (title + summary) and Google News headlines from the last ~36 hours
  - pictures of the people/scenes involved:
      * episode STILLS that the PC grabbed (local/bb_stills.py -> work/bb_stills/stills.json), when it was on
      * always: the official uploads' full-HD THUMBNAILS (they show the contestants of that episode)
      * last resort only: a Pexels scene photo

    python scripts/bb_news.py   -> work/bb.json (+ work/bb_pics/*.jpg)
Env: GROQ_API_KEY; YOUTUBE_TOKEN_JSON or YT_TOKEN_FILE (official uploads via the YouTube API); PEXELS_KEY optional.
"""
import datetime
import email.utils
import html
import json
import os
import re
import urllib.parse

from common import ROOT, WORK, chat_json, http, load, save, search_phrases

SHOW = "Bigg Boss 20"
OFFICIAL = {"Colors TV": "UC55IWqFLDH1Xp7iu1_xknRA", "JioHotstar": "UC0PTktRYpZXb6On0_zFKWIg"}
HISTORY = ROOT / "state" / "bb_done.json"          # stories already covered, so we don't repeat ourselves
PICS = WORK / "bb_pics"
STILLS = WORK / "bb_stills"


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
            age = round((now - when).total_seconds() / 3600)
            out.append(f"[news, {age}h ago] " + title + (" — " + summary[:300] if summary else ""))
    return out


def headlines(hours=36):
    q = urllib.parse.quote(f'"{SHOW}"')
    items = []
    for url in (f"https://www.bing.com/news/search?q={q}&format=rss&qft=interval%3d%227%22",
                f"https://news.google.com/rss/search?q={q}+when:2d&hl=en-IN&gl=IN&ceid=IN:en"):
        try:
            items += _rss(url, hours)
        except Exception as e:                       # noqa: BLE001 - one feed down is fine
            print(f"  news feed unavailable: {str(e)[:80]}", flush=True)
    seen, out = set(), []
    for t in items:
        k = re.sub(r"[^a-z]", "", t.lower())[:50]
        if k not in seen:
            seen.add(k)
            out.append(t)
    return out[:36]


def youtube():
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build
    raw = os.environ.get("YOUTUBE_TOKEN_JSON", "").strip()
    if not raw and os.environ.get("YT_TOKEN_FILE"):
        raw = open(os.environ["YT_TOKEN_FILE"], encoding="utf-8-sig").read()
    if not raw:
        return None
    info = json.loads(raw)
    c = Credentials.from_authorized_user_info(info, info.get("scopes"))
    if not c.valid:
        c.refresh(Request())
    return build("youtube", "v3", credentials=c, cache_discovery=False)


def official_uploads(hours=60, n=6):
    """The official channels' latest Bigg Boss uploads: title, the detailed description (a written summary of the
    episode - the best fact source there is) and the full-HD thumbnail. Read through the YouTube API, nothing is
    downloaded except the thumbnail image."""
    yt = youtube()
    if not yt:
        print("  no YouTube token - official uploads skipped", flush=True)
        return []
    now = datetime.datetime.now(datetime.timezone.utc)
    out = []
    for name, cid in OFFICIAL.items():
        r = yt.playlistItems().list(part="snippet", playlistId="UU" + cid[2:], maxResults=50).execute()
        for it in r.get("items", []):
            s = it["snippet"]
            if "bigg boss" not in s["title"].lower():
                continue
            when = datetime.datetime.fromisoformat(s["publishedAt"].replace("Z", "+00:00"))
            if (now - when).total_seconds() > hours * 3600:
                continue
            th = s.get("thumbnails", {})
            # "fhd" is listed but often 404s; the image step tries these in order
            best = [th[k]["url"] for k in ("maxres", "fhd", "standard", "high") if k in th]
            desc = s["description"].split("---------")[0].strip()
            out.append({"title": s["title"], "desc": desc[:700], "thumbs": best, "when": s["publishedAt"],
                        "age": round((now - when).total_seconds() / 3600),
                        "channel": name, "id": s["resourceId"]["videoId"]})
    out.sort(key=lambda o: o["when"], reverse=True)
    return out[:n]


PROMPT = """You write a daily Bigg Boss 20 NEWS YouTube Short for Indian/Pakistani fans, in HINGLISH (Hindi in
English letters, the way TellyChakkar / Bollywood pe Charcha write; simple, punchy, conversational). Format: "Aaj
ki 3 badi khabrein" - the day's TOP 3 stories, text cards over pictures of the people involved, no voice.

NUMBERED SOURCES (official episode summaries first, then news; use ONLY these facts):
{sources}

WHAT FANS SEARCH ON YOUTUBE (use the fitting phrases in the title):
{search}

ALREADY COVERED ON EARLIER DAYS (do not repeat as a top story):
{done}

Pick the 3 biggest, most talked-about stories about what is happening IN the show now (evictions, nominations,
Ticket to Finale, finale, fights, captaincy, twists, Salman/Weekend Ka Vaar). FRESHEST and biggest first: the
newest episode's events beat older ones; spell names exactly as the sources do. Return JSON:
{{
 "hook": "2-5 word Hinglish shock line for the first 2 seconds, about story 1, e.g. 'Gullu Ka Game Over?'",
 "stories": [   // exactly 3
   {{"headline": "story heading on its title card, max 6 words Hinglish",
     "names": ["the 1-2 contestants at the centre, as fans call them"],
     "cards": [  // story 1: 4 cards, stories 2 and 3: 3 cards each; each ONE idea, in order
       {{"text": "max 14 words Hinglish", "names": ["names mentioned, max 2"], "src": [source numbers, REQUIRED],
        "mood": "shock|fight|sad|happy|twist"}}]}}
 ],
 "poll": {{"question": "max 8 words Hinglish, viewer's opinion on story 1", "a": "max 3 words", "b": "max 3 words"}},
 "title": "max 80 chars, starts 'Bigg Boss 20', Hinglish, names the hottest person/event, ends with #shorts",
 "hashtags": ["#BiggBoss20", "3-4 more"],
 "search_tags": ["5-8 of the searched phrases above that match"],
 "covered": ["one English line per story, for our records"]
}}
RULES: every card states ONLY what its cited sources say - no guessed reasons, task names, fan reactions or votes
that aren't written there. A claim only one outlet makes or marked 'reportedly' is worded as a rumour ('reports ke
mutabik', 'khabar hai'). No insults, nothing about private lives beyond the sources.
HINGLISH like a real fan page, everyday words: "Ghar mein hua bada dhamaka", "Gullu aur Nakul mein hui zabardast
ladai", "Kya Kanika ho gayi beghar?", "Salman ne lagayi class". No odd phrases or word-for-word translations."""

CHECK = """You are a strict fact-checker for a Bigg Boss news Short. Each card cites numbered sources ("src").
SOURCES:
{sources}

DRAFT (JSON):
{draft}

Compare EVERY card ONLY with the sources it cites: names, who did/said what to whom, which task, eliminations,
dates. Anything not in those sources (a guessed reason, task name, fan reaction, vote) must be removed or the card
rewritten; if a card cannot be supported, DELETE it. Check hook, headlines and title the same way (all stay
Hinglish). Soften 'reportedly'/single-outlet claims to 'reports ke mutabik'. Fix unnatural Hinglish. Keep the same
JSON shape. Return the corrected JSON only, plus "fixes": ["short English note per change"]."""

SAY = """These are on-screen Hinglish lines of a Bigg Boss news Short. The owner's voice will READ them aloud with a
Hindi text-to-speech model, which needs Devanagari. For each line, write what the narrator says: the same meaning in
natural spoken Hindi/Hindustani, Devanagari script, conversational like a news-gossip host, no English letters
(write English words like "task", "captain", "finale", "Ticket to Finale" in Devanagari as people say them:
टास्क, कैप्टन, फिनाले, टिकट टू फिनाले). Keep names as people say them. Do not add facts.
LINES (JSON list): {lines}
Reply JSON: {{"say": ["one Devanagari line per input line, same order"]}}"""


def add_speech(bb):
    """Devanagari 'say' lines for the voice (the screen keeps Hinglish)."""
    slots = [("hook", bb, "hook")]
    for st in bb["stories"]:
        slots.append(("headline", st, "headline"))
        slots += [("card", c, "text") for c in st["cards"]]
    slots.append(("poll", bb["poll"], "question"))
    lines = [obj[key] for _, obj, key in slots]
    out = chat_json(SAY.format(lines=json.dumps(lines, ensure_ascii=False)), temperature=0.2, max_tokens=3000,
                    effort="low").get("say", [])
    if len(out) != len(lines):
        raise SystemExit(f"speech lines: got {len(out)} for {len(lines)}")
    for (kind, obj, key), say in zip(slots, out):
        obj["say_" + key] = say


def fetch(url, dest):
    dest.write_bytes(http(url, raw=True))
    return str(dest)


def pictures(bb, uploads):
    """Give every card a picture of the people involved: PC stills first (matched by the names on them), then
    official thumbnails (matched by the names in their title/description), never the same picture twice in a row."""
    PICS.mkdir(parents=True, exist_ok=True)
    pool = []
    for s in load(STILLS / "stills.json", []):                     # from the PC, when it was on
        pool.append({"file": str(STILLS / s["file"]), "text": " ".join(s.get("names", []) + [s.get("about", "")])})
    for i, u in enumerate(uploads):
        for url in u.get("thumbs", []):
            try:
                pool.append({"file": fetch(url, PICS / f"thumb{i}.jpg"), "text": u["title"] + " " + u["desc"]})
                break
            except Exception as e:                                  # noqa: BLE001 - try the next size
                print(f"  thumbnail {i} {url.rsplit('/', 1)[-1]} unavailable: {str(e)[:60]}", flush=True)
    if not pool and os.environ.get("PEXELS_KEY"):                  # last resort: a neutral studio picture
        res = http("https://api.pexels.com/v1/search?query=stage%20spotlight%20studio&per_page=5&orientation=landscape",
                   {"Authorization": os.environ["PEXELS_KEY"].strip()})
        pool = [{"file": fetch(p["src"]["large2x"], PICS / f"px{i}.jpg"), "text": ""}
                for i, p in enumerate(res.get("photos", []))]
    if not pool:
        raise SystemExit("no pictures available")
    uses, last, k = {}, None, 0
    for st in bb["stories"]:
        for c in st["cards"]:
            names = [n.lower() for n in (c.get("names") or st.get("names") or [])]

            def score(p):
                t = p["text"].lower()
                return (sum(n.split()[0] in t for n in names if n), -uses.get(p["file"], 0))
            ranked = sorted((p for p in pool if p["file"] != last), key=score, reverse=True) or pool
            p = ranked[0]
            c["image"] = p["file"]
            c["crop"] = uses.get(p["file"], 0) % 3                  # reused pictures get another crop/zoom
            uses[p["file"]] = uses.get(p["file"], 0) + 1
            last = p["file"]
            k += 1
    print(f"pictures: {len(pool)} in pool ({len(load(STILLS / 'stills.json', []))} PC stills) for {k} cards",
          flush=True)


def main():
    WORK.mkdir(exist_ok=True)
    uploads = official_uploads()
    heads = headlines()
    sources = [f"[OFFICIAL {u['channel']} upload, {u['age']}h ago] {u['title']} — {u['desc']}" for u in uploads] + heads
    if len(sources) < 4:
        raise SystemExit(f"only {len(sources)} sources - no news Short today")
    search = list(dict.fromkeys(search_phrases(SHOW, "hi") + search_phrases(SHOW + " news")))[:14]
    done = load(HISTORY, [])
    print(f"{len(uploads)} official uploads, {len(heads)} news items, search: {search[:6]}", flush=True)
    numbered = "\n".join(f"{i}. {s}" for i, s in enumerate(sources, 1))
    draft = chat_json(PROMPT.format(sources=numbered, search="\n".join(f"- {s}" for s in search) or "- (none)",
                                    done="\n".join(f"- {d}" for d in done[-20:]) or "- (none)"),
                      temperature=0.5, max_tokens=4000, effort="low")
    bb = chat_json(CHECK.format(sources=numbered, draft=json.dumps(draft, ensure_ascii=False)), temperature=0.1,
                   max_tokens=4500, effort="medium")
    if isinstance(bb, list):                         # the checker sometimes wraps the object in a list
        bb = next((x for x in bb if isinstance(x, dict) and "stories" in x), draft)
    if "stories" not in bb:
        bb = draft
    for f in bb.pop("fixes", []) or []:
        print("  fact-check fix:", f, flush=True)
    ok = lambda c: c.get("src") and all(isinstance(n, int) and 1 <= n <= len(sources) for n in c["src"])  # noqa
    for st in bb.get("stories", []):
        for c in [c for c in st.get("cards", []) if not ok(c)]:
            print("  dropped (no valid source):", c.get("text"), flush=True)
        st["cards"] = [c for c in st.get("cards", []) if ok(c)]
    bb["stories"] = [st for st in bb.get("stories", []) if len(st["cards"]) >= 2][:3]
    if len(bb["stories"]) < 2:
        raise SystemExit("fewer than 2 sourced stories - no news Short today")
    bb["search_tags"] = [s for s in bb.get("search_tags", []) if s in search]
    print("hook:", bb["hook"], flush=True)
    for st in bb["stories"]:
        print(f"== {st['headline']}  {st.get('names')}", flush=True)
        for c in st["cards"]:
            print("  -", c["text"], "| src", c["src"], flush=True)
    add_speech(bb)
    pictures(bb, uploads)
    bb["official_ids"] = [u["id"] for u in uploads]
    save(WORK / "bb.json", bb)
    print("wrote work/bb.json", flush=True)


if __name__ == "__main__":
    main()
