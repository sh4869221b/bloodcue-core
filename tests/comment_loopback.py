"""Exercise the native comment UI with invented account proofs and loopback JSON."""
from __future__ import annotations

import argparse
import collections
import email.utils
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MARKERS = (
    "automatic-signed-no-cache",
    "explicit-public-and-ordinary-id",
    "offline-restore-no-guest-race",
    "refusal-rate-network-invalid-no-downgrade",
    "video-change-rejected-old-reply",
    "partial-public-no-past",
    "past-wait-during-double-speed",
    "independent-guest-baseline-protected-past",
    "account-switch-rejected-success-and-401",
    "logout-no-prior-history-or-rows",
    "expired-watch-guest-no-browser",
    "automatic-guest-snapshot",
    "local-expiry-discarded-result",
    "missing-viewer-guest",
    "profile-automatic-ok",
)
PRIVATE = (b"synthetic-app-test", b"second-synthetic-account", b"synthetic-access",
           b"user_session=", b"threadKey", b"viewer", b"older-page", b"signed-sm", b"second-sm")


def require(condition: bool, message: str):
    if not condition:
        raise RuntimeError(message)


def response(key, before):
    guest = key.startswith("guest-")
    row = {
        "body": "older-page" if before else key,
        "vposMs": 100 if before else 500,
        "id": "previous" if before else "current",
        "postedAt": ("2021-01-01T00:00:00Z" if before else
                     "2022-01-01T00:00:00Z" if guest else "2022-01-01T00:00:03Z"),
        "userId": "922",
    }
    rows = [row]
    if before:
        # 63 older comments over 16 seconds, plus the current row.
        rows = [dict(row, body=f"older-page-{i}", id=f"previous{i}", vposMs=100+250*i,
                     postedAt=f"2021-01-01T00:{i//60:02d}:{i%60:02d}Z") for i in range(63)]
    if key.endswith(("-sm21", "-sm31", "-sm36")):
        # 1,500 total rows across a 20-minute episode. Only a handful
        # overlap the moving 16-second portion of this synthetic movie.
        rows = [dict(row, body=f"{row['body']}-{i}", id=f"{row['id']}{i}",
                     vposMs=100+i*(2400 if before else 1200)+(500 if before else 0),
                     score=(-4800 if i % 25 == 0 else 0),
                     postedAt=(f"2021-01-01T00:{i//60:02d}:{i%60:02d}Z" if before else row["postedAt"]))
                for i in range(500 if before else 1000)]
    if key == "guest-sm16":
        rows.append({"id": "incomplete", "body": "missing-position"})
    thread = {"id": "205" if guest else "105", "fork": "main", "commentCount": len(rows), "comments": rows}
    return {"meta": {"status": 200}, "data": {"threads": [thread]}}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        retry = None
        try:
            require(self.path == "/v1/threads" and not self.headers.get("Cookie")
                    and not self.headers.get("Authorization"), "unexpected request")
            size = int(self.headers["Content-Length"])
            require(1 <= size <= 65536, "unexpected length")
            obj = json.loads(self.rfile.read(size))
            key = obj["threadKey"]
            require(re.fullmatch(r"(?:guest|signed|second|retired)-sm(?:9|1\d|2\d|3[0-6])", key), "unexpected key")
            before = obj["additionals"].get("when")
            special = key.startswith("signed-sm") and int(key[9:]) >= 21
            require(before is None or ((special or key == "signed-sm9") and before == 1640995201),
                    "past cursor must come from the public baseline")
            require(obj == {
                "params": {"language": "ja-jp", "targets": [
                    {"id": "205" if key.startswith("guest-") else "105", "fork": "main"}
                ]},
                "threadKey": key,
                "additionals": {} if before is None else {"when": before},
            }, "unprojected watch data")
            self.server.posts.append((key, before))
            if before and not special:
                # The UI has to keep presenting the signed view while the
                # worker waits. Do not approximate this with a fixed sleep.
                require(self.server.resume_past.wait(3), "no playback during past request")
            status = {"signed-sm11": 401, "retired-sm19": 401, "retired-sm14": 429}.get(key, 200)
            if before and special:
                time.sleep(0.82)
                if key == "signed-sm30":
                    self.close_connection = True
                    return
                status, retry = {
                    "signed-sm22": (429, "367"),
                    "signed-sm23": (429, email.utils.formatdate(time.time()+910, usegmt=True)),
                    "signed-sm24": (503, "420"),
                    "signed-sm25": (401, None),
                    "signed-sm26": (403, None),
                    "signed-sm28": (429, "620"),
                    "signed-sm29": (429, "not-a-date"),
                    "signed-sm33": (502, None),
                    "signed-sm34": (429, None),
                }.get(key, (200, None))
            payload = json.dumps(response(key, before)).encode("utf-8")
            if key == "signed-sm35" and before:
                payload = b'{"meta":{"status":429}}'
            if key == "retired-sm20":
                payload = b'{"meta":{"status":401}}'
        except Exception:
            self.server.errors.append("invalid request")
            status, payload = 400, b"{}"
        self.send_response(status)
        if retry is not None:
            self.send_header("Retry-After", retry)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)


