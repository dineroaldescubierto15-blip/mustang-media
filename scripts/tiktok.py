#!/usr/bin/env python3
"""Versió TikTok dels reels aprovats i publicació a TikTok a través de Zernio (pla gratuït, API oficial auditada).

Cada reel aprovat per Telegram es publica a Instagram i, si `tiktok.enabled` és cert a config/sources.json,
també a TikTok, amb canvis perquè no sigui una còpia exacta:
  · un ganxo escrit als 3 primers segons (patrons de l'estudi de reels virals),
  · el crèdit de l'autor escrit al vídeo durant tot el clip,
  · cap dels dos textos es posa a sobre d'un text que ja porti el vídeo (OCR amb tesseract): es busca un
    lloc lliure i, si no n'hi ha, aquell text no es posa,
  · una descripció pròpia per a TikTok (paraules clau per a la cerca + 4-5 hashtags).

Secrets: ZERNIO_API_KEY (GitHub). Config: tiktok.account_id (l'ID del compte de TikTok dins de Zernio).
Ús manual:
  python scripts/tiktok.py accounts                     # llista els comptes connectats a Zernio
  python scripts/tiktok.py preview --video X --author Y # genera la versió TikTok d'un vídeo
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
API = "https://zernio.com/api/v1"
WHITE, BLACK = (255, 255, 255), (0, 0, 0)


def ensure_deps() -> None:
    """Als workflows de publicació no hi ha ffmpeg ni Pillow: s'instal·len només quan cal."""
    if not shutil.which("ffmpeg") or not shutil.which("tesseract"):  # tesseract: detectar text del vídeo
        subprocess.run("sudo apt-get update -qq && sudo apt-get install -y -qq ffmpeg tesseract-ocr",
                       shell=True, check=True)
    try:
        import PIL  # noqa: F401
    except ImportError:
        subprocess.run([sys.executable, "-m", "pip", "install", "-q", "pillow"], check=True)


# ---------------------------------------------------------------- textos

def _text(c: dict) -> str:
    return (c.get("original_caption") or "").lower()


def hook(c: dict) -> str:
    """Ganxo curt per als primers segons, triat pel tema del vídeo (estudi de reels virals)."""
    import caption
    car, _ = caption.detect({"caption": c.get("original_caption"), "hashtags": []})
    t = _text(c)
    seed = int(hashlib.md5(c.get("shortCode", "").encode()).hexdigest(), 16)
    if re.search(r"19[6-7]\d|\b6[4-9]\b|fastback|eleanor|classic|vintage|restor|barn find", t):
        options = ["They don't make them like this anymore", "Name a better classic", f"Pure {car} history"]
    elif re.search(r"night|lights|glow|dark", t):
        options = [f"{car} hits different at night", "Night drives only", "Built for the night"]
    elif re.search(r"exhaust|sound|loud|cold start|rev|supercharg|whine|straight pipe", t):
        options = ["Turn your sound ON", "This sounds CRAZY", "Listen to this"]
    elif re.search(r"pov|drive|driving|manual|shift", t):
        options = [f"POV: you finally got the {car}", "This is why we drive manual", "Sunday drive"]
    else:
        options = [f"Your daily dose of {car}", f"This {car} is different", "Built different"]
    return options[seed % len(options)]


def tiktok_caption(c: dict) -> str:
    import caption
    from end_card import question_from_caption
    car, specific = caption.detect({"caption": c.get("original_caption"), "hashtags": []})
    q = (c.get("end_card") or question_from_caption(c.get("caption", ""))).replace(" ", " ")
    tags = list(dict.fromkeys(["fordmustang", "mustang"] + specific[:1] + ["carsoftiktok", "musclecar"]))[:5]
    credit = c["author"]
    return (f"{q} 👇\n\nFord {car if car != 'Mustang' else 'Mustang'} 🐎\n"
            f"🎥 @{credit} on Instagram\n\n" + " ".join("#" + t for t in tags))


# ---------------------------------------------------------------- vídeo

def _layout(text: str, w: int, size_ratio: float):
    """Línies, font i caixa (amplada, alçada) d'un text centrat."""
    from PIL import Image, ImageDraw, ImageFont
    from end_card import FONTS, _wrap
    d = ImageDraw.Draw(Image.new("RGBA", (w, 10)))
    size = int(w * size_ratio)
    font = ImageFont.truetype(str(FONTS / "Inter-Bold.otf"), size)
    lines = _wrap(d, text, font, int(w * 0.86))
    width = max(d.textlength(line, font=font) for line in lines)
    return lines, font, size, (int(width), int(size * 1.25 * len(lines)))


