#!/usr/bin/env python3
"""Descarrega posts/reels recents de hashtags amb l'actor d'Apify instagram-hashtag-scraper.

Llegeix APIFY_TOKEN de l'entorn (a GitHub Actions ve del secret del repositori).
Fa rotació de hashtags: cada dia en consulta `hashtags_per_day` de la llista de config/sources.json.
"""
import argparse
import datetime as dt
import json
import os
import sys
from pathlib import Path

import requests

ACTOR = "apify~instagram-hashtag-scraper"


def hashtags_for_today(config: dict, day: dt.date) -> list[str]:
    tags = config["hashtags"]
    per_day = min(config.get("hashtags_per_day", len(tags)), len(tags))
    start = (day.toordinal() * per_day) % len(tags)
    return [tags[(start + i) % len(tags)] for i in range(per_day)]


def run_actor(token: str, hashtags: list[str], results_type: str, limit: int) -> list[dict]:
    url = f"https://api.apify.com/v2/acts/{ACTOR}/run-sync-get-dataset-items"
    payload = {"hashtags": hashtags, "resultsType": results_type, "resultsLimit": limit}
    resp = requests.post(url, params={"token": token}, json=payload, timeout=600)
    resp.raise_for_status()
    return resp.json()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="config/sources.json")
    ap.add_argument("--output", required=True)
    args = ap.parse_args()

    token = os.environ.get("APIFY_TOKEN")
    if not token:
        sys.exit("Falta APIFY_TOKEN")

    config = json.loads(Path(args.config).read_text())
    tags = config["hashtags"] if os.environ.get("ALL_HASHTAGS") == "true" else hashtags_for_today(config, dt.date.today())
    limit = int(os.environ.get("RESULTS_PER_HASHTAG") or config.get("results_per_hashtag", 20))
    print(f"Hashtags d'avui: {', '.join('#' + t for t in tags)} ({limit} resultats cadascun)")

    items: list[dict] = []
    types = os.environ.get("CONTENT_TYPES", "").split(",") if os.environ.get("CONTENT_TYPES") else config.get("content_types", ["reels"])
    for results_type in types:
        batch = run_actor(token, tags, results_type, limit)
        print(f"  {results_type}: {len(batch)} resultats")
        items.extend(batch)

    creators = config.get("trusted_creators", [])
    if creators:  # creadors de confiança: els seus reels més recents, cada dia
        try:
            r = requests.post("https://api.apify.com/v2/acts/apify~instagram-reel-scraper/run-sync-get-dataset-items",
                              params={"token": token}, timeout=900,
                              json={"username": creators, "resultsLimit": int(config.get("reels_per_creator", 3))})
            r.raise_for_status()
            batch = r.json()
            for p in batch:
                p["_trusted"] = True
            print(f"  creadors de confiança ({len(creators)}): {len(batch)} reels")
            items.extend(batch)
        except requests.RequestException as e:
            print(f"  creadors de confiança: error ({e}); es continua només amb els hashtags")

    Path(args.output).parent.mkdir(parents=True, exist_ok=True)
    Path(args.output).write_text(json.dumps(items, indent=1, default=str))
    print(f"Desat a {args.output}")


if __name__ == "__main__":
    main()
