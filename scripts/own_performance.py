#!/usr/bin/env python3
"""Rendiment dels posts de @mustangemotion i rànquing dels autors originals (els "de confiança").

Descarrega els últims posts del perfil amb Apify (instagram-scraper), llegeix l'autor del crèdit ("🎥 by: @autor")
i ordena els autors per visualitzacions mitjanes. Amb --update-config desa els millors a config/sources.json
(`trusted_creators`), que la recerca diària vigila cada dia.
"""
import argparse
import json
import os
import re
import statistics
import sys
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
CREDIT = re.compile(r"by:\s*((?:@[A-Za-z0-9_.]+\s*)+)", re.I)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=60)
    ap.add_argument("--top", type=int, default=10)
    ap.add_argument("--update-config", action="store_true")
    args = ap.parse_args()
    token = os.environ.get("APIFY_TOKEN") or sys.exit("Falta APIFY_TOKEN")
    config = json.loads((ROOT / "config/sources.json").read_text())
    account = config["account"]
    r = requests.post("https://api.apify.com/v2/acts/apify~instagram-scraper/run-sync-get-dataset-items",
                      params={"token": token}, timeout=900,
                      json={"directUrls": [f"https://www.instagram.com/{account}/"], "resultsType": "posts",
                            "resultsLimit": args.limit, "addParentData": False})
    r.raise_for_status()
    posts = []
    for p in r.json():
        m = CREDIT.search(p.get("caption") or "")
        if not m:
            continue
        authors = [a.lstrip("@").lower() for a in m.group(1).split()]
        views = p.get("videoPlayCount") or p.get("videoViewCount") or 0
        posts.append({"shortCode": p.get("shortCode"), "timestamp": p.get("timestamp"), "authors": authors,
                      "views": views, "likes": p.get("likesCount") or 0, "comments": p.get("commentsCount") or 0,
                      "type": p.get("type")})
    if not posts:
        sys.exit("No s'han trobat posts amb crèdit")
    stats: dict[str, list[dict]] = {}
    for p in posts:
        for a in p["authors"]:
            stats.setdefault(a, []).append(p)
    med_views = statistics.median(p["views"] for p in posts) or 1
    med_likes = statistics.median(p["likes"] for p in posts) or 1
    ranking = []
    for a, ps in stats.items():
        # índex de rendiment: visualitzacions i m'agrada respecte a la mediana del perfil
        score = statistics.mean(0.6 * p["views"] / med_views + 0.4 * p["likes"] / med_likes for p in ps)
        ranking.append({"author": a, "posts": len(ps), "score": round(score, 2),
                        "avg_views": round(statistics.mean(p["views"] for p in ps)),
                        "avg_likes": round(statistics.mean(p["likes"] for p in ps))})
    ranking.sort(key=lambda x: x["score"], reverse=True)
    out = ROOT / "analysis/own-performance.json"
    out.write_text(json.dumps({"posts": posts, "median_views": med_views, "median_likes": med_likes,
                               "ranking": ranking}, indent=2, ensure_ascii=False) + "\n")
    print(f"{len(posts)} posts amb crèdit · mediana {med_views} visualitzacions, {med_likes} m'agrada")
    for i, x in enumerate(ranking, 1):
        print(f"{i:2}. @{x['author']:<24} índex {x['score']:>5}  posts {x['posts']}  "
              f"vis. {x['avg_views']:>7}  m'agrada {x['avg_likes']:>5}")
    if args.update_config:
        best = [x["author"] for x in ranking if x["score"] >= 1.0][: args.top]  # per sobre de la mediana
        merged = list(dict.fromkeys(config.get("trusted_creators", []) + best))
        config["trusted_creators"] = merged
        (ROOT / "config/sources.json").write_text(json.dumps(config, indent=2, ensure_ascii=False) + "\n")
        print("Creadors de confiança:", ", ".join("@" + a for a in merged))


if __name__ == "__main__":
    main()
