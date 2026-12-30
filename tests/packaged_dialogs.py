"""Check F1 and the title → related works tab with pause/resume through the stock Windows executable on its demo.
Only address windows owned by the child process. No injected desktop input.
"""
import argparse
import ctypes as ct
from ctypes import wintypes as wt
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


user = ct.WinDLL("user32", use_last_error=True)
user.FindWindowExW.argtypes = [wt.HWND, wt.HWND, wt.LPCWSTR, wt.LPCWSTR]
user.FindWindowExW.restype = wt.HWND
user.GetWindowThreadProcessId.argtypes = [wt.HWND, ct.POINTER(wt.DWORD)]
user.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ct.c_int]
user.IsWindowVisible.argtypes = [wt.HWND]
user.GetClientRect.argtypes = [wt.HWND, ct.POINTER(wt.RECT)]
user.GetDpiForWindow.argtypes = [wt.HWND]
user.InvalidateRect.argtypes = [wt.HWND, ct.POINTER(wt.RECT), wt.BOOL]
user.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]


def owned(hwnd, proc):
    pid = wt.DWORD()
    return (proc.poll() is None and user.GetWindowThreadProcessId(hwnd, ct.byref(pid))
            and pid.value == proc.pid)


def child(proc, name, prefix):
    until = time.monotonic() + 3
    buf = ct.create_unicode_buffer(128)
    while time.monotonic() < until and proc.poll() is None:
        prev = None
        while hwnd := user.FindWindowExW(None, prev, name, None):
            if owned(hwnd, proc) and user.IsWindowVisible(hwnd):
                user.GetWindowTextW(hwnd, buf, len(buf))
                if buf.value.startswith(prefix):
                    return hwnd
            prev = hwnd
        time.sleep(0.012)
    raise RuntimeError(f"Missing window for {prefix}")


def post(proc, hwnd, msg, code=0, data=1):
    require(owned(hwnd, proc) and user.PostMessageW(hwnd, msg, code, data), "Window ownership changed")


def click(proc, hwnd, *, title=False):
    require(owned(hwnd, proc), "Unexpected window")
    box = wt.RECT()
    require(user.GetClientRect(hwnd, ct.byref(box)), "No client area")
    scale = user.GetDpiForWindow(hwnd) / 96
    # Stay in the title strip above the comment link, or the second tab.
    x = box.right - round(210 * scale) if title else 3 * box.right // 4
    y = round((15 if title else 67) * scale)
    require(0 < x < box.right and 0 < y < box.bottom, "Invalid client point")
    point = (y << 16) | x
    post(proc, hwnd, 0x200, 0, point)
    post(proc, hwnd, 0x201, 1, point)
    post(proc, hwnd, 0x202, 0, point)


def trial(exe, product, root, pause, related):
    folder = root / ("NiconeonBlood" if product == "Local" else "BloodCueStream")
    folder.mkdir()
    settings = folder / "settings.json"
    config = dict(version=1, offline=True, font=28)
    if related:
        config.update(theme=2 if pause else 1)
    if pause:
        config.update(pause_dialogs=True, shared_ng=2, past_interval_seconds=197)
    settings.write_text(json.dumps(config), encoding="utf-8")
    env = dict(os.environ, BLOOD_TRACE="1", BLOOD_POC_SPEED="2", BLOOD_POC_SECONDS="5")
    cls = f"BloodCue{product}Window"
    with subprocess.Popen([exe, "--profile-dir", root, "--demo"], cwd=exe.parent, env=env,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as proc:
        timer = threading.Timer(30, proc.kill)
        timer.start()
        try:
            start, gate, events = None, None, []
            for line in proc.stdout:
                if not line.startswith(b"event="):
                    continue
                row = dict(pair.split("=", 1) for pair in line.decode("utf-8").split() if "=" in pair)
                events.append(row)
                if row["event"] != "tick" or int(row["media_ms"]) < 500 or start is not None:
                    continue
                start = row
                player = child(proc, cls, f"BloodCue {product}")
                if related:
                    click(proc, player, title=True)
                    guide = child(proc, cls, "動画情報・概要欄")
                    click(proc, guide)
                    require(child(proc, cls, "動画情報・関連作品") == guide, "Replaced the overview window")
                else:
                    post(proc, player, 0x100, 112)  # F1
                    guide = child(proc, cls, "ショートカットキー")
                if pause:
                    require(child(proc, cls, f"BloodCue {product}  ·  停止") == player, "Player did not pause")
                    # A paused player does not continuously repaint. Request
                    # two real repaints, well past the 500 ms trace interval.
                    for _ in range(2):
                        time.sleep(0.60)
                        require(owned(player, proc) and user.InvalidateRect(player, None, False),
                                "Unable to refresh paused movie")
                    time.sleep(0.15)
                else:
                    time.sleep(1.2)
                if related:
                    post(proc, guide, 0x100, 37)  # Left moves focus back to the description.
                    require(child(proc, cls, "動画情報・概要欄") == guide, "Cannot return to the description")
                post(proc, guide, 0x10)
                gate = time.monotonic()
            require(proc.wait() == 0 and start and gate and events[-1]["event"] == "close", "Demo incomplete")
        finally:
            timer.cancel()
            if proc.poll() is None:
                proc.kill()
    edges = [r for r in events if r["event"] == "pause"]
    if pause:
        require([r["paused"] for r in edges] == ["true", "false"], "Wrong pause ownership")
        a, b = edges
        # The first pause notification precedes painting the paused movie.
        # Its comment_ms still describes the previous presentation.
        frozen = [r for r in events if r["event"] == "tick" and r["paused"] == "true"]
        keys = ("media_ms", "video_ms", "audio_ms", "played", "uploaded")
        stamp = ("elapsed_ms", *keys, "comment_ms")
        print(f"{product} pause, repaints, resume and exit {stamp}",
              [tuple(row[k] for k in stamp) for row in [a, *frozen, b, events[-1]]], flush=True)
        require(int(b["elapsed_ms"])-int(a["elapsed_ms"]) >= 1000 and frozen,
                "Insufficient pause or no paused presentation")
        require(all(r[k] == a[k] for r in [*frozen, b] for k in keys) and
                all(r["comment_ms"] == b["comment_ms"] for r in frozen) and
                abs(int(b["comment_ms"])-int(b["media_ms"])) <= 120 and
                abs(int(b["video_ms"])-int(b["media_ms"])) <= 150 and
                int(events[-1]["media_ms"]) > int(b["media_ms"])+500, "Clocks did not freeze and resume together")
    else:
        ticks = [r for r in events if r["event"] == "tick" and
                 0 < int(r["elapsed_ms"])-int(start["elapsed_ms"]) <= 1200]
        require(not edges and ticks and all(int(ticks[-1][key]) > int(start[key])
                for key in ("uploaded", "presents", "media_ms", "video_ms", "comment_ms")), "Playback stalled under the reading window")
    saved = json.loads(settings.read_bytes())
    require(saved["font"] == 28 and saved["pause_dialogs"] is pause and
            saved["past_interval_seconds"] == (197 if pause else 60) and
            saved["shared_ng"] == (2 if pause else 0), "Lost old or new preferences")
    view = "related works" if related else "F1"
    print(f"{product} packaged {view} pause={pause} clocks, resume and preferences passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--product", choices=("Local", "Stream"), required=True)
    args = parser.parse_args()
    for check_related in (False, True):
        for enabled in (False, True):
            with tempfile.TemporaryDirectory(prefix="BloodCue-Demo-") as tmp:
                trial(args.exe.resolve(), args.product, Path(tmp), enabled, check_related)
