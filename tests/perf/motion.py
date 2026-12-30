"""Generate one moving, 16-second 1080p60 fixture outside the application ZIP."""
import argparse
from pathlib import Path
import subprocess


# Keep the compressed picture bytes and the source audio identical between
# Local MP4 and Stream's lossless HLS remux, even on different x86 runners.
# Hash the media packets only. FFmpeg writes its own version into the mux.
VIDEO_SHA256 = "9653b1083602d4bbc4209e40e46aedf536ded83a347ce8e9708b564bddb0ec97"
AUDIO_SHA256 = "e1219dc44ece2fe6331ca1262ca171083bdaa815115fdbd39cb2fc4d388a784a"


def verify_packets(path):
    for track, expected in (("v:0", VIDEO_SHA256), ("a:0", AUDIO_SHA256)):
        actual = subprocess.check_output([
            "ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-map", f"0:{track}",
            "-c", "copy", "-f", "hash", "-hash", "sha256", "-"
        ], text=True).strip()
        print(f"daily-motion {track} {actual}", flush=True)
        if actual != "SHA256=" + expected:
            raise ValueError(f"Unexpected {track} payload. Check the synthetic encoder before comparing players.")


def generate(path, *, fixed=False):
    # A moving test pattern with the existing synchronization clip's
    # synthetic audio. Each application compares both builds on one file.
    sync = Path(__file__).resolve().parents[2] / "testdata/sync.mp4"
    # One encoding thread alone still leaves CPU-specific x264 decisions.
    options = ["-x264-params", "cpu-independent=1"] if fixed else []
    subprocess.run(["ffmpeg", "-nostdin", "-n", "-v", "error", "-f", "lavfi", "-i",
                    "testsrc2=size=1920x1080:rate=60:duration=16", "-i", str(sync),
                    "-map", "0:v", "-map", "1:a", "-c:a", "copy", "-c:v", "libx264",
                    "-preset", "veryfast", "-threads", "1", "-pix_fmt", "yuv420p",
                    "-b:v", "5M", "-maxrate", "6M", "-bufsize", "10M",
                    "-g", "120", "-sc_threshold", "0", *options, str(path)], check=True)
    if fixed:
        verify_packets(path)
    subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                    "stream=codec_name,width,height,r_frame_rate,bit_rate,nb_frames", "-of", "compact",
                    str(path)], check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--fixed", action="store_true", help="require the common CPU-independent AVC/AAC samples")
    args = parser.parse_args()
    generate(args.output, fixed=args.fixed)
