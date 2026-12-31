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
    expect("missing Windows inputs", files - set(store["with"]["path"].splitlines()), set())
    # Catch a renamed/missing consumer, not just a hash transposed in its env.
    commands = [step.get("run", "") for step in jobs["windows"]["steps"]]
    for call in ("windows-smoke.ps1 -Sha256 $env:SHA256",
                 f"family-probe.ps1 -Product {adapter.name} -Sha256 $env:PROBE -Suite $env:SUITE"):
        expect(call, sum(call in cmd for cmd in commands), 1)
    consumers = ["windows", "native"]
    if adapter is Product.Stream:
        consumers.append("seek")
        media = jobs["seek-media"]["outputs"]
        expect("seek input", media["artifact"], "${{ steps.store.outputs.artifact-id }}")
        expect("seek manifest", media["manifest"], "${{ steps.origin.outputs.sha256 }}")
    for job in consumers:
        steps = jobs[job]["steps"]
        downloads = [s["with"] for s in steps if s.get("uses", "").startswith("actions/download-artifact@")]
        inputs = {"dist": "${{ needs.build.outputs.artifact }}"}
        if job == "seek":
            inputs["dist/seek-hls"] = "${{ needs.seek-media.outputs.artifact }}"
        expect(job + " downloads", len(downloads), len(inputs))
        expect(job + " inputs", {d["path"]: d.get("artifact-ids") for d in downloads}, inputs)
        for download in downloads:
            expect(job + " digest", download.get("digest-mismatch"), "error")
        roles = {"SHA256": "build.outputs.archive", "PROBE": "build.outputs.probe",
                 "CORE_COMMIT": "build.outputs.core", "MOTION": "build.outputs.motion",
                 "OLD": "build.outputs.reference", "NEW": "build.outputs.probe",
                 "MANIFEST": "seek-media.outputs.manifest" if job == "seek" else "build.outputs.hls"}
        for step in steps:
            for var, role in roles.items():
                if "$env:" + var in step.get("run", ""):
                    expect(f"{job}: {step['name']} {var}", step.get("env", {}).get(var),
                           "${{ needs." + role + " }}")
    retained = [s for s in jobs["native"]["steps"] if s.get("uses", "").startswith("actions/upload-artifact@")]
    if not retained:
        raise ValueError("Missing Windows-tested distribution")
    for step in retained:
        expect("verified before upload", "steps.verified.outcome == 'success'" in step.get("if", ""), True)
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
