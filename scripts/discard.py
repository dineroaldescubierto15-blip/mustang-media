#!/usr/bin/env python3
"""Descarta candidats pendents (d'un dia o per codis) i treu-ne els botons a Telegram."""
import argparse
import os

from common import CANDIDATES_DIR, Telegram, chat_id, load_json, mark_message, save_json


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--day", default="", help="fitxer data/candidates/<dia>.json")
    ap.add_argument("--codes", default="", help="shortCodes separats per comes")
    args = ap.parse_args()
    codes = {c.strip() for c in args.codes.split(",") if c.strip()}
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    tg, chat = (Telegram(token), chat_id()) if token else (None, None)
    n = 0
    for path in sorted(CANDIDATES_DIR.glob("*.json")):
        if args.day and path.stem != args.day:
            continue
        data = load_json(path, {"candidates": []})
        changed = False
        for c in data["candidates"]:
            if c.get("status", "pending") != "pending" or (codes and c.get("shortCode") not in codes):
                continue
            c["status"] = "rejected"
            c["rejected_reason"] = "descartat en bloc (filtre de qualitat)"
            if tg and chat:
                mark_message(tg, chat, c)
            changed, n = True, n + 1
        if changed:
            save_json(path, data)
    print(f"{n} candidats descartats")


if __name__ == "__main__":
    main()
