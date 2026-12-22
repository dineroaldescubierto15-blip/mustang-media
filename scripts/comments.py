#!/usr/bin/env python3
"""Comentaris d'Instagram → Telegram → resposta aprovada.

Cada execució del bot:
  1. Llegeix els comentaris nous dels posts recents de @mustangemotion (API de Meta, META_PAGE_TOKEN).
  2. Els classifica amb les regles d'ig-reply (suport, pregunta, opinió, crítica, etiqueta, spam).
  3. Envia cada comentari al Telegram amb una resposta suggerida i botons:
       ✅ Envia el suggeriment · ❌ Ignora · 🙈 Amaga
     o bé el propietari escriu la seva:  /r12 el teu text

PRIVACITAT: el repo és públic. A data/comments_state.json només es desen IDs, el tipus i
l'estat; mai el text ni el nom de qui comenta. Els logs tampoc no els mostren.
"""
import datetime as dt
import hashlib
import json
import os
import re

import requests

from common import ROOT, Telegram, load_json, save_json, chat_id as owner_chat_id

GRAPH = "https://graph.facebook.com/v21.0"
STATE = ROOT / "data" / "comments_state.json"
MAX_AGE_DAYS = 21        # posts dels quals es miren comentaris
FIRST_RUN_DAYS = 3       # la primera vegada, només s'envien comentaris d'aquests darrers dies
KEEP_ITEMS_DAYS = 30

# Respostes suggerides (en anglès, com els posts). Curtes: "match their length".
SUG_PREFIX = "Suggeriment: "
SUGGEST = {
    "support": ["Appreciate it 🙌", "Glad you like it 🔥", "Means a lot, thanks 🤝",
                "Right? What a machine 🐎", "Thanks for watching 🙌", "Couldn't agree more 🔥"],
    "substance": ["Fair point 👊 thanks for adding that", "Love this take 🐎", "Facts. Thanks for sharing 🙌"],
}
LABEL = {
    "support": "👍 Suport · n'hi ha prou amb 3–8 paraules",
    "question": "❓ Pregunta · respon-la de veritat (si es repeteix, és idea de reel)",
    "substance": "💡 Opinió/aportació · millor una resposta teva, més llarga",
    "critic": "⚠️ Crítica · reconeix el que sigui cert i mantén la línia; als haters, res",
    "tag": "👥 Etiqueta un amic · no cal resposta",
    "noise": "🚫 Spam/promo · ignora o amaga",
}

NOISE_RE = re.compile(r"https?://|www\.|\.com\b|\bdm\b|dm me|promo|collab|check (out )?my|follow (me|back)|"
                      r"ambassador|crypto|bitcoin|forex|giveaway|earn \$|send (pic|it)|influencer", re.I)
CRITIC_RE = re.compile(r"\b(ugly|trash|garbage|worst|overrated|slow|boring|fake|hate|sucks?|cringe|"
                       r"overpriced|junk)\b", re.I)
QUESTION_RE = re.compile(r"^(what|which|how|where|when|who|why|is|are|does|do|did|can|could|would|"
                         r"should|anyone|any)\b", re.I)
PRAISE_RE = re.compile(r"\b(love|beautiful|beauty|nice|clean|sick|fire|beast|dream|insane|amazing|"
                       r"awesome|gorgeous|perfect|wow|sexy|great|best|goat|stunning|mean|sound|"
                       r"want|need)\b", re.I)


def classify(text: str) -> str:
    t = (text or "").strip()
    words = re.findall(r"[A-Za-zÀ-ÿ']+", t)
    if NOISE_RE.search(t):
        return "noise"
    if t and all(w.startswith("@") for w in t.split()):
        return "tag"
    if "?" in t or QUESTION_RE.search(t):
        return "question"
    if CRITIC_RE.search(t):
        return "critic"
    if not words or len(words) <= 3 or (len(words) <= 8 and PRAISE_RE.search(t)):
        return "support"
    return "substance"


