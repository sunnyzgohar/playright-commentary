"""Weekly trend scout: keeps the studio list pointed at what people are actually watching.

Owner rule 2026-12-12: research before posting, and that includes WHICH channels we take clips from - the list must
not go stale. This reads YouTube's own trending charts (US, India, UK; all / film / entertainment / gaming), ranks
the official trailers and clips in them by views per day, and:
  - adds the uploading channel to config/studios.json when it is the rights holder (studio, streamer, TV network,
    record label, game publisher) and is not on the list yet - never fans, re-uploaders, reaction or news channels
    (a manual takedown is a strike). Checked by size (>= 200k subscribers; lookalikes had 85) and by the model;
  - never re-adds a channel the owner disabled (e.g. Star India: blocks every clip);
  - writes state/scout_report.md (also the GitHub run summary) so the owner sees what is hot and what changed.

    python scripts/trend_scout.py [--dry-run]      env YOUTUBE_TOKEN_JSON (or YT_TOKEN_FILE), GROQ_API_KEY
Quota: ~16 units (chart pages + one channels call), far below the daily 10,000.
"""
import datetime
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import ROOT, chat_json  # noqa: E402

from google.auth.transport.requests import Request  # noqa: E402
from google.oauth2.credentials import Credentials  # noqa: E402
from googleapiclient.discovery import build  # noqa: E402

STUDIOS = ROOT / "config" / "studios.json"
REPORT = ROOT / "state" / "scout_report.md"
REGIONS = ("US", "IN", "GB")
CATEGORIES = {"0": "All", "1": "Film", "24": "Entertainment", "20": "Gaming"}
CLIP_WORDS = re.compile(r"(?<![a-z])(trailer|teaser|official clip|first look|reveal)(?![a-z])", re.I)
MIN_HEAT = 300_000          # views per day: only clear hits move the list
MIN_SUBS = 200_000
MAX_ADDS = 5                # per run, so one odd week cannot flood the list

CHECK = """You decide whether YouTube channels are the OFFICIAL rights holder of the trailer they uploaded.
Official = the film studio, distributor, streaming service, TV network, record label that owns the film's music,
or game publisher/platform/awards show that owns the footage. NOT official = fan channels, re-uploaders, trailer
aggregators (e.g. "Movieclips Trailers", "FilmSelect"), reaction, review, news or media outlets (IGN, GameSpot),
meme pages, or anything you are unsure about.

For each channel also give the main spoken language of its trailers' AUDIO: "en" for English, "hi" for anything
else (Hindi, Tamil, Telugu, Kannada, Malayalam, Punjabi, Spanish ...) - non-English is auto-translated to English
subtitles. Judge by the trending titles: an Indian film (Hindi/Tamil/Telugu cast or title) is "hi" even when the
channel is a global brand's regional channel (e.g. Netflix India).

Channels:
{rows}

Return JSON: {{"channels": [{{"id": "...", "official": true/false, "kind": "studio|streamer|tv|label|games|other",
"lang": "en|hi", "reason": "max 12 words"}}]}}"""


def youtube():
    raw = os.environ.get("YOUTUBE_TOKEN_JSON", "").strip()
    info = json.loads(raw) if raw else json.loads(Path(os.environ["YT_TOKEN_FILE"]).read_text(encoding="utf-8-sig"))
    creds = Credentials.from_authorized_user_info(info, info.get("scopes"))
    if not creds.valid:
        creds.refresh(Request())
    return build("youtube", "v3", credentials=creds, cache_discovery=False)


def trending(yt):
    now = datetime.datetime.now(datetime.timezone.utc)
    seen = {}
    for region in REGIONS:
        for cat, cname in CATEGORIES.items():
            kw = dict(part="snippet,statistics", chart="mostPopular", regionCode=region, maxResults=50)
            if cat != "0":
                kw["videoCategoryId"] = cat
            try:
                items = yt.videos().list(**kw).execute().get("items", [])
            except Exception as e:                   # a category can be missing in a region
                print(f"  {region} {cname}: {str(e)[:80]}", flush=True)
                continue
            for v in items:
                sn = v["snippet"]
                pub = datetime.datetime.fromisoformat(sn["publishedAt"].replace("Z", "+00:00"))
                age = max((now - pub).total_seconds() / 86400, 0.25)
                heat = int(v["statistics"].get("viewCount", 0)) / age
                row = seen.setdefault(v["id"], {"id": v["id"], "title": sn["title"], "channel": sn["channelTitle"],
                                                "channel_id": sn["channelId"], "heat": round(heat), "charts": []})
                row["charts"].append(f"{region} {cname}")
    return sorted(seen.values(), key=lambda r: -r["heat"])


