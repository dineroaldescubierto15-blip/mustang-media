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


def fetch_tiktok_creators(tt: dict) -> list[dict]:
    """Últims vídeos de cada creador de TikTok de la llista, amb yt-dlp (estadístiques incloses, sense Apify)."""
    import subprocess
    out = []
    for user in tt["creators"]:
        r = subprocess.run(["yt-dlp", "--flat-playlist", "-I", f"1:{int(tt.get('videos_per_creator', 8))}",
                            "--dump-json", f"https://www.tiktok.com/@{user}"],
                           capture_output=True, text=True, timeout=180)
        n = 0
        for line in r.stdout.splitlines():
            try:
                it = json.loads(line)
            except ValueError:
                continue
            if not it.get("id") or not it.get("timestamp"):
                continue
            n += 1
            text = " ".join(filter(None, [it.get("title"), it.get("description")]))
            out.append({
                "shortCode": f"tt{it['id']}", "ownerUsername": user,
                "timestamp": dt.datetime.fromtimestamp(it["timestamp"], dt.timezone.utc).isoformat(),
                "caption": text, "hashtags": [], "videoUrl": None, "videoDuration": it.get("duration"),
                "likesCount": it.get("like_count"), "commentsCount": it.get("comment_count"),
                "videoPlayCount": it.get("view_count"), "url": f"https://www.tiktok.com/@{user}/video/{it['id']}",
                "_source": "tiktok", "_download": "ytdlp", "_tt_creator": True,
            })
        if not n:
            print(f"    @{user}: cap vídeo ({(r.stderr.strip().splitlines() or ['?'])[-1][:120]})")
    return out


def fetch_tiktok(token: str, tt: dict) -> list[dict]:
    """Vídeos de hashtags de TikTok amb l'actor clockworks~tiktok-scraper.

    Amb shouldDownloadVideos l'actor desa el vídeo sense la marca d'aigua de TikTok (mediaUrls),
    que és el que es descarrega: Instagram enfonsa els vídeos amb la marca d'aigua d'una altra xarxa."""
    r = requests.post("https://api.apify.com/v2/acts/clockworks~tiktok-scraper/run-sync-get-dataset-items",
                      params={"token": token}, timeout=900,
                      json={"hashtags": tt["hashtags"], "resultsPerPage": int(tt.get("per_hashtag", 15)),
                            "shouldDownloadVideos": False, "shouldDownloadCovers": False,
                            "shouldDownloadSubtitles": False, "shouldDownloadSlideshowImages": False})
    r.raise_for_status()
    out = []
    for it in r.json():
        author = (it.get("authorMeta") or {}).get("name")
        if not author or not it.get("id") or not it.get("webVideoUrl"):
            continue
        out.append({
            "shortCode": f"tt{it['id']}", "ownerUsername": author, "timestamp": it.get("createTimeISO"),
            "caption": it.get("text") or "", "hashtags": [h.get("name") for h in it.get("hashtags") or [] if h.get("name")],
            "videoUrl": None, "_download": "ytdlp", "videoDuration": (it.get("videoMeta") or {}).get("duration"),
            "likesCount": it.get("diggCount"), "commentsCount": it.get("commentCount"),
            "videoPlayCount": it.get("playCount"), "url": it.get("webVideoUrl"),
            "musicInfo": {"uses_original_audio": (it.get("musicMeta") or {}).get("musicOriginal")},
            "_source": "tiktok",
        })
    return out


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
    apify_ok = True
    for results_type in types:
        try:
            batch = run_actor(token, tags, results_type, limit)
        except requests.RequestException as e:
            print(f"  {results_type}: error d'Apify ({e}); es continua amb yt-dlp")
            apify_ok = False
            break
        print(f"  {results_type}: {len(batch)} resultats")
        items.extend(batch)

    creators = config.get("trusted_creators", []) if apify_ok else []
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

    tt = config.get("tiktok_source", {})
    if tt.get("enabled") and tt.get("creators"):  # creadors de TikTok amb yt-dlp: gratis, sense Apify
        batch = fetch_tiktok_creators(tt)
        print(f"  creadors de TikTok amb yt-dlp ({len(tt['creators'])}): {len(batch)} vídeos")
        items.extend(batch)
    if not items:
        sys.exit("No s'ha pogut descarregar res (ni Apify ni yt-dlp)")
    if tt.get("enabled") and apify_ok:  # vídeos de TikTok per a Instagram (prova): es normalitzen al format d'Instagram
        try:
            batch = fetch_tiktok(token, tt)
            print(f"  TikTok (#{', #'.join(tt['hashtags'])}): {len(batch)} vídeos")
            items.extend(batch)
        except requests.RequestException as e:
            print(f"  TikTok: error ({e}); es continua sense")

    Path(args.output).parent.mkdir(parents=True, exist_ok=True)
    Path(args.output).write_text(json.dumps(items, indent=1, default=str))
    print(f"Desat a {args.output}")


if __name__ == "__main__":
    main()
