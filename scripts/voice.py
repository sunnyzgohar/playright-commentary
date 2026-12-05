"""Step 4 - voice: speak work/script.json line by line, each line in its mood.

  --engine omnivoice   (GitHub Actions) the owner's cloned voice. One reference clip per mood, decoded from the
                       encrypted secrets into --refs; OmniVoice copies the style of the clip it is given, so each line
                       is spoken with the clip of its own mood. Missing mood -> calm.
  --engine kokoro      (local preview only) a stock voice, so the render can be checked on a PC that cannot run
                       OmniVoice. Never published.

Writes work/voice.wav (24 kHz mono) and work/voice.json: per line start, duration, mood, text - the render uses it
to time captions and the cut from the anchor clip to the commentary.
"""
import argparse
import json
import os
import re
import time
from pathlib import Path

import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parent.parent
WORK = ROOT / "work"
SR = 24000
GAP = {"calm": 0.35, "excited": 0.25, "curious": 0.4, "intense": 0.2, "sad": 0.55, "suspense": 0.6}
# exact words of each owner reference clip (a reference must match its text)
MOOD_TEXT = {
    "calm": "Goku has faced gods, androids and tyrants, but nothing prepared him for what happened in the Tournament of Power.",
    "excited": "And then it happened. His eyes went silver, his body moved on its own, and for the first time ever, "
               "Goku was faster than his own thoughts!",
    "curious": "So here's the real question. Was Ultra Instinct a power Goku earned, or one that was always sleeping "
               "inside him? Tell me in the comments.",
    "intense": "This is it! Every ounce of power he has left, all of it, right now, in one final attack!",
    "sad": "And just like that, he was gone. No last words. No goodbye. Only silence where his energy used to be.",
    "suspense": "But something was wrong. The air went still. And somewhere behind him, someone was watching.",
}


def omnivoice_engine(refs, steps):
    import torch
    from omnivoice import OmniVoice
    torch.set_num_threads(os.cpu_count() or 2)
    model = OmniVoice.from_pretrained("k2-fsa/OmniVoice", device_map="cpu", dtype=torch.float32)
    prompts = {m: model.create_voice_clone_prompt(ref_audio=str(Path(refs) / f"{m}.wav"), ref_text=t)
               for m, t in MOOD_TEXT.items() if (Path(refs) / f"{m}.wav").exists()}
    if not prompts:
        raise SystemExit("no voice references at all - add the VOICE_*_B64 secrets")
    # Playright has only some moods recorded so far; a missing mood borrows the closest one that exists.
    nearest = {"calm": ["suspense", "sad", "curious"], "excited": ["intense", "curious"],
               "curious": ["suspense", "calm"], "intense": ["excited", "suspense"],
               "sad": ["calm", "suspense"], "suspense": ["calm", "sad"]}

    def ref(mood):
        for m in [mood] + nearest.get(mood, []) + list(prompts):
            if m in prompts:
                return prompts[m]

    print("moods available:", ", ".join(prompts), flush=True)

    def speak(text, mood):
        return model.generate(text=text, voice_clone_prompt=ref(mood), num_step=steps)[0].astype(np.float32)
    return speak


def kokoro_engine(models_dir):
    from kokoro_onnx import Kokoro
    k = Kokoro(str(Path(models_dir) / "kokoro-v1.0.onnx"), str(Path(models_dir) / "voices-v1.0.bin"))
    speed = {"calm": 1.0, "excited": 1.12, "curious": 1.0, "intense": 1.15, "sad": 0.9, "suspense": 0.92}

    def speak(text, mood):
        text = re.sub(r"\[[a-z-]+\]\s*", "", text)          # Kokoro can't do OmniVoice sound tags
        audio, sr = k.create(text, voice="am_michael", speed=speed.get(mood, 1.0), lang="en-us")
        if sr != SR:
            idx = np.linspace(0, len(audio) - 1, int(len(audio) * SR / sr))
            audio = np.interp(idx, np.arange(len(audio)), audio)
        return audio.astype(np.float32)
    return speak


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", choices=["omnivoice", "kokoro"], required=True)
    ap.add_argument("--refs", help="folder with <mood>.wav owner references (omnivoice)")
    ap.add_argument("--kokoro-models", default="models")
    ap.add_argument("--steps", type=int, default=16)
    a = ap.parse_args()
    script = json.loads((WORK / "script.json").read_text(encoding="utf-8"))
    speak = omnivoice_engine(a.refs, a.steps) if a.engine == "omnivoice" else kokoro_engine(a.kokoro_models)
    parts, pos, lines = [np.zeros(int(0.15 * SR), np.float32)], 0.15, []
    for i, ln in enumerate(script["lines"]):
        t = time.time()
        audio = speak(ln["text"], ln["mood"])
        dur = len(audio) / SR
        gap = GAP.get(ln["mood"], 0.35)
        # each line also on its own, so the render can drop it exactly on an action peak
        sf.write(WORK / f"line{i}.wav", audio, SR, subtype="PCM_16")
        lines.append({"start": round(pos, 3), "dur": round(dur, 3), "mood": ln["mood"], "text": ln["text"],
                      "file": f"line{i}.wav"})
        print(f"[{ln['mood']:8s}] {dur:4.1f}s in {time.time() - t:5.1f}s | {ln['text'][:55]}", flush=True)
        parts += [audio, np.zeros(int(gap * SR), np.float32)]
        pos += dur + gap
    sf.write(WORK / "voice.wav", np.concatenate(parts), SR, subtype="PCM_16")
    (WORK / "voice.json").write_text(json.dumps({"engine": a.engine, "total": round(pos, 3), "lines": lines},
                                                indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"voice: {pos:.1f}s ({a.engine})", flush=True)


if __name__ == "__main__":
    main()
