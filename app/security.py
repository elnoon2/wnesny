"""Security headers and the development secret key.

Headers are added to every response by one `after_request` hook:
- Content-Security-Policy: scripts only from this site and the pinned CDN files (Bootstrap, Leaflet), no plugins,
  no framing, forms post only to this site. Inline `<script type="application/json">` data blocks are not executed, so
  they need no exception. Style attributes (`style="height: ..."`) are the one reason `style-src` allows 'unsafe-inline'.
- X-Frame-Options / frame-ancestors: the site cannot be shown inside another page (clickjacking).
- X-Content-Type-Options, Referrer-Policy, Permissions-Policy: standard hardening.
- Strict-Transport-Security only when the session cookie is secure (production over HTTPS).
- Cache-Control: no-store for signed-in pages, so a shared computer's back button does not show someone's data.
"""

import os
import secrets
from pathlib import Path
from urllib.parse import urlsplit

from flask import Flask, Response
from flask_login import current_user

CDN = "https://cdn.jsdelivr.net"
INSECURE_DEFAULT_KEY = "dev-only-change-me"


def _origin(url: str) -> str | None:
    """scheme://host of a tile URL template such as https://tile.openstreetmap.org/{z}/{x}/{y}.png."""
    parts = urlsplit(url.replace("{s}", "a"))
    if not parts.scheme or not parts.netloc:
        return None
    return f"{parts.scheme}://{parts.netloc}"


def content_security_policy(app: Flask) -> str:
    tiles = _origin(app.config.get("MAP_TILE_URL", "")) or "https://tile.openstreetmap.org"
    host = urlsplit(tiles).netloc
    # OpenStreetMap serves tiles from a.tile..., b.tile...; allow the whole tile domain.
    tile_sources = f"{tiles} https://*.{host}" if host.startswith("tile.") else tiles
    directives = {
        "default-src": "'self'",
        "script-src": f"'self' {CDN}",
        "style-src": f"'self' 'unsafe-inline' {CDN}",
        "img-src": f"'self' data: {CDN} {tile_sources}",
        "font-src": f"'self' data: {CDN}",
        "connect-src": "'self'",
        "object-src": "'none'",
        "base-uri": "'self'",
        "form-action": "'self'",
        "frame-ancestors": "'none'",
    }
    return "; ".join(f"{name} {value}" for name, value in directives.items())


def init_security(app: Flask) -> None:
    policy = content_security_policy(app)

    @app.after_request
    def add_security_headers(response: Response) -> Response:
        headers = response.headers
        headers.setdefault("Content-Security-Policy", policy)
        headers.setdefault("X-Frame-Options", "DENY")
        headers.setdefault("X-Content-Type-Options", "nosniff")
        headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        # Location is used by the Ride now pages; camera, microphone and payment are never used.
        headers.setdefault("Permissions-Policy", "geolocation=(self), camera=(), microphone=(), payment=()")
        if app.config.get("SESSION_COOKIE_SECURE"):
            headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        if current_user.is_authenticated and "Cache-Control" not in headers:
            headers["Cache-Control"] = "no-store"
        return response


def load_dev_secret_key(app: Flask) -> None:
    """Replace the well-known development key with a random one kept in instance/secret_key.

    Without this, anyone who can reach a development server on the network (a phone on the same Wi-Fi, a tunnel)
    could forge a signed session cookie, because the default key is public in the source code. The file lives in
    instance/ (ignored by Git) and is created once, so sign-ins survive a restart.
    """
    if app.config.get("SECRET_KEY") not in (None, "", INSECURE_DEFAULT_KEY) or app.config.get("TESTING"):
        return
    if app.config.get("CONFIG_NAME") == "production":
        return  # create_app already refuses to start without SECRET_KEY
    key_file = Path(app.instance_path) / "secret_key"
    try:
        key = key_file.read_text(encoding="utf-8").strip() if key_file.is_file() else ""
        if len(key) < 32:
            key = secrets.token_urlsafe(48)
            key_file.parent.mkdir(parents=True, exist_ok=True)
            key_file.write_text(key, encoding="utf-8")
            try:
                os.chmod(key_file, 0o600)
            except OSError:
                pass  # Windows: the file stays in the user's own folder
    except OSError:
        key = secrets.token_urlsafe(48)  # read-only disk: a random key for this run only
    app.config["SECRET_KEY"] = key
