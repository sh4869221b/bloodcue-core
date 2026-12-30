"""Windows CI only. Verify decoded PCM timing with a synthetic output clock.

This uses the test executable. Only renderer.py on the packaged executable
with --require-audio is evidence for an active XAudio2 output device.
"""
import argparse
import json
from pathlib import Path
import shutil
import tempfile

import daily
import renderer


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("product", choices=daily.VERSIONS)
    parser.add_argument("probe_sha")
    parser.add_argument("motion_sha")
    args = parser.parse_args()
    binary = f"BloodCue{args.product}Probe"
    with tempfile.TemporaryDirectory(prefix="BloodCue-HD-") as temp:
        root = Path(temp)
        clip = root / "sync.mp4"
        exe = root / f"{binary}.exe"
        shutil.copyfile(Path("dist") / exe.name, exe)
        shutil.copyfile(Path("dist/daily-motion.mp4"), clip)
        daily.verify(exe, args.probe_sha)
        daily.verify(clip, args.motion_sha)
        movie = daily.folder(root, clip) if args.product == "Local" else None
        for speed in (1, 2):
            for mode in renderer.MODES:
                label = f"{binary}-{speed}x-{mode}"
                trace = []
                try:
                    row = daily.play(exe, args.product, movie, root / label, speed, mode == "D3D11", seek=True,
                                     renderer=mode, trace=trace, pcm_probe=True)
                    if ("engine=synthetic-pcm-clock" not in trace or "contract=renderer-hd-pcm" not in trace
                            or row["audio"] != "true" or row["underruns"] != 0):
                        raise ValueError("Synthetic clock, pitch or audio queue check failed")
                    observed = renderer.inspect_trace(trace, mode, expected_cues=row["cues"], require_audio=True,
                                                      check_native=mode == renderer.NATIVE)
                finally:
                    for line in trace:
                        if line.startswith(("renderer=", "display=", "probe=pcm-clock-", "event=seek ", "pipeline=", "error=",
                                            "engine=synthetic-pcm-clock", "contract=renderer-hd-pcm")):
                            print(label, line, flush=True)
                        elif line.startswith("event=tick "):
                            fields = daily.fields(line)
                            print(label, "queue", fields["queued"], "underruns", fields["underruns"], flush=True)
                status = "confirmed-fallback-pcm" if observed["fallback"] else "verified-synthetic-pcm"
                print(status, label, json.dumps(observed), flush=True)


if __name__ == "__main__":
    main()
