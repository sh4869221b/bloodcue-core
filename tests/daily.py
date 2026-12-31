"""Compare two Windows x64 player ZIPs on the same synthetic offline input.

No real library, login or network media is used. The only optional download
is the exact release archive, verified before either executable is started.
"""
import argparse
import ctypes
from enum import Enum, unique
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
from statistics import quantiles
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import zipfile
import zlib

CORE = Path(__file__).resolve().parents[1]
VIDEO = CORE / "testdata" / "hd60.mp4"
VIDEO_SHA = "4f5d1600a3b797c33493ae09a667200027429d948c7a40c9bd46806b26b8ee3f"
VERSIONS = {
    "Local": ("0.2.2", "f63155b5e38689fd24c455dc6290008c17ea296e6cac1725fb45584115b096de"),
    "Stream": ("0.1.3", "6afd7e27203f00196ea0bff5c9f515b6db7f61493388042cc239cfa658985e27"),
}
METRICS = ("elapsed_ms media_ms decoded uploaded skipped presents p95_ms peak_us "
           "over25ms peak_lag_ms underruns retained_bytes dsp_us cues visible_max "
           "comment_frames tiles draws").split()


def sample_thumbnail():
    """A 320×180 RGB cache hit for WIC. Keep all fixture work outside playback."""
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    header = struct.pack(">IIBBBBB", 320, 180, 8, 2, 0, 0, 0)
    raw = bytearray()
    for y in range(180):
        raw.append(0)
        for x in range(320):
            raw.extend((x // 2, y, ((x + y) // 8) * 4))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def verify(file, sha):
    if hashlib.sha256(file.read_bytes()).hexdigest() != sha.lower():
        raise ValueError(f"Unexpected digest for {file.name}")


def extract(archive, sha, product, destination, video):
    verify(archive, sha)
    destination.mkdir()
    exe = destination / f"BloodCue{product}.exe"
    with zipfile.ZipFile(archive) as z:
        exe.write_bytes(z.read(exe.name))
        print(destination.name, z.read("COMMIT.txt").decode().strip(),
              z.read("CORE_COMMIT.txt").decode().strip(), sha, flush=True)
    # Stream --demo opens this file relative to its own executable. Neither
    # distribution nor the normal smoke test's directory is modified.
    shutil.copyfile(video, destination / "sync.mp4")
    return exe


def folder(root, video=VIDEO):
    directory = root / "動画"
    directory.mkdir()
    movies = []
    for i in range(512):
        path = directory / f"20261201｜sm{23000000+i}｜投稿者{i%32}｜散歩の記録 第{i%12+1}話｜0-24-03.mp4"
        path.touch()
        movies.append(path)
    movie = movies[0]
    shutil.copyfile(video, movie)
    rows = [{"vposMs": i * 250 + i * 43 % 133,
             "body": "いいね！" if i % 3 == 0 else f"今日も楽しみにしていました {i}",
             "commands": ["ue", "yellow"] if i % 19 == 0 else ["184", "white"]}
            for i in range(64)]
    movie.with_suffix(".comments.json").write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")
    return movie


@unique
class Product(Enum):
    Local = "NiconeonBlood", "file-panel.json"
    Stream = "BloodCueStream", "catalog-panel.json"

    def __init__(self, folder, panel):
        self.folder = folder
        self.panel = panel


@unique
class Renderer(Enum):
    D3D11 = "D3D11"
    Native12 = "D3D12Native"


def profile(root, product, *, renderer=None, audible=False, thumbnails=True):
    try:
        adapter = Product[product]
    except KeyError as err:
        raise ValueError("Unexpected product") from err
    try:
        mode = Renderer(renderer) if renderer is not None else None
    except ValueError as err:
        raise ValueError("Unexpected renderer") from err
    local = adapter is Product.Local
    state = root / adapter.folder
    state.mkdir(parents=True)
    settings = dict(version=1, offline=True, comments=True, fps=60, muted=True)
    if mode is not None:
        (state / "renderer.json").write_text(json.dumps(dict(version=1, renderer=mode.value)), encoding="utf-8")
    if audible:
        settings.update(muted=False, volume=10)
    panel = dict(version=1, show=True, thumbs=True, videos_only=local)
    (state / "settings.json").write_text(json.dumps(settings), encoding="utf-8")
    (state / adapter.panel).write_text(json.dumps(panel), encoding="utf-8")
    if local and thumbnails:
        cache = state / "thumbnails"
        cache.mkdir()
        png = sample_thumbnail()
        for i in range(32):
            (cache / f"sm{23000000+i}.img").write_bytes(png)


def counters(proc):
    # Read the child handle only. Win32 transfer counters include pipes,
    # file cache hits and other I/O. They do not count physical disk reads.
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    handle = ctypes.c_void_p(int(proc._handle))
    creation, end, system, user = (ctypes.c_uint64() for _ in range(4))
    io = (ctypes.c_uint64 * 6)()
    # PROCESS_MEMORY_COUNTERS on x64 has two DWORDs then eight SIZE_Ts.
    memory = (ctypes.c_uint64 * 9)()
    memory[0] = ctypes.sizeof(memory)
    if not (kernel.GetProcessTimes(handle, ctypes.byref(creation), ctypes.byref(end),
                                  ctypes.byref(system), ctypes.byref(user))
            and kernel.GetProcessIoCounters(handle, io)
            and kernel.K32GetProcessMemoryInfo(handle, memory, ctypes.sizeof(memory))):
        raise ctypes.WinError(ctypes.get_last_error())
    return dict(cpu_ms=(system.value + user.value) / 10000,
                peak_mib=memory[1] / 1048576, working_mib=memory[2] / 1048576,
                read_bytes=io[3], write_bytes=io[4],
                reads=io[0], writes=io[1])


def fields(line):
    return dict(item.split("=", 1) for item in line.split() if "=" in item)


def video_path(rows):
    # The first key identifies a trace record. Stream also logs video=byte_count
    # inside relaydiag records for the init and opening HLS fragments.
    paths = [row["video"] for row in rows if next(iter(row), None) == "video"]
    if len(paths) != 1 or paths[0] not in ("CPU", "GPU"):
        raise ValueError(f"Expected one video path, got {paths}")
    return paths[0]


def post_seek(proc, product, forward):
    # Post only to this test child's main window. Never send system-wide
    # keyboard events or interact with a foreground app or existing player.
    user = ctypes.WinDLL("user32", use_last_error=True)
    user.FindWindowExW.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_wchar_p]
    user.FindWindowExW.restype = ctypes.c_void_p
    previous = None
    while True:
        hwnd = user.FindWindowExW(None, previous, f"BloodCue{product}Window", None)
        if not hwnd or proc.poll() is not None:
            raise RuntimeError("Isolated test window not found")
        previous = hwnd
        owner = ctypes.c_ulong()
        win = ctypes.c_void_p(hwnd)
        user.GetWindowThreadProcessId(win, ctypes.byref(owner))
        if owner.value == proc.pid:
            key = 0x27 if forward else 0x25
            start = time.perf_counter_ns()
            if not user.PostMessageW(win, 0x100, key, 1):
                raise ctypes.WinError(ctypes.get_last_error())
            return start


def check_seek(row, old, forward):
    at = int(row["media_ms"])
    step = (at-old) * (1 if forward else -1)
    if (not 4000 <= step <= 6000 or int(row["comment_ms"]) != at
            or not 0 <= at - int(row["video_ms"]) <= 100):
        raise ValueError("Seek did not produce a matching video and comment clock")
    return at


def parse(lines, product, speed, *, hls=False, entry=False):
    rows = [fields(line) for line in lines]
    ticks = [r for r in rows if r.get("event") == "tick"]
    if len(ticks) < 2 or not any(r.get("event") == "close" for r in rows):
        raise ValueError("Incomplete playback")
    t = ticks[-1]
    result = {name: int(t[name]) for name in METRICS}
    video = video_path(rows)
    picture = next(r for r in rows if r.get("picture") == "staged")
    # Separate CMAF AAC can extend the VOD by the encoder priming
    # samples. Keep the packaged MP4 duration check exact.
    size = ("480", "270") if entry else ("1920", "1080")
    local_cues = 3 if entry else 64
    length_delta = abs(int(t["length_ms"]) - 16000)
    if (length_delta > (100 if hls else 0) or int(t["rate_pct"]) != speed * 100
            or (picture["width"], picture["height"]) != size
            or result["cues"] != (local_cues if product == "Local" else 12)
            or min(result["uploaded"], result["presents"], result["comment_frames"]) < 3
            or result["visible_max"] < 1 or result["media_ms"] < 900):
        raise ValueError("Unexpected picture, rate, presentation or overlay")
    if product == "Local":
        listing = next(r for r in rows if r.get("folder") == "finished")
        if listing["ok"] != "true" or int(listing["matched"]) != (1 if entry else 512):
            raise ValueError("Folder did not finish")
        result.update(folder_ms=int(listing["elapsed_ms"]))
    elif not any(r.get("catalog") == "ready" and r["rows"] == "1" for r in rows):
        raise ValueError("Offline catalog did not appear")
    return dict(video=video, audio=t["audio_master"], **result)


def play(exe, product, movie, isolated, speed, software, seek=False, *,
         renderer=None, audible=False, trace=None, pcm_probe=False, hls_probe=False, entry=False):
    presented_seek = renderer is not None or entry
    env = {k: v for k, v in os.environ.items() if not k.startswith(("BLOOD_", "BLOODCUE_"))}
    env.update(BLOOD_TRACE="1", BLOOD_POC_SPEED=str(speed), BLOOD_POC_SECONDS="7" if seek else "5",
               BLOOD_SOFTWARE="1" if software else "0")
    if hls_probe:
        if (product != "Stream" or exe.name != "BloodCueStreamProbe.exe" or movie or audible or not seek
                or renderer is None or not isolated.name.startswith("BloodCueStreamProbe-Hls-")
                or not (isolated / "mock-hls" / "index.m3u8").is_file()):
            raise ValueError("HLS is restricted to the isolated Stream probe and synthetic fixture")
        env.update(BLOODCUE_ENGINE="1", BLOODCUE_HLS_RENDER="pcm" if pcm_probe else "xaudio")
    elif pcm_probe:
        if exe.name != f"BloodCue{product}Probe.exe" or audible or not seek or renderer is None:
            raise ValueError("Synthetic PCM is restricted to the isolated HD probe")
        env.update(BLOODCUE_DAILY="1", BLOODCUE_ENGINE="renderer-pcm")
    profile(isolated, product, renderer=renderer, audible=audible, thumbnails=not entry)
    cmd = [exe, "--profile-dir", isolated, movie if movie else "--demo"]
    before = time.perf_counter_ns()
    with subprocess.Popen(cmd, cwd=exe.parent, env=env, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace") as proc:
        timer = threading.Timer(45, proc.kill)
        timer.start()
        lines = []
        start = sample = first = sent = None
        seeks = {}
        awaiting_display = None
        first_presents = {}
        forward = speed == 1  # at 4 s, jump from 4 to 9 or from 8 to 3
        old = 0
        try:
            for line in proc.stdout:
                if trace is not None:
                    trace.append(line.rstrip())
                if line.startswith("event=start "):
                    start = (time.perf_counter_ns() - before) / 1e6
                if line.startswith("event=tick "):
                    if sent is not None:
                        continue  # keep seek work separate from steady playback
                    sample = counters(proc)
                    tick = fields(line)
                    elapsed = int(tick["elapsed_ms"])
                    if first is None and start is not None:
                        first = elapsed, sample["cpu_ms"]
                    if seek and elapsed >= 4000:
                        old = int(tick["media_ms"])
                        sent = post_seek(proc, product, forward)
                elif line.startswith("event=seek ") and sent is not None:
                    delay = (time.perf_counter_ns() - sent) / 1e6
                    old = check_seek(fields(line), old, forward)
                    seeks["forward_ms" if forward else "back_ms"] = delay
                    if presented_seek:
                        # An event acknowledges preroll, before painting. Use
                        # the first post-Present record for the visible update
                        # and only then send the second key to this window.
                        awaiting_display = "forward_present_ms" if forward else "back_present_ms"
                    elif len(seeks) == 1:
                        forward = not forward
                        sent = post_seek(proc, product, forward)
                elif awaiting_display and line.startswith("display="):
                    first_presents[awaiting_display] = (time.perf_counter_ns() - sent) / 1e6
                    awaiting_display = None
                    if len(seeks) == 1:
                        old = int(fields(line)["media_ms"])
                        forward = not forward
                        sent = post_seek(proc, product, forward)
                lines.append(line)
            if proc.wait() != 0 or start is None or sample is None:
                raise RuntimeError("Player timed out or failed before the first presentation")
        finally:
            timer.cancel()
            if proc.poll() is None:
                proc.kill()
    if first is None or (seek and len(seeks) != 2):
        raise ValueError("Missing playback or seek measurements")
    if presented_seek and seek and len(first_presents) != 2:
        raise ValueError("Missing first post-seek presentation")
    result = parse(lines, product, speed, hls=hls_probe, entry=entry)
    if software and result["video"] != "CPU":
        raise ValueError("Software diagnostic was not active")
    # Use the last tick for both the process sample and presentation data.
    total = start + result["elapsed_ms"]
    steady = 100 * (sample["cpu_ms"] - first[1]) / (result["elapsed_ms"] - first[0])
    return dict(start_ms=start, **result, **sample, **seeks, **first_presents,
                steady_cpu_one_core_pct=steady,
                cpu_one_core_pct=100 * sample["cpu_ms"] / total,
                presents_s=1000 * result["presents"] / result["elapsed_ms"])


def quartiles(values):
    return [round(v, 3) for v in quantiles(values, n=4, method="inclusive")]


def probe_metrics(lines):
    """Time only the work inside the pinned test binaries' matching spans."""
    result, checks = {}, {}
    expected = {"wic": 32, "color": 256, "draw": 120, "library": 120}
    for line in lines:
        if line.startswith("frames="):
            if "dark100" in checks:
                raise ValueError("Duplicate frame checks")
            item = fields(line)
            checks["dark100"] = int(item["frames"])
            checks["light150"] = int(item["light"])
            continue
        if line.startswith("drain="):
            item = fields(line)
            tag = item["drain"]
            count = int(item["n"])
            if tag not in ("draw", "library") or count != expected[tag] or tag not in checks or tag + "_crc" in checks:
                raise ValueError("Unexpected readback")
            checks[tag + "_crc"] = int(item["crc"])
            elapsed = int(item["ns"]) / count
            if elapsed < result[tag + "_ns"]:
                raise ValueError("Readback precedes EndDraw")
            result[tag + "_drained_ns"] = elapsed
            continue
        if not line.startswith("daily="):
            continue
        item = fields(line)
        tag = item["daily"]
        count = int(item["n"])
        if tag not in expected or count != expected[tag] or tag in checks:
            raise ValueError("Unexpected diagnostic span")
        checks[tag] = int(item["check"])
        for metric in ("ns", "bytes", "alloc"):
            result[f"{tag}_{metric}"] = int(item[metric]) / count
    if (checks.keys() != expected.keys() | {"dark100", "light150", "draw_crc", "library_crc"}
            or not checks["draw"] or not checks["library"] or checks["draw_crc"] != checks["dark100"]
            or checks["dark100"] == checks["light150"]):
        raise ValueError("Missing diagnostic data")
    return result, checks


def step_metrics(lines):
    result = {}
    for line in lines:
        if not line.startswith("steps="):
            continue
        item = {k: int(v) for k, v in fields(line).items()}
        speed = item["steps"]
        prefix = f"{speed}_"
        elapsed = item["elapsed"]
        idle, long = item["idle"], item["over8"]
        if (speed not in (100, 200) or prefix + "presents_s" in result or elapsed < 1200000000
                or item["frames"] < 1 or not 0 <= long <= idle or not 0 <= item["idle_ns"] <= elapsed):
            raise ValueError("Invalid playback step sample")
        result[prefix + "presents_s"] = 1e9 * item["frames"] / elapsed
        result[prefix + "nonpresent_s"] = 1e9 * idle / elapsed
        result[prefix + "nonpresent_over8_s"] = 1e9 * long / elapsed
        result[prefix + "nonpresent_pct"] = 100 * item["idle_ns"] / elapsed
    if len(result) != 8:
        raise ValueError("Missing playback step sample")
    return result


def probe_trials(product, binaries, runs, software):
    with tempfile.TemporaryDirectory(prefix="BloodCue-render-") as d:
        root = Path(d)
        players = []
        for label, path, digest in (("release", *binaries[:2]), ("pr", *binaries[2:])):
            directory = root / label
            directory.mkdir()
            exe = directory / f"BloodCue{product}Probe.exe"
            shutil.copyfile(path, exe)
            verify(exe, digest)
            shutil.copyfile(VIDEO, directory / "sync.mp4")
            (directory / "daily.png").write_bytes(sample_thumbnail())
            players.append((label, exe))
        env = {k: v for k, v in os.environ.items() if not k.startswith(("BLOOD_", "BLOODCUE_"))}
        env.update(BLOOD_TRACE="1", BLOODCUE_DAILY="1", BLOOD_SOFTWARE="1" if software else "0")
        data = {label: [] for label, _ in players}
        first = None
        for i in range(-1, runs):
            for label, exe in (players if i % 2 == 0 else reversed(players)):
                trial = root / f"BloodCue{product}Probe-{label}-{i}"
                command = [exe, "--profile-dir", trial, "--demo"]
                trace = subprocess.check_output(command, cwd=exe.parent, env=env, timeout=60,
                                                text=True, encoding="utf-8", errors="replace")
                row, checks = probe_metrics(trace.splitlines())
                row.update(step_metrics(trace.splitlines()))
                if first is None:
                    first = checks
                    print("probe-checks", checks, flush=True)
                if checks != first:
                    raise ValueError("Mismatched thumbnail, color or UI fixture")
                if i >= 0:
                    data[label].append(row)
                    print("probe-sample", label, i, json.dumps(row), flush=True)
        for label, rows in data.items():
            result = {k: quartiles([row[k] for row in rows]) for k in rows[0]}
            print("probe-quartiles", label, json.dumps(result), flush=True)


def summary(rows):
    if len({(r["video"], r["audio"]) for r in rows}) != 1:
        raise ValueError("Mixed video/audio backends. Compare like-for-like runs only.")
    return {k: quartiles([r[k] for r in rows]) for k in rows[0] if k not in ("video", "audio")}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("product", choices=VERSIONS)
    ap.add_argument("candidate", type=Path)
    ap.add_argument("sha256", help="Expected SHA-256 of the candidate ZIP")
    ap.add_argument("--reference", type=Path, help="Already downloaded release ZIP")
    ap.add_argument("--runs", type=int, default=5)
    ap.add_argument("--motion", nargs=2, metavar=("CLIP", "SHA256"), help="Alternate fixture from perf/motion.py")
    ap.add_argument("--probes", nargs=4, metavar=("OLD_EXE", "OLD_SHA", "NEW_EXE", "NEW_SHA"),
                    help="Also compare redraws, WIC and container metadata in the diagnostic binaries")
    ap.add_argument("--software", action="store_true", help="Force the CPU path in both players")
    ap.add_argument("--seek", action="store_true", help="After the playback sample, post arrow keys to the test child only")
    a = ap.parse_args()
    if sys.platform != "win32" or ctypes.sizeof(ctypes.c_void_p) != 8 or a.runs < 3:
        ap.error("Run on Windows with 64-bit Python and at least three trials")
    video, expected = (Path(a.motion[0]), a.motion[1]) if a.motion else (VIDEO, VIDEO_SHA)
    verify(video, expected)
    print("video-sha256", expected, flush=True)
    if a.probes:
        verify(VIDEO, VIDEO_SHA)
        probe_trials(a.product, a.probes, a.runs, a.software)
    version, digest = VERSIONS[a.product]
    with tempfile.TemporaryDirectory(prefix="BloodCue-daily-") as temp:
        root = Path(temp)
        reference = a.reference
        if not reference:
            reference = root / f"BloodCue-{a.product}-win-x64.zip"
            url = (f"https://github.com/sh4869221b/bloodcue-{a.product.lower()}/releases/"
                   f"download/v{version}/{reference.name}")
            with urllib.request.urlopen(url, timeout=45) as src, reference.open("wb") as dst:
                shutil.copyfileobj(src, dst)
        players = [extract(reference, digest, a.product, root / "release", video),
                   extract(a.candidate, a.sha256, a.product, root / "pr", video)]
        movie = folder(root, video) if a.product == "Local" else None
        for exe in players:
            play(exe, a.product, movie, root / f"warm-{exe.parent.name}", 1, a.software)
        for speed in (1, 2):
            data = {"release": [], "pr": []}
            for run in range(a.runs):
                for exe in (players if run % 2 == 0 else reversed(players)):
                    label = exe.parent.name
                    trial = root / f"{label}-{speed}-{run}"
                    row = play(exe, a.product, movie, trial, speed, a.software, a.seek)
                    data[label].append(row)
                    print("sample", speed, label, run, json.dumps(row), flush=True)
            if any(data["release"][0][k] != data["pr"][0][k] for k in ("video", "audio")):
                raise ValueError("Video or audio backend changed between builds")
            for label, rows in data.items():
                print("q1-median-q3", speed, label, json.dumps(summary(rows)), flush=True)


if __name__ == "__main__":
    main()
