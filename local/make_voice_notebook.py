"""Build the Colab notebook that voices a script in the owner's voice (IndexTTS2 on Colab's free T4 GPU).

Owner decisions 2026-12-12: the voice's SOUND comes from the owner's natural 12.5 s sample, the emotion is chosen by
the model (not copied from how the owner read). Long videos use style B (each line's emotion read from its own
words, gentle: emo_alpha 0.45, about 142 words a minute); Shorts use style A (one steady friendly tone).
The owner's PC cannot run the model (2 GB GPU), so the owner opens the notebook in Colab and presses Run all.

    python local/make_voice_notebook.py --script <WORK>/script.json --out <folder> [--style B]
Writes <folder>/lines.json (one entry per spoken line, text cleaned for speech) and <folder>/Voice_<name>.ipynb.
The notebook returns voice_lines.zip: one WAV per line, named by line id, so the render can time footage per line.
"""
import argparse
import json
import re
from pathlib import Path

STEADY = ("A relaxed, friendly YouTuber telling a friend about a movie he loves: curious, warm, a little excited, "
          "natural and conversational, never dramatic.")

GEN = r'''
import json, os, shutil, time
from indextts.infer_v2 import IndexTTS2

STEADY = %r
job = json.load(open("/content/lines.json", encoding="utf-8"))
out = job["out_dir"]
os.makedirs(out, exist_ok=True)
tts = IndexTTS2(cfg_path="checkpoints/config.yaml", model_dir="checkpoints", use_fp16=True)
t0, todo = time.time(), [l for l in job["lines"] if not os.path.exists(f"{out}/{l['id']}.wav")]
print(f"{len(job['lines']) - len(todo)} lines already done, {len(todo)} to go", flush=True)
for k, ln in enumerate(todo, 1):
    if job["style"] == "B":    # long videos: each line's emotion read from its own words, kept gentle
        kw = dict(use_emo_text=True, emo_alpha=0.45)
    else:                      # Shorts: one steady, friendly tone
        kw = dict(use_emo_text=True, emo_text=STEADY, emo_alpha=0.6)
    tmp = f"/content/_line.wav"
    tts.infer(spk_audio_prompt="/content/voice_sample_natural.wav", text=ln["say"], output_path=tmp,
              use_random=False, verbose=False, **kw)
    # only finished lines land in the output folder; shutil.move, not os.replace: Drive is another file system
    shutil.move(tmp, f"{out}/{ln['id']}.wav")
    el = time.time() - t0
    print(f"{k}/{len(todo)} {ln['id']}  ({el / 60:.1f} min so far, about {el / k * (len(todo) - k) / 60:.0f} min left)",
          flush=True)
print("DONE")
''' % STEADY


def speakable(t):
    """Spell out what a speech model would read letter by letter or skip."""
    t = t.replace("*", "").replace("&", " and ").replace("–", ", ").replace("—", ", ")
    for a, b in ((r"\bDr\.", "Doctor"), (r"\bJr\.", "Junior"), (r"\bMr\.", "Mister"), (r"\bMs\.", "Miz"),
                 (r"\bvs\.?", "versus"), (r"\bMCU\b", "M C U"), (r"\bUK\b", "U K"), (r"\bUS\b", "U S"),
                 (r"\b4DX\b", "four D X"), (r"\b3D\b", "three D"), (r"\bD-Box\b", "D Box"),
                 (r"\bDOOM\b", "Doom")):
        t = re.sub(a, b, t)
    return re.sub(r"\s+", " ", t).strip()


