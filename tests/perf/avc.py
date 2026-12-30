"""Feed synthetic x264 pictures to Blood's production AVC parser on Linux.

Only the test adapter uses ffprobe for container packet boundaries and an
independent presentation order. No FFmpeg code or DLL goes into the apps.
"""
import argparse
import json
import os
import re
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[2]


def unpack(data, n):
    offset = 0
    while offset < len(data):
        size = int.from_bytes(data[offset:offset+n], "big")
        offset += n
        if not size or size > len(data) - offset:
            raise ValueError("Unexpected x264 NAL length")
        yield data[offset:offset+size]
        offset += size


def pictures(path):
    data = path.read_bytes()
    raw = subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_packets",
                                   "-show_entries", "packet=pts,size,pos", "-of", "json", path])
    packets = json.loads(raw)["packets"]
    rank = {value: i for i, value in enumerate(sorted(p["pts"] for p in packets))}
    if len(rank) != len(packets):
        raise ValueError("Duplicate fixture timestamps")
    # Controlled MP4 files with one avcC box, one SPS and one PPS.
    pos = data.index(b"avcC")
    size = int.from_bytes(data[pos-4:pos], "big")
    config = data[pos+4:pos+size-4]
    if config[4:6] != b"\xff\xe1":
        raise ValueError("Unexpected x264 header")
    length = int.from_bytes(config[6:8], "big")
    extra = config[8:8+length], next(unpack(config[9+length:], 2))
    for annex in (False, True):
        header = b"".join(b"\0\0\0\1" + nal for nal in extra) if annex else config
        out = bytearray(struct.pack("<I", len(header)) + header)
        for item in packets:
            start = int(item["pos"])
            packet = data[start:start+int(item["size"])]
            if annex:
                packet = b"".join(b"\0\0\1" + nal for nal in unpack(packet, 4))
            out.extend(struct.pack("<IQ", len(packet), rank[item["pts"]]))
            out.extend(packet)
        yield "annex-b" if annex else "avcC", out


def compile_parser(tmp):
    app = tmp / "app"
    app.mkdir()
    # Use the same compiler pin as the player when building the isolated parser.
    spec = (ROOT / "workspace.blood").read_text(encoding="utf-8")
    version, = re.findall(r'^ +toolchain: "(\d+\.\d+\.\d+)"$', spec, re.M)
    (tmp / "workspace.blood").write_text(f'Workspace {{ toolchain: "{version}", members: ["app"] }}\n')
    (app / "package.blood").write_text('Package { name: "player", entry: "player.main", caps: [.Stdio] }\n')
    for name in ("avc_color", "h264_headers", "h264_slices", "h264_time", "h264_dpb"):
        shutil.copyfile(ROOT / "windows" / "playback" / (name + ".blood"), app / (name + ".blood"))
    shutil.copyfile(Path(__file__).with_name("avc_assay.blood"), app / "main.blood")
    subprocess.run([os.environ["BLOOD"], "build", "player.main", "--release", "--emit", "ir", "-o", "ir"],
                   cwd=tmp, check=True)
    binary = tmp / "avc"
    subprocess.run([os.environ["ZIG"], "cc", "-target", "x86_64-linux-gnu", "-march=haswell", "-O2",
                    "-Wno-override-module", *sorted((tmp / "ir").glob("*.ll")), "-o", binary], cwd=tmp, check=True)
    return binary


def verify(binary, path, profile, frames):
    for packetization, stream in pictures(path):
        result = subprocess.run([binary], input=stream, stdout=subprocess.PIPE, timeout=45)
        if profile == 110:
            if result.returncode != 96:
                raise ValueError("High 10 must be rejected at header negotiation")
            print(path.name, packetization, "rejected High 10")
            continue
        result.check_returncode()
        row = result.stdout.decode().strip()
        print(path.name, packetization, row, flush=True)
        values = {k: int(v) for k, v in (pair.split("=") for pair in row.split())}
        if (values["profile"] != profile or values["frames"] != frames or values["timed"] != 2 * frames
                or values["idr"] < 2
                or (frames == 180 and values["multi"] != frames)
                or (profile != 66 and not (values["b"] and values["mmco"]))):
            raise ValueError("Unexpected AVC fixture coverage")


def motion_time(motion):
    # Read the same MP4 sample positions and sizes with and without the
    # edit list, independently of the Blood clock and MF. Never remux it.
    def read(ignore):
        args = ["ffprobe", "-v", "error", "-ignore_editlist", str(ignore), "-select_streams", "v:0",
                "-show_entries", "stream=time_base:packet=pos,pts,dts,size,flags", "-of", "json", motion]
        result = json.loads(subprocess.check_output(args))
        if result["streams"][0]["time_base"] != "1/15360":
            raise ValueError("Unexpected motion fixture timescale")
        return result["packets"]

    movie, media = read(0), read(1)
    if len(movie) != 960 or len(media) != len(movie):
        raise ValueError("Unexpected motion fixture length")
    boundary = []
    for i, (left, right) in enumerate(zip(movie, media)):
        if (any(left[k] != right[k] for k in ("pos", "size", "flags")) or
                right["dts"] != i * 256 or any(right[k] - left[k] != 512 for k in ("pts", "dts"))):
            raise ValueError(f"Unexpected edit mapping at packet {i}")
        dts, pts = right["dts"], right["pts"]
        ticks = dts * 10_000_000 // 15360 + (pts - dts) * 10_000_000 // 15360
        frame = left["pts"] // 256
        if 117 <= frame <= 122:
            boundary.append((frame, i, ticks))
    if max((tick, f, i) for f, i, tick in boundary if tick <= 20_000_000) != (19_999_999, 118, 119):
        raise ValueError("The split conversion no longer reproduces the late B picture")
    print("unedited split ticks (presentation index, decode index, raw ticks)", sorted(boundary), flush=True)


