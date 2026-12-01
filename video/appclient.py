"""Preparing a scene through the app's own pages, BEFORE the recording starts: sign a demo account in, or send a form
(for example publish the ride that the next scene searches for). It uses the browser context's request client, so
the cookies are the same as the recorded page's. Nothing here is shown in the video."""

import html
import re

DEMO_PASSWORD = "wnesny-demo-2026"        # the public demo password printed by `flask seed-demo`
TOKEN = re.compile(r'name="csrf_token" value="([^"]+)"')


def csrf_token(context, url: str) -> str:
    """The CSRF token from a page of the app (the same session as the context)."""
    page_text = context.request.get(url).text()
    match = TOKEN.search(page_text)
    if not match:
        raise RuntimeError(f"No CSRF token on {url}.")
    return html.unescape(match.group(1))


def post_form(context, base_url: str, path: str, data: dict, token_page: str | None = None) -> str:
    """POST a form like the browser would, following redirects; returns the final URL."""
    token = csrf_token(context, base_url + (token_page or path))
    response = context.request.post(base_url + path, form={"csrf_token": token, **data})
    if response.status >= 400:
        raise RuntimeError(f"POST {path} answered {response.status}.")
    return response.url


def sign_in(context, base_url: str, email: str) -> None:
    """Sign a demo account in (demo accounts only: the address must be on the demo domain)."""
    if not email.endswith("@demo.wnesny.test"):
        raise ValueError("The video uses demo accounts only.")
    post_form(context, base_url, "/login", {"email": email, "password": DEMO_PASSWORD})
    if "/login" in context.request.get(base_url + "/dashboard").url:
        raise RuntimeError(f"Could not sign {email} in.")


def last_id(url: str, kind: str) -> int:
    """The id in a URL such as /rides/42."""
    match = re.search(rf"/{kind}/(\d+)", url)
    if not match:
        raise RuntimeError(f"No {kind} id in {url}.")
    return int(match.group(1))
