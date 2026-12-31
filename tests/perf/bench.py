"""Interleaved Linux x64 measurements of pure paths from two pinned app checkouts.

Run with Python 3.11+, BLOOD and ZIG set to the same executables as build.sh.
Set BLOOD_REFERENCE when the reference checkout pins a different compiler.
The Windows shell and the local adapter are staged exactly as in a player
build. Replace the entry point in a temporary directory, dropping exported
worker symbols so that unreachable Win32 code does not require native DLLs.
"""
import argparse
import csv
import os
from pathlib import Path
import re
import resource
import shutil
from statistics import median, quantiles
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
CASES = {
    "local": "nv12 pcm-100 pcm-200 rate-change seek-window sidecar filter-track "
             "past-merge past-wire history-limit listing folder-wire sort columns row-ui wanted "
             "toggle placement trail".split(),
    "stream": "search playlist relay-playlist fragment split".split(),
}
# Blood passes the target triple to its IR compiler and an @response
# file to the linker. Use Zig's Clang and the local glibc linker.
COMPILER = """#!/usr/bin/env bash
set -eu
if [[ "$1" == @* ]]; then exec cc "$@"; fi
args=()
for arg in "$@"; do
    if [[ "$arg" != -- ]]; then args+=("${arg/x86_64-unknown-linux-gnu/x86_64-linux-gnu}"); fi
done
exec "$ZIG" cc "${args[@]}"
"""


def output(*cmd, cwd=None):
    return subprocess.check_output(cmd, text=True, cwd=cwd).strip()


def adapt(work, shared, cases, product):
    # Only the test calls change across APIs. Both old and new production
    # implementations and the adapter's synthetic inputs remain untouched.
    queue = (work / "app/library/image_queue.blood").read_text()
    if "fn visible_ids(lib:" in queue:
        shared = shared.replace("visible_ids(mut ids,lib,true)", "ids=visible_ids(lib,true)")
    history = (work / "app/comments/past_history.blood").read_text()
    if not re.search(r"\bstruct PastResponse\s*\{[^}]*\btotal\s*:", history):
        shared = shared.replace("wire.ends_with(current)", "wire.ends_with(legacy)")
    if "fn past_increment(old:" in history:
        shared = shared.replace("past_increment(move old,move page,", "past_increment(old,page,")
    if "fn fits_history(video:str,rows:" in history:
        shared = shared.replace('fits_history("sm9",mut ', 'fits_history("sm9",')
    if "fn watch_cell_width(" not in (work / "app/ui/library_view.blood").read_text():
        shared = shared.replace("let title_width=140u64", "let title_width=148u64")
    if "fn reindex_history(" not in (work / "app/browse/shelf.blood").read_text():
        shared = shared.replace("shelf.records.push(", "shelf.data.recent.push(")
        shared = shared.replace("    reindex_history(mut shelf)\n", "")
    if product == "stream":
        old_fetch = "fn fetch(resource:delivery.Resource,range:str)"
        if old_fetch in (work / "app/relay/transport.blood").read_text():
            cases = cases.replace("fn fetch(resource:delivery.Resource,range:str,view:u64)", old_fetch)
        if "pub fn video_fragment(" not in (work / "delivery/movie.blood").read_text():
            cases = cases.replace("let .Some(out)=delivery.video_fragment(move frame,1,1,i+1) else",
                                  "let out:Vec<u8>=[]\n        if !delivery.append_fragment(mut out,frame,1,1,i+1)")
        if "fn segment_buffer(" not in (work / "app/relay/identity.blood").read_text():
            cases = cases.replace("segment_buffer(source.len()+8,2899968)", "Vec.filled<u8>(source.len()+8,0)")
    (work / "app/micro.blood").write_text(shared)
    (work / "app/cases.blood").write_text(cases)


def compiler(repo, key):
    spec = (repo / "workspace.blood").read_text()
    version = re.search(r'^ +toolchain: "(\d+\.\d+\.\d+)"$', spec, re.M)[1]
    binary = os.environ.get(key, os.environ["BLOOD"])
    if not output(binary, "--version", cwd=repo).startswith(f"blood {version} "):
        raise ValueError(f"Set {key} to Blood {version} for {repo}")
    return binary


