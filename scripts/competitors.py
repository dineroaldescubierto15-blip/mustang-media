#!/usr/bin/env python3
"""Anàlisi de pàgines de Mustang a Instagram (API oficial, Business Discovery a través de Make).

Per a cada pàgina: els seus últims posts (tipus, data, likes, comentaris, visualitzacions, descripció).
Desa analysis/competitors/raw.json i summary.json, i descarrega fotogrames dels reels més vistos per veure com editen."""
import datetime as dt
import json
import os
import re
import statistics
import subprocess
import sys
from pathlib import Path
from urllib.parse import unquote

import requests

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "analysis" / "competitors"
NOW = dt.datetime.now(dt.timezone.utc)


def fetch(hook, users, limit):
    r = requests.post(hook, json={"action": "creators", "creators": [{"u": u} for u in users], "limit": limit}, timeout=600)
    r.raise_for_status()
    rows = []
    for line in r.text.splitlines():
        f = line.split("|")
        if len(f) != 11 or not f[1]:
            continue
        user, _id, ts, product, mtype, likes, comments, views, link, media, cap = f
        num = lambda x: int(x) if x.strip().isdigit() else None
        rows.append({"user": user, "id": _id, "ts": ts.replace("+0000", "+00:00"), "product": product, "type": mtype,
                     "likes": num(likes), "comments": num(comments), "views": num(views),
                     "url": unquote(link), "caption": unquote(cap)})
    return rows


def med(xs):
    xs = [x for x in xs if x is not None]
    return int(statistics.median(xs)) if xs else None


def summarize(user, posts):
    posts.sort(key=lambda p: p["ts"], reverse=True)
    ages = [(NOW - dt.datetime.fromisoformat(p["ts"])).total_seconds() / 86400 for p in posts]
    span = (ages[-1] - ages[0]) if len(ages) > 1 else 0
    reels = [p for p in posts if p["product"] == "REELS"]
    recent = [p for p, a in zip(posts, ages) if 2 <= a <= 30]
    older = [p for p, a in zip(posts, ages) if a > 30]
    caps = [p["caption"] for p in posts]
    has = lambda rx: round(100 * sum(bool(re.search(rx, c, re.I)) for c in caps) / max(len(caps), 1))
    return {
        "user": user, "n": len(posts), "posts_per_day": round(len(posts) / span, 2) if span else None,
        "last_post_days": round(ages[0], 1) if ages else None,
        "pct_reels": round(100 * len(reels) / max(len(posts), 1)),
        "pct_carousel": round(100 * sum(p["type"] == "CAROUSEL_ALBUM" for p in posts) / max(len(posts), 1)),
        "pct_image": round(100 * sum(p["type"] == "IMAGE" for p in posts) / max(len(posts), 1)),
        "views_med_recent": med(p["views"] for p in recent if p["product"] == "REELS"),
        "views_med_older": med(p["views"] for p in older if p["product"] == "REELS"),
        "likes_med_recent": med(p["likes"] for p in recent), "likes_med_older": med(p["likes"] for p in older),
        "comments_med_recent": med(p["comments"] for p in recent),
        "views_max": max([p["views"] or 0 for p in reels] or [0]),
        "caption_len_med": med(len(c) for c in caps),
        "hashtags_med": med(c.count("#") for c in caps),
        "pct_question": has(r"\?"), "pct_tag_friend": has(r"tag|send this|share"),
        "pct_credit": has(r"🎥|📸|credit|via @|by @|owner|@\w"), "pct_dm_removal": has(r"dm|removal|remove"),
        "pct_follow_cta": has(r"follow"), "pct_giveaway": has(r"giveaway|win|merch|shop|link in bio|discount|code"),
    }


def frames(url, dest):
    """Descarrega el reel amb yt-dlp i en fa una tira de 5 fotogrames."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".mp4")
    r = subprocess.run(["yt-dlp", "-q", "-f", "best[ext=mp4]/best", "-o", str(tmp), url], capture_output=True, text=True, timeout=300)
    if r.returncode or not tmp.exists():
        print("   no s'ha pogut descarregar", url, r.stderr.strip()[-150:])
        return None
    d = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(tmp)],
                             capture_output=True, text=True).stdout or 0)
    ins = []
    for i, t in enumerate([0.3, 1.5, d * 0.35, d * 0.65, max(d - 1, 0)]):
        f = dest.parent / f"_{dest.stem}_{i}.jpg"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{t:.2f}", "-i", str(tmp), "-frames:v", "1",
                        "-vf", "scale=-2:480", str(f)])
        if f.exists():
            ins.append(f)
    if ins:
        cmd = ["ffmpeg", "-v", "error", "-y"]
        for f in ins:
            cmd += ["-i", str(f)]
        cmd += ["-filter_complex", "".join(f"[{i}]scale=270:480:force_original_aspect_ratio=decrease,pad=270:480:(ow-iw)/2:(oh-ih)/2[v{i}];" for i in range(len(ins)))
                + "".join(f"[v{i}]" for i in range(len(ins))) + f"hstack={len(ins)}", str(dest)]
        subprocess.run(cmd)
    for f in ins:
        f.unlink()
    tmp.unlink()
    return {"duration": round(d, 1)}


def main():
    hook = os.environ["MAKE_WEBHOOK_URL"]
    pages = json.loads((ROOT / "config" / "competitors.json").read_text())
    if os.environ.get("PAGES"):  # llista ad hoc (descoberta): "grup:usuari1,usuari2"
        g, us = os.environ["PAGES"].split(":", 1)
        pages = {g: [u.strip() for u in us.split(",") if u.strip()]}
    users = [u for g in pages.values() for u in g]
    rows = []
    for i in range(0, len(users), 8):
        batch = users[i:i + 8]
        try:
            got = fetch(hook, batch, int(os.environ.get("LIMIT", "60")))
        except requests.RequestException as e:
            print("error a Make:", batch, e)
            continue
        print(f"{batch}: {len(got)} posts")
        rows += got
    OUT.mkdir(parents=True, exist_ok=True)
    tag = os.environ.get("TAG", "")
    (OUT / f"raw{tag}.json").write_text(json.dumps(rows, ensure_ascii=False, indent=0))
    by = {}
    for r in rows:
        by.setdefault(r["user"], []).append(r)
    summary = []
    for g, us in pages.items():
        for u in us:
            if u in by:
                s = summarize(u, by[u])
                s["group"] = g
                summary.append(s)
            else:
                summary.append({"user": u, "group": g, "n": 0, "note": "no és compte d'empresa/creador o no existeix"})
    # reels més vistos dels darrers 45 dies de cada pàgina: fotogrames per veure com editen
    for s in summary:
        reels = [r for r in by.get(s["user"], []) if r["product"] == "REELS" and r["views"]
                 and (NOW - dt.datetime.fromisoformat(r["ts"])).days <= 45]
        reels.sort(key=lambda r: -r["views"])
        s["top"] = []
        for r in reels[:2]:
            info = frames(r["url"], OUT / "frames" / f"{s['user']}_{r['id']}.jpg") if os.environ.get("FRAMES") == "1" else None
            s["top"].append({"url": r["url"], "views": r["views"], "likes": r["likes"], "comments": r["comments"],
                             "ts": r["ts"][:10], "caption": r["caption"][:600], **(info or {})})
    (OUT / f"summary{tag}.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1))
    for s in sorted(summary, key=lambda s: -(s.get("views_med_recent") or 0)):
        print(json.dumps({k: v for k, v in s.items() if k != "top"}, ensure_ascii=False))


if __name__ == "__main__":
    main()
