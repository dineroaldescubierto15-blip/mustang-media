# Carrusels de notícies (format propi)

Contingut original per al feed d'Instagram (el que compta per sortir de la penalització d'agregadors).
Calendari: **dilluns, dimecres i divendres**. Es publica a la franja de `publish_times` (12:00 Nova York),
a més del repost del dia (que va a Històries + TikTok).

## Flux
1. Una sessió programada de Claude (dl/dc/dv al matí) busca la notícia de Mustang més forta de les últimes 48–72 h,
   en verifica les xifres en dues fonts o més i escriu `carousels/<slug>.json`.
2. En fer push, `.github/workflows/carousel.yml` renderitza les diapositives (`scripts/news_carousel.py`) a
   `media/carousels/<slug>/`, crea el candidat `car-<slug>` (`scripts/carousel_candidate.py`) i l'envia a Telegram:
   àlbum amb les diapositives + missatge amb el botó ✅ + esborrany de la descripció.
3. En aprovar-lo, `scripts/publish.py` l'envia a Make (`media_type: CAROUSEL`, `files: [{media_type, image_url}]`)
   a la propera franja. Make el publica amb `instagram-business:CreateCarouselPhoto` i posa el primer comentari.

Per tornar a renderitzar i enviar un carrusel ja creat: Actions → "Carrusel de notícies" → `spec` + `force`.

## Format del JSON
Mira `carousels/gtd-555.json`. Camps: `slug`, `photo` (opcional, `assets/photos/...`), `photo_credit`,
`photo_focus_x` (0–1), `source`, `source_url`, `caption`, `first_comment`, `slides` (2–10).
Tipus de diapositiva: `cover`, `big`, `bars`, `text`, `specs`, `cta`. `**paraula**` = color d'accent.

## Regles
- Mai inventar notícies ni xifres. Cada xifra ha de sortir d'una font citada a l'última diapositiva i a la descripció.
- Fotos: només pròpies o amb llicència lliure (Wikimedia Commons CC0 / CC BY / CC BY-SA, Unsplash, Pexels), amb crèdit
  a `photo_credit`. Mai la foto de l'article. De Wikimedia, baixa miniatures de mida estàndard (p. ex. `1280px-`).
- Si no hi ha cap notícia sòlida, un carrusel d'història, comparativa o dada curiosa (verificada), marcat com a tal.
- Textos en anglès (el públic és dels EUA). Portada ≤ 3 línies; última diapositiva amb pregunta + crida a enviar-lo.
