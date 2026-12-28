"""/open of a path that leads nowhere (deleted, or outside the project folders): to a browser — a page of "Files" that says
so, names the path and has a way out; to a program — the plain line, as before."""
import html
import os
from urllib.parse import parse_qs

from core import i18n


def asked(query):
    """The path as the address has it, for the page to name: also one the server would not look up."""
    return (parse_qs(query).get("path") or [""])[0]


def answer(static, headers, lang, port, path, embedded):
    """(body, type) of the 404."""
    say = lambda key: i18n.tr(lang, key)
    if "text/html" not in (headers.get("Accept") or ""):
        return say("files.open_not_found"), "text/plain; charset=utf-8"
    with open(os.path.join(static, "lost.html"), encoding="utf-8") as f:
        page = i18n.render_html(f.read(), lang)
    page = page.replace("<html ", f'<html data-hub-port="{port}"' + (" data-embed" if embedded else "") + " ", 1)
    return page.replace("<!-- path -->", html.escape(path[:1000])), "text/html; charset=utf-8"
