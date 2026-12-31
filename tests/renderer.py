"""Check D3D11 at 1x and 2x. Add --native to compare it with D3D12 Video.

Uses only generated profiles and offline media. No release download or login.
A presentation, a completed D3D12 draw and a new video frame are distinct.
"""
import argparse
import ctypes
import json
from pathlib import Path
from statistics import median
import sys
import tempfile

import daily


NATIVE = daily.Renderer.Native12.value
MODES = tuple(mode.value for mode in daily.Renderer)
TIMINGS = ("decode_completed", "decode_wait_us", "decode_peak_us", "read_peak_us", "draw_wait_us",
           "draw_peak_us", "present_us", "present_peak_us", "native_draws", "glyph_runs")


def trial_order(repeat, speed):
    """Alternate the first renderer for each run and each playback speed."""
    return MODES if (repeat + speed) % 2 else tuple(reversed(MODES))


def native_surfaces(rows, device):
    """Require the stream's negotiated capabilities and actual ID3D12Resource description."""
    selected = [r for r in rows if r.get("candidate") == "D3D12"]
    feature = [r for r in rows if r.get("support") == "VIDEO_DECODE_SUPPORT" and r.get("stage") == "stream"]
    accepted = [r for r in rows if r.get("h264") == "accepted"]
    if (not selected or selected[-1]["same_adapter"] != "true" or len(feature) != 1 or len(accepted) != 1
            or any(device[k] != selected[-1][k] for k in ("adapter", "vendor_id", "device_id"))):
        raise ValueError("Missing same-adapter H.264 decoder evidence")
    f, a = feature[0], accepted[0]
    if (f["codec"] != "H264" or f["format"] != "NV12" or int(f["hr"]) < 0
            or any(f[k] != a[k] for k in ("support_flags", "configuration_flags", "tier", "coded_w", "coded_h"))
            or int(a["tier"]) not in (1, 2, 3) or not int(a["support_flags"]) & 1
            or int(a["profile"]) not in (66, 77, 100) or int(a["color_space"]) not in (6, 7, 8, 9)):
        raise ValueError("H.264/NV12 stream was not supported")
    num, den, bitrate = (int(f[k]) for k in ("frame_num", "frame_den", "bitrate"))
    if (den <= 0 or num < 0 or bitrate < 0 or (not num and den != 1)
            or (num and not 59.9 <= num / den <= 60.1)):
        raise ValueError("Unexpected 1080p60 decode support query")
    config = int(a["configuration_flags"])
    count = int(a["array_size"])
    if (config & ~15 or (int(a["tier"]) == 3 and config & 4) or str(bool(config & 1)).lower() != a["align32"]
            or str(bool(config & 4)).lower() != a["reference_only"] or not 2 <= count <= 16
            or a["same_device"] != "true" or a["same_adapter"] != "true" or int(a["output_id"]) <= 0
            or a["output_format"] != "NV12" or a["bitstream"] != "cpu-upload" or a["statistics"] != "readback"
            or a["decoded_cpu_transfer"] != "false" or a["gpu_copy"] != "false"):
        raise ValueError("Output or transfer evidence mismatch")
    if [int(a[k]) for k in ("coded_w", "coded_h", "output_w", "output_h", "visible_x", "visible_y",
                            "visible_w", "visible_h")] != [1920, 1088, 1920, 1088, 0, 0, 1920, 1080]:
        raise ValueError("Incorrect 1080p aperture")
    textures = [r for r in rows if r.get("texture") == "NV12"]
    flags = [0, 0x48] if config & 4 else [0]
    if [int(r["flags"]) for r in textures] != flags or any(
            (r["same_device"], int(r["width"]), int(r["height"]), int(r["array_size"]),
             int(r["format"]), int(r["mips"])) != ("true", 1920, 1088, count, 103, 1) for r in textures):
        raise ValueError("Missing NV12 texture or reference-only allocation")
    last_completed, after_seek = 0, False
    for row in rows:
        if row.get("event") == "seek":
            after_seek = True
        if "display" not in row:
            continue
        y = int(row["display_y_subresource"])
        if (row["same_output"] != "true" or row["output_id"] != a["output_id"]
                or not 0 <= int(row["decode_slot"]) < count or not 0 <= y < count
                or int(row["display_uv_subresource"]) != y + count
                or row.get("shown_type") not in ("IDR", "I", "P", "B")
                or not 0 < int(row["shown_serial"]) <= int(row["decode_completed"])
                or (after_seek and int(row["shown_serial"]) <= last_completed)):
            raise ValueError("Decoded array or displayed subresource mismatch")
        last_completed, after_seek = int(row["decode_completed"]), False
    data = {k: a[k] for k in ("profile", "tier", "support_flags", "configuration_flags", "array_size",
                              "reference_only", "align32", "output_id", "decoded_cpu_transfer", "gpu_copy")}
    return dict(data, frame_num=num, frame_den=den, bitrate=bitrate)


