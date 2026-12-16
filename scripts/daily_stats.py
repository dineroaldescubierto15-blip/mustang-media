#!/usr/bin/env python3
"""Repàs diari de les estadístiques d'Instagram i TikTok, sense Apify.

- Instagram: els últims posts de @mustangemotion amb l'API oficial (Business Discovery) a través de Make.
- TikTok: els últims vídeos de @mustangemotion amb yt-dlp.
Cada post es relaciona amb el que s'havia publicat (autor, origen, estil de descripció, hora) i es compara
per grups per veure què funciona. Desa analysis/daily-stats.json i analysis/stats-history.json i envia
un resum a Telegram."""
import datetime as dt
import json
import os
import statistics
import subprocess
from pathlib import Path

import requests

from fetch_hashtags import fetch_make_creators
from common import CANDIDATES_DIR, Telegram, chat_id, load_json

ROOT = Path(__file__).resolve().parent.parent
UTC = dt.timezone.utc
NOW = dt.datetime.now(UTC)


def published_index() -> dict:
    """Autor → dades del que vam publicar (origen, estil, hora)."""
    by_code = {}
    for f in sorted(CANDIDATES_DIR.glob("*.json")):
        for c in load_json(f, {"candidates": []})["candidates"]:
            by_code[c.get("shortCode")] = c
    out = []
    for h in load_json(ROOT / "data" / "history.json", {"published": []})["published"]:
        c = by_code.get(h["shortCode"], {})
        src = c.get("source") or "instagram"
        out.append({"author": h["author"].lower(), "published_at": h["published_at"], "style": h.get("caption_style"),
                    "source": {"banc": "banc", "tiktok": "tiktok"}.get(src, "instagram"),
                    "tiktok": bool(c.get("tiktok_post_id")), "code": h["shortCode"]})
    return out


def match(text: str, ts: dt.datetime, pubs: list) -> dict:
    """El post publicat que correspon a un vídeo: l'autor citat a la descripció, el més proper en el temps."""
    text = (text or "").lower()
    best = None
    for p in pubs:
        if p["author"] and p["author"] in text:
            d = abs((dt.datetime.fromisoformat(p["published_at"]) - ts).total_seconds())
            if best is None or d < best[0]:
                best = (d, p)
    return best[1] if best else {}


def parse_ts(s: str) -> dt.datetime:
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00").replace("+0000", "+00:00"))


def slot(ts: dt.datetime) -> str:
    h = (ts.hour - 5) % 24  # hora de Nova York aprox. (el públic és dels EUA)
    return "matí ET" if h < 12 else "tarda ET" if h < 18 else "vespre/nit ET"


def instagram(pubs) -> list:
    hook = os.environ.get("MAKE_WEBHOOK_URL")
    if not hook:
        return []
    rows = fetch_make_creators(hook, ["mustangemotion"], 60, need_media=False)
    out = []
    for r in rows:
        ts = parse_ts(r["timestamp"])
        m = match(r["caption"], ts, pubs)
        out.append({"id": r["shortCode"], "date": ts.isoformat(), "views": r["videoPlayCount"] or 0,
                    "likes": r["likesCount"] or 0, "comments": r["commentsCount"] or 0, "author": m.get("author"),
                    "source": m.get("source", "manual"), "style": m.get("style"), "slot": slot(ts)})
    return out


def tiktok(pubs) -> tuple[list, dict]:
    r = subprocess.run(["yt-dlp", "--flat-playlist", "-I", "1:150", "--dump-json", "https://www.tiktok.com/@mustangemotion"],
                       capture_output=True, text=True, timeout=300)
    out, acct = [], {}
    for line in r.stdout.splitlines():
        try:
            it = json.loads(line)
        except ValueError:
            continue
        if not it.get("timestamp"):
            continue
        acct["followers"] = it.get("channel_follower_count") or acct.get("followers")
        ts = dt.datetime.fromtimestamp(it["timestamp"], UTC)
        m = match(" ".join(filter(None, [it.get("title"), it.get("description")])), ts, pubs)
        out.append({"id": it["id"], "date": ts.isoformat(), "views": it.get("view_count") or 0,
                    "likes": it.get("like_count") or 0, "comments": it.get("comment_count") or 0,
                    "shares": it.get("repost_count") or 0, "author": m.get("author"), "style": m.get("style"),
                    "slot": slot(ts)})
    if not out:
        print("TikTok:", (r.stderr.strip().splitlines() or ["?"])[-1][:200])
    elif not acct.get("followers"):  # el llistat no porta els seguidors: es llegeixen del vídeo més recent
        latest = max(out, key=lambda p: p["date"])["id"]
        v = subprocess.run(["yt-dlp", "--skip-download", "--dump-json",
                            f"https://www.tiktok.com/@mustangemotion/video/{latest}"],
                           capture_output=True, text=True, timeout=120)
        try:
            acct["followers"] = json.loads(v.stdout).get("channel_follower_count")
        except ValueError:
            pass
    return out, acct


