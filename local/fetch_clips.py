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
import os
import shutil
import socket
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


def ls_dirs(clips, folder):
    """Folder names under queue/ or done/ as GitHub has them. The clone is sparse (no queued videos are
    downloaded: 2026-12-12 the full clone of ~11 moments failed 4 times on the home line), so ask git, not the disk."""
    r = subprocess.run(["git", "ls-tree", "-d", "--name-only", "HEAD", f"{folder}/"], cwd=clips,
                       capture_output=True, text=True)
    return {Path(n).name for n in r.stdout.split()}


# Moments that were cut but could not be pushed (connection down at the end) wait here for the next run. On
# 2026-12-06 a finished Bigg Boss moment was lost because the cleanup deleted the unpushed clone.
PENDING = Path(os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()) / "playright_pending_queue"


def resync(clips):
    """Another batch pushed in between and both changed used.json, so the rebase conflicts (2026-12-10: four
    moments stuck). Instead of a git merge: keep our queue folders, take GitHub's state, put ours back on top and
    merge the used lists."""
    git = lambda *a: subprocess.run(["git", *a], cwd=clips, capture_output=True)  # noqa: E731
    git("rebase", "--abort")
    if git("fetch", "-q", "origin").returncode:
        return False
    keep = Path(tempfile.mkdtemp(prefix="playright_resync_"))
    try:
        mine = [d for d in (clips / "queue").glob("*") if d.is_dir()]
        for d in mine:
            shutil.copytree(d, keep / d.name)
        used = json.loads((clips / "used.json").read_text(encoding="utf-8"))
        git("reset", "-q", "--hard", "@{u}")
        theirs_used = json.loads((clips / "used.json").read_text(encoding="utf-8")) \
            if (clips / "used.json").exists() else []
        done = ls_dirs(clips, "done")
        for d in keep.iterdir():
            # already made into a Short meanwhile -> don't queue it again
            if d.name not in done and not (clips / "queue" / d.name).exists():
                shutil.copytree(d, clips / "queue" / d.name)
        merged = theirs_used + [u for u in used if u not in theirs_used]
        (clips / "used.json").write_text(json.dumps(merged, indent=1), encoding="utf-8")
        git("add", "-A", "queue", "used.json")
        git("commit", "-q", "-m", "Queue moments (re-applied after a parallel batch)")
        return True
    finally:
        wipe(keep)


def push(clips):
    for attempt in range(5):
        pulled = subprocess.run(["git", "pull", "-q", "--rebase"], cwd=clips).returncode == 0 or resync(clips)
        if pulled and subprocess.run(["git", "push", "-q"], cwd=clips).returncode == 0:
            return True
        print(f"push attempt {attempt + 1} failed, retrying in 30 s", flush=True)
        time.sleep(30)
    return False


def push_pending():
    """Push moments a previous run could not. True = nothing left waiting."""
    if not PENDING.exists():
        return True
    print("pushing moments left over from the last run", flush=True)
    if wait_for_internet() and push(PENDING):
        wipe(PENDING)
        return True
    return False


def online(host="www.youtube.com"):
    try:
        socket.getaddrinfo(host, 443)
        return True
    except OSError:
        return False


def wait_for_internet(limit_s=1800):
    """The home connection drops for minutes at a time (2026-12-06: 3 KB/s, resets, DNS failures). Pause instead
    of failing clip after clip; give up after limit_s."""
    waited = 0
    while not online():
        if waited >= limit_s:
            return False
        if waited == 0:
            print("offline - waiting for the internet to come back", flush=True)
        time.sleep(30)
        waited += 30
    return True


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


LOCK = PENDING.parent / "playright_batch.lock"


def pid_alive(pid):
    """True if that process still runs a Python batch (Windows tasklist; PIDs get reused, so check the name)."""
    if not pid.isdigit():
        return False
    r = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"], capture_output=True, text=True)
    return "python" in r.stdout.lower()


def main():
    # one batch at a time: on 2026-12-10 the scheduled batch and a manual one ran together, shared work/ and
    # fought over the queue. A lock older than 12 h is from a crashed run and is ignored.
    if LOCK.exists() and time.time() - LOCK.stat().st_mtime < 12 * 3600 and pid_alive(LOCK.read_text().strip()):
        raise SystemExit(f"another batch is running (lock {LOCK}) - not starting a second one")
    # a lock whose process is gone was left by a batch that was killed (2026-12-20: window closed / PC asleep,
    # and the lock then blocked every batch for 12 hours) - take it over
    LOCK.write_text(str(os.getpid()))
    stay_awake(True)
    try:
        run_batch()
    finally:
        stay_awake(False)
        LOCK.unlink(missing_ok=True)


