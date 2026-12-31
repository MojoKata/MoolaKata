"""Web addresses people type (S7.8.1): checked in one place, so a field called a link holds a
link, and never a script's address (`javascript:`) that would run once it is clicked."""

from urllib.parse import urlsplit

MOST = 2000  # characters: what browsers and servers commonly take


def why_not(text: str, schemes: tuple[str, ...] = ("http", "https")) -> str | None:
    """Why `text` isn't a web address with one of `schemes` and a host, as the refusal's code
    (`link-too-long` names MOST as `most`), or None."""
    if len(text) > MOST:
        return "link-too-long"
    refused = "link-invalid"
    if any(c.isspace() for c in text):
        return refused
    try:
        u = urlsplit(text)
        host = u.hostname
    except ValueError:
        return refused
    if u.scheme.lower() not in schemes or not host:
        return refused
    return None
