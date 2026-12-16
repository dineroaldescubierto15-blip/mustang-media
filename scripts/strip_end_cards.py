#!/usr/bin/env python3
"""Treu la pantalla negra final dels vídeos que ja són a la cua (pendents o aprovats).

Es retallen els últims SECONDS segons i es deixa `end_card` buit (així la versió TikTok no retalla res més)."""
import subprocess
import tempfile
from pathlib import Path

from common import CANDIDATES_DIR, ROOT, load_json, save_json
from end_card import SECONDS


def duration(p: Path) -> float:
    return float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(p)],
                                capture_output=True, text=True, check=True).stdout)


def main() -> None:
    for f in sorted(CANDIDATES_DIR.glob("*.json")):
        data, changed = load_json(f, {"candidates": []}), False
        for c in data["candidates"]:
            if c.get("status") not in ("pending", "approved") or not c.get("end_card"):
                continue
            src = ROOT / c["media_path"]
            if not src.exists():
                continue
            d = duration(src)
            with tempfile.TemporaryDirectory() as tmp:
                out = Path(tmp) / "out.mp4"
                subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(src), "-t", f"{d - SECONDS:.3f}",
                                "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
                                "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(out)], check=True)
                out.replace(src)
            print(f"{c['shortCode']}: {d:.1f}s → {duration(src):.1f}s")
            c["end_card_removed"], c["end_card"] = c["end_card"], None
            changed = True
        if changed:
            save_json(f, data)


if __name__ == "__main__":
    main()
