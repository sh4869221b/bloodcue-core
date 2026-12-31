"""Build and inspect a Windows x64 candidate from an explicit allowlist."""
import argparse
import hashlib
import os
import posixpath
import re
import struct
import subprocess
from pathlib import Path
from zipfile import BadZipFile, ZipFile, ZIP_DEFLATED, ZipInfo

from pin import APP as ROOT, CORE, product, verify
OUT = ROOT / "dist"
FILES = (
    "README.md", "LICENSE.md", "NOTICES.md", "notices/LICENSE",
    "notices/THIRD-PARTY-NOTICES.md", "notices/UNICODE-LICENSE.txt",
    "notices/MyGo-LICENSE",
    "docs/BUILD.md", "docs/BLOOD.md", "docs/NUCBOX.md", "docs/PARITY.md", "docs/UI.md",
    "docs/ISSUES.md", "docs/VERIFICATION.md",
    "docs/screenshots/catalog-search-tags-sort.png",
    "docs/screenshots/catalog-video-detail.png",
    "docs/screenshots/family.png",
    "docs/screenshots/local-full.png",
    "docs/screenshots/local-library.png",
    "docs/screenshots/local-narrow.png",
    "docs/screenshots/local-settings.png",
    "docs/screenshots/overview-and-comments.png",
)


def check_resources(blob, label):
    """Require byte-for-byte BloodCue icon payloads at every display size."""
    if label == "Stream":
        icon = (ROOT / "resources/bloodcue-stream.ico").read_bytes()
        expected = "45f7b680bf9058580f5a93e501583f2d3324bb501a0696a5fc43149fea436364"
    else:
        icon = (ROOT / "resources/bloodcue-local.ico").read_bytes()
        expected = "074b0bd9df7a75ecbe84188e9f9558cacc5fb9b0854cab3060f63d3a208a7156"
    if f"sh4869221b.BloodCue.{label}".encode() not in blob or f"BloodCue {label}".encode("utf-16-le") not in blob:
        raise ValueError("Unexpected application identity")
    if hashlib.sha256(icon).hexdigest() != expected:
        raise ValueError("Unexpected icon source")
    for i, pixels in enumerate((16, 20, 24, 32, 40, 48, 64, 128, 256)):
        width, height, size, offset = struct.unpack_from("<BB6xII", icon, 6 + 16*i)
        if ((width or 256) != pixels or width != height or offset+size > len(icon) or
                icon[offset:offset+size] not in blob):
            raise ValueError(f"Missing icon resource at {pixels} px")
    if b"PerMonitorV2" not in blob or b'level="asInvoker"' not in blob:
        raise ValueError("Missing Windows application manifest")


def check_entry(blob, label):
    """Reject a renamed probe or an executable built with the wrong adapter."""
    if label not in ("Local", "Stream"):
        raise ValueError("Unknown BloodCue product")
    for marker in (b"BLOODCUE_PROFILE_STEP", b"BLOODCUE_CONTRACT", b"BLOODCUE_TEST_DIR",
                   b"synthetic-app-test", b"probe=profile-", b"ExecuteScript",
                   b"BLOODCUE_PAST_TRIAL", b"BLOODCUE_RENDER_STEP", b"BLOODCUE_SAVE_FRAMES", b"contract=renderer-",
                   b"D3D12GetDebugInterface", b"BLOODCUE_DEBUG_LAYER", b"probe=startup-",
                   b"SendInput", b"SetCursorPos", b"probe=pcm-clock-"):
        if marker in blob or marker.decode().encode("utf-16-le") in blob:
            raise ValueError("Inspection or scripting feature in application entry")
    folded = blob.lower()
    for marker in (b"FinalRoot", b"D3D12-shared-fence", b"D3D12-share", b"D3D11-Signal", b"D3D11-open"):
        if marker.lower() in folded:
            raise ValueError(f"Retired renderer component {marker!r}")
    toolchain = re.search(r'toolchain: "([0-9]+\.[0-9]+\.[0-9]+)"', (ROOT / "workspace.blood").read_text())
    if not toolchain:
        raise ValueError("Missing Blood version in workspace")
    for marker in (f"Blood {toolchain[1]}".encode("ascii"), b"session.v1", b"CryptProtectData", b"CryptUnprotectData",
                   b"account.nicovideo.jp", b"UIAutomationCore.DLL", b"D3D12CreateDevice",
                   b"D3DCompile", b"SV_VertexID", b"renderer.json", b"D3D12Native", b"VIDEO_DECODE_SUPPORT",
                   b"scene_video"):
        if marker.lower() not in folded:
            raise ValueError(f"Missing common player component {marker!r}")
    for marker, target in ((b"delivery.domand.nicovideo.jp", "Stream"),
                           (b"asset.domand.nicovideo.jp", "Stream"),
                           (b"WS2_32.dll", "Stream"), (b"SHQueryRecycleBinW", "Local")):
        if (marker.lower() in folded) != (target == label):
            raise ValueError(f"Unexpected {label} adapter for {marker!r}")