def motion_pixels(motion):
    # Regenerate the eight diagnostic CRCs using an independent sequential
    # decode. These constants identify the frame, they never allow a pixel
    # tolerance between the Windows GPU and MF references.
    src = (ROOT / "tests/shared/native12_reference.blood").read_text(encoding="utf-8")
    rows = {int(k): int(v) for k, v in re.findall(r"^        (\d+)=>(\d+)$", src, re.M)}
    if sorted(rows) != [65, 118, 119, 120, 121, 122, 300, 373] or len(set(rows.values())) != 8:
        raise ValueError("Missing or ambiguous NV12 frame signatures")
    table = []
    for i in range(256):
        for _ in range(8):
            i = (i >> 1) ^ (0x82F63B78 if i & 1 else 0)
        table.append(i)
    select = "select=" + "+".join(f"eq(n\\,{index})" for index in sorted(rows))
    cmd = ["ffmpeg", "-v", "error", "-nostdin", "-threads", "1", "-i", motion, "-map", "0:v:0", "-an",
           "-vf", select, "-fps_mode", "passthrough", "-frames:v", "8", "-pix_fmt", "nv12",
           "-threads", "1", "-f", "rawvideo", "pipe:1"]
    buf = subprocess.check_output(cmd)
    size = 1920 * 1080 * 3 // 2
    if len(buf) != size * len(rows):
        raise ValueError("Incorrect NV12 extent")
    for index, frame in enumerate(sorted(rows)):
        crc = 0xffffffff
        for byte in memoryview(buf)[index * size:(index + 1) * size]:
            crc = (crc >> 8) ^ table[(crc ^ byte) & 255]
        if (crc ^ 0xffffffff) != rows[frame]:
            raise ValueError(f"NV12 signature mismatch at frame {frame}")
    print("NV12 reference frames", rows, flush=True)


def main(motion, unsupported=None):
    motion_time(motion)
    motion_pixels(motion)
    with tempfile.TemporaryDirectory(prefix="blood-avc-") as folder:
        tmp = Path(folder)
        # Decode independently to validate the designated seek samples in
        # presentation order before using this fixture in either Windows app.
        raw = subprocess.check_output(["ffprobe", "-v", "error", "-threads", "1", "-select_streams", "v:0",
                                       "-show_frames", "-show_entries", "frame=pict_type,key_frame", "-of", "json", motion])
        frames = json.loads(raw)["frames"]
        targets = {i: (frames[i]["pict_type"], frames[i]["key_frame"]) for i in (120, 373, 65, 300)}
        if targets != {120: ("I", 1), 373: ("B", 0), 65: ("B", 0), 300: ("P", 0)}:
            raise ValueError(f"Unexpected seek sample types in motion fixture: {targets}")
        print("ffprobe seek targets", targets, flush=True)
        binary = compile_parser(tmp)
        for clip in (ROOT / "testdata/sync.mp4", ROOT / "testdata/hd60.mp4", motion):
            verify(binary, clip, 100, 960)
        for name, profile in (("baseline", 66), ("main", 77), ("high", 100), ("high10", 110)):
            path = tmp / (name + ".mp4")
            subprocess.run(["ffmpeg", "-nostdin", "-n", "-v", "error", "-f", "lavfi", "-i",
                            "testsrc2=size=640x358:rate=60:duration=3", "-c:v", "libx264", "-threads", "1",
                            "-pix_fmt", "yuv420p10le" if profile == 110 else "yuv420p", "-profile:v", name,
                            "-x264-params", "slices=4:keyint=60:scenecut=0:ref=3", "-an", path], check=True)
            verify(binary, path, profile, 180)
        if unsupported:
            # Valid eight-bit AVC with a non-flat quantizer. The regular
            # Windows MF decoder can play it, our short-slice subset must
            # reject its PPS before submitting any packet to D3D12 Video.
            subprocess.run(["ffmpeg", "-nostdin", "-n", "-v", "error", "-i", ROOT / "testdata/sync.mp4",
                            "-t", "4", "-c:v", "libx264", "-threads", "1", "-preset", "veryfast",
                            "-pix_fmt", "yuv420p", "-x264-params", "cqm=jvt", "-c:a", "copy", unsupported], check=True)
            for packetization, stream in pictures(unsupported):
                if subprocess.run([binary], input=stream, timeout=45).returncode != 96:
                    raise ValueError("Custom quantization matrix must fail at header negotiation")
                print(unsupported.name, packetization, "rejected non-flat PPS", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("motion", type=Path)
    parser.add_argument("--unsupported", type=Path)
    args = parser.parse_args()
    main(args.motion, args.unsupported)
