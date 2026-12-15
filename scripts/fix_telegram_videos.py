#!/usr/bin/env python3
"""Torna a pujar, al mateix missatge de Telegram, els vídeos pendents que es veien aixafats (quadrats).

Fa servir editMessageMedia amb l'amplada i l'alçada reals: el missatge, els botons i l'esborrany no canvien."""
import json
import os

from common import CANDIDATES_DIR, ROOT, Telegram, chat_id, header, load_json, video_meta

MAX_UPLOAD = 49 * 1024 * 1024


def main() -> None:
    tg, chat = Telegram(os.environ["TELEGRAM_BOT_TOKEN"]), chat_id()
    fixed = 0
    for f in sorted(CANDIDATES_DIR.glob("*.json")):
        day = f.stem
        for c in load_json(f, {"candidates": []})["candidates"]:
            if c.get("status") != "pending" or c.get("message_kind") != "media" or c.get("media_type") != "REELS":
                continue
            media = ROOT / c["media_path"]
            if not media.exists() or media.stat().st_size > MAX_UPLOAD:
                continue
            meta = video_meta(media)
            keyboard = {"inline_keyboard": [[
                {"text": "✅ Aprovar per publicar", "callback_data": f"a|{day}|{c['shortCode']}"},
            ]]}
            try:
                with media.open("rb") as fh:
                    tg.call("editMessageMedia", files={"video": fh}, chat_id=chat, message_id=c["message_id"],
                            media={"type": "video", "media": "attach://video", "caption": header(c), **meta, "supports_streaming": True},
                            reply_markup=keyboard)
                fixed += 1
                print(f"  {c['shortCode']}: {meta.get('width')}x{meta.get('height')}")
            except Exception as e:
                print(f"  {c['shortCode']}: no s'ha pogut corregir ({e})")
    print(f"Corregits {fixed} vídeos")


if __name__ == "__main__":
    main()