def run(exe, product, trial, server):
    # Run in an isolated directory including the local filename entry point.
    placed = trial / exe.name
    shutil.copyfile(exe, placed)
    for name in ("sync.mp4", "sm9.mp4"):
        shutil.copyfile(Path(__file__).resolve().parents[1] / "testdata/sync.mp4", trial / name)
    profile = trial / f"BloodCue{product}Probe-Automatic"
    if os.name == "nt":
        command, folder = [str(placed)], str(profile)
    else:
        command, folder = ["wine64", str(placed)], f"C:\\{trial.name}\\{profile.name}"
    env = dict(os.environ, BLOOD_TRACE="1", BLOODCUE_PROFILE_STEP="automatic",
               BLOODCUE_COMMENT_PORT=str(server.server_port))
    trace = bytearray()
    with subprocess.Popen(command + ["--profile-dir", folder, "--demo"], cwd=trial, env=env,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as proc:
        timeout = threading.Timer(100, proc.kill)
        timeout.start()
        try:
            for line in proc.stdout:
                trace.extend(line)
                if line.strip() == b"probe=past-wait-during-double-speed":
                    server.resume_past.set()
            proc.wait()
        finally:
            timeout.cancel()
            if proc.poll() is None:
                proc.kill()
    markers = [line[6:] for line in trace.decode("utf-8", errors="replace").splitlines()
               if re.fullmatch(r"probe=[A-Za-z0-9_-]+", line)]
    for name in markers:
        if name in MARKERS or name.endswith(("-failed", "-timeout")):
            print(f"{product} probe={name}", flush=True)
    require(not server.errors, "invalid request on the loopback wire")
    require(proc.returncode == 0, f"{product} native automatic probe failed ({proc.returncode})")
    require(all(name in markers for name in MARKERS), "missing native checks")
    require(not any(token in trace for token in PRIVATE[:5]), "unexpected trace data")
    require(markers[:markers.index(MARKERS[0])].count("signed-sm9") == 1,
            "duplicate watch before the first signed result")
    guest = markers[markers.index("expired-watch-guest-no-browser"):markers.index("automatic-guest-snapshot")]
    require(guest.count("guest-sm9") == 1,
            "duplicate watch during guest playback")
    if product == "Stream":
        require(markers.count("consumed-playback-plan") == 2, "missing relay handoff")
        require("reused-key-refresh-once-never-on-limit" in markers
                and "expired-stream-initial-public-retry" in markers, "missing stream coverage")
        for number in (19, 20):
            require(server.posts.count((f"retired-sm{number}", None)) == 1
                    and markers.count(f"signed-sm{number}") == 1, "unexpected key renewal")
        require(server.posts.count(("retired-sm14", None)) == 1 and markers.count("signed-sm14") == 1,
                "retried after rate limit")
    else:
        require("local-sidecar-and-mismatch-before-watch" in markers, "missing sidecar check")
    between = markers[markers.index(MARKERS[1]):markers.index(MARKERS[2])]
    require(not any(m.startswith("guest-") for m in between), "guest read during restore")
    calls = collections.Counter(server.posts)
    require(calls["signed-sm9", 1640995201] == 1, "expected exactly one past page")
    require(calls["signed-sm11", None] == 1, "unexpected thread retry")
    for blocked in (11, 13, 14, 15, 18):
        require(f"guest-sm{blocked}" not in markers, "unexpected guest fallback after refusal")
    require(calls["guest-sm12", None] == 1 and calls["second-sm12", None] == 1,
            "old watch failure interfered with the current session")
    files = [path for path in profile.rglob("*") if path.is_file()]
    require(files, "empty profile")
    archives = [path for path in files if path.suffix == ".past"]
    require(len(archives) == 1 and re.fullmatch(r"[0-9a-f]{64}\.past", archives[0].name)
            and re.fullmatch(rb"[0-9a-f]+", archives[0].read_bytes()), "unprotected past history")
    for path in files:
        data = path.read_bytes()
        require(not any(token in data for token in PRIVATE), "private data persisted in profile")
    for name in ("sm9.json", "sm9.history.json", "sm12.json"):
        present = [p for p in files if p.name == name and p.parent.name == "comments"]
        require(len(present) == 1 and b"guest-sm" in present[0].read_bytes(), "missing public rows")
    print(f"{product} automatic comments verified ({len(server.posts)} synthetic thread requests)")


def motion_cases(exe, product, trial, server):
    """Independent storage roots avoid resetting a real or simulated cooldown."""
    command = [str(trial / exe.name)] if os.name == "nt" else ["wine64", str(trial / exe.name)]
    for number in [21, 21, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 31, 32, 33, 34, 35, 36]:
        video = f"sm{number}"
        profile = trial / f"BloodCue{product}Probe-Motion-{number}-{len(server.posts)}"
        folder = str(profile) if os.name == "nt" else f"C:\\{trial.name}\\{profile.name}"
        env = dict(os.environ, BLOOD_TRACE="1", BLOODCUE_PROFILE_STEP="automatic",
                   BLOODCUE_PAST_TRIAL=video, BLOODCUE_COMMENT_PORT=str(server.server_port))
        index = len(server.posts)
        started = int(time.time()*1000)
        result = subprocess.run(command+["--profile-dir", folder, "--demo"], cwd=trial, env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=40)
        lines = result.stdout.decode("utf-8", errors="replace").splitlines()
        stages = collections.defaultdict(list)
        for line in lines:
            if re.fullmatch(r"probe=(?:motion|pcm-clock)-[a-z0-9-]+", line):
                print(f"{product} {line}", flush=True)
            if item := re.fullmatch(r"event=past stage=(\d+) ui_us=(\d+)", line):
                stages[item[1]].append(int(item[2]))
        print(f"{product} {video} UI peak us {dict((k,max(v)) for k,v in stages.items())}", flush=True)
        if server.errors or result.returncode or "probe=motion-ok" not in lines:
            print(f"{product} {video} requests {server.posts[index:]} errors {len(server.errors)}")
        require(not server.errors and result.returncode == 0 and "probe=motion-ok" in lines,
                f"{product} {video} motion trial failed ({result.returncode})")
        calls = server.posts[index:]
        expected = [] if number == 32 else [f"signed-{video}"]
        require([key for key, cursor in calls if cursor] == expected,
                f"{video} unexpected repeat or missing page")
        require(("guest-sm10", None) not in calls, "cooldown ignored by second product")
        rate = json.loads((profile / "BloodCue-past-requests.json").read_text())
        require(set(rate) == {"version", "started", "until", "restricted"} and
                started <= rate["started"] <= time.time()*1000, "unexpected rate state")
        if number in (21, 36):
            require(calls.count((f"signed-{video}", None)) == 1 and
                    calls.count((f"guest-{video}", None)) == 1, "NG setting caused an extra fetch")
            files = list(profile.rglob(f"{video}.json"))
            require(len(files) == 1, "missing independent guest snapshot")
            public = json.loads(files[0].read_bytes())["rows"]
            require(len(public) == 1000 and all(r["body"].startswith("guest-") for r in public) and
                    sum(r["score"] == -4800 for r in public) == 40 and
                    all(r.get("score_disabled", False) == (number == 36) for r in public),
                    "public snapshot lost the guest scores or video policy")
        if number == 32:
            require(calls.count(("signed-sm32", None)) == 1, "watch rejection retried with a thread key")
        minimum = {22: 367, 23: 908, 24: 420, 28: 620, 29: 900, 30: 300, 33: 300,
                   34: 900, 35: 900}.get(number, 0)
        if minimum:
            require(rate["started"] + minimum*1000 <= rate["until"] <= time.time()*1000+(minimum+4)*1000,
                    f"{video} lost cooldown or ignored Retry-After")
        else:
            require(rate["until"] == 0, f"{video} spurious penalty")
        require(len(list(profile.rglob("*.past"))) == (1 if number in (21, 36) else 0),
                f"{video} unexpected archive publication")
        for path in profile.rglob("*.json"):
            require(not any(token in path.read_bytes() for token in PRIVATE),
                    "a private response escaped into public JSON")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--product", choices=("Local", "Stream"), required=True)
    args = parser.parse_args()
    parent = None if os.name == "nt" else Path(os.environ["WINEPREFIX"]) / "drive_c"
    with tempfile.TemporaryDirectory(prefix="BloodCue-Auto-", dir=parent) as trial, \
            ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        server.posts, server.errors = [], []
        server.resume_past = threading.Event()
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            run(args.exe.resolve(), args.product, Path(trial), server)
            # The first Local journey intentionally creates an adjacent
            # comments file. Never let it shadow these network fixtures.
            with tempfile.TemporaryDirectory(prefix="BloodCue-Auto-", dir=parent) as clean:
                for name in (args.exe.name, "sync.mp4", "sm9.mp4"):
                    shutil.copyfile(Path(trial) / name, Path(clean) / name)
                motion_cases(args.exe.resolve(), args.product, Path(clean), server)
        finally:
            server.shutdown()
            thread.join()


if __name__ == "__main__":
    main()
