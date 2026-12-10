#!/usr/bin/env python3
"""Reserva de reels aprovats: si n'hi ha menys de `reserve.min`, la recerca del matí n'envia més per aprovar.

Escriu RESERVE_CANDIDATES=<n> a $GITHUB_ENV (quants candidats enviar avui) i avisa per Telegram si cal completar.
"""
import datetime as dt
import json
import os

from common import CANDIDATES_DIR, ROOT, Telegram, chat_id, load_json, now_utc
from publish import MAX_QUEUE_AGE


def counts() -> tuple[int, int]:
    """(aprovats que encara es poden publicar, pendents de decidir que encara no han caducat)."""
    approved = pending = 0
    for path in CANDIDATES_DIR.glob("*.json"):
        for c in load_json(path, {"candidates": []})["candidates"]:
            if c.get("status") == "approved":
                decided = dt.datetime.fromisoformat(c.get("decided_at", now_utc().isoformat()))
                if now_utc() - decided <= MAX_QUEUE_AGE:
                    approved += 1
            elif c.get("status", "pending") == "pending":
                pending += 1
    return approved, pending


def main() -> None:
    config = json.loads((ROOT / "config/sources.json").read_text())
    base = int(config.get("candidates_per_day", 8))
    res = config.get("reserve", {})
    target, minimum = int(res.get("target", 8)), int(res.get("min", 7))
    per_missing = float(res.get("candidates_per_missing", 2))  # no s'aproven tots: se n'envien més dels que falten
    cap = int(res.get("max_candidates", 20))
    have, pending = counts()
    want = base
    # els pendents encara es poden aprovar: compten com a mig aprovat cadascun
    if have < minimum:
        missing = target - have - pending / per_missing
        if missing > 0:
            want = min(cap, base + round(missing * per_missing))
    print(f"Reserva: {have} aprovats i {pending} pendents (objectiu {target}); candidats d'avui: {want}")
    if env := os.environ.get("GITHUB_ENV"):
        with open(env, "a") as fh:
            fh.write(f"RESERVE_CANDIDATES={want}\n")
            if want > base:  # per trobar-ne més, es demanen més resultats per hashtag (gasta més crèdit d'Apify)
                fh.write(f"RESERVE_RESULTS={int(res.get('results_per_hashtag', 40))}\n")
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if want > base and token and chat_id():
        Telegram(token).call("sendMessage", chat_id=chat_id(), disable_notification=True,
                             text=f"📦 Reserva baixa: només hi ha {have} reels aprovats (objectiu {target}). "
                                  f"Avui t'envio {want} candidats en lloc de {base} per tornar-la a omplir.")


if __name__ == "__main__":
    main()
