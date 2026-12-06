"""Runs on the OWNER'S PC once a week: pick this week's official studio clips, subtitle them, cut the moments and
queue them in the PRIVATE repo sunnyzgohar/playright-clips for the GitHub job (2 Shorts a day).

Why the PC: YouTube refuses downloads from GitHub's data-centre machines. From a home connection this is ordinary
viewing traffic. Only the cut moments (a few MB each) leave the PC, and only into the PRIVATE queue repo - never the
public pipeline repo, because it is the studios' footage.

Leaves NOTHING behind: the queue is cloned into a temp folder, and that and work/ are deleted at the end, also on
failure. A clip whose download fails (some YouTube servers are unreachable from this connection) is skipped and the
next pick is tried.

    python local/fetch_clips.py              # top the queue up to 14 moments (one week at 2 a day)
    python local/fetch_clips.py --top-up 4   # e.g. a quick test

Needs: GROQ_API_KEY in the environment (Whisper subtitles + moment picking), python, yt-dlp, node, ffmpeg on PATH.
"""
import argparse
import datetime
import json
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WORK = ROOT / "work"
REPO = "https://github.com/sunnyzgohar/playright-clips"


def sh(cmd, cwd=None):
    print("+", " ".join(str(c) for c in cmd), flush=True)
    subprocess.run(cmd, check=True, cwd=cwd)


def push(clips):
    for attempt in range(5):
        if subprocess.run(["git", "pull", "-q", "--rebase"], cwd=clips).returncode == 0 and \
                subprocess.run(["git", "push", "-q"], cwd=clips).returncode == 0:
            return
        print(f"push attempt {attempt + 1} failed, retrying in 30 s", flush=True)
        time.sleep(30)
    raise SystemExit("could not push the queue after 5 attempts")


def wipe(path):
    def unlock(func, p, _exc):
        Path(p).chmod(stat.S_IWRITE)
        func(p)
    if Path(path).exists():
        shutil.rmtree(path, onexc=unlock) if sys.version_info >= (3, 12) else shutil.rmtree(path, onerror=unlock)


def stay_awake(on):
    """The first batch (2026-12-06) froze for 16 h because the PC went to sleep mid-download. While the batch runs,
    ask Windows not to sleep; normal sleep settings apply again as soon as it ends."""
    if sys.platform == "win32":
        import ctypes
        ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001
        ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | (ES_SYSTEM_REQUIRED if on else 0))


def main():
    stay_awake(True)
    try:
        run_batch()
    finally:
        stay_awake(False)


def run_batch():
    ap = argparse.ArgumentParser()
    ap.add_argument("--top-up", type=int, default=14, help="queue until this many moments are waiting")
    a = ap.parse_args()
    tmp = Path(tempfile.mkdtemp(prefix="playright_queue_"))
    clips = tmp / "clips"
    try:
        sh(["git", "clone", "-q", "--depth", "1", REPO, str(clips)])
        sh(["git", "config", "user.name", "Sunny Gohar"], cwd=clips)
        sh(["git", "config", "user.email", "sunnyzgohar@users.noreply.github.com"], cwd=clips)
        used_path = clips / "used.json"
        used = json.loads(used_path.read_text(encoding="utf-8")) if used_path.exists() else []
        waiting = len([d for d in (clips / "queue").glob("*") if d.is_dir()]) if (clips / "queue").exists() else 0
        need = max(0, a.top_up - waiting)
        print(f"{waiting} moment(s) waiting; queueing {need} more", flush=True)
        if not need:
            return
        # ask for extra picks: some downloads fail on this connection and are skipped
        WORK.mkdir(exist_ok=True)
        rc = subprocess.run([sys.executable, "-u", str(ROOT / "scripts" / "clip_find.py"), str(used_path),
                             str(need + 6)]).returncode
        if rc:
            raise SystemExit("could not list the studio channels (offline?) - try again later")
        picks = json.loads((WORK / "picks.json").read_text(encoding="utf-8"))
        made = failed = 0
        for p in picks:
            if made >= need:
                break
            pf = tmp / "pick.json"
            pf.write_text(json.dumps(p, ensure_ascii=False), encoding="utf-8")
            if subprocess.run([sys.executable, "-u", str(ROOT / "scripts" / "clip_cut.py"), str(pf)]).returncode:
                failed += 1
                print(f"skipping {p['id']} ({p['title'][:50]}): download or cut failed", flush=True)
                for f in WORK.glob("*"):                  # keep picks.json, drop this clip's files
                    if f.name != "picks.json":
                        f.unlink() if f.is_file() else wipe(f)
                continue
            item = clips / "queue" / f"{datetime.datetime.now():%Y%m%d_%H%M%S}_{p['id']}"
            item.mkdir(parents=True)
            for name in ("moment.mp4", "subs.json", "source.json"):
                shutil.copy2(WORK / name, item / name)
            used.append(p["id"])
            used_path.write_text(json.dumps(used, indent=1), encoding="utf-8")
            sh(["git", "add", "-A", "queue", "used.json"], cwd=clips)
            sh(["git", "commit", "-q", "-m", f"Queue moment: {p['title'][:60]}"], cwd=clips)
            made += 1
            print(f"queued {item.name} ({made}/{need})", flush=True)
            for f in WORK.glob("*"):
                if f.name != "picks.json":
                    f.unlink() if f.is_file() else wipe(f)
            if made % 4 == 0:
                push(clips)                               # a dropped line can't lose hours of work
        print(f"queued {made}, skipped {failed}", flush=True)
        push(clips)
    finally:
        wipe(WORK)
        wipe(tmp)
        print("cleaned up: no clips left on this PC", flush=True)


if __name__ == "__main__":
    main()
