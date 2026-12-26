"""Rebuild the family artwork. Optional, requires Inkscape 1.4.
The compiler and the Windows apps use the checked-in ICOs directly.
All shapes are authored here, no fonts or external artwork are required.
"""
from pathlib import Path
import struct
import subprocess

ROOT = Path(__file__).resolve().parents[1]
SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)
DEST = ROOT / "build/branding"


def art(product, small):
    # The 16px optical master keeps a full pixel between symbols.
    stroke = "18" if small else "13"
    stream = ""
    if product == "Stream":
        arc = "M 176 32 A 64 64 0 0 1 235 91 M 183 70 A 32 32 0 0 1 201 90" if small else (
            "M 173 28 A 70 70 0 0 1 235 88 M 180 57 A 42 42 0 0 1 208 88")
        stream = f'\n  <path d="{arc}" fill="none" stroke="#ff1638" stroke-width="{stroke}" stroke-linecap="round"/>'
    symbol = '<path fill="#fff" d="M116 116 Q116 107 124 112 L179 146 Q187 151 179 156 L124 190 Q116 195 116 186Z"/>'
    if small:
        symbol = '<path fill="#fff" d="M112 108 L184 152 L112 196Z"/>'
    if product == "Core":
        layers = "M102 178 L144 200 L186 178" if small else "M108 155 L144 174 L180 155 M108 178 L144 197 L180 178"
        edge = "M96 132 L144 106 L192 132 L144 158Z" if small else (
            "M105 129 Q99 134 105 139 L139 156 Q144 159 149 156 L183 139 Q189 134 183 129 L149 112 Q144 109 139 112Z")
        symbol = f'''<path fill="#fff" d="{edge}"/>
  <path d="{layers}" fill="none" stroke="#fff" stroke-width="{stroke}" stroke-linecap="round" stroke-linejoin="round"/>'''
    streaks = "M24 120 H52 M24 152 H48" if small else "M30 123 H62 M30 156 H53"
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256" width="256" height="256">
  <title>BloodCue {product}</title>
  <defs>
    <linearGradient id="ink" x2="0" y2="1">
      <stop stop-color="#1b1b21"/><stop offset="1" stop-color="#101014"/>
    </linearGradient>
    <linearGradient id="ruby" x2="0.35" y2="1">
      <stop stop-color="#f30831"/><stop offset="1" stop-color="#c20226"/>
    </linearGradient>
  </defs>
  <rect width="256" height="256" rx="48" fill="url(#ink)"/>
  <path d="{streaks}" fill="none" stroke="#ff1638" stroke-width="{stroke if small else '15'}" stroke-linecap="round"/>
  <path fill="url(#ruby)" d="M144 32 C124 66 72 117 72 161 A72 72 0 1 0 216 161 C216 117 164 66 144 32Z"/>{stream}
  {symbol}
</svg>
'''


def render(product, dest):
    stem = dest / f"bloodcue-{product.lower()}"
    for small in (True, False):
        path = stem.with_suffix(".small.svg" if small else ".svg")
        path.write_text(art(product, small), encoding="utf-8", newline="\n")
    header = bytearray(struct.pack("<HHH", 0, 1, len(SIZES)))
    payload = bytearray()
    for n in SIZES:
        path = stem.with_suffix(".small.svg" if n <= 24 else ".svg")
        png = subprocess.run(["inkscape", str(path), "--export-type=png",
                              "--export-filename=-", f"--export-width={n}", f"--export-height={n}"],
                             capture_output=True, check=True).stdout
        if not png.startswith(b"\x89PNG\r\n\x1a\n") or struct.unpack_from(">II", png, 16) != (n, n):
            raise ValueError(f"Bad Inkscape output for {product} {n}px")
        header.extend(struct.pack("<BBBBHHII", n % 256, n % 256, 0, 0, 1, 32,
                                  len(png), 6 + 16 * len(SIZES) + len(payload)))
        payload.extend(png)
    stem.with_suffix(".ico").write_bytes(header + payload)


if __name__ == "__main__":
    DEST.mkdir(exist_ok=True, parents=True)
    for name in ("Local", "Stream", "Core"):
        render(name, DEST)
