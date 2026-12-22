"""Comprova que META_PAGE_TOKEN i ANTHROPIC_API_KEY funcionen, sense mostrar-los.

Desa només resultats sí/no i recomptes a data/meta_check.json (el repo és públic:
cap text ni nom de comentaris, cap token).
"""
import datetime as dt
import json
import os
import urllib.error
import urllib.parse
import urllib.request

GRAPH = "https://graph.facebook.com/v21.0"


def get(url, headers=None):
    req = urllib.request.Request(url, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        try:
            body = json.load(e)
        except Exception:
            body = {}
        return e.code, body


def graph(path, token, **params):
    params["access_token"] = token
    return get(f"{GRAPH}/{path}?{urllib.parse.urlencode(params)}")


def err(body):
    e = body.get("error", {}) if isinstance(body, dict) else {}
    return {"code": e.get("code"), "type": e.get("type"), "message": (e.get("message") or "")[:200]}


def check_meta(out):
    token = os.environ.get("META_PAGE_TOKEN", "").strip()
    out["meta_token_present"] = bool(token)
    if not token:
        return
    st, me = graph("me", token, fields="id")
    out["meta_token_valid"] = st == 200
    if st != 200:
        out["meta_error"] = err(me)
        return
    st, perms = graph("me/permissions", token)
    if st == 200:
        out["granted"] = sorted(p["permission"] for p in perms.get("data", []) if p.get("status") == "granted")
    st, acc = graph("me/accounts", token, fields="name,instagram_business_account{id,username}")
    if st != 200:
        out["accounts_error"] = err(acc)
        return
    pages = acc.get("data", [])
    out["pages"] = [p.get("name") for p in pages]
    ig = next((p["instagram_business_account"] for p in pages if p.get("instagram_business_account")), None)
    out["instagram_linked"] = bool(ig)
    if not ig:
        return
    out["instagram_username"] = ig.get("username")
    st, media = graph(f"{ig['id']}/media", token, fields="id,comments_count,media_type", limit=5)
    if st != 200:
        out["media_error"] = err(media)
        return
    items = media.get("data", [])
    out["media_read"] = len(items)
    out["recent_comments_count"] = sum(m.get("comments_count", 0) for m in items)
    target = next((m for m in items if m.get("comments_count")), None)
    if target:
        st, com = graph(f"{target['id']}/comments", token, fields="id,timestamp", limit=5)
        out["comments_readable"] = st == 200
        if st == 200:
            out["comments_sample_count"] = len(com.get("data", []))
        else:
            out["comments_error"] = err(com)


def check_anthropic(out):
    key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    out["anthropic_key_present"] = bool(key)
    if not key:
        return
    st, body = get("https://api.anthropic.com/v1/models?limit=1",
                   {"x-api-key": key, "anthropic-version": "2023-06-01"})
    out["anthropic_key_valid"] = st == 200
    if st != 200:
        out["anthropic_status"] = st


def check_gemini(out):
    out["gemini_key_present"] = bool(os.environ.get("GEMINI_API_KEY", "").strip())
    if not out["gemini_key_present"]:
        return
    import sys
    sys.path.insert(0, os.path.dirname(__file__))
    from comments import gemini_reply, GEMINI_LAST_ERROR  # mateix codi que fa servir el bot
    r = gemini_reply("What a beast, how fast is it?",
                     "The Ford Mustang GTD: 815 hp, 202 mph top speed, Nurburgring 6:57.", "question")
    out["gemini_ok"] = bool(r and r[0])
    if r:
        out["gemini_sample"] = r[0]
    if GEMINI_LAST_ERROR:
        out["gemini_errors"] = GEMINI_LAST_ERROR


def main():
    out = {"checked_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")}
    check_meta(out)
    check_anthropic(out)
    check_gemini(out)
    os.makedirs("data", exist_ok=True)
    with open("data/meta_check.json", "w") as f:
        json.dump(out, f, indent=2, ensure_ascii=False)
    print(json.dumps(out, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
