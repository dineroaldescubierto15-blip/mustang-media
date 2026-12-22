"""Funcions compartides: fitxers d'estat, Telegram i rutes."""
import datetime as dt
import json
import os
import time
from zoneinfo import ZoneInfo
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
CANDIDATES_DIR = ROOT / "data" / "candidates"
STATE_FILE = ROOT / "data" / "telegram_state.json"
HISTORY_FILE = ROOT / "data" / "history.json"
CONFIG_FILE = ROOT / "config" / "sources.json"
UTC = dt.timezone.utc


def load_json(path: Path, default):
    return json.loads(path.read_text()) if path.exists() else default


def save_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def now_utc() -> dt.datetime:
    return dt.datetime.now(UTC)


def raw_url(media_path: str) -> str:
    repo = os.environ.get("GITHUB_REPOSITORY", "dineroaldescubierto15-blip/mustang-media")
    return f"https://raw.githubusercontent.com/{repo}/main/{media_path}"


class Telegram:
    def __init__(self, token: str):
        self.base = f"https://api.telegram.org/bot{token}"

    def call(self, method: str, files=None, **params):
        for attempt in range(3):  # Telegram de vegades talla la connexió: es reintenta
            try:
                return self._call(method, files, **params)
            except requests.exceptions.ConnectionError:
                if attempt == 2:
                    raise
                if files:
                    for fh in files.values():
                        fh.seek(0)
                time.sleep(2 * (attempt + 1))

    def _call(self, method: str, files=None, **params):
        if files:
            data = {k: (json.dumps(v) if isinstance(v, (dict, list)) else v) for k, v in params.items()}
            r = requests.post(f"{self.base}/{method}", data=data, files=files, timeout=300)
        else:
            r = requests.post(f"{self.base}/{method}", json=params, timeout=60)
        body = r.json()
        if not body.get("ok"):
            raise RuntimeError(f"Telegram {method}: {body.get('description')}")
        return body["result"]


def chat_id() -> int | None:
    env = os.environ.get("TELEGRAM_CHAT_ID")
    if env:
        return int(env)
    return load_json(STATE_FILE, {}).get("chat_id")


# ---------- Missatges de Telegram ----------

STATUS_LABEL = {
    "pending": "⏳ Pendent · clica ✅ si el vols publicar (caduca en 3 dies)",
    "approved": "✅ APROVAT · a la cua per publicar",
    "rejected": "❌ DESCARTAT",
    "published": "📣 PUBLICAT",
    "expired": "⌛ CADUCAT · no s'ha aprovat",
}

EXPIRE_DAYS = 3


def title(c: dict) -> str:
    """Nom curt del candidat: tipus, autor i l'inici del text original."""
    if c["media_type"] == "CAROUSEL":
        return f"Carrusel propi · «{(c.get('original_caption') or '')[:60]}»"
    kind = "Reel" if c["media_type"] == "REELS" else "Post"
    first = (c.get("original_caption") or "").strip().splitlines()
    snippet = first[0][:45].strip() if first else ""
    origin = " (TikTok)" if c.get("source") == "tiktok" else ""
    return f"{kind}{origin} de @{c['author']}" + (f" · «{snippet}»" if snippet else "")


def header(c: dict) -> str:
    if c["media_type"] == "CAROUSEL":
        src = "\n".join(f"📰 {x}" for x in c.get("sources", []))
        return (f"🗞 {title(c)}\n{len(c.get('media_paths', []))} diapositives\n{src}\n"
                f"{('🔗 ' + c['original_url']) if c.get('original_url') else ''}\n\n"
                f"{STATUS_LABEL.get(c.get('status', 'pending'), '')}")[:4096]
    views = f" · 👁 {c['views']:,}" if c.get("views") else ""
    return (
        f"🐎 {title(c)}\n"
        f"❤️ {c['likes']:,} · 💬 {c['comments']:,}{views} · fa {c['age_hours']:.0f} h\n"
        f"🔗 {c['original_url']}\n\n"
        f"{STATUS_LABEL.get(c.get('status', 'pending'), '')}"
    )[:1024]


def mark_message(tg: "Telegram", chat: int, c: dict) -> None:
    """Treu els botons i deixa escrit l'estat al missatge del candidat."""
    if not c.get("message_id"):
        return
    c["marked_status"] = c.get("status")
    try:
        method = "editMessageText" if c.get("message_kind") == "text" else "editMessageCaption"
        field = "text" if method == "editMessageText" else "caption"
        tg.call(method, chat_id=chat, message_id=c["message_id"], **{field: header(c)},
                reply_markup={"inline_keyboard": []})
    except RuntimeError as e:
        if "not modified" not in str(e):
            print(f"No s'ha pogut actualitzar el missatge de {c['shortCode']}: {e}")


