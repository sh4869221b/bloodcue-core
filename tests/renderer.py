"""Run the same packaged Windows player at 1x and 2x on D3D11 and D3D12.

Uses only generated profiles and offline media. No release download or login.
A presentation, a completed D3D12 draw and a new video frame are distinct.
"""
import argparse
import ctypes
import json
from pathlib import Path
import sys
import tempfile

import daily


MODES = ("D3D11", "D3D12")


def inspect_trace(lines, renderer, *, require_audio=False, require_hardware=False, expected_cues=None):
    rows = [daily.fields(line) for line in lines]
    devices = [r for r in rows if "renderer" in r]
    if (len(devices) != 1 or devices[0]["renderer"] != renderer or devices[0]["requested"] != renderer
            or devices[0]["fallback"] != "false" or devices[0]["reason"] != "startup"):
        raise ValueError(f"Expected uninterrupted {renderer} playback, got {devices}")
    device = devices[0]
    if require_hardware and (device["warp"] != "false" or device["adapter"] != "hardware"):
        raise ValueError("A hardware DXGI adapter is required")
    frames, steady, resumed = [], [], []
    audio_deltas = []
    target = None
    landed = []
    landed_audio = []
    jumps = 0
    for row in rows:
        if require_audio and row.get("event") == "tick" and int(row["underruns"]) != 0:
            raise ValueError("Audio underrun during playback or seek")
        if row.get("event") == "seek":
            if target is not None:
                raise ValueError("Second seek before the first new image")
            jumps += 1
            target = int(row["media_ms"])
        if "display" not in row:
            continue
        if row["display"] != renderer or row["dxgi_ok"] != "true":
            raise ValueError("Unexpected renderer or failed DXGI counter")
        present, fence, uploaded, pts, media, comment, audio = (
            int(row[k]) for k in ("dxgi_presents", "dx12_completed", "uploaded", "video_ms",
                                  "media_ms", "comment_ms", "audio_after_ms"))
        # Local loads the sidecar asynchronously. A first video image can
        # arrive before paint_comments has a track and a clock to advance.
        # Never forgive a missing track after startup or a stale active clock.
        cues = int(row["comment_cues"])
        pending = not frames and not jumps and media < 300 and cues == comment == 0
        if not pending and (cues <= 0 or (expected_cues is not None and cues != expected_cues) or comment != media):
            raise ValueError(f"Missing comment track or stale comment clock {row}")
        if (present <= 0 or (frames and present <= frames[-1][0])
                or (renderer == "D3D11" and fence != 0)
                or (renderer == "D3D12" and (not 0 < fence < 2**64-1 or (frames and fence <= frames[-1][1])))):
            raise ValueError(f"Invalid presentation {row}")
        if target is not None:
            # Normally up to 500 ms between samples (1 s of content at
            # 2x). A D3D12 seek additionally traces the very first image.
            if not target - 150 <= pts <= target + 1500:
                raise ValueError("Seeked video did not reach the requested position")
            if renderer == "D3D12" and row["voice"] == "true":
                if row.get("seek_start") != "true" or media != target or not 0 <= target - pts <= 100:
                    raise ValueError("D3D12 seek voice did not start at the first presented image")
            landed.append(pts)
            landed_audio.append(audio - pts if row["voice"] == "true" else None)
            target = None
        frame = (present, fence, uploaded, pts, media, audio)
        frames.append(frame)
        if jumps == 0:
            steady.append(frame)
        if jumps == 2:
            resumed.append(frame)
        if media >= 300:
            if row["voice"] == "true":
                audio_deltas.append(audio - pts)
            elif require_audio:
                raise ValueError("Missing XAudio2 playback clock")
    if jumps != 2 or len(landed) != 2 or len(steady) < 3 or len(resumed) < 2:
        raise ValueError("Missing steady playback, seek or post-seek presentations")
    for window in (steady, resumed):
        for old, new in zip(window, window[1:]):
            if new[2] <= old[2] or new[3] <= old[3] or new[4] <= old[4]:
                raise ValueError("DXGI advanced without new video")
            if require_audio and new[5] <= old[5]:
                raise ValueError("Video advanced without new audio")
    if require_audio and len(audio_deltas) < 3:
        raise ValueError("Missing post-Present audio samples")
    if require_audio and max(map(abs, audio_deltas)) > 150:
        raise ValueError(f"Sampled audio/video difference exceeded 150 media ms: {audio_deltas}")
    return dict(adapter=device["adapter"], warp=device["warp"], vendor_id=int(device.get("vendor_id", 0)),
                device_id=int(device.get("device_id", 0)), dxgi_presents=frames[-1][0],
                dx12_completed=frames[-1][1], display_samples=len(frames),
                resumed_samples=len(resumed), post_seek_pts_ms=landed, post_seek_audio_minus_pts_ms=landed_audio,
                audio_samples=len(audio_deltas),
                audio_minus_pts_ms=[min(audio_deltas), max(audio_deltas)] if audio_deltas else None)


