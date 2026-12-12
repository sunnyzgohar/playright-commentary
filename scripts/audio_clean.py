"""Gentle breath cleanup for the owner's cloned voice.

Owner feedback 2026-12-12: "too much breathing", then after a hard cut "feels like the voice was cut". So breaths are
DUCKED, never cut: frames far quieter than the speech (breaths, mouth noise) get a smooth gain dip to about -10 dB
with fades, the line's leading/trailing breath is trimmed with a short fade, and only pauses longer than max_gap_s
are shortened (their middle removed with a crossfade).
"""
import numpy as np


def debreath(audio, sr, frame_s=0.02, below_db=26.0, keep_s=0.08, duck=0.3, fade_s=0.04, max_gap_s=0.5):
    n = max(1, int(frame_s * sr))
    frames = len(audio) // n
    if frames < 3:
        return audio.astype(np.float32)
    rms = np.sqrt(np.mean(audio[:frames * n].reshape(frames, n) ** 2, axis=1) + 1e-12)
    db = 20 * np.log10(rms)
    loud = db > (np.percentile(db, 95) - below_db)
    pad = max(1, int(keep_s / frame_s))
    speech = np.convolve(loud.astype(int), np.ones(2 * pad + 1, int), mode="same") > 0
    idx = np.flatnonzero(speech)
    if not len(idx):
        return audio.astype(np.float32)
    gain = np.repeat(np.where(speech, 1.0, duck), n)
    gain = np.concatenate([gain, np.full(len(audio) - len(gain), duck)])
    k = max(1, int(fade_s * sr))
    gain = np.convolve(gain, np.ones(k) / k, mode="same")
    y = (audio * gain)[idx[0] * n:(idx[-1] + 1) * n].copy()
    f = min(len(y) // 4, int(0.015 * sr))
    if f:
        y[:f] *= np.linspace(0, 1, f)
        y[-f:] *= np.linspace(1, 0, f)
    sp = speech[idx[0]:idx[-1] + 1]
    out, cur, i, keep = [], 0, 0, int(max_gap_s * sr)
    while i < len(sp):
        if sp[i]:
            i += 1
            continue
        j = i
        while j < len(sp) and not sp[j]:
            j += 1
        s, e = i * n, j * n
        if e - s > keep + 2 * k:
            c0, c1 = s + keep // 2, e - keep // 2
            out.append(y[cur:c0])
            x = np.linspace(1, 0, k)
            out.append(y[c0:c0 + k] * x + y[c1 - k:c1] * (1 - x))
            cur = c1
        i = j
    out.append(y[cur:])
    return np.concatenate(out).astype(np.float32)