def add_channels(entries):
    """Append channel lines to studios.json keeping its hand-made one-line-per-channel layout."""
    text = STUDIOS.read_text(encoding="utf-8")
    m = re.search(r"\n  \],\n  \"skip_title_words\"", text)
    if not m:
        raise SystemExit("studios.json layout changed - cannot add channels safely")
    lines = "".join(",\n    " + json.dumps(e, ensure_ascii=False) for e in entries)
    new = text[:m.start()] + lines + text[m.start():]
    json.loads(new)                                  # never write a broken file
    STUDIOS.write_text(new, encoding="utf-8")


def main():
    dry = "--dry-run" in sys.argv
    cfg = json.loads(STUDIOS.read_text(encoding="utf-8"))
    listed = {c["id"]: c for c in cfg["channels"] if c.get("id")}
    yt = youtube()
    rows = trending(yt)
    clips = [r for r in rows if CLIP_WORDS.search(r["title"]) and r["heat"] >= MIN_HEAT]
    print(f"{len(rows)} trending videos, {len(clips)} official-looking trailers/clips above {MIN_HEAT:,}/day",
          flush=True)

    new_ids = list(dict.fromkeys(r["channel_id"] for r in clips if r["channel_id"] not in listed))
    stats = {}
    for i in range(0, len(new_ids), 50):
        for ch in yt.channels().list(part="snippet,statistics", id=",".join(new_ids[i:i + 50])).execute()["items"]:
            stats[ch["id"]] = {"title": ch["snippet"]["title"],
                               "subs": int(ch["statistics"].get("subscriberCount", 0) or 0)}
    big = [cid for cid in new_ids if stats.get(cid, {}).get("subs", 0) >= MIN_SUBS]
    small = [cid for cid in new_ids if cid not in big]

    verdicts = {}
    if big:
        lines = []
        for cid in big:
            ex = [r["title"] for r in clips if r["channel_id"] == cid][:3]
            lines.append(f'- id {cid}: "{stats[cid]["title"]}", {stats[cid]["subs"]:,} subscribers; trending: '
                         + " | ".join(ex))
        out = chat_json(CHECK.format(rows="\n".join(lines)), temperature=0.1, effort="low")
        verdicts = {v.get("id"): v for v in (out.get("channels") if isinstance(out, dict) else out) or []}

    added, rejected = [], []
    for cid in big:
        v = verdicts.get(cid) or {"official": False, "reason": "no verdict"}
        if v.get("official") and len(added) >= MAX_ADDS:
            rejected.append((stats[cid]["title"], "official, but this week's limit of new channels is reached - "
                                                  "comes up again next week if still trending"))
        elif v.get("official"):
            games = v.get("kind") == "games"
            added.append({"name": stats[cid]["title"], "id": cid, "lang": "hi" if v.get("lang") == "hi" else "en",
                          "max_per_batch": 1,
                          "must_contain": ["trailer", "teaser", "reveal", "gameplay"] if games else ["trailer", "teaser"],
                          "_added": f"{datetime.date.today()} trend scout: {v.get('kind')}, {v.get('reason', '')}"})
        else:
            rejected.append((stats[cid]["title"], v.get("reason", "")))
    rejected += [(stats.get(cid, {}).get("title", cid), f"{stats.get(cid, {}).get('subs', 0):,} subscribers - too "
                  "small to be sure it is official") for cid in small]
    if added and not dry:
        add_channels(added)

    # report for the owner
    today = datetime.date.today()
    md = [f"# Trend scout - {today}", "",
          "What YouTube's trending charts (US, India, UK) show right now, ranked by views per day.", "",
          "## Trending official trailers and clips", "", "| Views/day | Channel | Video | On our list? |",
          "|---:|---|---|---|"]
    for r in clips[:25]:
        ch = listed.get(r["channel_id"])
        if ch:
            on = "disabled by owner" if ch.get("disabled") else "yes"
        else:
            on = "ADDED now" if any(a["id"] == r["channel_id"] for a in added) else "no"
        md.append(f"| {r['heat'] / 1e6:.1f}M | {r['channel']} | {r['title'][:70]} | {on} |")
    md += ["", "## Added to the studio list" + (" (dry run - not written)" if dry else ""), ""]
    md += [f"- {a['name']} ({a['lang']}): {a['_added']}" for a in added] or ["- nothing new this week"]
    md += ["", "## Seen but not added", ""]
    md += [f"- {t}: {why}" for t, why in rejected] or ["- none"]
    md += ["", "## Top of the charts overall (any kind - for format ideas, not clipped)", ""]
    md += [f"- {r['heat'] / 1e6:.1f}M/day - {r['channel']}: {r['title'][:80]}" for r in rows[:15]]
    text = "\n".join(md) + "\n"
    if not dry:
        REPORT.parent.mkdir(exist_ok=True)
        REPORT.write_text(text, encoding="utf-8")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(text)
    sys.stdout.reconfigure(encoding="utf-8")
    print(text, flush=True)


if __name__ == "__main__":
    main()
