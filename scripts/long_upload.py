"""Long video, upload step: PRIVATE upload for the owner's review; public only on the owner's word.

    PLAYRIGHT_WORK=<video folder> python scripts/long_upload.py --title "..." --thumb thumbs/thumb_a.jpg
    PLAYRIGHT_WORK=<video folder> python scripts/long_upload.py --publish VIDEO_ID [--at 2026-12-15T13:00:00Z]

Upload: WORK/render/final.mp4 with the title, description (script meta + chapters + sources + credits), tags,
custom thumbnail (needs a phone-verified channel) and WORK/render/captions.srt as English captions. Then it waits
for YouTube's processing and the copyright check (a blocked video never goes public). It always stays PRIVATE:
the owner watches it first. --publish makes it public (now, or scheduled with --at).
Env: YT_TOKEN_FILE or YOUTUBE_TOKEN_JSON (the Playright Vault channel's own token). Quota: upload 1,600 +
thumbnail 50 + captions 400 units.
"""
import argparse
import json
import re

from googleapiclient.http import MediaFileUpload

from bb_news import youtube
from clip_upload import watch_for_block
from common import WORK, load, save

ENTERTAINMENT = "24"


def description(script, pack, chapters_txt):
    m = script.get("meta") or {}
    by_n = {s["n"]: s for s in pack["sources"]}
    cited = sorted({n for c in script["chapters"] for ln in c["lines"] for n in (ln.get("src") or [])})
    news = [by_n[n]["title"] for n in cited if by_n[n]["kind"] == "news"][:6]
    wiki = any(by_n[n]["kind"] == "wiki" for n in cited)
    official = sorted({by_n[n]["url"] for c in script["chapters"] for ln in c["lines"]
                       for n in [ln.get("show")] if n and by_n.get(n, {}).get("url")})
    parts = [m.get("description", "").strip(), "", "Chapters:", chapters_txt.strip(), "",
             "Sources:"]
    if wiki:
        parts.append("- Wikipedia: " + pack["topic"])
    parts += [f"- {t}" for t in news]
    parts += ["", "Footage: official Marvel Entertainment uploads, used for commentary:"] + official[:8]
    parts += ["", "Narration: the channel owner's voice, generated with IndexTTS2 (bilibili Index team).",
              "", " ".join("#" + re.sub(r"[^A-Za-z0-9]", "", t.title()) for t in m.get("tags", [])[:3])]
    return "\n".join(parts)[:4900]


def upload(a):
    yt = youtube()
    me = yt.channels().list(part="snippet", mine=True).execute()["items"][0]
    if "playright" not in me["snippet"]["title"].lower():
        raise SystemExit("refusing: this login is not the Playright Vault channel")
    script, pack = load(WORK / "script.json"), load(WORK / "sources.json")
    chapters = (WORK / "render" / "chapters.txt").read_text(encoding="utf-8")
    title = a.title or (script.get("meta", {}).get("titles") or [script["video"]])[0]
    tags = list(dict.fromkeys(script.get("meta", {}).get("tags", []) + pack.get("searches", [])))[:15]
    body = {"snippet": {"title": title[:100], "description": description(script, pack, chapters),
                        "tags": tags, "categoryId": ENTERTAINMENT, "defaultLanguage": "en",
                        "defaultAudioLanguage": "en"},
            "status": {"privacyStatus": "private", "selfDeclaredMadeForKids": False,
                       "containsSyntheticMedia": bool(a.synthetic)}}
    req = yt.videos().insert(part="snippet,status", body=body,
                             media_body=MediaFileUpload(str(WORK / "render" / "final.mp4"), mimetype="video/mp4",
                                                        resumable=True, chunksize=16 * 1024 * 1024))
    resp = None
    while resp is None:
        status, resp = req.next_chunk()
        if status:
            print(f"  uploaded {status.progress() * 100:.0f}%", flush=True)
    vid = resp["id"]
    print(f"uploaded PRIVATE: https://youtu.be/{vid}", flush=True)
    if a.thumb:
        try:
            yt.thumbnails().set(videoId=vid, media_body=MediaFileUpload(str(WORK / a.thumb))).execute()
            print("  thumbnail set", flush=True)
        except Exception as e:                       # noqa: BLE001
            print(f"  thumbnail NOT set ({str(e)[:160]}) - custom thumbnails need a phone-verified channel: "
                  "youtube.com/verify, then set it in Studio", flush=True)
    srt = WORK / "render" / "captions.srt"
    if srt.exists():
        try:
            yt.captions().insert(part="snippet", body={"snippet": {"videoId": vid, "language": "en",
                                                                   "name": "English", "isDraft": False}},
                                 media_body=MediaFileUpload(str(srt), mimetype="application/octet-stream")).execute()
            print("  English captions added", flush=True)
        except Exception as e:                       # noqa: BLE001
            print(f"  captions NOT added: {str(e)[:160]}", flush=True)
    blocked = watch_for_block(yt, vid, 20)
    save(WORK / "uploaded.json", {"video_id": vid, "title": title, "blocked": blocked})
    if blocked:
        print(f"COPYRIGHT BLOCK: {blocked} - it stays private", flush=True)
    else:
        print(f"no block found. Watch it privately: https://youtu.be/{vid} - publish with --publish {vid}",
              flush=True)


def publish(a):
    yt = youtube()
    status = {"privacyStatus": "public", "selfDeclaredMadeForKids": False,
              "containsSyntheticMedia": bool(a.synthetic)}
    if a.at:
        status = {"privacyStatus": "private", "publishAt": a.at, "selfDeclaredMadeForKids": False,
                  "containsSyntheticMedia": bool(a.synthetic)}
    yt.videos().update(part="status", body={"id": a.publish, "status": status}).execute()
    print(f"{'scheduled for ' + a.at if a.at else 'PUBLIC now'}: https://youtu.be/{a.publish}", flush=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--title")
    ap.add_argument("--thumb", help="path inside WORK, e.g. thumbs/thumb_a_doom_mask.jpg")
    ap.add_argument("--synthetic", action="store_true", help="tick YouTube's altered/synthetic content label")
    ap.add_argument("--publish", help="make this video public (only after the owner approved it)")
    ap.add_argument("--at", help="with --publish: schedule instead, ISO time in UTC")
    a = ap.parse_args()
    publish(a) if a.publish else upload(a)


if __name__ == "__main__":
    main()
