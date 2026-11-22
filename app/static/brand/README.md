# Wnesny brand files

- `wnesny-logo.svg`: the full logo (the W route followed by "nesny"). The Overpass 800 font is embedded
  (SIL Open Font License 1.1, see `../fonts/OFL-Overpass.txt`), so the file renders the same anywhere.
- `wnesny-mark.svg`: the W route on its own, for app icons, avatars and small spaces.
- `favicon.svg`: the mark on a Paper tile, used as the browser tab icon.

In the app, the header renders the logo inline from `templates/components/logo.html` and colours it with
theme tokens. Use the files here only outside the app.

Rules: keep clear space of at least the height of the start ring around the logo. Don't show the full
logo smaller than 20 px tall, or the mark smaller than 16 px. Don't recolour, stretch, rotate, outline or
add a shadow. Use it only on Paper or white; amber is never part of the logo.