def text_boxes(src: Path, start: float, end: float, w: int, h: int, step: float = 1.5) -> list[tuple]:
    """Caixes (x0, y0, x1, y1) del text que ja porta el vídeo entre `start` i `end` (OCR amb tesseract).

    Serveix perquè el ganxo i el crèdit no quedin a sobre d'un text del vídeo original."""
    if not shutil.which("tesseract"):
        return []
    frames, t = [], start + 0.3
    with tempfile.TemporaryDirectory() as tmp:
        while t < end:
            img = Path(tmp) / "f.png"
            r = subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{t:.2f}", "-i", str(src), "-frames:v", "1",
                                "-vf", f"scale={w}:{h}", str(img)], capture_output=True)
            t += step
            if r.returncode or not img.exists():
                continue
            tsv = subprocess.run(["tesseract", str(img), "stdout", "--psm", "11", "tsv"],
                                 capture_output=True, text=True).stdout
            found = []
            for row in tsv.splitlines()[1:]:
                c = row.split("\t")
                if len(c) < 12:
                    continue
                word = re.sub(r"[^A-Za-z0-9@]", "", c[11])
                # paraules de 3+ caràcters i amb confiança alta: les textures del cotxe donen soroll de 2 lletres
                if len(word) >= 3 and float(c[10]) >= 75:
                    x, y, bw, bh = map(int, c[6:10])
                    if bh < h * 0.4:
                        found.append((x, y, x + bw, y + bh))
            frames.append(found)

    def near(a, b):
        m = h * 0.02
        return a[0] - m < b[2] and a[2] + m > b[0] and a[1] - m < b[3] and a[3] + m > b[1]
    # un text de veritat es manté uns quants fotogrames al mateix lloc; el soroll de l'OCR, no
    if len(frames) == 1:
        return frames[0]
    return [b for i, f in enumerate(frames) for b in f
            if any(near(b, o) for j, g in enumerate(frames) if j != i for o in g)]


def free_y(boxes: list[tuple], box: tuple, w: int, h: int, options: list[float]) -> int | None:
    """Primera posició vertical (de `options`) on el text centrat no toca cap caixa de text existent."""
    bw, bh = box
    x0, x1 = (w - bw) / 2 - w * 0.03, (w + bw) / 2 + w * 0.03
    pad = int(h * 0.015)
    for r in options:
        y0, y1 = int(h * r) - pad, int(h * r) + bh + pad
        if y1 > h * 0.8:  # a sota hi ha la descripció i els botons de TikTok
            continue
        if not any(b[0] < x1 and b[2] > x0 and b[1] < y1 and b[3] > y0 for b in boxes):
            return int(h * r)
    return None


