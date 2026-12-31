"""Check dependency pinning using disposable repositories, without a network."""
from pathlib import Path
import hashlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZIP_DEFLATED, ZipFile
import zlib

CORE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CORE / 'tools'))
from package import check_archive, check_documents, FILES, sync_clip, write_archive
import pin
import daily
import renderer
import portable
import ci_contracts
from manual_test import Trace


def git(root, *args):
    return subprocess.check_output([
        "git", "-C", str(root), "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", *args
    ], text=True).strip()


class Portable(unittest.TestCase):
    def test_guide_and_distributable_notices(self):
        files = {name: (CORE / ("GUIDE.md" if name == "README.md" else name)).read_bytes() for name in FILES}
        check_documents(files)
        self.assertTrue({"LICENSE.md","NOTICES.md","notices/LICENSE","notices/MyGo-LICENSE"} <= files.keys())
        self.assertEqual(hashlib.sha256((CORE/"testdata/sync.mp4").read_bytes()).hexdigest(),
                         'dc59e4145d7a69f5a7137904264b3e83e3eb6ab266948c7cb090b6ed7ae65d21')
        with self.assertRaises(ValueError):
            check_documents({"guide.md": b"[bad](../not-an-asset)"})

    def test_no_app_adapter_or_build_products(self):
        self.assertFalse((CORE/"source").exists())
        self.assertFalse((CORE/"delivery").exists())
        for raw in git(CORE, "ls-files").splitlines():
            self.assertNotRegex(raw.lower(), r'\.(?:exe|dll|pdb|zip|bundle|log|trc|pfx|key|pem)$')

    def test_changed_demo_is_rejected_before_packaging(self):
        with tempfile.TemporaryDirectory() as tmp, patch("package.CORE", Path(tmp)):
            folder = Path(tmp) / "testdata"
            folder.mkdir()
            (folder / "sync.mp4").write_bytes(b"not the bundled clip")
            with self.assertRaisesRegex(ValueError, "sync.mp4"):
                sync_clip()

    def test_zip_readback_and_per_entry_deflate(self):
        payload = "".join(f"row {i} title {i%71:02d} author {i%30}\n" for i in range(1000)).encode()
        files = {"z.txt": payload, "a.txt": payload[::-1]}
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "candidate.zip"
            write_archive(path, files)
            check_archive(path, files)
            with ZipFile(path) as z:
                for info in z.infolist():
                    self.assertEqual(info.date_time, (1980, 1, 1, 0, 0, 0))
                    self.assertEqual(info.external_attr, 0o100644 << 16)
                    self.assertEqual(info.compress_type, ZIP_DEFLATED)
                    expected = zlib.compress(files[info.filename], level=9, wbits=-15)
                    self.assertEqual(info.compress_size, len(expected))
            original = path.read_bytes()
            write_archive(path, files)
            self.assertEqual(path.read_bytes(), original)
            with self.assertRaisesRegex(ValueError, "file list"):
                check_archive(path, {"z.txt": payload})
            with self.assertRaisesRegex(ValueError, "content"):
                check_archive(path, files | {"a.txt": b"changed"})
            damaged = bytearray(original)
            damaged[damaged.index(b"PK\x01\x02") + 16] ^= 1  # Central directory CRC.
            path.write_bytes(damaged)
            with self.assertRaisesRegex(ValueError, "checksum"):
                check_archive(path, files)

    def test_workspace_has_no_network_capabilities(self):
        for part in ("cue","browse"):
            self.assertIn("caps: []", (CORE/part/"package.blood").read_text())
            self.assertNotIn("std.Unsafe", "\n".join(p.read_text() for p in (CORE/part).glob("*.blood")))

    def test_toolchain_and_windows_regex_pin(self):
        self.assertEqual((CORE / "workspace.blood").read_text().count('toolchain: "0.0.28"'), 1)
        lock = (CORE / "windows/package.lock").read_text()
        self.assertEqual(lock.count('ref: "refs/tags/v0.0.28"'), 1)
        self.assertIn('commit: "c3b7430d145ebedb7248e0b92a86780d14c8c211"', lock)
        self.assertIn('hash: "blake3:4e403bb44039226f861fe18384b2f20dc3f049853fe9547b1a1c4ae54596886c"', lock)
        self.assertIn('path: "pkg/regex"', lock)