def pick(bucket: str, comment_id: str) -> int | None:
    options = SUGGEST.get(bucket)
    if not options:
        return None
    return int(hashlib.sha1(comment_id.encode()).hexdigest(), 16) % len(options)


def suggestion(item: dict) -> str | None:
    opts, t = SUGGEST.get(item.get("b")), item.get("t")
    return opts[t] if opts and t is not None and t < len(opts) else None


# ---------- Gemini (gratuït) ----------

GEMINI_LAST_ERROR = []  # per diagnosticar (sense textos de comentaris)
GEMINI_MODELS = ["gemini-flash-latest", "gemini-3.8-flash", "gemini-flash-lite-latest", "gemini-3.5-flash-lite"]
GEMINI_SYSTEM = """You manage replies for @mustangemotion, an Instagram page about Ford Mustangs.
Write ONE reply to the comment, following these rules:
- Reply in the comment's language (English by default).
- Match their length: a short compliment gets 3 to 8 words; a real question gets a real answer in 1 or 2 short sentences.
- Answer the actual question. Use only facts from the post caption or widely known Mustang facts you are sure of.
  If you are not sure of a fact, do not invent it: set "check" to true.
- Sound like a person who loves cars: warm, specific, relaxed. Never generic ("Great post!", "Thanks for your comment").
- Do not use the commenter's name or @handle. No hashtags. No links. At most one emoji. No em dashes.
- Critic: agree with the true part first, then hold the line, calmly. Bad faith, hate, spam or friend tags: reply "".
- Never ask them to DM, follow or check the page.
Return JSON: {"reply": "...", "check": true|false}"""


def gemini_reply(comment: str, caption: str, bucket: str) -> tuple[str, bool] | None:
    key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not key or bucket in ("noise", "tag"):
        return None
    prompt = (f"Post caption:\n{(caption or '')[:1200]}\n\nComment type: {bucket}\n"
              f"Comment:\n{(comment or '')[:600]}")
    body = {"systemInstruction": {"parts": [{"text": GEMINI_SYSTEM}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0.8,
                                 "maxOutputTokens": 1024}}
    for model in GEMINI_MODELS:
        try:
            r = requests.post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                              headers={"x-goog-api-key": key}, json=body, timeout=60)
        except requests.RequestException as e:
            GEMINI_LAST_ERROR.append(f"{model}: {type(e).__name__}")
            continue
        if r.status_code != 200:
            try:
                msg = r.json().get("error", {}).get("message", "")[:160]
            except ValueError:
                msg = r.text[:160]
            GEMINI_LAST_ERROR.append(f"{model}: HTTP {r.status_code} {msg}")
            print(f"Gemini {model}: HTTP {r.status_code}")
            if r.status_code in (404, 429, 500, 503):
                continue  # model no disponible o saturat: prova el següent
            return None
        try:
            parts = r.json()["candidates"][0]["content"]["parts"]
            data = json.loads("".join(p.get("text", "") for p in parts))
            reply = re.sub(r"\s+", " ", str(data.get("reply", ""))).replace("—", ",").strip()
            return (reply[:300], bool(data.get("check"))) if reply else ("", False)
        except (KeyError, IndexError, ValueError):
            GEMINI_LAST_ERROR.append(f"{model}: resposta il·legible")
            print(f"Gemini {model}: resposta il·legible")
            return None
    return None


# ---------- API de Meta ----------

class Meta:
    def __init__(self, token: str):
        self.token = token

    def get(self, path: str, **params):
        params["access_token"] = self.token
        r = requests.get(f"{GRAPH}/{path}", params=params, timeout=30)
        body = r.json()
        if "error" in body:
            raise RuntimeError(f"Meta {path.split('/')[-1]}: {body['error'].get('message', '')[:150]}")
        return body

    def post(self, path: str, **params):
        params["access_token"] = self.token
        r = requests.post(f"{GRAPH}/{path}", data=params, timeout=30)
        body = r.json()
        if "error" in body:
            raise RuntimeError(f"Meta: {body['error'].get('message', '')[:200]}")
        return body

    def instagram(self) -> dict:
        pages = self.get("me/accounts", fields="instagram_business_account{id,username}").get("data", [])
        ig = next((p["instagram_business_account"] for p in pages if p.get("instagram_business_account")), None)
        if not ig:
            raise RuntimeError("El token no veu cap compte d'Instagram vinculat")
        return ig


