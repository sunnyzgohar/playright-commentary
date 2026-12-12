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
import time  # noqa: E402

ENTERTAINMENT = "24"


def block_state(yt, vid):
    """'blocked: ...', 'ok' (processed, plays everywhere) or 'processing'."""
    items = yt.videos().list(part="status,contentDetails", id=vid).execute()["items"]
    if not items:
        return "blocked: video gone"
    st, cd = items[0]["status"], items[0].get("contentDetails", {})
    if st.get("uploadStatus") in ("rejected", "failed", "deleted"):
        return f"blocked: {st.get('uploadStatus')} {st.get('rejectionReason') or st.get('failureReason') or ''}"
    regions = (cd.get("regionRestriction") or {}).get("blocked") or []
    if regions:
        return f"blocked in {len(regions)} countries"
    return "ok" if st.get("uploadStatus") == "processed" else "processing"


def watch_for_block(yt, vid, minutes):
    """Wait for processing, then watch `minutes` more: Content ID blocks (Star India blocked every Bigg Boss clip)
    land within minutes. The publish time is always >= 1 h after upload, so this ends well before it.
    Returns the block reason, or None. Claims that only take the ad money are fine (owner accepted them)."""
    t0, done_at = time.time(), None
    while time.time() - t0 < (minutes + 20) * 60:
        try:
            s = block_state(yt, vid)
        except Exception as e:                       # a hiccup in the check must not lose the upload
            print(f"  block check hiccup: {e}", flush=True)
            s = "processing"
        if s.startswith("blocked"):
            return s
        if s == "ok" and done_at is None:
            done_at = time.time()
            print("  processed; watching for copyright blocks", flush=True)
        if done_at and time.time() - done_at >= minutes * 60:
            print("  no block found", flush=True)
            return None
        time.sleep(60)
    print("  still processing after the watch window - leaving the schedule as it is", flush=True)
    return None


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
    blocked = None
    if publish_at:
        blocked = watch_for_block(yt, vid, float(os.environ.get("BLOCK_WATCH_MIN", "15")))
        if blocked:
            # owner 2026-12-12: a blocked clip must never go public - drop the schedule, keep it private
            yt.videos().update(part="status", body={"id": vid, "status": {
                "privacyStatus": "private", "selfDeclaredMadeForKids": False,
                "containsSyntheticMedia": False}}).execute()
            print(f"BLOCKED by copyright ({blocked}) - schedule removed, kept PRIVATE: https://youtu.be/{vid}",
                  flush=True)
            publish_at = None
    save(WORK / "uploaded.json", {"video_id": vid, "title": title, "publish_at": publish_at,
                                  "blocked": blocked, "channel": src["channel"]})
    if blocked:
        return
    if publish_at:
        print(f"uploaded: {title} -> https://youtu.be/{vid} - goes PUBLIC at {publish_at} UTC", flush=True)
    elif auto:
        print(f"uploaded PRIVATE and HELD ({'; '.join(check['problems'])}) -> https://youtu.be/{vid}", flush=True)
    else:
        print(f"uploaded PRIVATE: {title} -> https://youtu.be/{vid}", flush=True)


if __name__ == "__main__":
    main()
