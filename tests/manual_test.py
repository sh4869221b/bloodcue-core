"""Synthetic logs for the manual playback-clock checker."""
from contextlib import redirect_stdout
import io
from pathlib import Path
import tempfile
import unittest

import check_trace


def report(event, ms, elapsed=None, paused=False):
    n = ms * 48
    return (f"event={event} elapsed_ms={ms if elapsed is None else elapsed} rate_pct=100 "
            f"paused={str(paused).lower()} audio_master=true epoch=1 base_ms=0 "
            f"media_ms={ms} video_ms={ms} audio_ms={ms} comment_ms={ms} "
            f"played={n} input_used={n} pcm_in={n} rendered_in={n} submitted_out={n} "
            "queued=0 underruns=0")


class Trace(unittest.TestCase):
    def check(self, *events, elapsed=30000, queued=0):
        end = report("end", 30000, elapsed).replace("queued=0", f"queued={queued}")
        lines = ["audio=PCM hz=48000", report("start", 0), report("tick", 15000),
                 *events, end, report("close", 30000, elapsed)]
        with tempfile.TemporaryDirectory() as tmp, redirect_stdout(io.StringIO()):
            path = Path(tmp) / "trace.log"
            path.write_text("\n".join(lines))
            check_trace.check(path, expect_end=True, expect_switch=False)

    def test_diagnostics_are_not_playback_clocks(self):
        self.check("event=main_drag frames=30", "event=dialog_drag frames=20",
                   "event=past stage=decode ui_us=30", "event=avc_seek target=0",
                   "event=stream_seek target=0", "event=stream_prime target=0")
        with self.assertRaisesRegex(SystemExit, "audio_master"):
            self.check(report("tick", 16000).replace("audio_master=true ", ""))

    def test_pause_only_exempts_end_to_end_speed(self):
        pauses = (report("pause", 15000, paused=True), report("pause", 15000, 17000))
        self.check(*pauses, elapsed=32000)
        with self.assertRaisesRegex(SystemExit, "end-to-end speed"):
            self.check(elapsed=32000)
        with self.assertRaisesRegex(SystemExit, "incomplete drain"):
            self.check(*pauses, elapsed=32000, queued=1)
        with self.assertRaisesRegex(SystemExit, "audio starvation"):
            self.check(pauses[0].replace("underruns=0", "underruns=1"), pauses[1], elapsed=32000)
