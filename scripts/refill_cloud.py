"""GitHub refill: top up the private moment queue without the owner's PC (owner 2026-12-21: "nothing should be
running on my pc" and "pc off should not block anything").

YouTube blocks downloads from cloud machines, so every yt-dlp call goes through the residential proxy in
YTDLP_PROXY (clip_find / clip_cut add it). Behind the proxy only the audio and the chosen moment are downloaded.
Downloads are spaced out with random pauses and capped per run: a burst of 20 back-to-back downloads is what got the
home connection flagged on 2026-12-20.

    python scripts/refill_cloud.py CLIPS_DIR [--top-up 12] [--max-new 6]
CLIPS_DIR = a checkout of the private queue repo (the workflow checks it out with the deploy key).
Env: YTDLP_PROXY, GROQ_API_KEY.
"""
import argparse
import datetime
import json
import os
import random
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORK = ROOT / "work"


def git(clips, *args, check=True):
    return subprocess.run(["git", *args], cwd=clips, check=check, capture_output=True, text=True)


def push(clips):
    for attempt in range(5):
        if git(clips, "pull", "-q", "--rebase", check=False).returncode == 0 and \
                git(clips, "push", "-q", check=False).returncode == 0:
            return True
        git(clips, "rebase", "--abort", check=False)
        print(f"push attempt {attempt + 1} failed, retrying in 20 s", flush=True)
        time.sleep(20)
    return False


def clear_work():
    for f in WORK.glob("*"):
        if f.name != "picks.json":
            f.unlink() if f.is_file() else shutil.rmtree(f, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("clips")
    ap.add_argument("--top-up", type=int, default=12, help="queue until this many moments wait (3 days at 4 a day)")
    ap.add_argument("--max-new", type=int, default=6, help="at most this many downloads per run")
    a = ap.parse_args()
    clips = Path(a.clips)
    used_path = clips / "used.json"
    used = json.loads(used_path.read_text(encoding="utf-8")) if used_path.exists() else []
    waiting = len([d for d in (clips / "queue").glob("*") if d.is_dir()]) if (clips / "queue").exists() else 0
    need = min(a.max_new, max(0, a.top_up - waiting))
    print(f"{waiting} moment(s) waiting; making {need} now (top-up {a.top_up}, max {a.max_new} a run)", flush=True)
    if not need:
        return
    WORK.mkdir(exist_ok=True)
    if subprocess.run([sys.executable, "-u", str(ROOT / "scripts" / "clip_find.py"), str(used_path),
                       str(need + 4)]).returncode:
        raise SystemExit("could not list the studio channels (proxy down or out of data?)")
    picks = json.loads((WORK / "picks.json").read_text(encoding="utf-8"))
    made = failed = streak = 0
    for p in picks:
        if made >= need or streak >= 3:
            break
        if made or failed:
            pause = random.randint(40, 110)          # look like a person, not a burst
            print(f"  pausing {pause} s", flush=True)
            time.sleep(pause)
        pf = WORK / "_pick.json"
        pf.write_text(json.dumps(p, ensure_ascii=False), encoding="utf-8")
        # one sticky home address per clip: DataImpulse's port 823 rotates on EVERY request, and YouTube's download
        # links only work from the address that asked for them (2026-12-21 test: 3 of 3 moment downloads refused);
        # ports 10000+ keep one address for a while
        env = dict(os.environ)
        base = env.get("YTDLP_PROXY", "")
        if base.rsplit(":", 1)[-1].isdigit():
            env["YTDLP_PROXY"] = f"{base.rsplit(':', 1)[0]}:{random.randint(10000, 10999)}"
        r = subprocess.run([sys.executable, "-u", str(ROOT / "scripts" / "clip_cut.py"), str(pf)], env=env)
        if r.returncode:
            failed += 1
            streak += 1
            print(f"skipping {p['id']} ({p['title'][:50]}): download or cut failed", flush=True)
            clear_work()
            continue
        streak = 0
        item = clips / "queue" / f"{datetime.datetime.utcnow():%Y%m%d_%H%M%S}_{p['id']}"
        item.mkdir(parents=True)
        for name in ("moment.mp4", "subs.json", "source.json"):
            shutil.copy2(WORK / name, item / name)
        used.append(p["id"])
        used_path.write_text(json.dumps(used, indent=1), encoding="utf-8")
        git(clips, "add", "-A", "queue", "used.json")
        git(clips, "commit", "-q", "-m", f"Queue moment (cloud): {p['title'][:60]}")
        made += 1
        print(f"queued {item.name} ({made}/{need})", flush=True)
        clear_work()
        if not push(clips):                           # push each one: a later failure can't lose it
            raise SystemExit("could not push the queue")
    print(f"queued {made}, skipped {failed}", flush=True)
    if streak >= 3:
        raise SystemExit("3 downloads in a row failed - is the proxy blocked or out of data?")


if __name__ == "__main__":
    main()
