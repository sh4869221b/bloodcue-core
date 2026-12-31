"""Resolve a Windows adapter and require its exact, clean Core submodule."""
import re
import subprocess
from pathlib import Path

CORE = Path(__file__).resolve().parents[1]
APP = CORE.parent
REMOTE = "https://github.com/sh4869221b/bloodcue-core.git"


def git(root, *args):
    return subprocess.check_output(["git", "-C", str(root), *args], text=True).strip()


def product():
    version = (APP / "source/version.blood").read_text(encoding="utf-8")
    match = re.search(r'^priv const PRODUCT_NAME:str="BloodCue (Local|Stream)"$', version, re.M)
    if not match:
        raise ValueError("Unsupported BloodCue adapter")
    return match[1]


def verify():
    """Check the superproject commit, not just the mutable working index."""
    if CORE.name != "bloodcue-core" or Path(git(CORE, "rev-parse", "--show-toplevel")).resolve() != CORE:
        raise ValueError("Initialize the pinned submodule at bloodcue-core")
    if git(APP, "config", "-f", ".gitmodules", "submodule.bloodcue-core.url") != REMOTE:
        raise ValueError("Unexpected submodule origin in .gitmodules")
    head = git(CORE, "rev-parse", "HEAD")
    if not re.fullmatch(r"[a-f0-9]{40}", head):
        raise ValueError("Missing Core commit")
    link = git(APP, "ls-tree", "HEAD", "--", "bloodcue-core")
    if link != f"160000 commit {head}\tbloodcue-core":
        raise ValueError("Core revision mismatch. Run git submodule update --init")
    if git(CORE, "status", "--porcelain", "--untracked-files=all"):
        raise ValueError("Local edits inside the pinned Core checkout")
    for workspace in (CORE, APP):
        # Both public workspaces and the staged Windows target share this pin.
        spec = (workspace / "workspace.blood").read_text(encoding="utf-8")
        if not re.search(r'^    toolchain: "0\.0\.28"$', spec, re.M):
            raise ValueError("Expected Blood 0.0.28")
    return head


if __name__ == "__main__":
    print(product(), verify())
