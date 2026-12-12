"""Long video, step 1: the numbered source pack the script is allowed to use.

Owner rules: research first (what people search for decides the angle), and nothing in a script may be invented -
every fact line cites a numbered source here, and a fact-check pass drops what the sources do not support.

    python scripts/long_research.py "Avengers: Doomsday" --match doomsday --channel UCvC4D8onUfXzvjTOM-dBfEA
Writes WORK/sources.json - run with PLAYRIGHT_WORK pointing at the video's own folder, because the clip batch
wipes the shared work/ folder when it ends.

Sources, numbered from 1:
  [wiki]     the topic's Wikipedia article, one source per section (lead, premise, cast, production, release ...)
  [official] the studio's own uploads about the topic: title, description, date, views. These are also the ONLY
             footage the video may use (official uploads only - a manual takedown is a strike).
  [dialogue] what the top official trailers/clips actually say, transcribed with times (WORK/transcripts/)
  [news]     Bing News (title + summary) and Google News headlines from the last 30 days
Env: YOUTUBE_TOKEN_JSON or YT_TOKEN_FILE (official uploads); Wikipedia and news need no key.
"""
import argparse
import datetime
import email.utils
import html
import re
import urllib.parse

from common import WORK, http, load, save, search_phrases
from facts import wiki_search, wiki_text

KEEP_SECTIONS = ("lead", "premise", "plot", "cast", "production", "development", "casting", "filming", "music",
                 "marketing", "release", "future", "sequel")


def wiki_sources(topic):
    hits = wiki_search(topic, 3)
    if not hits:
        return []
    # whole article: wiki_text only trims when longer than head + tail (tail=0 would append the text twice)
    title, text = wiki_text(hits[0], head=10 ** 7, tail=10 ** 7)
    parts = re.split(r"\n(=+)\s*(.*?)\s*=+\n", "\n" + text)
    out = [("lead", parts[0].strip())]
    for i in range(1, len(parts) - 2, 3):
        out.append((parts[i + 1].strip(), parts[i + 2].strip()))
    url = "https://en.wikipedia.org/wiki/" + urllib.parse.quote(title.replace(" ", "_"))
    srcs = []
    for name, body in out:
        if not body or not any(k in name.lower() for k in KEEP_SECTIONS):
            continue
        body = re.sub(r"\s+\n", "\n", body)
        srcs.append({"kind": "wiki", "title": f"Wikipedia: {title} - {name}", "text": body[:2200], "url": url})
    return srcs


def official_sources(match, channel_id, pages=4):
    from bb_news import youtube                      # the same token helper the news Shorts used
    yt = youtube()
    if not yt:
        print("  no YouTube token - official uploads skipped", flush=True)
        return []
    items, token = [], None
    for _ in range(pages):
        r = yt.playlistItems().list(part="snippet", playlistId="UU" + channel_id[2:], maxResults=50,
                                    pageToken=token).execute()
        items += [it for it in r.get("items", []) if match.lower() in it["snippet"]["title"].lower()]
        token = r.get("nextPageToken")
        if not token:
            break
    ids = [it["snippet"]["resourceId"]["videoId"] for it in items]
    stats = {}
    for i in range(0, len(ids), 50):
        for v in yt.videos().list(part="statistics,contentDetails", id=",".join(ids[i:i + 50])).execute()["items"]:
            stats[v["id"]] = {"views": int(v["statistics"].get("viewCount", 0)),
                              "duration": v["contentDetails"]["duration"]}
    out = []
    for it in items:
        s = it["snippet"]
        vid = s["resourceId"]["videoId"]
        out.append({"kind": "official", "title": s["title"], "date": s["publishedAt"][:10], "id": vid,
                    "url": f"https://www.youtube.com/watch?v={vid}", "views": stats.get(vid, {}).get("views", 0),
                    "duration": stats.get(vid, {}).get("duration", ""),
                    "text": re.sub(r"\s+", " ", s["description"])[:600]})
    return out