def iter_candidates(max_days: int = 5):
    """Candidats recents: (fitxer, dades, candidat)."""
    cutoff = (now_utc() - dt.timedelta(days=max_days)).date().isoformat()
    for path in sorted(CANDIDATES_DIR.glob("*.json")):
        if path.stem < cutoff:
            continue
        data = load_json(path, {"candidates": []})
        for c in data["candidates"]:
            yield path, data, c


def queue_text(config: dict) -> str:
    approved, pending = [], []
    for _, _, c in iter_candidates():
        if c.get("status") == "approved":
            approved.append(c)
        elif c.get("status", "pending") == "pending" and c.get("message_id"):
            pending.append(c)
    approved.sort(key=lambda c: c.get("decided_at", ""))

    def section(items, empty):
        reels = [c for c in items if c["media_type"] == "REELS"]
        cars = [c for c in items if c["media_type"] == "CAROUSEL"]
        posts = [c for c in items if c["media_type"] not in ("REELS", "CAROUSEL")]
        lines = []
        for name, group in (("🗞 Carrussels", cars), ("🎬 Reels", reels), ("🖼 Posts", posts)):
            if name.startswith("🗞") and not group:
                continue
            lines.append(f"{name} ({len(group)})")
            lines += [f"  {i}. {title(c)}" for i, c in enumerate(group, 1)] or ["  —"]
        return "\n".join(lines) if items else f"  {empty}"

    times = " i ".join(config.get("publish_times", []))
    return (
        f"📋 CUA DE @{config.get('account', 'mustangemotion')}\n"
        f"Actualitzat: {now_utc().astimezone(ZoneInfo('Europe/Madrid')):%d/%m %H:%M} (Manresa)\n\n"
        f"✅ Aprovats, per ordre de publicació ({len(approved)}):\n{section(approved, "Cap. No es publicarà res fins que n'aprovis algun.")}\n\n"
        f"⏳ Pendents d'aprovar ({len(pending)}):\n{section(pending, 'Cap.')}\n\n"
        f"🕐 Es publica a les {times} (Nova York)."
    )[:4096]


def update_pinned(tg: "Telegram", state: dict, config: dict) -> None:
    """Manté un missatge fixat al xat amb la cua de pendents i aprovats."""
    chat = state.get("chat_id")
    if not chat:
        return
    text = queue_text(config)
    if state.get("pinned_text") == text.split("\n", 2)[2]:
        return  # res no ha canviat (ignorem la línia de l'hora)
    try:
        if state.get("pinned_message_id"):
            tg.call("editMessageText", chat_id=chat, message_id=state["pinned_message_id"], text=text)
        else:
            raise RuntimeError("sense missatge fixat")
    except RuntimeError as e:
        if "not modified" in str(e):
            return
        msg = tg.call("sendMessage", chat_id=chat, text=text, disable_notification=True)
        state["pinned_message_id"] = msg["message_id"]
        try:
            tg.call("pinChatMessage", chat_id=chat, message_id=msg["message_id"], disable_notification=True)
        except RuntimeError as pin_err:
            print(f"No s'ha pogut fixar el missatge: {pin_err}")
    state["pinned_text"] = text.split("\n", 2)[2]


def sync_drafts(tg: "Telegram", chat: int) -> None:
    """Envia o actualitza l'esborrany de descripció dels candidats pendents/aprovats si ha canviat."""
    for path, data, c in iter_candidates():
        if c.get("status", "pending") not in ("pending", "approved") or not c.get("message_id"):
            continue
        if c.get("caption_sent") == c["caption"]:
            continue
        text = f"📝 Esborrany de la descripció:\n\n{c['caption']}"
        try:
            if c.get("caption_message_id"):
                tg.call("editMessageText", chat_id=chat, message_id=c["caption_message_id"], text=text)
            else:
                msg = tg.call("sendMessage", chat_id=chat, reply_to_message_id=c["message_id"], text=text,
                              disable_notification=True)
                c["caption_message_id"] = msg["message_id"]
        except RuntimeError as e:
            if "not modified" not in str(e):
                print(f"No s'ha pogut actualitzar l'esborrany de {c['shortCode']}: {e}")
                continue
        c["caption_sent"] = c["caption"]
        save_json(path, data)


