"""Check the two boundaries Blood and GitHub Actions cannot type-check together."""
import argparse
import json
from pathlib import Path
import re
import sys
import tempfile

from pin import APP, CORE, product

sys.path.insert(0, str(CORE / "tests"))
from daily import Product, Renderer, profile


def expect(where, actual, expected):
    # Python's True == 1, but these are distinct JSON and Blood types.
    if type(actual) is not type(expected) or actual != expected:
        raise ValueError(f"{where}: expected {expected!r}, got {actual!r}")


def check_document(path, source, record, **fields):
    """Check only fields written by the fixture, not all possible user settings."""
    data = json.loads(path.read_bytes())
    expect(path.name, sorted(data), sorted(fields))
    struct = re.search(rf"^priv\s+struct\s+{record}\s*\{{(.*?)^\}}", source, re.M | re.S)
    if not struct:
        raise ValueError(f"Cannot find {record} in settings.blood")
    types = dict(re.findall(r"^\s*(\w+)\s*:\s*(\w+)", struct[1], re.M))
    for key, value in fields.items():
        expect(f"{path.name}.{key}", data[key], value)
        expect(f"{record}.{key}", types.get(key), {bool: "bool", int: "u64"}[type(value)])


def check_profiles(adapter):
    settings = (CORE / "windows/settings.blood").read_text()
    renderer = (CORE / "windows/playback/renderer.blood").read_text()
    # Only the persisted names, not UI labels, legacy migration or trace text.
    names = re.search(r"^priv\s+fn\s+renderer_name\b(.*?)^\}", renderer, re.M | re.S)
    if not names:
        raise ValueError("Missing renderer_name")
    expect("Renderer persistence", dict(re.findall(r'\.(\w+)\s*=>\s*"([^"]+)"', names[1])),
           {mode.name: mode.value for mode in Renderer})
    local = adapter is Product.Local
    for mode in (None, *Renderer):
        with tempfile.TemporaryDirectory() as tmp:
            profile(Path(tmp), adapter.name, renderer=mode and mode.value, audible=bool(mode))
            root = Path(tmp) / adapter.folder
            check_document(root / "settings.json", settings, "Settings", version=1, offline=True,
                           comments=True, fps=60, muted=not mode, **({"volume": 10} if mode else {}))
            check_document(root / adapter.panel, settings, "PanelPrefs", version=1, show=True,
                           thumbs=True, videos_only=local)
            file = root / "renderer.json"
            expect(file.name, file.exists(), bool(mode))
            if mode:
                data = json.loads(file.read_bytes())
                expect(file.name, sorted(data), ["renderer", "version"])
                expect("renderer.version", data["version"], 1)
                expect("renderer.renderer", data["renderer"], mode.value)
    print(adapter.name, "default, D3D11 and native D3D12 fixtures match Blood preferences")


def check_adapter(adapter):
    expect("Product", product(), adapter.name)
    for const, file, value in (("PROFILE_NAME", "version", adapter.folder),
                               ("LIBRARY_STORE", "local" if adapter is Product.Local else "version", adapter.panel)):
        source = (APP / f"source/{file}.blood").read_text()
        expect(const, re.findall(rf'^priv const {const}\s*:\s*str\s*=\s*"([^"]+)"', source, re.M), [value])


