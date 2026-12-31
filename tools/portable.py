"""Check the actual Blood 0.0.28 verdicts, including missing or refused cases."""
from concurrent.futures import ThreadPoolExecutor
import json
import os
import shlex
import subprocess
import sys
import tempfile
from threading import Lock
import time


FUZZ_SECONDS = 3
MAX_TARGETS = 16
OUTPUT = Lock()


def log(*fields):
    # Keep parallel VM and Native diagnostics on separate lines.
    with OUTPUT:
        print(*fields, flush=True)


def blood(*args, cache=None):
    command = [os.environ["BLOOD"], "test", "--json", *args]
    env = {**os.environ, "BLOOD_NO_VERDICT_CACHE": "1"}
    if cache is not None:
        env["BLOOD_CACHE_DIR"] = cache
    start = time.monotonic()
    result = subprocess.run(command, stdout=subprocess.PIPE, text=True, env=env)
    elapsed = time.monotonic() - start
    try:
        report = json.loads(result.stdout)
    except json.JSONDecodeError:
        log(result.stdout)
        raise
    if not report.get("ok") or result.returncode:
        log(f"Failed after {elapsed:.2f}s: {shlex.join(command)}")
        for test in report.get("choices", []):
            obs = test.get("observation") or {}
            if obs.get("stop") == "Complete" and not test.get("refusal"):
                continue
            log(test["name"], test.get("refusal"), obs.get("detail"))
            token = obs.get("reduced") or obs.get("original")
            if token:
                log("Replay:", shlex.join(["blood", "test", "--engine", "vm", "--replay", token]))
            elif obs.get("rerun"):
                log("Rerun:", obs["rerun"])
        if not report.get("choices"):
            log(report)
        raise SystemExit("Blood failed")
    return report, elapsed


def verify(report, expected, engine, fuzz):
    size = len(expected)
    if (not size or not report["ok"] or report["failed"] or report["refused"] or
            report["skipped"] or report["omitted"] or report["cached"] or
            any(report[k] != size for k in ("picked", "executed", "passed")) or
            len(report["choices"]) != size or {c["name"] for c in report["choices"]} != set(expected)):
        raise SystemExit(f"Missing, skipped or refused {engine} test: {report}")
    for test in report["choices"]:
        obs = test["observation"] or {}
        name = test["name"]
        if (test["refusal"] or test["cached"] or obs.get("stop") != "Complete" or
                obs.get("engine") != engine or obs.get("ran", 0) <= 0):
            raise SystemExit(f"Invalid {engine} result: {test}")
        if fuzz:
            if not obs["budget_reached"] or report["search_seconds"] != FUZZ_SECONDS:
                raise SystemExit(f"Exploration stopped early: {test}")
        elif test["first"] != 0 or test["cases"] != expected[name] or obs["ran"] != expected[name]:
            raise SystemExit(f"Different seed range or case count: {test}")
        log(f'{engine} PASS {name} cases={obs["ran"]}')


def run(tests, engine, *args, cache=None):
    log(f"{engine}: {len(tests)} targets", *args)
    filters = [item for name in tests for item in ("-k", name)]
    flags = ["--engine", "native", "--release"] if engine == "release" else ["--engine", "vm"]
    report, elapsed = blood(*flags, "--exact", *filters, *args, cache=cache)
    verify(report, tests, engine, "--fuzz" in args)
    log(f"{engine}: {len(tests)} passed in {elapsed:.2f}s")


def discover(packages):
    # Since 0.0.26 --list is plan-only (zero cases, no Tape/fiber flags).
    # Require a complete VM run of that plan before using its test metadata.
    plan, _ = blood("--list")
    report, elapsed = blood("--engine", "vm")
    cases = {test["name"]: test["cases"] for test in report["choices"]}
    names = [test["name"] for test in plan["choices"]]
    if len(names) != len(cases) or set(names) != set(cases):
        raise SystemExit("VM discovery did not execute the complete test plan")
    verify(report, cases, "vm", False)
    log(f"vm: {len(cases)} tests discovered in {elapsed:.2f}s")
    fixed, seeded, tape = {}, {}, {}
    for case in report["choices"]:
        name = case["name"]
        if name.partition(".")[0] not in packages:
            continue
        if case["refusal"] or name in fixed or name in seeded or name in tape:
            raise SystemExit(f"Refused or ambiguous test: {name}")
        if case["fibers"]:
            log(f"VM only (fibers): {name}")
            continue
        # Tape exploration needs the VM, but replaying a seed range also
        # exercises the optimized native implementation on Blood 0.0.28.
        if case["tape"]:
            tape[name] = case["cases"]
        if case["tape"] or case["cases"] > 1:
            seeded[name] = 32
        else:
            fixed[name] = 1
    if (len(tape) > MAX_TARGETS or
            any({n.partition(".")[0] for n in group} != packages for group in (fixed, tape))):
        raise SystemExit(f"Expected fixed and Tape tests from each package in {sorted(packages)}")
    return fixed, seeded, tape


def run_batches(batches, cache=None):
    failures = 0
    for batch in batches:
        try:
            run(*batch, cache=cache)
        except SystemExit as error:
            log(error)
            failures += 1
    return failures


def main():
    fixed, seeded, tape = discover(set(sys.argv[1:]) or {"bloodcue", "browse"})
    # --fuzz uses wall time per target. Finish it on an otherwise idle runner
    # before starting either comparison, using the discovery VM's warm cache.
    failures = run_batches([(tape, "vm", "--fuzz", f"{FUZZ_SECONDS}s")])

    def compare(engine, cache=None):
        # Blood 0.0.28 rejects --release with --engine vm. Compare exactly
        # the same fixed examples and seeds, with verdict reuse disabled.
        return run_batches([(fixed, engine), (seeded, engine, "--seeds", "0:32")], cache)

    # Only the fixed-size batches can overlap. Give Native a separate store.
    with tempfile.TemporaryDirectory() as cache, ThreadPoolExecutor(max_workers=1) as pool:
        native = pool.submit(compare, "release", cache)
        failures += compare("vm") + native.result()
    if failures:
        raise SystemExit(f"{failures} failed batch(es)")


if __name__ == "__main__":
    main()
