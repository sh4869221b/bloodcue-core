"""Inspect the actual application and diagnostic binaries from the current build."""
from hashlib import sha256
from pathlib import Path
import re
import subprocess
import unittest
from zipfile import ZipFile

import sys
CORE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CORE / "tools"))
from pin import APP as BASE, product, verify
from package import check_entry, check_pe, documents

DIST = BASE / "dist"


class FamilyArchive(unittest.TestCase):
    def test_exact_files_and_origin(self):
        head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=BASE)
        label, root = product(), DIST
        with self.subTest(label=label):
            path = root / f"BloodCue-{label}-win-x64.zip"
            digest = sha256(path.read_bytes()).hexdigest()
            self.assertEqual((root / "SHA256SUMS.txt").read_text("ascii"),
                             f"{digest}  {path.name}\n")
            with ZipFile(path) as archive:
                app = f"BloodCue{label}.exe"
                files = documents(label)
                files.update({"COMMIT.txt": head, "CORE_COMMIT.txt": (verify()+"\n").encode("ascii"), "sync.mp4": (CORE / "testdata/sync.mp4").read_bytes(),
                              app: archive.read(app)})
                self.assertEqual(archive.namelist(), sorted([*files, "SHA256SUMS.txt"]))
                self.assertEqual([name for name in files if name.endswith(".exe")], [app])
                self.assertEqual("Measure.ps1" in files, label == "Local")
                self.assertFalse(any(name.endswith((".dll", ".pdb", ".json", ".m3u8", ".old"))
                                     or "v0.1.1/" in name for name in files))
                checks = "".join(f"{sha256(files[f]).hexdigest()}  {f}\n" for f in sorted(files))
                self.assertEqual(checks.encode("ascii"), archive.read("SHA256SUMS.txt"))
                for name, content in files.items():
                    self.assertEqual(archive.read(name), content, name)
                self.assertIn(head.strip(), files[app])
                check_pe(files[app], label)
                other = "Stream" if label == "Local" else "Local"
                with self.assertRaisesRegex(ValueError, "adapter"):
                    check_entry(files[app], other)

    def test_bad_pe_fields_and_build_references_reject_an_otherwise_valid_player(self):
        label = product()
        with ZipFile(DIST / f"BloodCue-{label}-win-x64.zip") as archive:
            player = archive.read(f"BloodCue{label}.exe")
        pe = int.from_bytes(player[0x3C:0x40], "little")
        for reason, offset, value in [
                ("DOS header", 0, b"XX"),
                ("PE header", 0x3C, (len(player)-4).to_bytes(4, "little")),
                ("PE header", pe, b"PX"),
                ("AMD64", pe+4, b"\x64\xaa"),
                ("optional header", pe+20, b"\x45\0"),
                ("PE32", pe+24, b"\x0b\x01"),
                ("GUI", pe+24+68, b"\x03\0"),
                ("debug reference", len(player), f"BloodCue{label}.pdb".encode())]:
            with self.subTest(reason=reason, offset=offset), self.assertRaisesRegex(ValueError, reason):
                check_pe(player[:offset] + value + player[offset+len(value):], label)
        with self.assertRaisesRegex(ValueError, "Missing required DLL"):
            check_pe(re.sub(rb"mfplat\.dll", b"absent.dll", player, flags=re.I), label)

    def test_probe_cannot_pass_even_when_renamed(self):
        label = product()
        with self.subTest(label=label):
            diagnostic = (DIST / f"BloodCue{label}Probe.exe").read_bytes()
            self.assertIn(b"BLOODCUE_PROFILE_STEP", diagnostic)
            self.assertIn(b"BLOODCUE_RENDER_STEP", diagnostic)
            with self.assertRaisesRegex(ValueError, "Inspection"):
                check_entry(diagnostic, label)


if __name__ == "__main__":
    unittest.main()
