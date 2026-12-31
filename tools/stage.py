"""Assemble one Blood 0.0.29 Windows package and its real workspace dependencies.
The public package APIs are independent. The Windows shell and the selected
source adapter share a namespace so private handles never become a public API.
"""
import argparse
import re
import shutil
from pathlib import Path

from pin import APP as ROOT, CORE, product as current_product, verify


def sources(src, dest, *, omit=frozenset()):
    for path in sorted(src.rglob("*.blood")):
        names = path.relative_to(src).parts
        if path.relative_to(src).as_posix() in omit or any(n.startswith(".") for n in names):
            continue
        if any(src.joinpath(*names[:i+1]).is_symlink() for i in range(len(names))):
            raise ValueError(f"Symlink in build input: {path}")
        target = dest.joinpath(*names)
        if target.exists() or not path.is_file():
            raise ValueError(f"Ambiguous build input: {path}")
        target.parent.mkdir(exist_ok=True, parents=True)
        shutil.copyfile(path, target)


def stage(product, work, probe=False):
    verify()
    if product != current_product().lower():
        raise ValueError("Selected product does not match the adapter")
    app = work / "app"
    sources(CORE / "cue", work / "cue")
    # Native probes use synthetic HTTP responses behind the actual typed
    # sign-in, decryption, permission and history request boundaries.
    # Only probes can delay a profile flush or an MF read.
    substitutes = {"account/transport.blood", "storage_flush.blood", "playback/reader_delay.blood"}
    sources(CORE / "windows", app, omit=substitutes if probe else set())
    stream = product == "stream"
    sources(ROOT / "source", app,
            omit={"relay/send_media.blood"} if stream and probe else set())
    version = re.search(r'^ +toolchain: "(\d+\.\d+\.\d+)"$', (ROOT / "workspace.blood").read_text(), re.M)[1]
    members = '"app", "cue"'
    manifest = app / "package.blood"
    package = manifest.read_text()
    adapter = ROOT / "source"
    # A worker is always an exported Blood function with the Win32 thread ABI.
    # Generate the symbol allowlist and callback declarations from the same input.
    bindings = [line.split() for line in (adapter / "ffi.txt").read_text().splitlines()]
    if probe and stream:
        bindings.append(["bc_demo_relay", "demo_relay_fn"])
    if probe:
        bindings.append(["bc_release_drag", "release_drag_fn"])
        bindings.extend([["WindowFromPoint"], ["SetCursorPos"], ["SendInput"], ["UnregisterClassW"]])
    if any(len(entry) not in (1, 2) for entry in bindings):
        raise ValueError("Each line names an import or a worker and its callback")
    symbols = [word for entry in bindings for word in entry]
    if len(symbols) != len(set(symbols)) or not all(re.fullmatch(r"[A-Za-z_][A-Za-z_0-9]*", n) for n in symbols):
        raise ValueError("Invalid adapter FFI declarations")
    declarations = []
    for entry in bindings:
        if len(entry) == 1:
            continue  # Win32 imports have no callback.
        symbol, name = entry
        declarations.append(f'    @c_symbol("{symbol}") fn {name}() -> std.ffi.CFn<fn(u64) -> u32>')
    if probe:
        # Probe-only clocked PCM sink for hosts without an audio endpoint.
        for name, signature in (
            ("release", "fn(u64) -> u32"),
            ("open", "fn(u64,u64,u64,u32,f32,u64,u64,u64) -> i32"),
            ("volume", "fn(u64,f32,u32) -> i32"),
            ("destroy", "fn(u64)"),
            ("start", "fn(u64,u32,u32) -> i32"),
            ("stop", "fn(u64,u32,u32) -> i32"),
            ("submit", "fn(u64,u64,u64) -> i32"),
            ("state", "fn(u64,u64,u32)"),
        ):
            bindings.append([f"bc_pcm_{name}"])
            declarations.append(f'    @c_symbol("bc_pcm_{name}") fn pcm_{name}_fn() -> std.ffi.CFn<{signature}>')
        # Simulate completion/cancellation at the runtime boundary. Do not
        # load an installed WebView2 or send a request from the test build.
        bindings.append(["bc_test_login"])
        declarations.append('    @c_symbol("bc_test_login") fn test_login_fn() -> std.ffi.CFn<fn(u32, u32, u64, u64, u64) -> i32>')
    win = app / "win.blood"
    marker = "priv extern service Callbacks {"
    win.write_text(win.read_text().replace(marker, "\n".join([marker, *declarations])))
    package = package.replace('        "@indirect",', '        "@indirect",\n' + '\n'.join(f'        "{n}",' for n, *_ in bindings))
    sources(CORE / "browse", work / "catalog")
    members += ', "catalog"'
    package = package.replace('    deps: [', '    deps: [\n        Dep { name: "browse", caps: [] }')
    if stream:
        sources(ROOT / "delivery", work / "delivery")
        members += ', "delivery"'
        package = package.replace('    deps: [', '    deps: [\n        Dep { name: "delivery", caps: [] }')
    manifest.write_text(package)
    shutil.copyfile(CORE / "windows/package.lock", work / "package.lock")
    (work / "workspace.blood").write_text(f'Workspace {{\n    toolchain: "{version}"\n    members: [{members}]\n}}\n')


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("product", choices=["local", "stream"])
    p.add_argument("work", type=Path)
    p.add_argument("--probe", action="store_true")
    a = p.parse_args()
    stage(a.product, a.work, a.probe)
