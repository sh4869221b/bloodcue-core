"""Start the extracted shipping binary once, with no renderer override."""
import argparse
import json
from pathlib import Path
import shutil

import daily
import renderer


def run(exe, product, profile):
    adapter = daily.Product[product]
    if exe.name != f"BloodCue{product}.exe" or profile.exists():
        raise ValueError("Expected a packaged player and a fresh profile")
    movie = None
    if adapter is daily.Product.Local:
        media = profile.parent / "media"
        media.mkdir()
        movie = media / "試験 A｜長い名前｜区切り.mp4"
        shutil.copyfile(exe.parent / "sync.mp4", movie)
        rows = [dict(body="fixture-privacy-check", commands=["ue", "yellow"], vposMs=0, userId="765432109876"),
                dict(body="下固定", commands=["shita", "small"], vposMs=500),
                dict(body="右から左", commands=["cyan", "big"], vposMs=2400)]
        movie.with_suffix(".comments.json").write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8-sig")
    trace = []
    result = daily.play(exe, product, movie, profile, 2, False, seek=True, trace=trace, entry=True)
    if any(value in line for line in trace for value in ("765432109876", "sm900900900", "fixture-privacy-check")):
        raise ValueError("A trace leaked input data")
    renderer.inspect_trace(trace, daily.Renderer.D3D11.value, expected_cues=result["cues"])
    if movie:
        panel = json.loads((profile / adapter.folder / adapter.panel).read_bytes())
        if Path(panel["last_path"]) != movie:
            raise ValueError("Unexpected selected media path")
    print(f"probe=packaged-D3D11-seeks-ok cues={result['cues']} audio_master={result['audio']}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--profile", type=Path, required=True)
    parser.add_argument("--product", choices=daily.Product.__members__, required=True)
    run(**vars(parser.parse_args()))