class CiScheduling(unittest.TestCase):
    def test_json_numbers_cannot_stand_in_for_booleans(self):
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "settings.json"
            file.write_text('{"offline": 1}')
            source = (CORE / "windows/settings.blood").read_text()
            with self.assertRaisesRegex(ValueError, "settings.json.offline"):
                ci_contracts.check_document(file, source, "Settings", offline=True)
            file.write_text('{"offline": true}')
            with self.assertRaisesRegex(ValueError, "Settings.offline"):
                ci_contracts.check_document(file, source.replace("offline: bool", "offline: str"),
                                            "Settings", offline=True)

    def test_parallel_steps_join_and_propagate_either_failure(self):
        script = """
            source tools/ci-parallel.sh
            a=$1 b=$2
            left() { (exit "$a"); echo left; }
            right() { (exit "$b"); echo right; }
            ci_pair left right
            echo accepted
        """
        for left, right in ((0, 0), (0, 5), (4, 0), (4, 5)):
            with self.subTest(left=left, right=right):
                result = subprocess.run(["bash", "-ec", script, "ci", str(left), str(right)],
                                        cwd=CORE, capture_output=True, text=True)
                self.assertEqual(result.returncode, right or left, result.stderr)
                expected = [name for name, status in (("left", left), ("right", right),
                                                       ("accepted", left or right)) if not status]
                self.assertCountEqual(result.stdout.splitlines(), expected)

    def test_candidate_does_not_package_if_any_parallel_task_fails(self):
        for failure in ("fixtures", "app", "--probe"):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as tmp:
                root = Path(tmp)
                tools = root / "bloodcue-core/tools"
                tools.mkdir(parents=True)
                shutil.copyfile(CORE / "tools/ci-parallel.sh", tools / "ci-parallel.sh")
                (tools / "pin.py").write_text('print("Stream " + "a"*40)\n')
                (tools / "package.py").write_text('open("published", "w").close()\n')
                (root / "tests").mkdir()
                (root / "tests/hls_probe.py").write_text(
                    f'print("fixtures")\nraise SystemExit({7 if failure == "fixtures" else 0})\n')
                for tool in ("ffmpeg", "openssl"):
                    (root / tool).symlink_to("/bin/false")
                task = "${1:-app}"
                build = root / "build.sh"
                build.write_text(f'#!/bin/bash\necho "{task}"\n[[ "{task}" != "{failure}" ]] || exit 7\n')
                build.chmod(0o700)
                result = subprocess.run(["bash", CORE / "tools/ci-player.sh", "--actions"], cwd=root,
                                        env={"PATH": f"{root}:/usr/bin:/bin", "GITHUB_ACTIONS": "true",
                                             "RUNNER_OS": "Linux"}, capture_output=True, text=True)
                self.assertEqual(result.returncode, 7, result.stderr)
                self.assertCountEqual(result.stdout.splitlines(), ["fixtures", "app", "--probe"])
                self.assertFalse((root / "published").exists())

    def test_bad_downloads_and_cached_zig_never_reach_extraction(self):
        # These offline stubs write invalid bytes and record any extraction.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            curl = root / "curl"
            curl.write_text('#!/bin/bash\necho bad > "${@: -2:1}"\n')
            tar = root / "tar"
            tar.write_text('#!/bin/bash\ntouch "$RUNNER_TEMP/extracted"\n')
            for program in (curl, tar):
                program.chmod(0o700)
            for cached in (False, True):
                with self.subTest(cached=cached):
                    archive = root / "zig.tar.xz"
                    if cached:
                        archive.write_text("stale")
                    result = subprocess.run(["bash", "tools/ci-toolchain.sh"], cwd=CORE, env={
                        "PATH": f"{root}:/usr/bin:/bin", "RUNNER_TEMP": tmp,
                        "GITHUB_ENV": str(root / "env"), "BLOODCUE_ZIG_ARCHIVE": str(archive),
                        "LC_ALL": "C",
                    }, capture_output=True, text=True)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("blood.tar.gz: FAILED", result.stdout)
                    self.assertIn("zig.tar.xz: FAILED", result.stdout)
                    self.assertFalse((root / "extracted").exists())
                    self.assertFalse((root / "env").exists())
                    self.assertEqual(archive.exists(), cached)