def meta() -> Meta | None:
    token = os.environ.get("META_PAGE_TOKEN", "").strip()
    return Meta(token) if token else None


# ---------- Lectura ----------

def parse_ts(s: str) -> dt.datetime:
    return dt.datetime.strptime(s, "%Y-%m-%dT%H:%M:%S%z")


def fetch_new(api: Meta, state: dict) -> tuple[str, list[dict]]:
    ig = api.instagram()
    own = (ig.get("username") or "").lower()
    now = dt.datetime.now(dt.timezone.utc)
    first_run = not state.get("seen")
    cutoff_first = now - dt.timedelta(days=FIRST_RUN_DAYS)
    seen = set(state.get("seen", []))
    media = api.get(f"{ig['id']}/media", fields="id,caption,timestamp,permalink,comments_count",
                    limit=15).get("data", [])
    new = []
    for m in media:
        if parse_ts(m["timestamp"]) < now - dt.timedelta(days=MAX_AGE_DAYS) or not m.get("comments_count"):
            continue
        comments = api.get(f"{m['id']}/comments", fields="id,text,username,timestamp,replies{username}",
                           limit=50).get("data", [])
        for c in comments:
            if c["id"] in seen:
                continue
            seen.add(c["id"])
            answered = any((r.get("username") or "").lower() == own
                           for r in (c.get("replies") or {}).get("data", []))
            if (c.get("username") or "").lower() == own or answered:
                continue
            if first_run and parse_ts(c["timestamp"]) < cutoff_first:
                continue
            new.append({"comment": c, "media": m})
    state["seen"] = sorted(seen)[-3000:]
    return own, new


# ---------- Telegram ----------

def keyboard(n: int, item: dict, permalink: str | None = None) -> dict:
    row1 = []
    if item.get("has_sug", bool(suggestion(item))):
        row1.append({"text": "✅ Envia el suggeriment", "callback_data": f"ca|{n}|"})
    if os.environ.get("GEMINI_API_KEY") or item.get("ai"):
        row1.append({"text": "🔄 Una altra", "callback_data": f"cr|{n}|"})
    row2 = [{"text": "❌ Ignora", "callback_data": f"cx|{n}|"},
            {"text": "🙈 Amaga", "callback_data": f"ch|{n}|"}]
    rows = [r for r in (row1, row2) if r]
    if permalink:
        rows.append([{"text": "↗️ Obre el post", "url": permalink}])
    return {"inline_keyboard": rows}


def done_keyboard(label: str) -> dict:
    return {"inline_keyboard": [[{"text": label, "callback_data": "cn|0|"}]]}


def send(tg: Telegram, chat: int, n: int, item: dict, c: dict, m: dict) -> int:
    cap = re.sub(r"\s+", " ", (m.get("caption") or "").strip())[:70]
    ai = gemini_reply(c.get("text", ""), m.get("caption", ""), item["b"])
    if ai is not None:
        item["ai"] = 1
        item["t"] = None
    sug = ai[0] if ai else suggestion(item)
    lines = [f"💬 Comentari nou · #{n}",
             f"Post: «{cap}»" if cap else "Post: (sense descripció)",
             "",
             f"👤 @{c.get('username', '?')}: {c.get('text', '')}",
             "",
             LABEL[item["b"]]]
    if sug:
        lines.append(f"{SUG_PREFIX}{sug}")
        if ai and ai[1]:
            lines.append("⚠️ Comprova la dada abans d'enviar-la")
    lines += ["", f"✏️ Resposta teva: /r{n} el teu text · 🔄 una altra: /g{n}"]
    item["has_sug"] = bool(sug)
    msg = tg.call("sendMessage", chat_id=chat, text="\n".join(lines),
                  reply_markup=keyboard(n, item, m.get("permalink")), disable_web_page_preview=True)
    return msg["message_id"]