def notebook(name, drive_dir):
    cells = [
        ("markdown",
         f"# Voice-over: {name}\n"
         "1. **Runtime > Change runtime type > T4 GPU**, Save.\n"
         "2. **Runtime > Run all**.\n"
         "3. When Google asks, allow Drive access. Progress is saved there, so if Colab disconnects, Run all "
         "again and it carries on where it stopped.\n"
         "4. When asked to upload, pick **both** files from this folder: `voice_sample_natural.wav` and "
         "`lines.json`.\n"
         "5. At the end `voice_lines.zip` downloads. Put it back in this folder.\n\n"
         "WARNING/ERROR lines about \"dependency conflicts\" are normal. Only a cell that stops with a Python "
         "traceback matters."),
        ("code", "!nvidia-smi --query-gpu=name,memory.total --format=csv || echo 'NO GPU: Runtime > Change runtime type > T4 GPU'"),
        ("code", "from google.colab import drive\ndrive.mount('/content/drive')\n"
                 f"!mkdir -p '{drive_dir}'"),
        ("code", "%cd /content\n"
                 "![ -d index-tts ] || git clone -q https://github.com/index-tts/index-tts.git\n"
                 "%cd /content/index-tts\n"
                 "!pip -q install -U uv\n"
                 "!uv sync -q\n"
                 "![ -f checkpoints/config.yaml ] || uvx --from huggingface-hub hf download IndexTeam/IndexTTS-2 --local-dir=checkpoints"),
        ("code", "from google.colab import files\nimport shutil, json\n"
                 "up = files.upload()  # pick BOTH voice_sample_natural.wav and lines.json\n"
                 "for n in up:\n"
                 "    dest = '/content/lines.json' if n.endswith('.json') else '/content/voice_sample_natural.wav'\n"
                 "    shutil.move(n, dest)\n"
                 f"job = json.load(open('/content/lines.json'))\njob['out_dir'] = '{drive_dir}'\n"
                 "json.dump(job, open('/content/lines.json', 'w'))\n"
                 "print(len(job['lines']), 'lines, style', job['style'])"),
        ("code", "%%writefile /content/index-tts/gen_lines.py\n" + GEN.lstrip()),
        ("code", "%cd /content/index-tts\n!uv run python gen_lines.py"),
        ("code", f"!cd '{drive_dir}' && rm -f /content/voice_lines.zip && zip -q /content/voice_lines.zip *.wav\n"
                 "from google.colab import files\nfiles.download('/content/voice_lines.zip')"),
    ]
    nb = {"nbformat": 4, "nbformat_minor": 5,
          "metadata": {"accelerator": "GPU", "colab": {"provenance": []},
                       "kernelspec": {"name": "python3", "display_name": "Python 3"}}, "cells": []}
    for kind, src in cells:
        c = {"cell_type": kind, "metadata": {}, "source": src.splitlines(keepends=True)}
        if kind == "code":
            c.update(execution_count=None, outputs=[])
        nb["cells"].append(c)
    return nb


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--script", required=True)
    ap.add_argument("--out", required=True, help="folder the owner works from (Desktop)")
    ap.add_argument("--style", default="B", choices=["A", "B"])
    ap.add_argument("--name", default="doomsday")
    a = ap.parse_args()
    script = json.loads(Path(a.script).read_text(encoding="utf-8"))
    lines = []
    for ci, ch in enumerate(script["chapters"]):
        for li, ln in enumerate(ch["lines"]):
            if ln.get("type") == "moment":            # real trailer audio plays there - nothing to voice
                continue
            lines.append({"id": f"c{ci:02d}_l{li:02d}", "say": speakable(ln["say"])})
    out = Path(a.out)
    out.mkdir(parents=True, exist_ok=True)
    drive_dir = f"/content/drive/MyDrive/playright_voice/{a.name}"
    (out / "lines.json").write_text(json.dumps({"style": a.style, "lines": lines}, ensure_ascii=False, indent=1),
                                    encoding="utf-8")
    compile(GEN, "gen_lines.py", "exec")
    nb_path = out / f"Voice_{a.name}.ipynb"
    nb_path.write_text(json.dumps(notebook(script.get("video", a.name), drive_dir), indent=1), encoding="utf-8")
    words = sum(len(l["say"].split()) for l in lines)
    print(f"{len(lines)} lines, {words} words -> {out / 'lines.json'}; notebook -> {nb_path}")


if __name__ == "__main__":
    main()