def run_batch():
    ap = argparse.ArgumentParser()
    ap.add_argument("--top-up", type=int, default=28, help="queue until this many moments are waiting "
                    "(4 a day x 7 days, so a week with the PC off still posts)")
    ap.add_argument("--front", action="store_true",
                    help="post these before what is already waiting (hot topic that can't wait for the queue)")
    a = ap.parse_args()
    if not push_pending():
        raise SystemExit("still cannot push last run's moments (offline?) - they are kept; try again later")
    tmp = Path(tempfile.mkdtemp(prefix="playright_queue_"))
    clips = tmp / "clips"
    pushed = True
    try:
        for attempt in range(3):                          # this line drops mid-clone sometimes (2026-12-12)
            try:
                # sparse + no blobs: only used.json is downloaded, never the queued videos
                sh(["git", "clone", "-q", "--depth", "1", "--filter=blob:none", "--sparse", REPO, str(clips)])
                break
            except subprocess.CalledProcessError:
                wipe(clips)
                if attempt == 2 or not wait_for_internet():
                    raise
                print(f"clone failed (try {attempt + 1}/3) - retrying", flush=True)
                time.sleep(30)
        sh(["git", "config", "user.name", "Sunny Gohar"], cwd=clips)
        sh(["git", "config", "user.email", "sunnyzgohar@users.noreply.github.com"], cwd=clips)
        used_path = clips / "used.json"
        used = json.loads(used_path.read_text(encoding="utf-8")) if used_path.exists() else []
        waiting = len(ls_dirs(clips, "queue"))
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
        made = failed = streak = 0
        for p in picks:
            if made >= need:
                break
            if streak >= 3:
                # three in a row failing means the connection is bad, not the clips (the first batch skipped 17
                # trailers in 11 minutes this way): stop and leave the rest for the next run
                print("3 downloads in a row failed - the connection looks bad; stopping, try again later", flush=True)
                break
            if not wait_for_internet():
                print("still offline after 30 min - stopping", flush=True)
                break
            pf = tmp / "pick.json"
            pf.write_text(json.dumps(p, ensure_ascii=False), encoding="utf-8")
            if subprocess.run([sys.executable, "-u", str(ROOT / "scripts" / "clip_cut.py"), str(pf)]).returncode:
                failed += 1
                streak += 1
                print(f"skipping {p['id']} ({p['title'][:50]}): download or cut failed", flush=True)
                for f in WORK.glob("*"):                  # keep picks.json, drop this clip's files
                    if f.name != "picks.json":
                        f.unlink() if f.is_file() else wipe(f)
                continue
            # the GitHub job takes the alphabetically first folder: "0_" sorts before the dated names
            item = clips / "queue" / f"{'0_' if a.front else ''}{datetime.datetime.now():%Y%m%d_%H%M%S}_{p['id']}"
            sh(["git", "sparse-checkout", "add", f"queue/{item.name}"], cwd=clips)   # so git add sees it
            item.mkdir(parents=True)
            for name in ("moment.mp4", "subs.json", "source.json"):
                shutil.copy2(WORK / name, item / name)
            used.append(p["id"])
            used_path.write_text(json.dumps(used, indent=1), encoding="utf-8")
            sh(["git", "add", "-A", "queue", "used.json"], cwd=clips)
            sh(["git", "commit", "-q", "-m", f"Queue moment: {p['title'][:60]}"], cwd=clips)
            made += 1
            streak = 0
            print(f"queued {item.name} ({made}/{need})", flush=True)
            for f in WORK.glob("*"):
                if f.name != "picks.json":
                    f.unlink() if f.is_file() else wipe(f)
            pushed = False
            if made % 4 == 0:
                pushed = push(clips)                      # a dropped line can't lose hours of work
        print(f"queued {made}, skipped {failed}", flush=True)
        if not pushed:
            pushed = push(clips)
    finally:
        wipe(WORK)
        if not pushed and clips.exists():
            wipe(PENDING)
            shutil.move(str(clips), str(PENDING))
            print(f"could not push - {made} moment(s) kept in {PENDING}; the next run pushes them", flush=True)
        wipe(tmp)
        print("cleaned up" + ("" if pushed else " (except the unpushed moments)"), flush=True)
    if not pushed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