def mark(tg: Telegram, chat: int, item: dict, label: str) -> None:
    if item.get("g"):
        try:
            tg.call("editMessageReplyMarkup", chat_id=chat, message_id=item["g"],
                    reply_markup=done_keyboard(label))
        except RuntimeError:
            pass


def prune(state: dict) -> None:
    limit = (dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=KEEP_ITEMS_DAYS)).date().isoformat()
    state["items"] = {k: v for k, v in state.get("items", {}).items() if v.get("d", "9999") >= limit}


# ---------- Accions ----------

def do_reply(api: Meta, item: dict, text: str) -> None:
    api.post(f"{item['c']}/replies", message=text)
    item["s"] = "replied"


def message_text(tg: Telegram, chat: int, item: dict, n: str, label: str) -> str:
    """Canvia els botons a «label» i retorna el text del missatge (Telegram el torna en editar)."""
    msg = tg.call("editMessageReplyMarkup", chat_id=chat, message_id=item["g"],
                  reply_markup=done_keyboard(label))
    return msg.get("text", "") if isinstance(msg, dict) else ""


def sug_from(text: str) -> str | None:
    line = next((l for l in text.splitlines() if l.startswith(SUG_PREFIX)), None)
    return line[len(SUG_PREFIX):].strip() if line else None


def handle_callback(tg: Telegram, state_tg: dict, action: str, n: str, cb_id: str | None) -> None:
    """Clic a un botó d'un comentari (ca = envia suggeriment, cr = una altra, cx = ignora, ch = amaga)."""
    chat = state_tg.get("chat_id")
    state = load_json(STATE, {})
    item = state.get("items", {}).get(n)
    answer = "Fet ✅"
    if action == "cn" or not item:
        answer = "" if action == "cn" else "Aquest comentari ja no hi és."
    elif item.get("s") != "pending":
        answer = "Ja estava gestionat."
    else:
        api = meta()
        try:
            if action == "ca" and api and item.get("g"):
                text = message_text(tg, chat, item, n, "⏳ Enviant…")
                sug = sug_from(text) or suggestion(item)
                if not sug:
                    raise RuntimeError("no hi ha suggeriment")
                do_reply(api, item, sug)
                mark(tg, chat, item, "✅ Respost amb el suggeriment")
            elif action == "cr" and api and item.get("g"):
                answer = regenerate(tg, api, chat, item, n)
            elif action == "ch" and api:
                api.post(item["c"], hide="true")
                item["s"] = "hidden"
                mark(tg, chat, item, "🙈 Amagat")
            elif action == "cx":
                item["s"] = "ignored"
                mark(tg, chat, item, "❌ Ignorat")
            else:
                answer = "Falta META_PAGE_TOKEN"
        except RuntimeError as e:
            answer = f"Error: {str(e)[:150]}"
            if item.get("s") == "pending" and item.get("g"):
                try:
                    tg.call("editMessageReplyMarkup", chat_id=chat, message_id=item["g"],
                            reply_markup=keyboard(int(n), item))
                except RuntimeError:
                    pass
        save_json(STATE, state)
    if cb_id:
        try:
            tg.call("answerCallbackQuery", callback_query_id=cb_id, text=answer)
        except RuntimeError:
            pass


def regenerate(tg: Telegram, api: Meta, chat: int, item: dict, n: str) -> str:
    """Torna a demanar a Gemini una resposta i substitueix la línia del suggeriment."""
    c = api.get(item["c"], fields="text")
    m = api.get(item["m"], fields="caption,permalink")
    ai = gemini_reply(c.get("text", ""), m.get("caption", ""), item["b"])
    if not ai or not ai[0]:
        return "Gemini no ha donat cap resposta"
    text = message_text(tg, chat, item, n, "🔄 …")
    lines = [l for l in text.splitlines() if not l.startswith("⚠️ Comprova")]
    new = f"{SUG_PREFIX}{ai[0]}"
    i = next((k for k, l in enumerate(lines) if l.startswith(SUG_PREFIX)), None)
    extra = ["⚠️ Comprova la dada abans d'enviar-la"] if ai[1] else []
    if i is None:
        j = next((k for k, l in enumerate(lines) if l.startswith("✏️")), len(lines))
        lines[j - 1:j - 1] = [new] + extra
    else:
        lines[i:i + 1] = [new] + extra
    item["ai"], item["has_sug"] = 1, True
    tg.call("editMessageText", chat_id=chat, message_id=item["g"], text="\n".join(lines),
            reply_markup=keyboard(int(n), item, m.get("permalink")), disable_web_page_preview=True)
    return "Nova proposta ✨"


