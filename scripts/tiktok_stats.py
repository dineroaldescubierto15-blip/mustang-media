#!/usr/bin/env python3
"""Estadístiques públiques del compte de TikTok (Zernio per saber l'usuari + Apify per als números).

Desa analysis/tiktok-stats.json amb cada vídeo (data, visualitzacions, likes, comentaris, compartits, desats)."""
import json
import os
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
CONFIG = json.loads((ROOT / "config" / "sources.json").read_text())
ZAPI = "https://zernio.com/api/v1"


def zernio(path: str):
    r = requests.get(ZAPI + path, headers={"Authorization": f"Bearer {os.environ['ZERNIO_API_KEY']}"}, timeout=60)
    return r.status_code, (r.json() if "json" in r.headers.get("content-type", "") else r.text[:300])


def username() -> str:
    code, data = zernio("/accounts")
    accounts = data.get("accounts", data) if isinstance(data, dict) else data
    for a in accounts if isinstance(accounts, list) else []:
        if a.get("_id") == CONFIG["tiktok"]["account_id"] or a.get("id") == CONFIG["tiktok"]["account_id"]:
            return a.get("username") or a.get("handle") or a.get("name")
    raise SystemExit(f"No trobo el compte a Zernio ({code})")


def main() -> None:
    user = username().lstrip("@")
    print("Compte:", user)
    # analítiques de Zernio, si el pla les dona
    for p in ("/analytics?platform=tiktok", f"/accounts/{CONFIG['tiktok']['account_id']}/analytics"):
        code, data = zernio(p)
        print("Zernio", p, code, json.dumps(data)[:300])
    r = requests.post("https://api.apify.com/v2/acts/clockworks~tiktok-scraper/run-sync-get-dataset-items",
                      params={"token": os.environ["APIFY_TOKEN"]}, timeout=600,
                      json={"profiles": [user], "resultsPerPage": 60, "profileScrapeSections": ["videos"],
                            "shouldDownloadVideos": False, "shouldDownloadCovers": False})
    r.raise_for_status()
    items = r.json()
    videos, followers = [], None
    for it in items:
        a = it.get("authorMeta") or {}
        followers = a.get("fans", followers)
        videos.append({"id": it.get("id"), "date": it.get("createTimeISO"), "views": it.get("playCount"),
                       "likes": it.get("diggCount"), "comments": it.get("commentCount"),
                       "shares": it.get("shareCount"), "saves": it.get("collectCount"),
                       "duration": (it.get("videoMeta") or {}).get("duration"),
                       "text": (it.get("text") or "")[:120], "url": it.get("webVideoUrl")})
    videos.sort(key=lambda v: v["date"] or "")
    out = {"user": user, "followers": followers, "videos": videos}
    (ROOT / "analysis" / "tiktok-stats.json").write_text(json.dumps(out, indent=1, ensure_ascii=False))
    hist_path = ROOT / "analysis" / "tiktok-history.json"  # evolució diària (seguidors i totals)
    hist = json.loads(hist_path.read_text()) if hist_path.exists() else []
    from datetime import datetime, timezone
    hist.append({"date": datetime.now(timezone.utc).isoformat()[:16], "followers": followers,
                 "videos": len(videos), "views": sum(v["views"] or 0 for v in videos),
                 "likes": sum(v["likes"] or 0 for v in videos)})
    hist_path.write_text(json.dumps(hist, indent=1))
    print("Seguidors:", followers)
    for v in videos:
        print(v["date"], v["views"], v["likes"], v["comments"], v["shares"], v["saves"], v["duration"], v["text"][:60])


if __name__ == "__main__":
    main()