def run(args):
    clip, digest = (Path(args.motion[0]), args.motion[1]) if args.motion else (daily.VIDEO, daily.VIDEO_SHA)
    daily.verify(clip, digest)
    print("video-sha256", digest, flush=True)
    if args.logs:
        args.logs.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix="BloodCue-renderer-") as temp:
        root = Path(temp)
        exe = daily.extract(args.archive, args.sha256, args.product, root / "player", clip)
        movie = daily.folder(root, clip) if args.product == "Local" else None
        for repeat in range(args.runs):
            for speed in (1, 2):
                for mode in MODES if (repeat + speed) % 2 else reversed(MODES):
                    label = f"{args.product}-{repeat + 1}-{speed}x-{mode}"
                    print("trial", label, flush=True)
                    output = []
                    try:
                        row = daily.play(exe, args.product, movie, root / label, speed, args.software,
                                         seek=True, renderer=mode, audible=args.audible, trace=output)
                        observed = inspect_trace(output, mode, expected_cues=row["cues"], require_audio=args.require_audio,
                                                 require_hardware=args.require_hardware)
                        if args.require_audio and (row["audio"] != "true" or row["underruns"] != 0):
                            raise ValueError("Missing audio master or buffer underrun")
                    finally:
                        # All inputs are synthetic. Keep paths, text and any unrelated output out of shared logs.
                        sample = [s for s in output if s.startswith(("renderer=", "display=", "video=",
                                  "event=tick ", "event=seek ", "event=close ", "picture=staged "))]
                        if args.logs:
                            (args.logs / (label + ".log")).write_text("\n".join(sample) + "\n", encoding="utf-8")
                        for line in sample:
                            if line.startswith(("renderer=", "display=")):
                                print(label, line, flush=True)
                    summary = {k: row[k] for k in ("video", "audio", "elapsed_ms", "media_ms", "uploaded",
                               "comment_frames", "cues", "visible_max", "p95_ms", "peak_lag_ms", "underruns",
                               "forward_ms", "back_ms")}
                    print("verified", label, json.dumps(summary | observed), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("product", choices=daily.VERSIONS)
    parser.add_argument("archive", type=Path, help="Path to the player ZIP")
    parser.add_argument("sha256", help="Expected SHA-256 of that ZIP")
    parser.add_argument("--motion", nargs=2, metavar=("CLIP", "SHA256"), help="Alternate fixture from perf/motion.py")
    parser.add_argument("--software", action="store_true", help="Force CPU video decoding only")
    parser.add_argument("--require-hardware", action="store_true", help="Reject software or unidentified DXGI adapters")
    parser.add_argument("--require-audio", action="store_true", help="Require advancing XAudio2, no underrun and sampled A/V difference within 150 media ms")
    parser.add_argument("--audible", action="store_true", help="Play the synthetic sync tones at 10%% player volume")
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--logs", type=Path, help="New directory for synthetic trial logs")
    args = parser.parse_args()
    if sys.platform != "win32" or ctypes.sizeof(ctypes.c_void_p) != 8 or args.runs < 1:
        parser.error("Run on Windows with 64-bit Python and at least one trial")
    run(args)


if __name__ == "__main__":
    main()
