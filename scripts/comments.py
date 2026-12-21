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
    if suggestion(item):
        row1.append({"text": "✅ Envia el suggeriment", "callback_data": f"ca|{n}|"})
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
    sug = suggestion(item)
    lines = [f"💬 Comentari nou · #{n}",
             f"Post: «{cap}»" if cap else "Post: (sense descripció)",
             "",
             f"👤 @{c.get('username', '?')}: {c.get('text', '')}",
             "",
             LABEL[item["b"]]]
    if sug:
        lines.append(f"Suggeriment: {sug}")
    lines += ["", f"✏️ Resposta teva: /r{n} el teu text"]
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


def handle_callback(tg: Telegram, state_tg: dict, action: str, n: str, cb_id: str | None) -> None:
    """Clic a un botó d'un comentari (ca = envia suggeriment, cx = ignora, ch = amaga)."""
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
            if action == "ca" and api and suggestion(item):
                do_reply(api, item, suggestion(item))
                mark(tg, chat, item, "✅ Respost amb el suggeriment")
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
        save_json(STATE, state)
    if cb_id:
        try:
            tg.call("answerCallbackQuery", callback_query_id=cb_id, text=answer)
        except RuntimeError:
            pass


REPLY_CMD = re.compile(r"^/r\s*(\d+)\s+(.+)$", re.S)


def handle_text(tg: Telegram, state_tg: dict, raw: str) -> bool:
    """Ordre «/r12 text»: respon el comentari #12 amb aquest text. Retorna True si era una ordre /r."""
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
