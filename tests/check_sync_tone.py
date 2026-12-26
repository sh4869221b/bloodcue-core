"""Validate repetitions and pitch of the synthetic sync.mp4 tone in two WAV captures."""

from pathlib import Path
import argparse
import wave

import numpy as np


def tone(path):
    with wave.open(str(path), "rb") as audio:
        assert audio.getnchannels() == 1 and audio.getsampwidth() == 2 and audio.getframerate() == 48000
        x = np.frombuffer(audio.readframes(audio.getnframes()), dtype="<i2").astype(float)
    assert x.size >= 6 * 48000
    rms = np.sqrt(np.mean(x[: x.size // 240 * 240].reshape(-1, 240) ** 2, axis=1))
    assert rms.max() > 120
    active = np.flatnonzero(rms > rms.max() * 0.17)
    groups = np.split(active, np.flatnonzero(np.diff(active) > 20) + 1)
    groups = [g for g in groups if g.size >= 4]
    assert 14 <= len(groups) <= 16, len(groups)
    periods = np.diff([g[0] for g in groups]) / 200.0
    assert np.max(periods) - np.min(periods) < 0.2, periods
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
        assert abs(pitch - 660) <= 10 and abs(period * speed - 1.0) < 0.05
    assert abs(results[0][2] - results[1][2]) <= 6
