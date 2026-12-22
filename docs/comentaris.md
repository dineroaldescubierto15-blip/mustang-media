# Comentaris d'Instagram → Telegram

Cada vegada que s'executa el bot (`bot.yml`), `scripts/comments.py` llegeix els comentaris nous dels posts
dels últims 21 dies amb l'API de Meta (secret `META_PAGE_TOKEN`, usuari del sistema `mustang-bot`, sense caducitat).

Cada comentari arriba al Telegram amb:
- el tipus (regles d'ig-reply, `Jakeschincariol/instagram-agent-skill`, MIT): suport, pregunta, opinió,
  crítica, etiqueta o spam;
- una resposta suggerida feta a mida per **Gemini** (gratuït, secret `GEMINI_API_KEY`, aistudio.google.com),
  amb les regles d'ig-reply; sense la clau, plantilles fixes. **🔄 Una altra** en demana una de nova;
  ⚠️ vol dir que conté una dada que cal comprovar;
- botons **✅ Envia el suggeriment**, **❌ Ignora**, **🙈 Amaga**, i l'enllaç al post.

Per respondre amb el teu text: `/r12 el teu text`. Per demanar una altra proposta: `/g12` (12 = el número del comentari).
Make només reenvia missatges que comencen per `/`, per això la resposta va amb aquesta ordre.

Regles: respon d'hora (la primera hora compta més), una sola vegada per fil, als haters res,
i les preguntes que es repeteixen poden ser un reel ("respondre amb un reel").

Privacitat: el repo és públic. El suggeriment no es desa: en clicar ✅ es llegeix del mateix missatge de Telegram. `data/comments_state.json` només guarda IDs, tipus i estat.
Ni el text ni els noms de qui comenta es desen al repo ni surten als logs.

Comprovar el token: Actions → "Comprova claus de Meta i Claude".
