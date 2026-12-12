"""Long video, PC step: download the official footage a long video may use (1080p), with resume.

Owner rule: footage ONLY from the rights holder's own uploads (sources.json "official", short promo uploads -
trailers, spots, clips; no podcasts, no ads, no duplicate UK versions). YouTube refuses these downloads on GitHub's
machines, so this runs on the PC. The files stay on the PC (never committed: the repo is public).

    PLAYRIGHT_WORK=<video folder> python local/long_footage.py
Writes WORK/footage/<id>.mp4 and WORK/footage.json (id -> title, seconds). Re-running only fetches what is missing.
"""
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from common import WORK, load, save  # noqa: E402
from long_research import iso_seconds  # noqa: E402

SKIP = ("uk cinemas", "popcorn", "marvel rivals", "podcast")


def wait_for_internet(limit_s=1800):
    """The home line drops for minutes (2026-12-12: 13 downloads failed in a row on a DNS outage)."""
    import socket
    import time
    waited = 0
    while True:
        try:
            socket.getaddrinfo("www.youtube.com", 443)
            return True
        except OSError:
            if waited >= limit_s:
                return False
            if waited == 0:
                print("offline - waiting for the internet to come back", flush=True)
            time.sleep(30)
            waited += 30


def main():
    pack = load(WORK / "sources.json")
    want = [s for s in pack["sources"] if s["kind"] == "official" and 0 < iso_seconds(s.get("duration")) <= 240
            and not any(w in s["title"].lower() for w in SKIP)]
    want.sort(key=lambda s: -s.get("views", 0))
    first = [x for x in (sys.argv[1].split(",") if len(sys.argv) > 1 else []) if x]
    want.sort(key=lambda s: 0 if s["id"] in first else 1)   # videos the script uses come first
    out_dir = WORK / "footage"
    out_dir.mkdir(parents=True, exist_ok=True)
    have = load(WORK / "footage.json", {})
    excluded = {p.stem for p in (WORK / "footage_excluded").glob("*.mp4")}   # checked by eye: not about the film
    for s in want:
        if s["id"] in excluded:
            continue
        mp4 = out_dir / f"{s['id']}.mp4"
        if mp4.exists():
            have[s["id"]] = {"title": s["title"], "seconds": iso_seconds(s["duration"]), "file": mp4.name}
            continue
        if not wait_for_internet():
            print("still offline after 30 min - stopping; run again later (finished files are kept)", flush=True)
            break
        print(f"downloading {s['title'][:70]} ({iso_seconds(s['duration'])} s)", flush=True)
        try:
            # 10 minutes per video at most: one YouTube server was unreachable from the home line for an hour
            # (2026-12-12), and a stuck download must not hold up the rest
            r = subprocess.run([sys.executable, "-m", "yt_dlp", "-q", "--no-warnings", "--no-playlist",
                                "-f", "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/b[height<=1080]",
                                "--merge-output-format", "mp4", "--retries", "5", "--fragment-retries", "10",
                                "--socket-timeout", "30", "-o", str(out_dir / "%(id)s.%(ext)s"), s["url"]],
                               capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600)
        except subprocess.TimeoutExpired:
            print("  gave up after 10 minutes - try again later", flush=True)
            continue
        if r.returncode or not mp4.exists():
            print(f"  failed: {r.stderr.strip()[-160:]}", flush=True)
            continue
        have[s["id"]] = {"title": s["title"], "seconds": iso_seconds(s["duration"]), "file": mp4.name}
        save(WORK / "footage.json", have)
    save(WORK / "footage.json", have)
    print(f"{len(have)} of {len(want)} official uploads on disk", flush=True)


if __name__ == "__main__":
    main()