class PortableVerdicts(unittest.TestCase):
    def test_discovery_uses_completed_vm_metadata_and_requires_every_planned_name(self):
        fixed = {"bloodcue.a": 1, "browse.b": 1}
        tape = {"bloodcue.c": 8, "browse.d": 8}
        counts = fixed | tape | {"bloodcue.e": 8}
        plan = dict(choices=[dict(name=name, cases=0, tape=False, fibers=False) for name in counts])
        choices = [dict(name=name, first=0, cases=n, tape=name in tape, fibers=False,
                        cached=False, refusal="", observation=dict(engine="vm", ran=n, stop="Complete"))
                   for name, n in counts.items()]
        report = dict(ok=True, failed=0, skipped=0, omitted=0, cached=0, refused=0,
                      picked=5, executed=5, passed=5, choices=choices)
        with patch.object(portable, "blood", side_effect=[(plan, 0), (report, 1)]):
            seeded = dict.fromkeys([*tape, "bloodcue.e"], 32)
            self.assertEqual(portable.discover({"bloodcue", "browse"}), (fixed, seeded, tape))
        plan["choices"].append(dict(name="browse.extra"))
        with patch.object(portable, "blood", side_effect=[(plan, 0), (report, 1)]):
            with self.assertRaisesRegex(SystemExit, "complete test plan"):
                portable.discover({"bloodcue", "browse"})

    def test_both_backends_must_actually_run_the_same_inputs(self):
        case = dict(name="browse.sample", first=0, cases=32, cached=False, refusal="",
                    observation=dict(engine="release", ran=32, stop="Complete"))
        report = dict(ok=True, failed=0, skipped=0, omitted=0, cached=0, refused=0,
                      picked=1, executed=1, passed=1, choices=[case])
        expected = {"browse.sample": 32}
        portable.verify(report, expected, "release", False)
        for change in (dict(skipped=1), dict(cached=1), dict(refused=1), dict(executed=0),
                       dict(choices=[]), dict(choices=[case, case]), dict(choices=[dict(case, refusal="blocked")]),
                       dict(choices=[dict(case, first=1)]),
                       dict(choices=[dict(case, observation=None)])):
            with self.subTest(change=change), self.assertRaises(SystemExit):
                portable.verify(report | change, expected, "release", False)
        for names, engine in (({}, "release"), ({"browse.other": 32}, "release"),
                              (expected, "vm"), ({"browse.sample": 31}, "release")):
            with self.subTest(names=names, engine=engine), self.assertRaises(SystemExit):
                portable.verify(report, names, engine, False)

    def test_a_short_fuzz_run_does_not_meet_the_time_budget(self):
        case = dict(name="bloodcue.sample", cached=False, refusal="",
                    observation=dict(engine="vm", ran=20, stop="Complete", budget_reached=False))
        report = dict(ok=True, failed=0, skipped=0, omitted=0, cached=0, refused=0,
                      picked=1, executed=1, passed=1, choices=[case], search_seconds=portable.FUZZ_SECONDS)
        with self.assertRaises(SystemExit):
            portable.verify(report, {"bloodcue.sample": 8}, "vm", True)


class DailyPlayback(unittest.TestCase):
    def test_isolated_file_list_and_profile(self):
        import json
        daily.verify(daily.VIDEO, daily.VIDEO_SHA)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            movie = daily.folder(root)
            self.assertEqual(len(list(movie.parent.glob("*.mp4"))), 512)
            self.assertEqual(movie.read_bytes(), daily.VIDEO.read_bytes())
            rows = json.loads(movie.with_suffix(".comments.json").read_bytes())
            self.assertEqual(len(rows), 64)
            self.assertLess(rows[-1]["vposMs"], 16000)
            for product, state in (("Stream", "BloodCueStream"), ("Local", "NiconeonBlood")):
                daily.profile(root, product)
                settings = json.loads((root / state / "settings.json").read_bytes())
                self.assertTrue(settings["offline"] and settings["muted"])
                self.assertEqual(settings["fps"], 60)
            cache = root / "NiconeonBlood/thumbnails"
            self.assertEqual(len(list(cache.glob("*.img"))), 32)
            self.assertEqual((cache / "sm23000000.img").read_bytes()[16:24].hex(), "00000140000000b4")

    def test_native_spans_require_complete_matching_windows(self):
        data = ["daily=wic n=32 ns=960 alloc=32 bytes=512 check=103",
                "daily=color n=256 ns=512 alloc=256 bytes=0 check=0",
                "daily=draw n=120 ns=600 alloc=240 bytes=6000 check=9022",
                "drain=draw n=120 ns=840 crc=543",
                "daily=library n=120 ns=360 alloc=120 bytes=3000 check=9010",
                "drain=library n=120 ns=600 crc=234",
                "frames=543 light=321"]
        row, checks = daily.probe_metrics(["unrelated", *data])
        self.assertEqual(row["draw_bytes"], 50)
        self.assertEqual(row["wic_ns"], 30)
        self.assertEqual(row["draw_drained_ns"], 7)
        self.assertEqual(row["library_ns"], 3)
        self.assertEqual(checks, {"wic": 103, "color": 0, "draw": 9022, "library": 9010,
                                  "draw_crc": 543, "library_crc": 234, "dark100": 543, "light150": 321})
        for invalid in (data[:-1], data + data, [*data[:2], data[2].replace("n=120", "n=12"), *data[3:]],
                        [*data[:3], data[3].replace("840", "20"), *data[4:]],
                        [*data[:5], data[-1]], [*data[:-1], "frames=123 light=123"],
                        [*data[:-1], "frames=432 light=321"]):
            with self.assertRaises(ValueError):
                daily.probe_metrics(invalid)

    def test_player_steps_are_separate_from_presentations(self):
        old = "steps=100 elapsed=1250000000 frames=60 idle=20 idle_ns=250000000 over8=10"
        fast = "steps=200 elapsed=1250000000 frames=70 idle=0 idle_ns=0 over8=0"
        data = daily.step_metrics([old, "event=start", fast])
        self.assertEqual(data["100_nonpresent_pct"], 20)
        self.assertEqual(data["100_nonpresent_over8_s"], 8)
        self.assertEqual(data["200_presents_s"], 56)
        for bad in ([fast], [fast, fast], [old, fast.replace("over8=0", "over8=1")]):
            with self.assertRaises(ValueError):
                daily.step_metrics(bad)

    def test_seek_requires_a_new_picture_and_aligned_comments(self):
        updated = daily.fields("event=seek media_ms=9200 video_ms=9183 comment_ms=9200")
        self.assertEqual(daily.check_seek(updated, 4200, True), 9200)
        self.assertEqual(daily.check_seek(updated, 14200, False), 9200)
        for change in (dict(comment_ms=4200), dict(video_ms=4200), dict(media_ms=4200)):
            with self.assertRaises(ValueError):
                daily.check_seek(updated | change, 4200, True)

    def test_comparisons_require_real_progress_and_same_backend(self):
        values = dict.fromkeys(daily.METRICS, 10)
        values.update(rate_pct=200, media_ms=9800, length_ms=16000, cues=64, visible_max=16, audio_master="false")
        tick = "event=tick " + " ".join(f"{k}={v}" for k, v in values.items())
        lines = ["video=CPU", "picture=staged width=1920 height=1080",
                 "folder=finished matched=512 ok=true elapsed_ms=7", tick, tick, "event=close"]
        result = daily.parse(lines, "Local", 2)
        self.assertEqual(result["folder_ms"], 7)
        self.assertEqual(daily.summary([result] * 3)["visible_max"], [16, 16, 16])
        with self.assertRaises(ValueError):
            daily.summary([result, result, dict(result, video="GPU")])
        with self.assertRaises(ValueError):
            daily.parse(lines, "Local", 1)
        with self.assertRaises(ValueError):
            daily.parse(lines[:-1], "Local", 2)