def check_pe(blob, label):
    if len(blob) < 1024 or not blob.startswith(b"MZ"):
        raise ValueError("Invalid DOS header")
    pe = struct.unpack_from("<I", blob, 0x3C)[0]
    optional = pe + 24
    if pe < 64 or optional > len(blob) or blob[pe:pe+4] != b"PE\0\0":
        raise ValueError("Invalid PE header")
    if struct.unpack_from("<H", blob, pe+4)[0] != 0x8664:
        raise ValueError("Expected AMD64")
    size = struct.unpack_from("<H", blob, pe+20)[0]
    if size < 70 or optional + size > len(blob):
        raise ValueError("Invalid PE optional header size")
    if struct.unpack_from("<H", blob, optional)[0] != 0x20B:
        raise ValueError("Expected PE32+")
    if struct.unpack_from("<H", blob, optional+68)[0] != 2:
        raise ValueError("Expected GUI")
    check_entry(blob, label)
    check_resources(blob, label)
    folded = blob.lower()
    if f"BloodCue{label}.pdb".encode().lower() in folded:
        raise ValueError("Build-path-specific debug reference in candidate")
    for name in (b"mfplat.dll", b"mfreadwrite.dll", b"d3d11.dll", b"d2d1.dll",
                 b"dwrite.dll", b"xaudio2_9.dll", b"winhttp.dll", b"bcrypt.dll"):
        if name not in folded:
            raise ValueError(f"Missing required DLL {name!r}")


def check_documents(files):
    """Reject stale relative links and UI screenshots left out of the portable kit."""
    referenced = set()
    for name, data in files.items():
        if not name.endswith(".md"):
            continue
        for link in re.findall(r"\]\(([^)]+)\)", data.decode("utf-8")):
            link = link.partition("#")[0]
            if not link or ":" in link:
                continue
            path = posixpath.normpath(posixpath.join(posixpath.dirname(name), link))
            if path not in files:
                raise ValueError(f"Unpackaged link in {name}: {link}")
            referenced.add(path)
    for name, data in files.items():
        if name.startswith("docs/screenshots/"):
            if name not in referenced or not data.startswith(b"\x89PNG\r\n\x1a\n"):
                raise ValueError(f"Unused or invalid screenshot: {name}")


def documents(label):
    if label != product():
        raise ValueError("Wrong product for this checkout")
    files = {name: (CORE / ("GUIDE.md" if name == "README.md" else name)).read_bytes() for name in FILES}
    if label == "Local":
        files["Measure.ps1"] = (ROOT / "Measure.ps1").read_bytes()
    check_documents(files)
    return files


def sync_clip():
    data = (CORE / "testdata/sync.mp4").read_bytes()
    if hashlib.sha256(data).hexdigest() != "dc59e4145d7a69f5a7137904264b3e83e3eb6ab266948c7cb090b6ed7ae65d21":
        raise ValueError("Unexpected sync.mp4 digest")
    return data


def write_archive(archive, files):
    with ZipFile(archive, "w") as z:
        for key, data in sorted(files.items()):
            info = ZipInfo(key)
            info.external_attr = 0o100644 << 16
            z.writestr(info, data, compress_type=ZIP_DEFLATED, compresslevel=9)


def check_archive(archive, files):
    with ZipFile(archive) as z:
        if z.namelist() != sorted(files):
            raise ValueError("Invalid ZIP file list")
        for name, expected in files.items():
            try:
                data = z.read(name)  # A full read also checks the entry CRC.
            except BadZipFile as error:
                raise ValueError(f"Invalid ZIP checksum for {name}") from error
            if data != expected:
                raise ValueError(f"Unexpected ZIP content for {name}")


def package(exe, label):
    APP = f"BloodCue{label}.exe"
    NAME = f"BloodCue-{label}-win-x64.zip"
    if exe.name != APP or not exe.is_file() or exe.is_symlink():
        raise ValueError(f"Expected a regular {APP} from the selected build")
    core_commit = verify()
    if subprocess.check_output(["git", "status", "--porcelain", "--untracked-files=all"], cwd=ROOT).strip():
        raise ValueError("Package from a clean application checkout")
    files = documents(label)
    files[APP] = exe.read_bytes()
    check_pe(files[APP], label)
    files["sync.mp4"] = sync_clip()
    commit = subprocess.check_output(["git", "rev-parse", "HEAD"], text=True, cwd=ROOT).strip()
    if (len(commit) != 40 or commit.encode("ascii") not in files[APP] or
            ("+" + commit).encode("utf-16-le") not in files[APP]):
        raise ValueError("Build the executable again from this exact commit")
    files["COMMIT.txt"] = (commit + "\n").encode("ascii")
    files["CORE_COMMIT.txt"] = (core_commit + "\n").encode("ascii")
    files["SHA256SUMS.txt"] = "".join(f"{hashlib.sha256(files[name]).hexdigest()}  {name}\n"
                                       for name in sorted(files)).encode("ascii")
    OUT.mkdir(exist_ok=True)
    archive = OUT / NAME
    write_archive(archive, files)
    check_archive(archive, files)
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    (OUT / "SHA256SUMS.txt").write_bytes(f"{digest}  {NAME}\n".encode("ascii"))
    if os.getenv("GITHUB_OUTPUT"):
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
            print(f"sha256={digest}", file=out)
    print(f"{digest}  {NAME}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("exe", type=Path, nargs="?")
    parser.add_argument("--check-docs", action="store_true", help="Check the portable documentation before compiling")
    args = parser.parse_args()
    if args.check_docs:
        if args.exe is not None:
            parser.error("Do not pass an executable with --check-docs")
        verify()
        label = product()
        files = documents(label)
        print(f"Checked {label} links and {sum(f.endswith('.png') for f in files)} screenshots")
    elif args.exe is None:
        parser.error("Pass a built executable or --check-docs")
    else:
        package(args.exe, product())
