"""Quality gate before a Short may go public by itself (owner chose auto-post; this is the safety net).

Writes work/check.json {"ok": bool, "problems": [...]}. upload.py schedules it public only when ok; otherwise it is
uploaded PRIVATE and held for the owner. A held Short is better than a broken one in public.
"""
import re
import subprocess

from common import WORK, load, save


def probe(args):
    return subprocess.run(["ffmpeg", "-hide_banner", *args, "-f", "null", "-"], capture_output=True, text=True,
                          encoding="utf-8", errors="replace").stderr


def main():
    problems = []
    video = WORK / "short.mp4"
    script = load(WORK / "script.json", {})
    if not video.exists():
        problems.append("no video rendered")
    else:
        dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                                    str(video)], capture_output=True, text=True).stdout.strip() or 0)
        if not 20 <= dur <= 60:
            problems.append(f"length {dur:.1f}s is outside 20-60 s")
        m = re.findall(r"I:\s+(-?[\d.]+) LUFS", probe(["-i", str(video), "-af", "ebur128"]))
        if not m or not -17.5 <= float(m[-1]) <= -10.5:
            problems.append(f"loudness {m[-1] if m else '?'} LUFS is off target (-14)")
        err = probe(["-i", str(video), "-vf", "crop=1080:700:0:500,fps=2,signalstats,"
                     "metadata=print:key=lavfi.signalstats.YAVG", "-an"])
        luma = [float(x) for x in re.findall(r"YAVG=([\d.]+)", err)]
        if not luma or sum(luma) / len(luma) < 18:
            problems.append("the picture area is (nearly) black")
        elif max(luma) - min(luma) < 1.0:
            problems.append("the picture area looks frozen")
    lines = script.get("lines", [])
    if len(lines) < 5:
        problems.append(f"only {len(lines)} voice lines")
    if script.get("changed_by_factcheck") is None:
        problems.append("the fact-check pass did not run")
    if any(re.search(r"\[[a-z-]+\]", ln.get("caption", "")) for ln in lines):
        problems.append("a sound tag leaked into the captions")
    ok = not problems
    save(WORK / "check.json", {"ok": ok, "problems": problems})
    print("quality check: PASS - may auto-publish" if ok else "quality check: HOLD - " + "; ".join(problems),
          flush=True)


if __name__ == "__main__":
    main()