def native_seeks(rows, *, targets=None):
    """Relate the compressed preroll to the actual first image following each seek."""
    result, pending = [], None
    for row in rows:
        if row.get("event") == "avc_seek":
            if pending is not None:
                raise ValueError("Overlapping native prerolls")
            keys = ("target", "request", "raw_first", "first", "shift", "raw_pts", "pts", "next_pts", "poc",
                    "serial", "decoded", "position_us", "prime_us", "decode_wait_us")
            pending = {key: int(row[key]) for key in keys}
            if (not 0 <= pending["request"] <= pending["target"] or
                    not 0 <= pending["first"] <= pending["pts"] <= pending["target"] < pending["next_pts"] or
                    not 0 <= pending["decode_wait_us"] <= pending["prime_us"] or
                    pending["decoded"] < 1 or pending["position_us"] < 0):
                raise ValueError("A native seek did not cover the requested presentation time")
        if pending and "display" in row:
            if (pending["serial"] != int(row["shown_serial"]) or pending["pts"] != int(row["shown_pts"]) or
                    pending["raw_pts"] != int(row["raw_pts"]) or pending["poc"] != int(row["shown_poc"]) or
                    pending["shift"] != int(row["shift_ticks"]) or pending["pts"] // 10000 != int(row["video_ms"]) or
                    pending["target"] // 10000 != int(row["media_ms"])):
                raise ValueError("Native preroll and first presented frame disagree")
            result.append(pending)
            pending = None
    if pending:
        raise ValueError("Missing the final post-seek native frame identity")
    if targets is None:
        if len(result) != 2:
            raise ValueError("Missing the two post-seek native frame identities")
    elif not targets or [item["target"] for item in result] != targets:
        raise ValueError("Native frame identities disagree with the requested seek sequence")
    return result


def pipeline_details(rows, requested, check_native=False, require_hardware=False):
    if requested not in MODES:
        raise ValueError("Unexpected renderer request")
    devices = [r for r in rows if "renderer" in r]
    pipelines = [r for r in rows if "pipeline" in r]
    if len(devices) != 1 or len(pipelines) != 1:
        raise ValueError(f"Expected one renderer and one decoder, got {devices} {pipelines}")
    device, pipeline = devices[0], pipelines[0]
    active = device["renderer"]
    fallback = device["fallback"] == "true"
    if (device["requested"] != requested or pipeline["pipeline"] != active
            or device["fallback"] != pipeline["fallback"] or device["fallback"] not in ("false", "true")):
        raise ValueError(f"Renderer selection mismatch {device} {pipeline}")
    if fallback:
        # A hosted runner may lack the video engine. Only this explicit
        # CI check can accept it, and the result is labeled as D3D11.
        if not (check_native and requested == NATIVE and active == "D3D11" and device["reason"] == "init"
                and any(r.get("error") == "no-D3D12-H264-adapter" for r in rows)):
            raise ValueError(f"{requested} fell back to {active} ({device['reason']})")
    elif active != requested or device["reason"] != "startup":
        raise ValueError(f"Unexpected renderer {device}")
    native = active == NATIVE
    compose = "D3D12" if native else "D2D"
    present = "D3D12" if native else "D3D11"
    legacy = "false" if native else "true"
    if (any((r["compose"], r["present"]) != (compose, present) for r in (device, pipeline))
            or device["d3d11_device"] != legacy or device["d2d_target"] != legacy):
        raise ValueError(f"Unexpected compositor or device {device} {pipeline}")
    hardware = daily.video_path(rows) == "GPU"
    expected = ("D3D12Video", "D3D12") if native else (
        ("MF-D3D11", "D3D11VP") if hardware else ("MF-NV12", "CPU"))
    if (pipeline["decode"], pipeline["convert"]) != expected:
        raise ValueError(f"Wrong decode path {pipeline}")
    if require_hardware or native:
        if (not hardware or device["warp"] != "false" or device["adapter"] != "hardware"
                or int(device.get("vendor_id", 0)) in (0, 0x1414) or not int(device.get("device_id", 0))):
            raise ValueError("A hardware decoder and identifiable non-Microsoft GPU are required")
    return device, pipeline


def timing_fields(row, native, previous):
    values = {k: int(row[k]) for k in TIMINGS}
    if int(row["decode_status"]) != 0 or any(v < 0 for v in values.values()):
        raise ValueError("Invalid decode status or wait times")
    for key in ("decode_completed", "native_draws", "glyph_runs"):
        if native:
            if values[key] <= previous.get(key, 0):
                raise ValueError(f"No native {key} progress")
        elif values[key]:
            raise ValueError(f"Unexpected native {key}")
    if native and (values["decode_completed"] < int(row["uploaded"]) or not values["decode_wait_us"]
                   or values["native_draws"] != int(row["dx12_completed"]) or not values["draw_wait_us"]):
        raise ValueError("Missing native decode, waits or graphics fence")
    if any(values[key] < previous.get(key, 0) for key in TIMINGS):
        raise ValueError("Counter regressed")
    return values


def inspect_trace(lines, renderer, *, require_audio=False, require_hardware=False, expected_cues=None,
                  check_native=False):
    rows = [daily.fields(line) for line in lines]
    device, pipeline = pipeline_details(rows, renderer, check_native, require_hardware)
    renderer = device["renderer"]
    surfaces = native_surfaces(rows, device) if renderer == NATIVE else {}
    if renderer == NATIVE:
        surfaces["native_seeks"] = native_seeks(rows)
    timings = {}
    frames, steady, resumed = [], [], []
    before_seek = {}
    audio_deltas = []
    peak = None
    landing_present = None
    target = None
    landed = []
    landed_audio = []
    jumps = 0
    for row in rows:
        if require_audio and "underruns" in row and int(row["underruns"]) != 0:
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
        timings = timing_fields(row, renderer == NATIVE, timings)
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
                or (renderer == NATIVE and (not 0 < fence < 2**64-1 or (frames and fence <= frames[-1][1])))):
            raise ValueError(f"Invalid presentation {row}")
        landing = target is not None
        if landing:
            landing_present = present
            # Each mode traces the first post-seek image. D3D12 also
            # defers the primed voice until after its first Present.
            if not target - 150 <= pts <= target + 1500:
                raise ValueError("Seeked video did not reach the requested position")
            if renderer == NATIVE and row["voice"] == "true":
                if row.get("seek_start") != "true" or media != target or not 0 <= target - pts <= 100:
                    raise ValueError("D3D12 seek voice did not start at the first presented image")
            landed.append(pts)
            landed_audio.append(audio - pts if row["voice"] == "true" else None)
            target = None
        frame = (present, fence, uploaded, pts, media, audio)
        frames.append(frame)
        if jumps == 0:
            steady.append(frame)
            before_seek = dict(**timings, dxgi_presents=present, uploaded=uploaded, media_ms=media)
        if jumps == 2:
            resumed.append(frame)
        if media >= 300:
            if row["voice"] == "true":
                # Keep the end-to-end comparison, including both seek landings.
                # The two signed components explain the same sampled difference.
                audio_deltas.append(audio - pts)
                if peak is None or abs(audio - pts) > abs(peak["audio_minus_pts_ms"]):
                    phase = "landing" if landing else "resumed" if jumps else "steady"
                    peak = dict(sample=len(audio_deltas), phase=phase, seek=jumps, dxgi_presents=present,
                                presents_since_landing=present - landing_present if jumps else None,
                                video_ms=pts, media_ms=media, audio_after_ms=audio,
                                media_minus_pts_ms=media - pts, audio_minus_media_ms=audio - media,
                                audio_minus_pts_ms=audio - pts)
                    # Old traces have only cumulative costs. Never substitute
                    # present_peak_us or read_peak_us for this interval.
                    for stage in ("audio", "video", "draw", "end_draw", "present"):
                        key = f"interval_{stage}_us"
                        if key in row:
                            peak[key] = int(row[key])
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
        raise ValueError(f"Sampled audio/video difference exceeded 150 media ms: {audio_deltas} "
                         f"peak={json.dumps(peak)}")
    return dict(requested=device["requested"], actual=renderer, fallback=device["fallback"] == "true",
                decode=pipeline["decode"], convert=pipeline["convert"], compose=pipeline["compose"],
                present=pipeline["present"], pre_seek=before_seek, **timings, **surfaces,
                adapter=device["adapter"], warp=device["warp"], vendor_id=int(device.get("vendor_id", 0)),
                device_id=int(device.get("device_id", 0)), dxgi_presents=frames[-1][0],
                dx12_completed=frames[-1][1], display_samples=len(frames),
                resumed_samples=len(resumed), post_seek_pts_ms=landed, post_seek_audio_minus_pts_ms=landed_audio,
                audio_samples=len(audio_deltas), audio_peak=peak,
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
        trials = []
        for repeat in range(args.runs):
            for speed in (1, 2):
                modes = (NATIVE,) if args.check_native else ("D3D11",)
                if args.native:
                    modes = trial_order(repeat, speed)
                for mode in modes:
                    label = f"{args.product}-{repeat + 1}-{speed}x-{mode}"
                    print("trial", label, flush=True)
                    output = []
                    try:
                        row = daily.play(exe, args.product, movie, root / label, speed, args.software,
                                         seek=True, renderer=mode, audible=args.audible, trace=output)
                        observed = inspect_trace(output, mode, expected_cues=row["cues"], require_audio=args.require_audio,
                                                 require_hardware=args.require_hardware,
                                                 check_native=args.check_native)
                        if args.require_audio and (row["audio"] != "true" or row["underruns"] != 0):
                            raise ValueError("Missing audio master or buffer underrun")
                    finally:
                        # All inputs are synthetic. Keep paths, text and any unrelated output out of shared logs.
                        sample = [s for s in output if s.startswith(("renderer=", "display=", "video=",
                                  "pipeline=", "h264=", "error=", "recovery=", "cost=decoder ",
                                  "candidate=", "support=", "texture=",
                                  "event=tick ", "event=seek ", "event=avc_seek ", "event=close ", "picture=staged "))]
                        if args.logs:
                            (args.logs / (label + ".log")).write_text("\n".join(sample) + "\n", encoding="utf-8")
                        for line in sample:
                            if line.startswith(("renderer=", "display=", "pipeline=", "h264=", "error=",
                                                "candidate=", "support=", "texture=")):
                                print(label, line, flush=True)
                    summary = {k: row[k] for k in ("video", "audio", "elapsed_ms", "media_ms", "uploaded",
                               "comment_frames", "cues", "visible_max", "p95_ms", "peak_lag_ms", "underruns",
                               "forward_ms", "back_ms", "forward_present_ms", "back_present_ms",
                               "decoded", "skipped", "presents", "presents_s",
                               "steady_cpu_one_core_pct", "start_ms", "over25ms")}
                    summary["uploaded_fps"] = 1000 * row["uploaded"] / row["elapsed_ms"]
                    result = dict(trial=repeat + 1, speed=speed, **summary, **observed)
                    trials.append(result)
                    if args.logs:
                        (args.logs / (label + ".json")).write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
                    status = "confirmed-fallback" if observed["fallback"] else "verified"
                    print(status, label, json.dumps(result), flush=True)
        for speed in (1, 2):
            for mode in sorted({t["actual"] for t in trials}):
                group = [t for t in trials if t["speed"] == speed and t["actual"] == mode and not t["fallback"]]
                if group:
                    values = {k: round(median(t[k] for t in group), 3) for k in (
                        "uploaded_fps", "presents_s", "p95_ms", "peak_lag_ms", "forward_ms", "back_ms",
                        "forward_present_ms", "back_present_ms", "steady_cpu_one_core_pct", "underruns")}
                    print("median", speed, mode, len(group), json.dumps(values), flush=True)
        if args.logs:
            report = dict(product=args.product, archive_sha256=args.sha256.lower(), video_sha256=digest.lower(),
                          trials=trials)
            (args.logs / "summary.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("product", choices=daily.VERSIONS)
    parser.add_argument("archive", type=Path, help="Path to the player ZIP")
    parser.add_argument("sha256", help="Expected SHA-256 of that ZIP")
    parser.add_argument("--motion", nargs=2, metavar=("CLIP", "SHA256"), help="Alternate fixture from perf/motion.py")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--native", action="store_true", help="Compare D3D11 and D3D12 Video, rejecting fallback")
    modes.add_argument("--check-native", action="store_true", help="Check the native request alone, allowing explicit unsupported-adapter fallback")
    parser.add_argument("--software", action="store_true", help="Force CPU video decoding only")
    parser.add_argument("--require-hardware", action="store_true", help="Reject software or unidentified DXGI adapters")
    parser.add_argument("--require-audio", action="store_true", help="Require advancing XAudio2, no underrun and sampled A/V difference within 150 media ms")
    parser.add_argument("--audible", action="store_true", help="Play the synthetic sync tones at 10%% player volume")
    parser.add_argument("--runs", type=int, default=1)
    parser.add_argument("--logs", type=Path, help="New directory for synthetic trial logs")
    args = parser.parse_args()
    if args.software and (args.native or args.require_hardware or args.check_native):
        parser.error("Forced CPU decode is incompatible with native or hardware checks")
    if sys.platform != "win32" or ctypes.sizeof(ctypes.c_void_p) != 8 or args.runs < 1:
        parser.error("Run on Windows with 64-bit Python and at least one trial")
    run(args)


if __name__ == "__main__":
    main()
