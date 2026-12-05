"""Quality gate for a movie/TV clip Short (auto-post only when it passes; otherwise uploaded PRIVATE and held)."""
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import WORK, load, save  # noqa: E402


def probe(args):
    return subprocess.run(["ffmpeg", "-hide_banner", *args, "-f", "null", "-"], capture_output=True, text=True,
                          encoding="utf-8", errors="replace").stderr


def main():
    problems = []
    video = WORK / "short.mp4"
    title = load(WORK / "title.json", {})
    if not video.exists():
        problems.append("no video rendered")
    else:
        dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                                    str(video)], capture_output=True, text=True).stdout.strip() or 0)
        if not 12 <= dur <= 60:
            problems.append(f"length {dur:.1f}s is outside 12-60 s")
        m = re.findall(r"I:\s+(-?[\d.]+) LUFS", probe(["-i", str(video), "-af", "ebur128"]))
        if not m or not -17.5 <= float(m[-1]) <= -10.5:
            problems.append(f"loudness {m[-1] if m else '?'} LUFS is off target (-14)")
        err = probe(["-i", str(video), "-vf", "crop=1080:400:0:660,fps=2,signalstats,"
                     "metadata=print:key=lavfi.signalstats.YAVG", "-an"])
        luma = [float(x) for x in re.findall(r"YAVG=([\d.]+)", err)]
        if not luma or sum(luma) / len(luma) < 12:
            problems.append("the clip area is (nearly) black")
        elif max(luma) - min(luma) < 1.0:
            problems.append("the clip area looks frozen")
    if not title.get("title") or not title.get("screen_text"):
        problems.append("no title written")
    ok = not problems
    save(WORK / "check.json", {"ok": ok, "problems": problems})
    print("quality check: PASS - may auto-publish" if ok else "quality check: HOLD - " + "; ".join(problems),
          flush=True)


if __name__ == "__main__":
    main()