def check_artifacts(jobs, adapter):
    """An artifact ID, an archive hash and a probe hash are all Actions strings."""
    build = jobs["build"]
    for role, output in (("artifact", "store.outputs.artifact-id"), ("archive", "player.outputs.sha256"),
                         ("probe", "player.outputs.probe"), ("core", "player.outputs.core")):
        expect(f"build.outputs.{role}", build["outputs"].get(role), "${{ steps." + output + " }}")
    archive = f"dist/BloodCue-{adapter.name}-win-x64.zip"
    files = {archive, f"dist/BloodCue{adapter.name}Probe.exe"}
    if adapter is Product.Stream:
        files.add("dist/mock-hls/")
    store, = [s for s in build["steps"] if s.get("id") == "store"]
    expect("Windows inputs", set(store["with"]["path"].splitlines()), files)
    native = jobs["native"]
    required = ["contracts", "build"]
    if adapter is Product.Stream:
        required.append("exploration")
    expect("Windows prerequisites", sorted(native["needs"]), sorted(required))
    expect("Windows result even after cancellation", native.get("if"), "${{ always() }}")
    steps = native["steps"]
    first = steps[0]
    expect("first Windows step", first.get("id"), "prerequisites")
    for job in required:
        expect("Windows prerequisite " + job, first["env"].get(job.upper()), "${{ needs." + job + ".result }}")
    download, = [s["with"] for s in steps if s.get("uses", "").startswith("actions/download-artifact@")]
    expect("Windows artifact", download.get("artifact-ids"), "${{ needs.build.outputs.artifact }}")
    expect("Windows directory", download.get("path"), "dist")
    expect("Windows digest", download.get("digest-mismatch"), "error")
    roles = {"SHA256": "archive", "PROBE": "probe", "CORE_COMMIT": "core"}
    for step in steps:
        for var, role in roles.items():
            if "$env:" + var in step.get("run", ""):
                expect(f"{step['name']} {var}", step.get("env", {}).get(var),
                       "${{ needs.build.outputs." + role + " }}")
    # A correct hash in an unused step cannot stand in for a Windows run.
    verified, = [i for i, s in enumerate(steps) if s.get("id") == "verified"]
    smoke = "windows-smoke.ps1 -Sha256 $env:SHA256"
    calls = [smoke + (" -Stream" if adapter is Product.Stream else ""),
             f"family-probe.ps1 -Product {adapter.name} -Sha256 $env:PROBE",
             "tests/hls_probe.py --exe $exe --fixture dist/mock-hls --identity --suite --stall-ms 300"
             if adapter is Product.Stream else "native-probe.ps1 -Sha256 $env:PROBE"]
    gate = steps[verified]
    expect("required result", gate.get("if"), "always()")
    for role, call in zip(("packaged", "shared", "product"), calls):
        matches = [s for s in steps[:verified] if call in s.get("run", "")]
        expect(f"required {call}", len(matches), 1)
        step = matches[0]
        expect(call, step.get("id"), role)
        expect(role + " result", f"steps.{role}.outcome == 'success'" in gate["env"]["PASSED"], True)
        expect(f"{call} guard", "if" in step or "continue-on-error" in step, False)
    retained = [s for s in steps if s.get("uses", "").startswith("actions/upload-artifact@")]
    prefix = adapter.name.lower()
    expect("Windows-tested distributions", sorted(s["with"]["name"] for s in retained),
           [prefix + "-diagnostics-${{ github.event.pull_request.head.sha }}",
            prefix + "-windows-${{ github.sha }}"])
    for step in retained:
        for guard in ("steps.verified.outcome == 'success'", "env.RETAIN == 'true'", "!cancelled()"):
            expect(f"retention guard {guard}", guard in step.get("if", ""), True)
        expect("retained distribution", sorted(step["with"]["path"].splitlines()),
               sorted([archive, "dist/SHA256SUMS.txt"]))
    print(adapter.name, "build outputs, Windows inputs and distribution allowlist agree")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("adapter", nargs="?", choices=Product.__members__)
    args = parser.parse_args()
    if args.adapter:
        import yaml  # Ubuntu runner's python3-yaml. Windows scripts need only the standard library.
        selected = Product[args.adapter]
        check_adapter(selected)
        check_profiles(selected)
        workflow = (APP / ".github/workflows/windows.yml").read_text()
        check_artifacts(yaml.load(workflow, Loader=yaml.BaseLoader)["jobs"], selected)
    else:
        for selected in Product:
            check_profiles(selected)