def expire_old(tg: "Telegram | None", chat: int | None) -> int:
    """Marca com a caducats els candidats pendents de fa més de EXPIRE_DAYS dies."""
    limit = (now_utc() - dt.timedelta(days=EXPIRE_DAYS)).date().isoformat()
    n = 0
    for path, data, c in iter_candidates(max_days=EXPIRE_DAYS + 7):
        if c.get("status", "pending") == "pending" and path.stem <= limit:
            c["status"] = "expired"
            save_json(path, data)
            if tg and chat:
                mark_message(tg, chat, c)
            n += 1
    return n


def handle_update(tg: "Telegram", state: dict, u: dict) -> None:
    """Processa una actualització de Telegram (clic a un botó o ordre de text)."""
    msg = u.get("message")
    if msg and msg.get("chat", {}).get("type") == "private":
        raw = (msg.get("text") or "").strip()
        if raw.lower()[:2] in ("/r", "/g") and msg["chat"]["id"] == state.get("chat_id"):
            import comments  # respostes a comentaris d'Instagram: /r12 text
            if comments.handle_text(tg, state, raw):
                return
        text = raw.lower()
        if text.startswith("/start") and not state.get("chat_id"):
            state["chat_id"] = msg["chat"]["id"]
            tg.call("sendMessage", chat_id=state["chat_id"],
                    text="👋 Bot de @mustangemotion configurat. T'enviaré cada dia els candidats per aprovar.")
        elif text.startswith("/cua") and msg["chat"]["id"] == state.get("chat_id"):
            state.pop("pinned_message_id", None)
            state.pop("pinned_text", None)
        return

    cq = u.get("callback_query")
    if not cq or cq.get("message", {}).get("chat", {}).get("id") != state.get("chat_id"):
        return  # només acceptem respostes del xat del propietari
    action, day, code = ((cq.get("data") or "x|x|x").split("|", 2) + ["x", "x"])[:3]
    if action in ("ca", "cr", "cx", "ch", "cn"):
        import comments  # botons dels comentaris d'Instagram
        comments.handle_callback(tg, state, action, day, cq.get("id"))
        return
    path = CANDIDATES_DIR / f"{day}.json"
    data = load_json(path, {"candidates": []})
    cand = next((c for c in data["candidates"] if c["shortCode"] == code), None)
    if cand and cand.get("status", "pending") in ("pending", "expired") and action in ("a", "r"):
        cand["status"] = "approved" if action == "a" else "rejected"
        cand["decided_at"] = now_utc().isoformat()
        save_json(path, data)
    if cand:
        mark_message(tg, state["chat_id"], cand)
    if cq.get("id"):
        try:
            tg.call("answerCallbackQuery", callback_query_id=cq["id"],
                    text="Desat ✅" if cand else "Aquest candidat ja no existeix.")
        except RuntimeError:
            pass  # la consulta pot haver caducat; l'estat ja està desat


def webhook_active(tg: "Telegram") -> bool:
    return bool(tg.call("getWebhookInfo").get("url"))


def sync_marks(tg: "Telegram", chat: int) -> None:
    """Actualitza els missatges dels candidats l'estat dels quals ha canviat sense passar per un clic."""
    for path, data, c in iter_candidates():
        if c.get("message_id") and c.get("status", "pending") != "pending" and c.get("marked_status") != c.get("status"):
            mark_message(tg, chat, c)
            save_json(path, data)


def video_meta(path) -> dict:
    """Amplada, alçada i durada d'un vídeo per enviar-les a Telegram.

    Sense aquestes dades Telegram de vegades mostra els vídeos verticals en quadrat (aixafats)."""
    import subprocess
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                            "stream=width,height:stream_side_data=rotation:format=duration", "-of", "json", str(path)],
                           capture_output=True, text=True, timeout=60)
        d = json.loads(r.stdout)
        st = d["streams"][0]
        w, h = int(st["width"]), int(st["height"])
        if any(abs(int(sd.get("rotation", 0))) == 90 for sd in st.get("side_data_list", [])):
            w, h = h, w
        return {"width": w, "height": h, "duration": int(float(d["format"]["duration"]) + 0.5),
                "supports_streaming": "true"}
    except Exception as e:  # sense ffprobe: s'envia igual, sense dimensions
        print(f"  no s'han pogut llegir les dimensions de {path}: {e}")
        return {}