def build(repo, work, product, cases, profiling, blood):
    core = repo / "bloodcue-core"
    pin = output(sys.executable, core / "tools/pin.py", cwd=repo)
    if pin.split()[0].lower() != product:
        raise ValueError("Both checkouts must be the same product")
    print(work.name, output("git", "rev-parse", "HEAD", cwd=repo), pin, flush=True)
    (work / "app").mkdir(parents=True)
    subprocess.run([sys.executable, core / "tools/stage.py", product, work], cwd=repo, check=True)
    subprocess.run(["git", "init", "-q"], cwd=work, check=True)
    for path in (work / "app").rglob("*.blood"):
        text = re.sub(r"^@c_fn\(.*\)\n", "", path.read_text(), flags=re.M)
        if path == work / "app/main.blood":
            text = text.split("pub fn main()")[0]
        path.write_text(text)
    adapt(work, (HERE / "shared.blood").read_text(), cases, product)
    wrapper = work / "ccwrap"
    wrapper.write_text(COMPILER.replace("exec cc ", "exec cc -pg ") if profiling else COMPILER)
    wrapper.chmod(0o700)
    env = dict(os.environ, BLOOD=blood, BLOOD_CC=str(wrapper), BLOOD_CPU="-march=haswell", BLOOD_TOOLCHAIN_AUTO="0")
    exe = work / "measure"
    for args in (["pkg", "fetch"], ["build", "player.main", "--release", "--opt", "2", "--symbols", "-o", exe]):
        subprocess.run([env["BLOOD"], *args], check=True, cwd=work, env=env)
    return exe


def measure(exe, case):
    before = resource.getrusage(resource.RUSAGE_CHILDREN)
    line = output(exe, case, cwd=exe.parent)
    after = resource.getrusage(resource.RUSAGE_CHILDREN)
    cpu = after.ru_utime + after.ru_stime - before.ru_utime - before.ru_stime
    name, count, ns, alloc, size, copies, check = line.split()
    n = int(count)
    if name != case or n < 1:
        raise ValueError(line)
    return n, int(ns)/n, int(alloc)/n, int(size)/n, int(copies)/n, check, cpu*1000


def compare(builds, cases, runs, csv_path):
    records, checks = {}, {}
    # First use of each binary is outside the recorded trials.
    for exe in builds.values():
        for case in cases:
            measure(exe, case)
    with csv_path.open("x", newline="") as dest:
        writer = csv.writer(dest)
        writer.writerow("trial build case n ns_per_op allocations bytes copies check process_cpu_ms".split())
        labels = list(builds)
        for trial in range(runs):
            for case in cases:
                for label in labels:
                    row = measure(builds[label], case)
                    if checks.setdefault(case, (row[0], row[5])) != (row[0], row[5]):
                        raise ValueError(f"Fixture result mismatch in {case} ({label})")
                    records.setdefault((case, label), []).append(row)
                    writer.writerow([trial, label, case, *row])
            dest.flush()
            labels.reverse()
    for (case, label), rows in records.items():
        _, times, allocs, sizes, _, _, cpus = zip(*rows)
        q1, mid, q3 = quantiles([ns/1000 for ns in times], method="inclusive")
        print(f"{case:12} {label:7} {mid:9.2f} us ({q1:.2f}–{q3:.2f}) "
              f"{median(allocs):7.1f} alloc {median(sizes):9.0f} B/op "
              f"{median(cpus):7.2f} ms CPU/process")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("reference", type=Path)
    ap.add_argument("candidate", type=Path)
    ap.add_argument("--runs", type=int, default=15)
    ap.add_argument("--csv", type=Path, default=Path("daily.csv"))
    ap.add_argument("--cpu", type=int, help="Pin the measurements to this allowed logical CPU")
    ap.add_argument("--profile", action="store_true", help="Sample CPU locations in a separate -pg build")
    ap.add_argument("--cases", nargs="+", help="Restrict measurements to the specified cases")
    args = ap.parse_args()
    if sys.platform != "linux" or args.runs < 3 or not shutil.which("cc"):
        ap.error("Use Linux x64, cc and at least three trials")
    os.environ["BLOOD_TOOLCHAIN_AUTO"] = "0"
    if output(os.environ["ZIG"], "version") != "0.14.1":
        ap.error("Use Zig 0.14.1")
    candidate = args.candidate.resolve()
    reference = args.reference.resolve()
    compilers = {"release": compiler(reference, "BLOOD_REFERENCE"), "pr": compiler(candidate, "BLOOD")}
    product = output(sys.executable, candidate / "bloodcue-core/tools/pin.py").split()[0].lower()
    cases = args.cases or CASES[product]
    if not set(cases).issubset(CASES[product]):
        ap.error("Available cases: " + " ".join(CASES[product]))
    driver = (candidate / "tests/perf.blood").read_text()
    with tempfile.TemporaryDirectory(prefix="bloodcue-perf-") as root:
        builds = {label: build(repo, Path(root)/label, product, driver, args.profile, compilers[label])
                  for label, repo in (("release", reference), ("pr", candidate))}
        if args.cpu is not None:
            os.sched_setaffinity(0, {args.cpu})
        if args.profile:
            from sample_pc import profile
            for label, exe in builds.items():
                profile(label, exe, cases)
        else:
            if "nv12" in cases:
                for exe in builds.values():
                    if output(exe, "pixels", cwd=exe.parent) != "134217728 pixel compares OK":
                        raise ValueError("Pixel oracle mismatch")
                print("Both NV12 kernels passed all matrix, range, Y, U and V combinations.")
            compare(builds, cases, args.runs, args.csv)


if __name__ == "__main__":
    main()
