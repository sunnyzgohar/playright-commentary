"""Bigg Boss news Short, last step: upload PRIVATE, wait for YouTube's checks, publish only if nothing is blocked.

Owner decision 2026-12-10: Star India blocked every earlier Bigg Boss upload, so a news Short never goes public
blind. It is uploaded private; once YouTube has processed it we keep checking for a while; if the video is
rejected or blocked anywhere it stays private (and the run says so), otherwise it is made public.
Limits: the Data API only shows blocks/rejections, not every claim - a claim that only takes the ad money still lets
the video play, which the owner accepted for official material.

    python scripts/bb_upload.py          (env YOUTUBE_TOKEN_JSON; WAIT_MIN default 25)
Writes work/uploaded.json and appends the covered stories to state/bb_done.json.
"""
import datetime
import json
import os
import re
import time

from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

from common import ROOT, WORK, load, save

ENTERTAINMENT = "24"
HISTORY = ROOT / "state" / "bb_done.json"


def status_of(yt, vid):
    v = yt.videos().list(part="status,contentDetails,processingDetails", id=vid).execute()["items"]
    if not v:
        return "gone", {}
    v = v[0]
    st, cd = v["status"], v.get("contentDetails", {})
    if st.get("uploadStatus") in ("rejected", "failed", "deleted"):
        return "blocked", {"uploadStatus": st.get("uploadStatus"), "reason": st.get("rejectionReason")}
    blocked = (cd.get("regionRestriction") or {}).get("blocked") or []
    if blocked:
        return "blocked", {"regions_blocked": len(blocked)}
    if st.get("uploadStatus") == "processed":
        return "ok", {}
    return "processing", {"uploadStatus": st.get("uploadStatus")}


def main():
    info = json.loads(os.environ["YOUTUBE_TOKEN_JSON"])
    yt = build("youtube", "v3", credentials=Credentials.from_authorized_user_info(info, info.get("scopes")),
               cache_discovery=False)
    me = yt.channels().list(part="snippet", mine=True).execute()["items"][0]
    if "playright" not in me["snippet"]["title"].lower():
        raise SystemExit("refusing: this login is not the Playright Vault channel")
    bb = load(WORK / "bb.json")
    title = re.sub(r"\s+", " ", bb["title"].replace("#shorts", "")).strip()[:90] + " #shorts"
    tags = list(dict.fromkeys(bb.get("search_tags", []) + [h.lstrip("#") for h in bb.get("hashtags", [])]
                              + ["Bigg Boss 20", "Bigg Boss 20 news", "Bigg Boss 20 today episode"]))[:15]
    lines = [f"{i}. {st['headline']}" for i, st in enumerate(bb["stories"], 1)]
    desc = "\n".join(["Bigg Boss 20 - aaj ki 3 badi khabrein:", *lines, "",
                      f"Poll: {bb['poll']['question']} A) {bb['poll']['a']}  B) {bb['poll']['b']} - comment karo!",
                      "", " ".join(bb.get("hashtags", []) + ["#shorts"])])[:4900]
    body = {"snippet": {"title": title, "description": desc, "categoryId": ENTERTAINMENT, "defaultLanguage": "hi",
                        "defaultAudioLanguage": "hi", "tags": tags},
            "status": {"privacyStatus": "private", "selfDeclaredMadeForKids": False,
                       "containsSyntheticMedia": False}}       # owner's decision (2026-12-05): don't label
    req = yt.videos().insert(part="snippet,status", body=body,
                             media_body=MediaFileUpload(str(WORK / "short.mp4"), mimetype="video/mp4",
                                                        resumable=True, chunksize=8 * 1024 * 1024))
    resp = None
    while resp is None:
        _, resp = req.next_chunk()
    vid = resp["id"]
    print(f"uploaded PRIVATE: https://youtu.be/{vid}  ({title})", flush=True)

    # wait for processing, then keep watching for a block before going public
    wait_s = float(os.environ.get("WAIT_MIN", "25")) * 60
    t0, processed_at, verdict, detail = time.time(), None, "processing", {}
    while time.time() - t0 < wait_s + 900:
        verdict, detail = status_of(yt, vid)
        if verdict in ("blocked", "gone"):
            break
        if verdict == "ok" and processed_at is None:
            processed_at = time.time()
            print("processed; watching for copyright blocks", flush=True)
        if processed_at and time.time() - processed_at >= wait_s:
            break
        time.sleep(60)
    if verdict == "ok" and processed_at and os.environ.get("NO_PUBLISH"):
        print("no block found - but this is a test run, so it stays PRIVATE for the owner to watch", flush=True)
        verdict = "ok-test"
    elif verdict == "ok" and processed_at:
        yt.videos().update(part="status", body={"id": vid, "status": {
            "privacyStatus": "public", "selfDeclaredMadeForKids": False, "containsSyntheticMedia": False}}).execute()
        print("no block found -> PUBLIC", flush=True)
    else:
        print(f"kept PRIVATE: {verdict} {detail}", flush=True)
    save(WORK / "uploaded.json", {"id": vid, "title": title, "result": "public" if verdict == "ok" and processed_at
                                  else verdict, "detail": detail,
                                  "at": datetime.datetime.now(datetime.timezone.utc).isoformat()})
    done = load(HISTORY, [])
    done += bb.get("covered", [])
    save(HISTORY, done[-60:])
    if verdict == "blocked":
        raise SystemExit("Star India blocked this one too - kept private; see the log")


if __name__ == "__main__":
    main()
