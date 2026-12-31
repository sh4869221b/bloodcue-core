"""Validate repetitions and pitch of the synthetic sync.mp4 tone in two WAV captures."""

from pathlib import Path
import argparse
import wave

import numpy as np


def tone(path):
    with wave.open(str(path), "rb") as audio:
        if (audio.getnchannels(), audio.getsampwidth(), audio.getframerate()) != (1, 2, 48000):
            raise SystemExit(f"FAIL {path}: expected 48 kHz mono 16-bit PCM")
        x = np.frombuffer(audio.readframes(audio.getnframes()), dtype="<i2").astype(float)
    if x.size < 6 * 48000:
        raise SystemExit(f"FAIL {path}: capture shorter than six seconds")
    rms = np.sqrt(np.mean(x[: x.size // 240 * 240].reshape(-1, 240) ** 2, axis=1))
    if rms.max() <= 120:
        raise SystemExit(f"FAIL {path}: signal too quiet")
    active = np.flatnonzero(rms > rms.max() * 0.17)
    groups = np.split(active, np.flatnonzero(np.diff(active) > 20) + 1)
    groups = [g for g in groups if g.size >= 4]
    if not 14 <= len(groups) <= 16:
        raise SystemExit(f"FAIL {path}: expected 14–16 tones, got {len(groups)}")
    periods = np.diff([g[0] for g in groups]) / 200.0
    if np.max(periods) - np.min(periods) >= 0.2:
        raise SystemExit(f"FAIL {path}: irregular intervals {periods}")
    frequencies = []
    for group in groups:
        chunk = x[group[0]*240:(group[-1]+1)*240]
        spectrum = np.abs(np.fft.rfft(chunk * np.hanning(chunk.size), 48000))
        frequencies.append(np.argmax(spectrum))
    return len(groups), np.median(periods), np.median(frequencies)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("normal", type=Path)
    parser.add_argument("double", type=Path)
    args = parser.parse_args()
    results = [tone(args.normal), tone(args.double)]
    for speed, (count, period, pitch) in enumerate(results, 1):
        print(f"HLS {speed}x events={count} interval={period:.3f}s pitch={pitch:.1f}Hz")
        if not (abs(pitch - 660) <= 10 and abs(period * speed - 1.0) < 0.05):
            raise SystemExit(f"FAIL {speed}x: unexpected pitch or repetition interval")
    if abs(results[0][2] - results[1][2]) > 6:
        raise SystemExit("FAIL: pitch changed by more than 6 Hz")
