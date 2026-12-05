"""Step 7 - upload the Short to PLAYRIGHT VAULT and schedule it.

Login: env YOUTUBE_TOKEN_JSON (the channel's own authorized-user token). Refuses any other channel.
Owner decisions 2026-12-05: auto-post when the quality check passed; NO synthetic-media label (owner's choice). The
voice model's licence still requires its credit line, and TMDB's terms require their notice - both go in the
description, together with the sources the facts came from.

Quota: shares the channel's Cloud project with the clip pipeline (3 clips + 2 commentary = 5 x 1,600 of 10,000).
"""
import datetime
import json
import os
import random
import re

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

from common import WORK, load, save

HIGGS = ("Built with Higgs Materials licensed from Boson AI USA, Inc., Copyright Boson AI USA, Inc., All Rights "
         "Reserved and Meta Llama 3 licensed under the Meta Llama 3 Community License, Copyright Meta Platforms, "
         "Inc., All Rights Reserved.")
TMDB_NOTICE = "This product uses the TMDB API but is not endorsed or certified by TMDB."
ENTERTAINMENT = "24"


def publish_time(slot, delay_hours, jitter_min=30):
    """Each scheduled run aims at its own daily slot (UTC "HH:MM"), +-30 min so times vary. A late run publishes
    1 h-1 h 20 min after upload instead - never in the past. Manual runs: delay_hours after upload."""
    now = datetime.datetime.now(datetime.timezone.utc)
    if slot:
        h, m = (int(x) for x in slot.split(":"))
        target = now.replace(hour=h, minute=m, second=0, microsecond=0) + datetime.timedelta(
            minutes=random.randint(-jitter_min, jitter_min))
        if target < now + datetime.timedelta(hours=1):
            target = now + datetime.timedelta(minutes=60 + random.randint(0, 20))
    else:
        target = now + datetime.timedelta(hours=delay_hours)
    return target.replace(microsecond=0).isoformat().replace("+00:00", "Z")


def hashtags(topic, niche):
    base = {"movies_tv": ["#movies", "#tvshow", "#entertainment"], "viral": ["#viral", "#trending", "#popculture"],
            "gaming": ["#gaming", "#games", "#gamingnews"]}.get(niche, ["#entertainment"])
    own = "#" + re.sub(r"[^A-Za-z0-9]", "", topic.split("(")[0].title())[:30]
    return [own] + base + ["#shorts"]


def main():
    raw = os.environ.get("YOUTUBE_TOKEN_JSON", "").strip()
    if not raw:
        raise SystemExit("YOUTUBE_TOKEN_JSON is not set")
    info = json.loads(raw)
    creds = Credentials.from_authorized_user_info(info, info.get("scopes"))
    yt = build("youtube", "v3", credentials=creds, cache_discovery=False)
    me = yt.channels().list(part="snippet", mine=True).execute()["items"][0]
    if "playright" not in me["snippet"]["title"].lower():
        raise SystemExit("refusing: this login is not the Playright Vault channel")

    script = load(WORK / "script.json")
    topic = load(WORK / "topic.json")
    images = load(WORK / "images.json", [])
    check = load(WORK / "check.json", {"ok": False, "problems": ["not checked"]})
    strip = lambda t: re.sub(r"\[[a-z-]+\]\s*", "", t)
    title = re.sub(r"\s+", " ", script["title"]).strip()[:88] + " #shorts"
    tags = hashtags(topic["title"], topic["niche"])
    credits = sorted({i["credit"] for i in images if i["source"] != "TMDB"})
    lines = [strip(script["lines"][0]["text"]), "", strip(script["lines"][-1]["text"]) + " Tell me in the comments!",
             "", "Sources: " + "; ".join(s["name"] for s in script.get("sources", [])) if script.get("sources") else "",
             "Commentary and opinion by Playright Vault.", ""]
    if any(i["source"] == "TMDB" for i in images):
        lines.append("Images: TMDB. " + TMDB_NOTICE)
    if credits:
        lines.append("; ".join(credits[:8]))
    lines += ["", " ".join(tags), "", "Voice: " + HIGGS]
    desc = "\n".join(l for l in lines if l is not None)[:4900]

    status = {"privacyStatus": "private", "selfDeclaredMadeForKids": False, "containsSyntheticMedia": False}
    auto = os.environ.get("AUTO_PUBLISH", "") == "1"
    publish_at = None
    if auto and check["ok"]:
        publish_at = publish_time(os.environ.get("PUBLISH_SLOT_UTC", ""),
                                  float(os.environ.get("PUBLISH_DELAY_HOURS", "2")))
        status["publishAt"] = publish_at
    body = {"snippet": {"title": title, "description": desc, "categoryId": ENTERTAINMENT, "defaultLanguage": "en",
                        "defaultAudioLanguage": "en", "tags": [t.lstrip("#") for t in tags][:12]},
            "status": status}
    media = MediaFileUpload(str(WORK / "short.mp4"), mimetype="video/mp4", resumable=True, chunksize=8 * 1024 * 1024)
    req = yt.videos().insert(part="snippet,status", body=body, media_body=media)
    resp = None
    while resp is None:
        _, resp = req.next_chunk()
    vid = resp["id"]
    save(WORK / "uploaded.json", {"video_id": vid, "title": title, "publish_at": publish_at})
    if publish_at:
        print(f"uploaded: {title} -> https://youtu.be/{vid} - goes PUBLIC at {publish_at} UTC", flush=True)
    elif auto:
        print(f"uploaded PRIVATE and HELD ({'; '.join(check['problems'])}) -> https://youtu.be/{vid}", flush=True)
    else:
        print(f"uploaded PRIVATE: {title} -> https://youtu.be/{vid} (publish it in YouTube Studio)", flush=True)


if __name__ == "__main__":
    main()
