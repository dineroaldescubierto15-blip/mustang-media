#!/usr/bin/env python3
"""Converteix un carrusel de notícies (carousels/<slug>.json) en candidat per aprovar a Telegram.

Renderitza les diapositives a media/carousels/<slug>/NN.jpg (Instagram les baixa de GitHub en publicar)
i afegeix el candidat (media_type CAROUSEL, original) al fitxer de candidats del dia.
Si el carrusel ja és candidat, no fa res (excepte amb --force, que el torna a renderitzar i el deixa pendent).
"""
import argparse
import json
from pathlib import Path

from common import CANDIDATES_DIR, ROOT, load_json, now_utc, save_json
import news_carousel


def existing(code):
    for f in CANDIDATES_DIR.glob("*.json"):
        data = load_json(f, {"candidates": []})
        for c in data["candidates"]:
            if c["shortCode"] == code:
                return f, data, c
    return None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("spec", nargs="+")
    ap.add_argument("--day", default=now_utc().date().isoformat())
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()

    out = CANDIDATES_DIR / f"{args.day}.json"
    for spec_path in args.spec:
        spec_path = Path(spec_path)
        spec = json.loads(spec_path.read_text())
        code = f"car-{spec['slug']}"
        found = existing(code)
        if found and not args.force:
            print(f"{code}: ja és candidat ({found[2].get('status')}); no es toca")
            continue
        missing = [k for k in ("caption", "slides") if not spec.get(k)]
        if missing:
            raise SystemExit(f"{spec_path}: falta {', '.join(missing)}")
        if not 2 <= len(spec["slides"]) <= 10:
            raise SystemExit(f"{spec_path}: un carrusel d'Instagram ha de tenir entre 2 i 10 diapositives")
        folder = ROOT / "media" / "carousels" / spec["slug"]
        for old in folder.glob("*.jpg"):
            old.unlink()
        paths = [str(p.relative_to(ROOT)) for p in news_carousel.build(spec_path, folder)]
        cover = spec["slides"][0]
        cand = {
            "shortCode": code, "author": "mustangemotion", "original": True,
            "original_url": spec.get("source_url", ""), "media_type": "CAROUSEL",
            "media_path": paths[0], "media_paths": paths,
            "likes": 0, "comments": 0, "age_hours": 0,
            "original_caption": (cover.get("title") or "").replace("**", ""),
            "caption": spec["caption"], "first_comment": spec.get("first_comment"),
            "sources": [s for s in (spec["slides"][-1].get("sources") or [spec.get("source")]) if s],
            "status": "pending", "source": "carousel", "spec": str(spec_path),
        }
        if found:
            f, data, c = found
            keep = {k: c[k] for k in ("message_id", "caption_message_id", "album_message_ids") if k in c}
            c.clear()
            c.update(cand)  # es tornarà a enviar a Telegram amb les imatges noves
            save_json(f, data)
            print(f"{code}: re-renderitzat i pendent de nou (abans: {keep})")
            continue
        data = load_json(out, {"generated_at": now_utc().isoformat(), "candidates": []})
        data["candidates"].append(cand)
        save_json(out, data)
        print(f"{code}: {len(paths)} diapositives → {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