def _overlay(text: str, w: int, h: int, out: Path, size_ratio: float, y_px: int, color=WHITE) -> None:
    from PIL import Image, ImageDraw
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    lines, font, size, _ = _layout(text, w, size_ratio)
    y = y_px
    stroke = max(2, size // 9)
    for line in lines:
        x = (w - d.textlength(line, font=font)) / 2
        d.text((x, y), line, font=font, fill=color, stroke_width=stroke, stroke_fill=BLACK)
        y += int(size * 1.25)
    img.save(out)


def make_version(src: Path, dst: Path, hook_text: str, author: str, question: str, trim_end: float = 0) -> bool:
    """Crea la versió TikTok: ganxo (0-3,5 s) + crèdit, sense pantalla final.

    `trim_end`: segons a treure del final (la pantalla final que ja porta la versió d'Instagram)."""
    from end_card import _probe
    try:
        w, h, fps, _ = _probe(src)
        dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                                    str(src)], capture_output=True, text=True, check=True).stdout)
        with tempfile.TemporaryDirectory() as tmp:
            hk, cr, out = Path(tmp) / "hook.png", Path(tmp) / "credit.png", Path(tmp) / "out.mp4"
            end = max(dur - trim_end, 1)
            # els textos nous no poden quedar a sobre del text que ja porta el vídeo
            early = text_boxes(src, 0, min(3.6, end), w, h, step=0.8)
            later = text_boxes(src, 3.6, end, w, h)
            hook_box = _layout(hook_text, w, 0.072)[3]
            own_hook = sum(b[3] < h * 0.6 for b in early) >= 4  # el vídeo ja porta el seu text (meme, frase)
            hook_y = None if own_hook else free_y(early, hook_box, w, h, [0.17, 0.24, 0.32, 0.12, 0.40, 0.62, 0.70])
            credit_text = f"video: @{author}"
            credit_box = _layout(credit_text, w, 0.032)[3]
            taken = early + later
            if hook_y is not None:
                taken.append(((w - hook_box[0]) // 2, hook_y, (w + hook_box[0]) // 2, hook_y + hook_box[1]))
            credit_y = free_y(taken, credit_box, w, h, [0.115, 0.09, 0.74, 0.30, 0.55])
            print(f"  Text del vídeo: {len(early)}+{len(later)} paraules · ganxo a "
                  f"{'no (el vídeo ja té el seu text)' if own_hook else 'no (no hi ha lloc lliure)' if hook_y is None else f'{hook_y / h:.2f}'} · crèdit a "
                  f"{'no (va a la descripció)' if credit_y is None else f'{credit_y / h:.2f}'}")
            from PIL import Image
            if hook_y is None:
                Image.new("RGBA", (w, h), (0, 0, 0, 0)).save(hk)
            else:
                _overlay(hook_text, w, h, hk, 0.072, hook_y)
            if credit_y is None:
                Image.new("RGBA", (w, h), (0, 0, 0, 0)).save(cr)
            else:
                _overlay(credit_text, w, h, cr, 0.032, credit_y, color=(235, 235, 235))
            fc = (f"[0:v]scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1[b];"
                  "[1:v]format=rgba,fade=out:st=3.2:d=0.4:alpha=1[hk];"
                  "[b][hk]overlay=0:0:enable='lte(t,3.6)'[v1];[v1][2:v]overlay=0:0,format=yuv420p[v]")
            cmd = ["ffmpeg", "-y", "-v", "error", "-t", f"{max(dur - trim_end, 1):.3f}", "-i", str(src),
                   "-loop", "1", "-t", "4", "-i", str(hk),
                   "-loop", "1", "-i", str(cr), "-filter_complex", fc, "-map", "[v]", "-map", "0:a?",
                   "-shortest", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-c:a", "aac", "-b:a", "128k",
                   "-movflags", "+faststart", str(out)]
            subprocess.run(cmd, check=True, capture_output=True, text=True)
            # sense pantalla negra final: a TikTok trenca el bucle i la retenció (anàlisi del 10/12/2026)
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(out), str(dst))
        return True
    except (subprocess.CalledProcessError, OSError, ValueError, KeyError, StopIteration) as e:
        print(f"  ⚠️ No s'ha pogut fer la versió TikTok: {str(getattr(e, 'stderr', '') or e)[-300:]}")
        return False


# ---------------------------------------------------------------- Zernio

def _api(method: str, path: str, **kw):
    import requests
    key = os.environ.get("ZERNIO_API_KEY")
    if not key:
        raise RuntimeError("Falta el secret ZERNIO_API_KEY")
    r = requests.request(method, API + path, headers={"Authorization": f"Bearer {key}"}, timeout=120, **kw)
    if r.status_code >= 400:
        raise RuntimeError(f"Zernio {path}: {r.status_code} {r.text[:300]}")
    return r.json()


def upload(path: Path) -> str:
    import requests
    pre = _api("POST", "/media/presign", json={"filename": path.name, "contentType": "video/mp4",
                                               "size": path.stat().st_size})
    with path.open("rb") as fh:
        r = requests.put(pre["uploadUrl"], data=fh, headers={"Content-Type": "video/mp4"}, timeout=600)
    r.raise_for_status()
    return pre["publicUrl"]


def publish_candidate(c: dict, config: dict) -> str:
    """Fa la versió TikTok del candidat i la publica. Retorna l'ID del post de Zernio."""
    tk = config.get("tiktok", {})
    if not tk.get("account_id"):
        raise RuntimeError("Falta tiktok.account_id a config/sources.json")
    ensure_deps()
    from end_card import question_from_caption
    question = c.get("end_card") or question_from_caption(c.get("caption", ""))
    src = ROOT / c["media_path"]
    with tempfile.TemporaryDirectory() as tmp:
        dst = Path(tmp) / f"{c['shortCode']}_tiktok.mp4"
        # el vídeo d'Instagram ja porta la pantalla final: es treu abans de fer la versió TikTok
        from end_card import SECONDS
        trim = SECONDS if c.get("end_card") else 0
        if not make_version(src, dst, hook(c), c["author"], question, trim_end=trim):
            raise RuntimeError("no s'ha pogut generar el vídeo")
        url = upload(dst)
    body = {
        "content": tiktok_caption(c),
        "mediaItems": [{"type": "video", "url": url}],
        "platforms": [{"platform": "tiktok", "accountId": tk["account_id"]}],
        "tiktokSettings": {"privacy_level": "PUBLIC_TO_EVERYONE", "allow_comment": True, "allow_duet": False,
                           "allow_stitch": False, "content_preview_confirmed": True, "express_consent_given": True},
        "publishNow": True,
    }
    res = _api("POST", "/posts", json=body)
    return (res.get("post") or {}).get("_id", "")


def main() -> None:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("accounts")
    pv = sub.add_parser("preview")
    pv.add_argument("--video", required=True)
    pv.add_argument("--author", required=True)
    pv.add_argument("--caption", default="")
    pv.add_argument("--out", required=True)
    sub.add_parser("backfill")  # 3r vídeo del dia: un reel antic d'Instagram que mai ha sortit a TikTok
    pb = sub.add_parser("publish")  # publica a TikTok un reel ja publicat a Instagram (proves o recuperació)
    pb.add_argument("--code", required=True, help="shortCode del candidat")
    args = ap.parse_args()
    if args.cmd == "accounts":
        for a in _api("GET", "/accounts").get("accounts", []):
            print(a.get("platform"), a.get("_id"), a.get("username") or a.get("displayName") or "")
    elif args.cmd == "preview":
        from end_card import question_from_caption
        import caption
        c = {"shortCode": Path(args.video).stem, "author": args.author, "original_caption": args.caption}
        car, _ = caption.detect({"caption": args.caption, "hashtags": []})
        c["caption"] = caption.build({"shortCode": c["shortCode"], "ownerUsername": args.author, "caption": args.caption,
                                      "media_type": "REELS"}, "A", "mustangemotion")
        q = question_from_caption(c["caption"])
        c["end_card"] = q
        ok = make_version(Path(args.video), Path(args.out), hook(c), args.author, q)
        print(json.dumps({"ok": ok, "hook": hook(c), "question": q, "caption": tiktok_caption(c)}, ensure_ascii=False))
    elif args.cmd == "backfill":
        from datetime import datetime, timezone
        config = json.loads((ROOT / "config/sources.json").read_text())
        perf_path = ROOT / "analysis/own-performance.json"
        views = {}  # visualitzacions a Instagram per autor (el nostre post amb el seu vídeo)
        if perf_path.exists():
            for p in json.loads(perf_path.read_text()).get("posts", []):
                for a in p.get("authors", []):
                    views[a.lower()] = max(views.get(a.lower(), 0), p.get("views") or 0)
        pool = []
        for f in sorted((ROOT / "data/candidates").glob("*.json")):
            data = json.loads(f.read_text())
            for c in data.get("candidates", []):
                if (c.get("status") == "published" and c.get("media_type") == "REELS"
                        and c.get("source") != "tiktok" and not c.get("tiktok_post_id")
                        and not c.get("tiktok_error") and (ROOT / c.get("media_path", "-")).exists()):
                    pool.append((views.get(c["author"].lower(), 0), f, c["shortCode"]))
        if not pool:
            print("No queden reels antics per a TikTok")
            return
        pool.sort(key=lambda x: x[0], reverse=True)
        _, f, code = pool[0]
        data = json.loads(f.read_text())
        c = next(x for x in data["candidates"] if x["shortCode"] == code)
        try:
            c["tiktok_post_id"] = publish_candidate(c, config) or "ok"
            c["tiktok_published_at"] = datetime.now(timezone.utc).isoformat()
            print("Publicat a TikTok:", code, c["author"], c["tiktok_post_id"], f"· en queden {len(pool) - 1}")
        except Exception as e:  # noqa: BLE001
            c["tiktok_error"] = str(e)[:300]  # no es torna a provar cada dia el mateix
            print("Error:", code, e)
        f.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    elif args.cmd == "publish":
        from datetime import datetime, timezone
        config = json.loads((ROOT / "config/sources.json").read_text())
        for f in sorted((ROOT / "data/candidates").glob("*.json"), reverse=True):
            data = json.loads(f.read_text())
            items = data.get("candidates", data) if isinstance(data, dict) else data
            for c in items if isinstance(items, list) else []:
                if c.get("shortCode") != args.code:
                    continue
                if c.get("media_type") != "REELS":
                    sys.exit("Només es poden publicar reels a TikTok")
                if c.get("tiktok_post_id"):
                    sys.exit(f"Ja està publicat a TikTok ({c['tiktok_post_id']})")
                c["tiktok_post_id"] = publish_candidate(c, config) or "ok"
                c["tiktok_published_at"] = datetime.now(timezone.utc).isoformat()
                f.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
                print("Publicat a TikTok:", args.code, c["tiktok_post_id"])
                return
        sys.exit(f"No s'ha trobat el candidat {args.code}")


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    main()
