"""Voiced hook, step 3 (before clip_render): put the hook in front of the moment.

The hook (owner's voice) plays over the lead-in footage - the seconds just before the moment - with the trailer's own
sound turned down to 15 %; then the moment plays exactly as cut. Without lead-in footage the moment's first frame is
held under the hook. The hook line is shown as the first caption. Updates WORK in place: moment.mp4 (the original is
kept as moment_raw.mp4), subs.json (shifted), source.json (moment_len, hook).

    python scripts/hook_mix.py        (WORK holds moment.mp4, subs.json, source.json, hook.wav, hook.json, leadin.mp4?)
"""
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import WORK  # noqa: E402


def probe(path, entries):
    return subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", entries, "-of",
                           "csv=p=0", str(path)], capture_output=True, text=True).stdout.strip()


def seconds(path):
    return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                                 str(path)], capture_output=True, text=True).stdout.strip() or 0)


def main():
    hook = WORK / "hook.wav"
    if not hook.exists():
        print("no hook.wav - the Short keeps its plain start", flush=True)
        return
    line = json.loads((WORK / "hook.json").read_text(encoding="utf-8"))["line"]
    moment, raw = WORK / "moment.mp4", WORK / "moment_raw.mp4"
    if not raw.exists():
        moment.replace(raw)
    w, h = (int(x) for x in probe(raw, "stream=width,height").split(",")[:2])
    H = round(max(2.5, seconds(hook) + 0.45), 2)
    lead = WORK / "leadin.mp4"
    stereo = "aformat=channel_layouts=stereo:sample_rates=48000"
    fit = f"scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black,setsar=1,fps=30"
    if lead.exists() and seconds(lead) >= 1.0:
        ld = seconds(lead)
        start = max(0.0, ld - H)
        inputs = ["-ss", f"{start:.2f}", "-i", str(lead)]
        pre_v = f"[0:v]{fit},tpad=stop_mode=clone:stop_duration={H:.2f},trim=0:{H:.2f},setpts=PTS-STARTPTS[pv]"
        pre_a = f"[0:a]{stereo},volume=0.15,apad,atrim=0:{H:.2f},asetpts=PTS-STARTPTS[pa0]"
    else:                                             # no footage before the moment: hold its first frame
        inputs = ["-i", str(raw)]
        pre_v = (f"[0:v]{fit},trim=end_frame=1,tpad=stop_mode=clone:stop_duration={H:.2f},trim=0:{H:.2f},"
                 "setpts=PTS-STARTPTS[pv]")
        pre_a = f"anullsrc=r=48000:cl=stereo,atrim=0:{H:.2f}[pa0]"
    inputs += ["-i", str(hook), "-i", str(raw)]
    fc = ";".join([
        pre_v, pre_a,
        f"[1:a]{stereo},adelay=150|150,apad,atrim=0:{H:.2f},asetpts=PTS-STARTPTS[pa1]",
        "[pa0][pa1]amix=inputs=2:normalize=0:duration=first[pa]",
        f"[2:v]{fit}[mv]", f"[2:a]{stereo}[ma]",
        "[pv][pa][mv][ma]concat=n=2:v=1:a=1[v][a]",
    ])
    subprocess.run(["ffmpeg", "-y", "-v", "error", *inputs, "-filter_complex", fc, "-map", "[v]", "-map", "[a]",
                    "-c:v", "libx264", "-preset", "medium", "-crf", "19", "-c:a", "aac", "-b:a", "192k",
                    str(moment)], check=True)
    subs = json.loads((WORK / "subs.json").read_text(encoding="utf-8")) if (WORK / "subs.json").exists() else []
    subs = [{"start": 0.15, "end": H, "text": line}] + [
        {**s, "start": round(s["start"] + H, 3), "end": round(s["end"] + H, 3)} for s in subs]
    (WORK / "subs.json").write_text(json.dumps(subs, ensure_ascii=False, indent=1), encoding="utf-8")
    src = json.loads((WORK / "source.json").read_text(encoding="utf-8"))
    src["moment_len"] = round(seconds(moment), 2)
    src["hook"], src["hook_len"] = line, H
    (WORK / "source.json").write_text(json.dumps(src, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"hook added: {H:.1f} s ({'lead-in footage' if lead.exists() else 'held frame'}) -> {src['moment_len']} s",
          flush=True)


if __name__ == "__main__":
    main()
