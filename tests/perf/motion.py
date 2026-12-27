"""Generate one moving, 16-second 1080p60 fixture outside the application ZIP."""
import argparse
from pathlib import Path
import subprocess


def generate(path):
    # A moving test pattern with the existing synchronization clip's
    # synthetic audio. Each application compares both builds on one file.
    sync = Path(__file__).resolve().parents[2] / "testdata/sync.mp4"
    subprocess.run(["ffmpeg", "-nostdin", "-n", "-v", "error", "-f", "lavfi", "-i",
                    "testsrc2=size=1920x1080:rate=60:duration=16", "-i", str(sync),
                    "-map", "0:v", "-map", "1:a", "-c:a", "copy", "-c:v", "libx264",
                    "-preset", "veryfast", "-threads", "1", "-pix_fmt", "yuv420p",
                    "-b:v", "5M", "-maxrate", "6M", "-bufsize", "10M",
                    "-g", "120", "-sc_threshold", "0", str(path)], check=True)
    subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                    "stream=codec_name,width,height,r_frame_rate,bit_rate,nb_frames", "-of", "compact",
                    str(path)], check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    generate(parser.parse_args().output)