def med(xs):
    return int(statistics.median(xs)) if xs else 0


def window(posts, a, b):
    return [p for p in posts if a <= (NOW - dt.datetime.fromisoformat(p["date"])).days < b]


def groups(posts, key):
    g = {}
    for p in posts:
        if p.get(key):
            g.setdefault(p[key], []).append(p["views"])
    return {k: (med(v), len(v)) for k, v in sorted(g.items(), key=lambda kv: -med(kv[1])) if len(v) >= 2}


def summary(name, posts, ref_days=14):
    recent = [p for p in posts if (NOW - dt.datetime.fromisoformat(p["date"])).total_seconds() > 36 * 3600]  # posts ja madurs
    last, prev = window(recent, 0, 7), window(recent, 7, 14)
    pool = window(recent, 0, ref_days)
    lines = [f"<b>{name}</b>",
             f"Mediana de visualitzacions: {med([p['views'] for p in last])} (7 dies) vs {med([p['views'] for p in prev])} (7 dies abans) · "
             f"likes {med([p['likes'] for p in last])} vs {med([p['likes'] for p in prev])}"]
    top = sorted(pool, key=lambda p: -p["views"])
    if top:
        lines.append("🔝 " + " · ".join(f"@{p['author'] or '?'} {p['views']}" for p in top[:3]))
        lines.append("🔻 " + " · ".join(f"@{p['author'] or '?'} {p['views']}" for p in top[-3:]))
    for key, label in (("source", "Per origen"), ("style", "Per estil de descripció"), ("slot", "Per franja")):
        g = groups(pool, key)
        if len(g) >= 2:
            lines.append(f"{label}: " + " · ".join(f"{k} {v[0]} ({v[1]})" for k, v in g.items()))
    return lines, pool


def conclusions(ig_pool, tt_pool) -> list:
    out = []
    for name, pool in (("Instagram", ig_pool), ("TikTok", tt_pool)):
        for key, label in (("source", "origen"), ("style", "estil"), ("slot", "franja")):
            g = groups(pool, key)
            if len(g) >= 2:
                (best, (bv, bn)), (worst, (wv, wn)) = list(g.items())[0], list(g.items())[-1]
                if wv and bv >= 1.5 * wv and bn >= 3:
                    out.append(f"{name}: per {label}, «{best}» fa {bv / wv:.1f}× més visualitzacions que «{worst}» "
                               f"({bn} i {wn} posts).")
    return out or ["Encara no hi ha prou diferències clares (calen més posts per grup)."]


def main() -> None:
    pubs = published_index()
    ig = instagram(pubs)
    tt, acct = tiktok(pubs)
    hist_f = ROOT / "analysis" / "stats-history.json"
    hist = load_json(hist_f, [])
    snap = {"date": NOW.strftime("%Y-%m-%d"), "tiktok_followers": acct.get("followers"),
            "ig_views_7d": med([p["views"] for p in window(ig, 0, 7)]), "tt_views_7d": med([p["views"] for p in window(tt, 0, 7)])}
    hist = [h for h in hist if h["date"] != snap["date"]] + [snap]
    hist_f.write_text(json.dumps(hist, indent=1) + "\n")
    (ROOT / "analysis" / "daily-stats.json").write_text(json.dumps({"date": snap["date"], "instagram": ig, "tiktok": tt},
                                                                  indent=1, ensure_ascii=False) + "\n")
    ig_lines, ig_pool = summary(f"📸 Instagram ({len(ig)} posts)", ig)
    tt_lines, tt_pool = summary(f"🎵 TikTok ({len(tt)} vídeos · {acct.get('followers', '?')} seguidors)", tt)
    prev = [h for h in hist if h["date"] < snap["date"] and h.get("tiktok_followers")]
    if prev and snap["tiktok_followers"]:
        tt_lines.append(f"Seguidors: {snap['tiktok_followers'] - prev[-1]['tiktok_followers']:+d} des del {prev[-1]['date']}")
    text = "\n".join([f"📊 <b>Repàs diari {snap['date']}</b>", "", *ig_lines, "", *tt_lines, "", "<b>Conclusions</b>",
                      *("• " + c for c in conclusions(ig_pool, tt_pool))])
    print(text)
    if os.environ.get("TELEGRAM_BOT_TOKEN") and chat_id():
        Telegram(os.environ["TELEGRAM_BOT_TOKEN"]).call("sendMessage", chat_id=chat_id(), text=text[:4000],
                                                         parse_mode="HTML", disable_notification=True)


if __name__ == "__main__":
    main()
