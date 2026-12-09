"""Bigg Boss news Short, step 2: the owner's cloned voice reads the Short in Hindi (owner decision 2026-12-10).

Reads the Devanagari "say_*" lines that bb_news.py wrote (the screen shows Hinglish; the voice model needs Hindi
script to pronounce it properly) and speaks them with OmniVoice, cloning the owner's mood references.
Writes work/bb_voice/<slot>.wav and work/bb_voice.json {slot: seconds}; bb_render.py times every segment to its
line and puts the voice over a ducked music bed.

Slots: hook, intro, title<n>, card<n>_<m>, poll  (n = story, m = card)
    python scripts/bb_voice.py --refs DIR [--steps 16]
"""
import argparse
import json
import time

import numpy as np
import soundfile as sf

from common import WORK, load
from voice import SR, omnivoice_engine

MOOD = {"shock": "intense", "fight": "intense", "sad": "sad", "twist": "suspense", "happy": "excited"}
INTRO = "आज की तीन बड़ी खबरें।"


def slots(bb):
    out = [("hook", bb["say_hook"], "intense"), ("intro", INTRO, "excited")]
    for n, st in enumerate(bb["stories"], 1):
        out.append((f"title{n}", f"खबर नंबर {['एक', 'दो', 'तीन'][n - 1]}। " + st["say_headline"], "suspense"))
        for m, c in enumerate(st["cards"], 1):
            out.append((f"card{n}_{m}", c["say_text"], MOOD.get(c.get("mood"), "calm")))
    out.append(("poll", bb["poll"]["say_question"] + " कमेंट करके बताइए, ए या बी?", "curious"))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--refs", required=True, help="folder with <mood>.wav owner references")
    ap.add_argument("--steps", type=int, default=16)
    a = ap.parse_args()
    bb = load(WORK / "bb.json")
    speak = omnivoice_engine(a.refs, a.steps)
    folder = WORK / "bb_voice"
    folder.mkdir(exist_ok=True)
    durs = {}
    for name, text, mood in slots(bb):
        t = time.time()
        audio = speak(text, mood)
        peak = float(np.max(np.abs(audio))) or 1.0
        audio = (audio / peak * 0.9).astype(np.float32)
        sf.write(folder / f"{name}.wav", audio, SR, subtype="PCM_16")
        durs[name] = round(len(audio) / SR, 3)
        print(f"{name:9s} [{mood:8s}] {durs[name]:4.1f}s in {time.time() - t:5.1f}s | {text[:50]}", flush=True)
    (WORK / "bb_voice.json").write_text(json.dumps(durs, indent=1), encoding="utf-8")
    print(f"voice: {sum(durs.values()):.1f}s spoken", flush=True)


if __name__ == "__main__":
    main()
