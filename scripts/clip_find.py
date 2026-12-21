"""PC step 1 - list recent uploads of the official studio channels and pick this week's clips.

Pick = most-viewed recent official uploads not used before (views are the audience's own vote), at most
max_per_batch per channel so the week is varied. Bigg Boss channels count only uploads that are about Bigg Boss.

    python scripts/clip_find.py USED_JSON COUNT   -> writes work/picks.json (a list)
Exit 2 = PC offline (stop and try later).
"""
import json
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORK = ROOT / "work"


def proxy_args():
    """Same residential proxy as clip_cut (the GitHub refill); empty on a home connection."""
    import os
    p = os.environ.get("YTDLP_PROXY", "").strip()
    return ["--proxy", p] if p else []


def listing(cid, n):
    for attempt in range(3):
        # approximate_date adds an upload timestamp to each entry, so we can rank by views PER DAY (what is going
        # viral right now) instead of lifetime views, which favours old uploads
        r = subprocess.run([sys.executable, "-m", "yt_dlp", "--flat-playlist", "-J", "--playlist-end", str(n),
                            "--extractor-args", "youtubetab:approximate_date", *proxy_args(),
                            f"https://www.youtube.com/channel/{cid}/videos"],
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        if r.returncode == 0 and r.stdout.strip():
            return json.loads(r.stdout).get("entries") or []
        print(f"  could not list {cid}: {r.stderr.strip()[-160:]}", flush=True)
    return None


def film_key(title):
    """'Spider-Man: Beyond the Spider-Verse - Official Trailer | Excl...' -> 'spider-man: beyond the spider-verse'."""
    head = re.split(r"\s[|–—-]\s|\s[|]|[|]\s", title.lower(), maxsplit=1)[0]
    head = re.sub(r"\b(official|final|new|teaser|trailer|hindi|tamil|telugu|kannada|malayalam|hd|4k)\b", " ", head)
    return re.sub(r"[^a-z0-9:&]+", " ", head).strip()


def video_stats(vid):
    """(view_count, upload timestamp) of one video, or (None, None)."""
    r = subprocess.run([sys.executable, "-m", "yt_dlp", "--skip-download", "--no-warnings", *proxy_args(),
                        "--print", "%(view_count)s %(timestamp)s", f"https://www.youtube.com/watch?v={vid}"],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    parts = (r.stdout.strip().splitlines() or [""])[-1].split()
    num = [int(p) if p.isdigit() else None for p in parts[:2]] + [None, None]
    return num[0], num[1]


def main():
    used_path, count = Path(sys.argv[1]), int(sys.argv[2])
    used = set(json.loads(used_path.read_text(encoding="utf-8"))) if used_path.exists() else set()
    cfg = json.loads((ROOT / "config" / "studios.json").read_text(encoding="utf-8"))
    skip = [w.lower() for w in cfg["skip_title_words"]]
    cands, failures = [], 0
    # "disabled" = owners whose policy is "block"; entries without an id are notes
    cfg["channels"] = [ch for ch in cfg["channels"] if ch.get("id") and not ch.get("disabled")]
    for ch in cfg["channels"]:
        entries = listing(ch["id"], cfg["recent_per_channel"])
        if entries is None:
            failures += 1
            continue
        kept = 0
        for pos, e in enumerate(entries):         # /videos lists newest first: pos 0 = latest upload
            title = e.get("title") or ""
            t = title.lower()
            dur = e.get("duration") or 0
            if e["id"] in used or "/shorts/" in (e.get("url") or ""):
                continue
            # whole words only: "live" must not match "alive", "press" not "impress"
            if not (cfg["min_seconds"] <= dur <= ch.get("max_seconds", cfg["max_seconds"])) or \
                    any(re.search(r"(?<![a-z])" + re.escape(w) + r"(?![a-z])", t) for w in skip):
                continue
            if ch.get("must_contain") and not any(w in t for w in ch["must_contain"]):
                continue
            views = e.get("view_count")
            if views is None and pos < 12:           # only recent uploads: keeps the batch fast
                # the channel listing hides the count on some fresh uploads (seen 2026-12-12: Love & War, 46M
                # views/day, read as 0 and dropped) - ask for that one video instead
                views, ts = video_stats(e["id"])
                if ts and not e.get("timestamp"):
                    e["timestamp"] = ts
            views = views or 0
            age_days = max(0.5, (time.time() - e["timestamp"]) / 86400) if e.get("timestamp") else 30
            focus = next((f for f in cfg.get("focus", []) if f["until"] >= time.strftime("%Y-%m-%d")
                          and any(w in t for w in f["words"])), None)
            cands.append({"id": e["id"], "title": title, "duration": dur, "views": views,
                          "heat": round(views / age_days), "focus": focus["name"] if focus else None,
                          "channel": ch["name"], "channel_id": ch["id"], "lang": ch["lang"],
                          "cap": ch["max_per_batch"], "floor": ch.get("min_per_batch", 0), "pos": pos,
                          "latest_first": bool(ch.get("latest_first")),
                          "url": f"https://www.youtube.com/watch?v={e['id']}"})
            kept += 1
        print(f"  {ch['name']:28s} {kept} usable of {len(entries)} recent", flush=True)
    if failures == len(cfg["channels"]):
        raise SystemExit(2)
    # owner rule 2026-12-10: only what people are watching right now - below the floor nothing is picked at all
    floor = cfg.get("min_heat", 0)
    cold = [c for c in cands if c["heat"] < floor]
    cands = [c for c in cands if c["heat"] >= floor]
    print(f"{len(cands)} candidates above {floor:,} views/day ({len(cold)} too cold)", flush=True)
    cands.sort(key=lambda c: -c["heat"])               # hottest first: views per day since upload
    # one clip per film per batch: the same trailer comes from several channels (Sony, Marvel, Sony India) and in
    # several languages (Love & War Hindi + Telugu) - keep only the hottest copy
    films, unique = set(), []
    for c in cands:
        key = film_key(c["title"])
        if key in films and not c["focus"]:          # focus films (Doomsday): many different official clips wanted
            continue
        films.add(key)
        unique.append(c)
    cands = unique
    per, picks = {}, []
    # hot topics (config "focus", e.g. Avengers: Doomsday until its release): reserved slots, their own cap, so a
    # viral film is not limited by its studio's normal per-batch cap
    for f in cfg.get("focus", []):
        for c in [c for c in cands if c["focus"] == f["name"] and c["heat"] >= f.get("min_heat", 0)][:f["max_per_batch"]]:
            picks.append(c)
            per[f["name"]] = per.get(f["name"], 0) + 1
    # reserved slots first (owner asked for Bigg Boss: its episodes have far fewer views than film trailers and
    # would never win on views alone). Owner 2026-12-06: Bigg Boss = the LATEST episodes, not the most-viewed
    # older ones, so channels marked latest_first pick by upload order.
    for ch in cfg["channels"]:
        mine = [c for c in cands if c["channel"] == ch["name"]]
        if ch.get("latest_first"):
            mine.sort(key=lambda c: c["pos"])
        for c in mine[:ch.get("min_per_batch", 0)]:
            if c in picks:
                continue
            per[c["channel"]] = per.get(c["channel"], 0) + 1
            picks.append(c)
    for c in cands:
        if c in picks:
            continue
        if c["focus"] or per.get(c["channel"], 0) >= c["cap"]:
            continue                                     # focus titles were already taken up to their own cap
        per[c["channel"]] = per.get(c["channel"], 0) + 1
        picks.append(c)
        if len(picks) >= count:
            break
    WORK.mkdir(exist_ok=True)
    (WORK / "picks.json").write_text(json.dumps(picks, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"picked {len(picks)}:", flush=True)
    for p in picks:
        print(f"  {p['heat']:>11,}/day  {p['duration']:>4}s  {p['channel']:24s} {p['title'][:60]}", flush=True)


if __name__ == "__main__":
    main()