class Renderer(unittest.TestCase):
    def test_an_output_clock_cannot_be_substituted_for_the_packaged_player(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for name, audible in (("BloodCueLocal.exe", False), ("BloodCueLocalProbe.exe", True)):
                with self.assertRaisesRegex(ValueError, "Synthetic PCM"):
                    daily.play(root / name, "Local", None, root / "profile", 2, True, seek=True,
                               renderer=renderer.NATIVE, audible=audible, pcm_probe=True)
                self.assertFalse((root / "profile").exists())

    def test_synthetic_hls_needs_the_stream_probe_and_isolated_inputs(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            trial = root / "BloodCueStreamProbe-Hls-isolated"
            for name in ("BloodCueStream.exe", "BloodCueStreamProbe.exe", "BloodCueLocalProbe.exe"):
                with self.assertRaisesRegex(ValueError, "HLS is restricted"):
                    daily.play(root / name, "Stream", None, trial, 1, False, seek=True,
                               renderer="D3D12Native", hls_probe=True)
                self.assertFalse(trial.exists())

    def test_explicit_preferences_are_separate_from_legacy_settings(self):
        import json
        with tempfile.TemporaryDirectory() as temp:
            for product, folder in (("Stream", "BloodCueStream"), ("Local", "NiconeonBlood")):
                for mode in (None, *renderer.MODES):
                    root = Path(temp) / str(mode)
                    daily.profile(root, product, renderer=mode, audible=mode is not None)
                    state = root / folder
                    config = json.loads((state / "settings.json").read_bytes())
                    self.assertNotIn("renderer", config)
                    self.assertEqual(config["muted"], mode is None)
                    self.assertTrue(config["offline"])
                    if mode:
                        self.assertEqual(json.loads((state / "renderer.json").read_bytes()),
                                         dict(version=1, renderer=mode))
                        self.assertEqual(config["volume"], 10)
                    else:
                        self.assertFalse((state / "renderer.json").exists())

    def test_unknown_adapter_cannot_silently_create_a_stream_profile(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "trial"
            with self.assertRaisesRegex(ValueError, "Unexpected product"):
                daily.profile(path, "Steam")
            self.assertFalse(path.exists())

    def test_retired_request_is_not_a_benchmark_or_an_opt_in(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "trial"
            with self.assertRaisesRegex(ValueError, "Unexpected renderer"):
                daily.profile(path, "Local", renderer="D3D12")
            self.assertFalse(path.exists())
        with self.assertRaisesRegex(ValueError, "Unexpected renderer"):
            renderer.inspect_trace(self.playback(), "D3D12")

    def playback(self, mode=renderer.NATIVE):
        native = mode == renderer.NATIVE
        composition = "D3D12" if native else "D2D"
        present = "D3D12" if native else "D3D11"
        legacy = str(not native).lower()
        rows = [f"renderer={mode} requested={mode} fallback=false reason=startup warp=false adapter=hardware "
                f"vendor_id=32902 device_id=123 compose={composition} present={present} "
                f"d3d11_device={legacy} d2d_target={legacy}"]
        for i in range(1, 6):
            if i == 4:
                rows += ["event=seek media_ms=7000",
                         f"display={mode} dxgi_ok=true dxgi_presents=100 dx12_completed={100 if native else 0} "
                         "uploaded=87 video_ms=6990 media_ms=7000 voice=true audio_after_ms=7010 comment_ms=7000 comment_cues=12 "
                         f"seek_start={str(native).lower()}",
                         "event=seek media_ms=2000"]
            fence = 30*i if native else 0
            rows.append(f"display={mode} dxgi_ok=true dxgi_presents={30*i} dx12_completed={fence} "
                        f"uploaded={28*i} video_ms={500*i-10} media_ms={500*i} "
                        f"voice=true audio_after_ms={500*i+10} comment_ms={500*i} comment_cues=12 "
                        f"seek_start={str(i == 4 and native).lower()}")
        for i, line in enumerate(rows):
            if not line.startswith("display="):
                continue
            f = daily.fields(line)
            completed = int(f["dx12_completed"]) if native else 0
            rows[i] += (f" decode_completed={completed} decode_status=0 decode_wait_us={completed} decode_peak_us=0"
                        f" read_peak_us=0 draw_wait_us={completed} draw_peak_us=0 present_us=0 present_peak_us=0"
                        f" native_draws={completed} glyph_runs={completed * 4} underruns=0")
            if native:
                rows[i] += (f" output_id=55 same_output=true decode_slot=3 shown_serial={completed-2}"
                            " shown_type=B display_y_subresource=1 display_uv_subresource=9"
                            f" shown_poc=118 shown_pts={f['video_ms']}0000 raw_pts={f['video_ms']}0000 shift_ticks=0")
        if native:
            for ms, serial in ((7000, 98), (2000, 118)):
                pts = (ms - 10) * 10000
                rows.insert(rows.index(f"event=seek media_ms={ms}") + 1,
                            f"event=avc_seek target={ms * 10000} request={pts} raw_first=0 first=0 shift=0 "
                            f"raw_pts={pts} pts={pts} next_pts={pts + 166667} poc=118 serial={serial} decoded=8 "
                            "position_us=500 prime_us=14000 decode_wait_us=12000")
            stream = "tier=2 support_flags=1 configuration_flags=5 coded_w=1920 coded_h=1088"
            rows.extend(["candidate=D3D12 adapter=hardware vendor_id=32902 device_id=123 same_adapter=true",
                         f"support=VIDEO_DECODE_SUPPORT stage=stream codec=H264 format=NV12 hr=0 frame_num=60 frame_den=1 bitrate=3000000 {stream}",
                         "texture=NV12 same_device=true width=1920 height=1088 array_size=8 mips=1 format=103 flags=0",
                         "texture=NV12 same_device=true width=1920 height=1088 array_size=8 mips=1 format=103 flags=72",
                         f"h264=accepted profile=100 {stream} align32=true reference_only=true same_device=true "
                         "same_adapter=true output_id=55 output_format=NV12 output_w=1920 output_h=1088 array_size=8 "
                         "visible_x=0 visible_y=0 visible_w=1920 visible_h=1080 color_space=8 bitstream=cpu-upload "
                         "decoded_cpu_transfer=false gpu_copy=false statistics=readback"])
        decode = "D3D12Video convert=D3D12" if native else "MF-D3D11 convert=D3D11VP"
        rows.extend(["video=GPU", f"pipeline={mode} decode={decode} compose={composition} present={present} fallback=false"])
        return rows

    def test_stream_checks_each_native_seek_in_order_including_repeated_targets(self):
        rows = [daily.fields(line) for line in self.playback()]
        targets = [70_000_000, 20_000_000] * 2
        self.assertEqual(len(renderer.native_seeks(rows + rows, targets=targets)), 4)
        with self.assertRaises(ValueError):
            renderer.native_seeks(rows + rows)
        for wrong in ([], targets[:-1], targets[::-1]):
            with self.assertRaises(ValueError):
                renderer.native_seeks(rows + rows, targets=wrong)
        changed = [dict(r, shown_serial="1") if r.get("seek_start") == "true" else r for r in rows]
        with self.assertRaises(ValueError):
            renderer.native_seeks(rows + changed, targets=targets)

    def test_hls_fragment_sizes_are_not_video_backend_records(self):
        diagnostics = ["relaydiag=init video=847 audio=732",
                       "relaydiag=opening video=1246572 audio=16384 mapped=1262956 reserved=0 slot=1"]
        for mode in renderer.MODES:
            lines = diagnostics + self.playback(mode)
            result = renderer.inspect_trace(lines, mode, require_audio=True, require_hardware=True)
            self.assertEqual(result["actual"], mode)
            self.assertFalse(result["fallback"])
            for bad in (["relaydiag=error video=GPU"], ["video=847"], ["video=GPU", "video=GPU"],
                        ["video=GPU", "video=CPU"]):
                changed = [row for row in lines if not row.startswith("video=")] + bad
                with self.subTest(mode=mode, bad=bad), self.assertRaisesRegex(ValueError, "one video path"):
                    renderer.inspect_trace(changed, mode, require_hardware=True)
        self.assertEqual(daily.video_path(map(daily.fields, diagnostics + ["video=CPU"])), "CPU")

    def test_native_trace_needs_decoder_graphics_glyph_and_audio_evidence(self):
        data = self.playback(renderer.NATIVE)
        result = renderer.inspect_trace(data, renderer.NATIVE, require_audio=True, require_hardware=True)
        self.assertEqual(result["decode_completed"], 150)
        self.assertEqual(result["pre_seek"]["decode_completed"], 90)
        self.assertEqual(result["pre_seek"]["uploaded"], 84)
        self.assertEqual(result["actual"], renderer.NATIVE)
        self.assertFalse(result["fallback"])
        for old, new in (("video=GPU", "video=CPU"), ("tier=2", "tier=0"), ("tier=2", "tier=3"),
                         ("profile=100", "profile=110"),
                         ("vendor_id=32902", "vendor_id=5140"), ("decode=D3D12Video", "decode=MF-D3D11"),
                         ("convert=D3D12", "convert=D3D11VP"), ("compose=D3D12", "compose=D2D"),
                         ("d2d_target=false", "d2d_target=true"), ("d3d11_device=false", "d3d11_device=true"),
                         ("decode_status=0", "decode_status=1"), ("decode_completed=60", "decode_completed=30"),
                         ("frame_num=60", "frame_num=30"), ("frame_den=1", "frame_den=0"),
                         ("support_flags=1", "support_flags=0"), ("configuration_flags=5", "configuration_flags=1"),
                         ("gpu_copy=false", "gpu_copy=true"), ("decoded_cpu_transfer=false", "decoded_cpu_transfer=true"),
                         ("same_adapter=true", "same_adapter=false"), ("same_device=true", "same_device=false"),
                         ("display_uv_subresource=9", "display_uv_subresource=12"), ("decode_slot=3", "decode_slot=8"),
                         ("shown_type=B", "shown_type=?"), ("shown_serial=98 ", "shown_serial=90 "),
                         ("same_output=true", "same_output=false"), ("visible_h=1080", "visible_h=1088"),
                         ("format=103 flags=72", "format=103 flags=0"), ("bitstream=cpu-upload", "bitstream=other"),
                         ("native_draws=90", "native_draws=89"), ("glyph_runs=240", "glyph_runs=120"),
                         ("draw_wait_us=150", "draw_wait_us=0"), ("underruns=0", "underruns=1"),
                         ("seek_start=true", "seek_start=false")):
            with self.subTest(field=old), self.assertRaises(ValueError):
                renderer.inspect_trace([line.replace(old, new) for line in data], renderer.NATIVE, require_audio=True)

    def test_preroll_must_cover_target_and_match_the_surface_actually_presented(self):
        trace = self.playback(renderer.NATIVE)
        seeks = renderer.inspect_trace(trace, renderer.NATIVE)["native_seeks"]
        self.assertEqual([item["serial"] for item in seeks], [98, 118])
        for old, new in (("next_pts=70066667", "next_pts=70000000"), ("poc=118 serial=98", "poc=116 serial=98"),
                         ("serial=98 decoded", "serial=97 decoded"), ("decoded=8 ", "decoded=0 "),
                         ("prime_us=14000", "prime_us=11000"), ("event=avc_seek ", "event=missing ")):
            changed = [line.replace(old, new) for line in trace]
            self.assertNotEqual(trace, changed)
            with self.subTest(field=old), self.assertRaises(ValueError):
                renderer.inspect_trace(changed, renderer.NATIVE)

    def test_native_no_hardware_is_only_an_explicit_recovery(self):
        data = [line.replace("requested=D3D11", "requested=D3D12Native").replace("reason=startup", "reason=init")
                .replace("fallback=false", "fallback=true") for line in self.playback("D3D11")]
        with self.assertRaises(ValueError):
            renderer.inspect_trace(data, renderer.NATIVE, check_native=True)
        data.insert(0, "error=no-D3D12-H264-adapter")
        with self.assertRaises(ValueError):
            renderer.inspect_trace(data, renderer.NATIVE)
        result = renderer.inspect_trace(data, renderer.NATIVE, check_native=True)
        self.assertTrue(result["fallback"])
        self.assertEqual(result["actual"], "D3D11")
        self.assertEqual(result["decode"], "MF-D3D11")

    def test_renderer_order_is_balanced(self):
        self.assertEqual(renderer.MODES, ("D3D11", "D3D12Native"))
        for speed in (1, 2):
            orders = [renderer.trial_order(i, speed) for i in range(4)]
            for order in orders:
                self.assertCountEqual(order, renderer.MODES)
            for position in zip(*orders):
                self.assertCountEqual(position, renderer.MODES * 2)
        self.assertNotEqual(renderer.trial_order(0, 1), renderer.trial_order(0, 2))

    def test_d3d12_first_seek_image_owns_the_new_audio_start(self):
        good = self.playback()
        self.assertEqual(renderer.inspect_trace(good, renderer.NATIVE)["post_seek_audio_minus_pts_ms"], [20, 20])
        for old, new in (("seek_start=true", "seek_start=false"),
                         ("event=seek media_ms=7000", "event=seek media_ms=6990"),
                         ("video_ms=6990", "video_ms=6899")):
            with self.subTest(field=old), self.assertRaisesRegex(ValueError, "first presented (image|frame)"):
                renderer.inspect_trace([row.replace(old, new) for row in good], renderer.NATIVE, require_audio=True)

    def test_only_the_first_image_can_precede_the_comment_track(self):
        data = self.playback("D3D11")
        data[1] = ("display=D3D11 dxgi_ok=true dxgi_presents=7 dx12_completed=0 uploaded=1 "
                   "video_ms=0 media_ms=1 voice=true audio_after_ms=75 comment_ms=0 comment_cues=0")
        data[1] += " " + " ".join(f"{key}=0" for key in renderer.TIMINGS) + " decode_status=0"
        renderer.inspect_trace(data, "D3D11", require_audio=True, expected_cues=12)
        for index, old, new in [(1, "media_ms=1", "media_ms=350"), (1, "comment_cues=0", "comment_cues=12"),
                                (2, "comment_cues=12", "comment_cues=11"),
                                (2, "comment_ms=1000 comment_cues=12", "comment_ms=0 comment_cues=0"),
                                (5, "comment_ms=7000 comment_cues=12", "comment_ms=0 comment_cues=0")]:
            changed = data.copy()
            changed[index] = changed[index].replace(old, new)
            with self.subTest(index=index, old=old), self.assertRaisesRegex(ValueError, "comment track"):
                renderer.inspect_trace(changed, "D3D11", expected_cues=12)

    def test_real_progress_and_audio_are_distinct(self):
        for mode in renderer.MODES:
            result = renderer.inspect_trace(self.playback(mode), mode, require_hardware=True, require_audio=True)
            self.assertEqual(result["dxgi_presents"], 150)
            self.assertEqual(result["dx12_completed"], 150 if mode == renderer.NATIVE else 0)
            self.assertEqual(result["audio_minus_pts_ms"], [20, 20])
            self.assertEqual(result["resumed_samples"], 2)
            self.assertEqual(result["post_seek_pts_ms"], [6990, 1990])
        silent = [r.replace("voice=true", "voice=false") for r in self.playback()]
        self.assertIsNone(renderer.inspect_trace(silent, renderer.NATIVE)["audio_minus_pts_ms"])
        with self.assertRaises(ValueError):
            renderer.inspect_trace(silent, renderer.NATIVE, require_audio=True)
        for invalid in ([*self.playback(), "event=tick underruns=1"],
                        [line.replace("audio_after_ms=1010", "audio_after_ms=500") for line in self.playback()],
                        [line.replace("audio_after_ms=1010", "audio_after_ms=1300") for line in self.playback()]):
            with self.assertRaises(ValueError):
                renderer.inspect_trace(invalid, renderer.NATIVE, require_audio=True)

    def test_replay_hls_2x_single_late_sample_after_two_seeks(self):
        import json
        # Synthetic Stream HLS on Windows, job 163175374160. Preserve the
        # present number, upload count and all three clocks in trace order.
        samples = [
            (5, 1, 0, 1, 43), (28, 24, 1016, 1022, 1057), (56, 52, 2033, 2037, 2100),
            (77, 73, 3083, 3085, 3177), (93, 89, 4083, 4095, 4187), (115, 111, 5133, 5139, 5202),
            (140, 136, 6116, 6124, 6216), (161, 157, 7200, 7202, 7243), (192, 188, 8200, 8214, 8246),
            (194, 195, 3233, 3247, 3250), (196, 198, 8249, 8253, 8256), (204, 206, 9133, 9172, 9372),
            (220, 222, 10366, 10366, 10401), (242, 244, 11366, 11380, 11424), (261, 263, 12383, 12395, 12456),
        ]
        trace = ["renderer=D3D11 requested=D3D11 fallback=false reason=startup warp=false adapter=hardware "
                 "vendor_id=5140 device_id=140 compose=D2D present=D3D11 d3d11_device=true d2d_target=true",
                 "video=CPU", "pipeline=D3D11 decode=MF-NV12 convert=CPU compose=D2D present=D3D11 fallback=false"]
        seeks = {194: 3246, 196: 8250}
        for present, uploaded, pts, media, audio in samples:
            if present in seeks:
                trace.append(f"event=seek media_ms={seeks[present]}")
            trace.append(f"display=D3D11 dxgi_ok=true dxgi_presents={present} dx12_completed=0 uploaded={uploaded} "
                         f"video_ms={pts} media_ms={media} voice=true audio_after_ms={audio} comment_ms={media} "
                         "comment_cues=12 seek_start=false decode_status=0 underruns=0 " +
                         " ".join(f"{k}=0" for k in renderer.TIMINGS))
        observed = renderer.inspect_trace(trace, "D3D11")
        self.assertEqual(observed["audio_samples"], 14)
        self.assertEqual(observed["post_seek_audio_minus_pts_ms"], [17, 7])
        self.assertEqual(observed["audio_peak"], dict(
            sample=11, phase="resumed", seek=2, dxgi_presents=204, presents_since_landing=8,
            video_ms=9133, media_ms=9172, audio_after_ms=9372, media_minus_pts_ms=39,
            audio_minus_media_ms=200, audio_minus_pts_ms=239))
        with self.assertRaisesRegex(ValueError, "exceeded 150 media ms") as error:
            renderer.inspect_trace(trace, "D3D11", require_audio=True)
        self.assertIn(json.dumps(observed["audio_peak"]), str(error.exception))

    def test_audio_bound_is_inclusive_in_each_phase_and_both_directions(self):
        for original, pts, phase in ((1010, 990, "steady"), (7010, 6990, "landing"), (2510, 2490, "resumed")):
            for delta in (-151, -150, 150, 151):
                with self.subTest(phase=phase, delta=delta):
                    trace = [line.replace(f"audio_after_ms={original} ",
                                          f"audio_after_ms={pts+delta} interval_present_us=4501 ")
                             for line in self.playback("D3D11")]
                    if abs(delta) > 150:
                        with self.assertRaisesRegex(ValueError, "exceeded 150 media ms"):
                            renderer.inspect_trace(trace, "D3D11", require_audio=True)
                    else:
                        peak = renderer.inspect_trace(trace, "D3D11", require_audio=True)["audio_peak"]
                        self.assertEqual((peak["phase"], peak["audio_minus_pts_ms"]), (phase, delta))
                        self.assertEqual(peak["interval_present_us"], 4501)

    def test_fail_on_silent_fallback_frozen_pixels_or_missing_draws(self):
        good = self.playback()
        for bad in [good[:3], good[:-1], good + [good[0]], self.playback("D3D11"),
                    [line for line in good if "video_ms=6990 " not in line],
                    [line.replace("video_ms=6990", "video_ms=1500") for line in good]]:
            with self.assertRaises(ValueError):
                renderer.inspect_trace(bad, renderer.NATIVE)
        for original, changed in [("fallback=false", "fallback=true"), ("warp=false", "warp=true"),
                                  ("adapter=hardware", "adapter=software"), ("dxgi_ok=true", "dxgi_ok=false"),
                                  ("dxgi_presents=60", "dxgi_presents=30"), ("uploaded=140", "uploaded=112"),
                                  ("video_ms=2490", "video_ms=1990"), ("display=D3D12Native", "display=D3D11"),
                                  ("dx12_completed=60", "dx12_completed=30"),
                                  ("dx12_completed=150", "dx12_completed=18446744073709551615"),
                                  ("comment_ms=500", "comment_ms=120")]:
            with self.subTest(field=original), self.assertRaises(ValueError):
                renderer.inspect_trace([r.replace(original, changed) for r in good], renderer.NATIVE, require_hardware=True)


class GitPin(unittest.TestCase):
    def setUp(self):
        trial = tempfile.TemporaryDirectory()
        self.addCleanup(trial.cleanup)
        self.app = Path(trial.name).resolve()
        self.core = self.app/'bloodcue-core'
        self.core.mkdir()
        self.original = (pin.APP, pin.CORE)
        self.addCleanup(self.restore)
        pin.APP, pin.CORE = self.app, self.core
        for path in (self.app,self.core):
            git(path,"init","-q","-b","main")
            shutil.copyfile(CORE/'workspace.blood',path/'workspace.blood')
        git(self.core,"add","workspace.blood")
        git(self.core,"commit","-qm","Core")
        self.sha=git(self.core,"rev-parse","HEAD")
        (self.app/".gitmodules").write_text('[submodule "bloodcue-core"]\n\tpath = bloodcue-core\n\turl = '+pin.REMOTE+'\n')
        git(self.app,"add","workspace.blood",".gitmodules")
        git(self.app,"update-index","--add","--cacheinfo","160000,"+self.sha+",bloodcue-core")
        git(self.app,"commit","-qm","App")
        self.assertEqual(pin.verify(),self.sha)

    def restore(self):
        pin.APP, pin.CORE = self.original

    def test_checkout_drift_and_uncommitted_pin(self):
        git(self.core,"commit","--allow-empty","-qm","New core")
        with self.assertRaisesRegex(ValueError,"revision mismatch"):pin.verify()
        git(self.app,"add","bloodcue-core")
        with self.assertRaisesRegex(ValueError,"revision mismatch"):pin.verify()
        git(self.app,"commit","-qm","Update pin")
        self.assertEqual(pin.verify(),git(self.core,"rev-parse","HEAD"))

    def test_untracked_and_modified_core(self):
        new = self.core/"extra.blood"
        new.write_text("# fixture")
        with self.assertRaisesRegex(ValueError,"Local edits"):pin.verify()
        new.unlink()
        (self.core/"workspace.blood").write_text('modified')
        with self.assertRaisesRegex(ValueError,"Local edits"):pin.verify()

    def test_unexpected_dependency_or_version(self):
        spec = self.app/"workspace.blood"
        spec.write_text(spec.read_text().replace("0.0.28", "0.0.27"))
        with self.assertRaisesRegex(ValueError, r"Expected Blood 0\.0\.28"):
            pin.verify()
        (self.app/'.gitmodules').write_text('[submodule "bloodcue-core"]\n\turl = https://example.invalid/\n')
        with self.assertRaisesRegex(ValueError,"origin"):pin.verify()


if __name__ == "__main__":
    unittest.main()