def iso_seconds(d):
    m = re.fullmatch(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", d or "")
    return sum(int(x or 0) * k for x, k in zip(m.groups(), (3600, 60, 1))) if m else 0


def transcripts(official, n=8, max_s=240):
    """What the official trailers and clips actually SAY, with times. The script may quote this dialogue (it is the
    studio's own material), and the render step uses the times to put each moment exactly where it belongs.
    Only short promo uploads (<= 4 min: trailers, spots, clips); podcasts and UK duplicates are skipped."""
    import subprocess
    import sys
    from clip_cut import groq_audio
    pool = [o for o in official if 0 < iso_seconds(o["duration"]) <= max_s and "uk cinemas" not in o["title"].lower()]
    pool.sort(key=lambda o: -o["views"])
    audio = WORK / "audio"
    audio.mkdir(exist_ok=True)
    out = []
    for o in pool[:n]:
        mp3 = audio / f"{o['id']}.mp3"
        done = load(WORK / "transcripts" / f"{o['id']}.json")
        if done:                                     # already transcribed on an earlier run: reuse, no re-upload
            lines = " ".join(f"[{s['start']:.0f}s] {s['text']}" for s in done["segments"])
            out.append({"kind": "dialogue", "title": f"Dialogue heard in the official upload: {o['title']}",
                        "id": o["id"], "url": o["url"], "date": o["date"], "text": lines[:2200]})
            continue
        if not mp3.exists():
            r = subprocess.run([sys.executable, "-m", "yt_dlp", "-q", "--no-warnings", "-f", "bestaudio", "-x",
                                "--audio-format", "mp3", "--audio-quality", "64K", "-o", str(audio / "%(id)s.%(ext)s"),
                                o["url"]], capture_output=True, text=True)
            if r.returncode or not mp3.exists():
                print(f"  audio failed: {o['title'][:50]} ({r.stderr.strip()[-120:]})", flush=True)
                continue
        res = groq_audio(mp3, translate=False)
        segs = [{"start": round(s["start"], 2), "end": round(s["end"], 2), "text": s["text"].strip()}
                for s in res.get("segments", []) if s.get("text", "").strip()]
        save(WORK / "transcripts" / f"{o['id']}.json", {"id": o["id"], "title": o["title"], "segments": segs,
                                                       "words": res.get("words", [])})
        lines = " ".join(f"[{s['start']:.0f}s] {s['text']}" for s in segs)
        out.append({"kind": "dialogue", "title": f"Dialogue heard in the official upload: {o['title']}",
                    "id": o["id"], "url": o["url"], "date": o["date"], "text": lines[:2200]})
        print(f"  transcribed: {o['title'][:60]} ({len(segs)} lines)", flush=True)
    return out


def _rss(url, days):
    raw = http(url, {"User-Agent": "Mozilla/5.0"}, raw=True).decode("utf-8", "replace")
    now = datetime.datetime.now(datetime.timezone.utc)
    out = []
    for it in re.findall(r"<item>(.*?)</item>", raw, re.S):
        title = html.unescape(re.search(r"<title>(.*?)</title>", it, re.S).group(1)).strip()
        d = re.search(r"<description>(.*?)</description>", it, re.S)
        desc = html.unescape(re.sub(r"<[^>]+>", " ", html.unescape(d.group(1)))).strip() if d else ""
        link = re.search(r"<link>(.*?)</link>", it, re.S)
        pub = re.search(r"<pubDate>(.*?)</pubDate>", it)
        when = email.utils.parsedate_to_datetime(pub.group(1)) if pub else now
        if when.tzinfo is None:
            when = when.replace(tzinfo=datetime.timezone.utc)
        if (now - when).days > days:
            continue
        summary = desc if desc and desc[:40].lower() not in title.lower() else ""
        out.append({"kind": "news", "title": title, "date": when.strftime("%Y-%m-%d"),
                    "url": html.unescape(link.group(1)).strip() if link else "", "text": summary[:400]})
    return out


def news_sources(topic, days=30, n=30):
    q = urllib.parse.quote(f'"{topic}"')
    items = []
    for url in (f"https://www.bing.com/news/search?q={q}&format=rss",
                f"https://news.google.com/rss/search?q={q}+when:{days}d&hl=en-US&gl=US&ceid=US:en"):
        try:
            items += _rss(url, days)
        except Exception as e:                       # noqa: BLE001 - one feed down is fine
            print(f"  news feed unavailable: {str(e)[:80]}", flush=True)
    seen, out = set(), []
    for t in sorted(items, key=lambda x: x["date"], reverse=True):
        k = re.sub(r"[^a-z]", "", t["title"].lower())[:50]
        if k not in seen:
            seen.add(k)
            out.append(t)
    return out[:n]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("topic")
    ap.add_argument("--match", required=True, help="word every official upload title must contain")
    ap.add_argument("--channel", required=True, help="the rights holder's YouTube channel id")
    a = ap.parse_args()
    WORK.mkdir(parents=True, exist_ok=True)
    srcs = wiki_sources(a.topic)
    print(f"  wikipedia: {len(srcs)} sections", flush=True)
    off = official_sources(a.match, a.channel)
    print(f"  official uploads: {len(off)}", flush=True)
    said = transcripts(off)
    news = news_sources(a.topic)
    print(f"  news: {len(news)}", flush=True)
    allsrc = srcs + off + said + news
    for i, s in enumerate(allsrc, 1):
        s["n"] = i
    searches = []
    for q in (a.topic, f"{a.topic} explained", f"{a.topic} everything"):
        try:
            searches += [p for p in search_phrases(q, n=10) if p not in searches]
        except Exception as e:                       # noqa: BLE001
            print(f"  search suggestions unavailable: {e}", flush=True)
    save(WORK / "sources.json", {"topic": a.topic, "made": datetime.date.today().isoformat(),
                                 "searches": searches, "sources": allsrc})
    print(f"{len(allsrc)} sources -> {WORK / 'sources.json'}", flush=True)


if __name__ == "__main__":
    main()
