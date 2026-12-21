"""Voiced hook, step 2: speak every hook line in the owner's cloned voice (IndexTTS2, style A), on GitHub's CPU.

Style A (owner's pick for Shorts, 2026-12-12): the whole line in one call with one steady, friendly tone. The voice
SOUND comes from the owner's natural 12.5 s sample (secret VOICE_NATURAL_B64); the delivery is chosen by the model.
Run inside the index-tts project environment (the workflow does `uv run python .../hook_voice.py`).

    python hook_voice.py SAMPLE_WAV ITEM_DIR [ITEM_DIR ...]     -> ITEM_DIR/hook.wav (cleaned, 48 kHz)
"""
import json
import subprocess
import sys
import time
from pathlib import Path

STEADY = ("A relaxed, friendly YouTuber hyping a movie clip to a friend: curious, warm, a little excited, natural "
          "and conversational, never dramatic.")


def main():
    sample, items = sys.argv[1], [Path(p) for p in sys.argv[2:]]
    todo = [i for i in items if (i / "hook.json").exists() and not (i / "hook.wav").exists()]
    if not todo:
        print("no hooks to voice")
        return
    from indextts.infer_v2 import IndexTTS2
    import torch
    t0 = time.time()
    tts = IndexTTS2(cfg_path="checkpoints/config.yaml", model_dir="checkpoints", use_fp16=torch.cuda.is_available())
    print(f"model loaded in {time.time() - t0:.0f} s (cuda: {torch.cuda.is_available()})", flush=True)
    for item in todo:
        line = json.loads((item / "hook.json").read_text(encoding="utf-8"))["line"]
        raw = item / "_hook_raw.wav"
        t = time.time()
        tts.infer(spk_audio_prompt=sample, text=line, output_path=str(raw), use_emo_text=True, emo_text=STEADY,
                  emo_alpha=0.6, use_random=False, verbose=False)
        # gentle cleanup: trim silence at the ends, a touch faster (Shorts pace), loudness for mixing
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(raw), "-af",
                        "silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.05,"
                        "areverse,silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.1,areverse,"
                        "atempo=1.04,loudnorm=I=-16:TP=-1.5:LRA=11", "-ar", "48000", "-ac", "1",
                        str(item / "hook.wav")], check=True)
        raw.unlink(missing_ok=True)
        print(f"voiced {item.name}: {line!r} in {time.time() - t:.0f} s", flush=True)


if __name__ == "__main__":
    main()
