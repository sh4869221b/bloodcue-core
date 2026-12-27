"""Sample the linked Blood functions with glibc gmon on little-endian Linux x64."""
import bisect
from collections import Counter
import re
import struct
import subprocess


def profile(label, exe, cases):
    # gprof discards some local Blood symbols containing $. Use the first
    # histogram with nm's actual text ranges. Leave unmapped bins unknown.
    symbols = {}
    for line in subprocess.check_output(["nm", "-S", "-n", exe], text=True).splitlines():
        parts = line.split()
        if len(parts) == 4 and parts[2] in ("T", "t", "W", "w"):
            addr, size = int(parts[0], 16), int(parts[1], 16)
            name = parts[3].removeprefix("blood$").split("$")[0]
            name = re.sub(r"^(\w+)_\1\.", "", name)
            symbols[addr] = (addr+size, re.sub(r"_[0-9a-f]{15,}.*", "", name))
    addresses = sorted(symbols)
    for case in cases:
        repeats = {"nv12": 6, "columns": 250, "fragment": 100, "rate-change": 150}.get(case, 65)
        subprocess.run([exe] + [case]*repeats, cwd=exe.parent, stdout=subprocess.DEVNULL, check=True)
        data = (exe.parent / "gmon.out").read_bytes()
        if data[:4] != b"gmon" or data[20] != 0:
            raise ValueError("Expected a glibc profiling histogram")
        low, high, count, hz = struct.unpack_from("<QQII", data, 21)
        hits = Counter()
        for index, n in enumerate(struct.unpack_from(f"<{count}H", data, 61)):
            if not n:
                continue
            pc = low + (high-low)*index//count
            slot = bisect.bisect_right(addresses, pc)-1
            end, name = symbols[addresses[slot]]
            hits[name if slot >= 0 and pc < end else "unknown"] += n
        total = hits.total()
        print(label, case, total, f"{hz}Hz",
              *(f"{key}={n*100/total:.1f}%" for key, n in hits.most_common(8)), flush=True)
