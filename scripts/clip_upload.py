"""Upload a movie/TV clip Short to PLAYRIGHT VAULT and schedule it (when the quality check passed).

Login: env YOUTUBE_TOKEN_JSON (the channel's own token). Refuses any other channel. The description credits the
official source (channel, title, link) and says how the subtitles were made. Quota: shares the Cloud project with
the clip pipeline (3 GTA clips + 2 of these = 5 x 1,600 of 10,000 units a day).
"""
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import WORK, load, save  # noqa: E402
from upload import publish_time  # noqa: E402

from google.oauth2.credentials import Credentials  # noqa: E402
from googleapiclient.discovery import build  # noqa: E402
from googleapiclient.http import MediaFileUpload  # noqa: E402
import json  # noqa: E402

ENTERTAINMENT = "24"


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

    src = load(WORK / "source.json")
    t = load(WORK / "title.json")
    check = load(WORK / "check.json", {"ok": False, "problems": ["not checked"]})
    title = re.sub(r"\s+", " ", t["title"]).strip()[:88] + " #shorts"
    tags = t.get("hashtags", []) + ["#movies", "#shorts"]
    how = ("Subtitles: auto-translated from Hindi." if src.get("translated") else "Subtitles: auto-transcribed.")
    desc = "\n".join([
        t.get("context", ""), "",
        f"Official clip from {src['channel']}: {src['title']}",
        src["url"],
        how, "",
        " ".join(tags),
    ])[:4900]
    status = {"privacyStatus": "private", "selfDeclaredMadeForKids": False, "containsSyntheticMedia": False}
    auto = os.environ.get("AUTO_PUBLISH", "") == "1"
    publish_at = None
    if auto and check["ok"]:
        publish_at = publish_time(os.environ.get("PUBLISH_SLOT_UTC", ""),
                                  float(os.environ.get("PUBLISH_DELAY_HOURS", "2")))
        status["publishAt"] = publish_at
    body = {"snippet": {"title": title, "description": desc, "categoryId": ENTERTAINMENT, "defaultLanguage": "en",
                        # real search phrases first (owner rule 2026-12-10: be found in search), then hashtags
                        "tags": list(dict.fromkeys(t.get("search_tags", []) + [x.lstrip("#") for x in tags]))[:15]},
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
        print(f"uploaded PRIVATE: {title} -> https://youtu.be/{vid}", flush=True)


if __name__ == "__main__":
    main()
