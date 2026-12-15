#!/usr/bin/env python3
"""Vídeo d'Instagram o TikTok a partir d'un enllaç, amb yt-dlp (sense Apify).

Desa a analysis/links/<plataforma>_<id>/: info.json (estadístiques), frames.jpg (fotogrames) i, si SEND=true,
envia el vídeo al Telegram del bot."""
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(Path(__file__).resolve().parent))

FIELDS = ["extractor_key", "id", "webpage_url", "uploader", "uploader_id", "channel", "timestamp", "upload_date",
          "duration", "view_count", "like_count", "comment_count", "repost_count", "save_count", "width", "height",
          "title", "description"]


def main(url: str) -> None:
    tmp = ROOT / "tmp_link"
    tmp.mkdir(exist_ok=True)
    r = subprocess.run(["yt-dlp", "--no-playlist", "--write-info-json", "-f", "best[ext=mp4]/best",
                        "-o", str(tmp / "video.%(ext)s"), url], capture_output=True, text=True)
    print(r.stdout[-800:], r.stderr[-1500:])
    info_file = next(tmp.glob("*.info.json"), None)
    if not info_file:
        sys.exit("yt-dlp no ha pogut llegir el vídeo")
    raw = json.loads(info_file.read_text())
    info = {k: raw.get(k) for k in FIELDS if raw.get(k) is not None}
    out = ROOT / "analysis" / "links" / f"{raw.get('extractor_key', 'x').lower()}_{raw.get('id')}"
    out.mkdir(parents=True, exist_ok=True)
    (out / "info.json").write_text(json.dumps(info, indent=1, ensure_ascii=False))
    print(json.dumps({k: v for k, v in info.items() if k != "description"}, ensure_ascii=False))
    video = next((p for p in tmp.iterdir() if p.suffix in (".mp4", ".webm", ".mov")), None)
    if video:
        dur = float(info.get("duration") or 6)
        times = [dur * f for f in (0.1, 0.35, 0.6, 0.85)]
        inputs = []
        for i, t in enumerate(times):
            f = tmp / f"f{i}.jpg"
            subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{t:.2f}", "-i", str(video), "-frames:v", "1",
                            "-vf", "scale=270:480:force_original_aspect_ratio=decrease,pad=270:480:(ow-iw)/2:(oh-ih)/2",
                            str(f)])
            inputs += ["-i", str(f)]
        subprocess.run(["ffmpeg", "-v", "error", "-y", *inputs, "-filter_complex", "hstack=4", str(out / "frames.jpg")])
        print("vídeo:", video.stat().st_size // 1024, "KB")
        if os.environ.get("SEND") == "true" and os.environ.get("TELEGRAM_BOT_TOKEN"):
            import requests
            from common import chat_id, video_meta
            cap = (f"🔗 {info.get('webpage_url')}\n👤 @{info.get('uploader_id') or info.get('uploader')}\n"
                   f"👁 {info.get('view_count')} · ❤️ {info.get('like_count')} · 💬 {info.get('comment_count')}")
            with video.open("rb") as fh:
                resp = requests.post(f"https://api.telegram.org/bot{os.environ['TELEGRAM_BOT_TOKEN']}/sendVideo",
                                     data={"chat_id": chat_id(), "caption": cap[:1000], **video_meta(video)}, files={"video": fh}, timeout=300)
            print("Telegram:", resp.status_code)


if __name__ == "__main__":
    main(sys.argv[1])