REPLY_CMD = re.compile(r"^/r\s*(\d+)\s+(.+)$", re.S)
REGEN_CMD = re.compile(r"^/g\s*(\d+)$")


def handle_text(tg: Telegram, state_tg: dict, raw: str) -> bool:
    """Ordre «/r12 text»: respon el comentari #12 amb aquest text. Retorna True si era una ordre /r."""
    g = REGEN_CMD.match(raw.strip())
    if g:
        n = g.group(1)
        state = load_json(STATE, {})
        item = state.get("items", {}).get(n)
        api = meta()
        if not item or not item.get("g") or item.get("s") != "pending" or not api:
            out = f"No puc refer el suggeriment del comentari #{n}."
        else:
            try:
                out = regenerate(tg, api, state_tg.get("chat_id"), item, n)
                save_json(STATE, state)
                out = f"{out} Mira el missatge del comentari #{n}."
            except RuntimeError as e:
                out = f"Error: {str(e)[:150]}"
        tg.call("sendMessage", chat_id=state_tg.get("chat_id"), text=out)
        return True
    m = REPLY_CMD.match(raw.strip())
    if not m:
        return False
    chat = state_tg.get("chat_id")
    n, text = m.group(1), m.group(2).strip()
    state = load_json(STATE, {})
    item = state.get("items", {}).get(n)
    api = meta()
    if not item:
        out = f"No trobo el comentari #{n}."
    elif not api:
        out = "Falta META_PAGE_TOKEN a GitHub."
    elif item.get("s") == "replied":
        out = f"El comentari #{n} ja té resposta. No responguis dues vegades al mateix fil."
    else:
        try:
            do_reply(api, item, text)
            mark(tg, chat, item, "✅ Respost amb el teu text")
            save_json(STATE, state)
            out = f"✅ Resposta publicada al comentari #{n}."
        except RuntimeError as e:
            out = f"No s'ha pogut respondre: {str(e)[:150]}"
    tg.call("sendMessage", chat_id=chat, text=out)
    return True


# ---------- Execució periòdica ----------

def main() -> None:
    api, token = meta(), os.environ.get("TELEGRAM_BOT_TOKEN")
    chat = owner_chat_id()
    if not api or not token or not chat:
        print("Falten META_PAGE_TOKEN, TELEGRAM_BOT_TOKEN o el xat: no es miren comentaris")
        return
    tg = Telegram(token)
    state = load_json(STATE, {})
    state.setdefault("items", {})
    _, new = fetch_new(api, state)
    today = dt.date.today().isoformat()
    counts: dict[str, int] = {}
    for x in sorted(new, key=lambda x: x["comment"]["timestamp"]):
        c, m = x["comment"], x["media"]
        n = state.get("next", 1)
        state["next"] = n + 1
        b = classify(c.get("text", ""))
        item = {"c": c["id"], "m": m["id"], "b": b, "t": pick(b, c["id"]), "s": "pending", "d": today}
        try:
            item["g"] = send(tg, chat, n, item, c, m)
        except RuntimeError as e:
            print("No s'ha pogut enviar un comentari:", str(e)[:120])
        state["items"][str(n)] = item
        counts[b] = counts.get(b, 0) + 1
    prune(state)
    save_json(STATE, state)
    print(f"{len(new)} comentaris nous enviats a Telegram", counts or "")


if __name__ == "__main__":
    main()
