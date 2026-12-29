"""The Content-Security-Policy of a file served as it is (/api/file of the page, /raw and /render of "Files", a plugin's
media).

Everything comes with `sandbox`: opened in a tab of its own, an html or an svg is a document of the hub's address and
must have no rights there. A sound or a video is the exception. The browser makes its own player's document for it, with
nothing of the file's in it to run, and that document then asks for the same address again; in a sandbox it has an opaque
origin, its request looks like another site's, and the player stays black. Only a type sent as audio/… or video/… with
nosniff may lose the sandbox; the rest of the policy (no scripts, no foreign addresses) stays."""
SANDBOX = "; sandbox"


def plays(ctype):
    """Whether the browser opens this Content-Type in its own player."""
    return ctype.startswith(("audio/", "video/"))


def policy(csp, ctype):
    """csp — the policy without the sandbox; the one to send with a file of this type."""
    return csp if plays(ctype) else csp + SANDBOX


def framed(page, plain, ctype):
    """The policy of a /render file: page — a report's (its own sandbox), plain — of a file /raw serves; both end so that the
    addresses that may frame the file can follow."""
    return plain + "; frame-ancestors 'self'" if plays(ctype) else page


def headers(base, ctype):
    """The headers of a file (base: sandboxed) for this type."""
    csp = base["Content-Security-Policy"].removesuffix(SANDBOX)
    return {**base, "Content-Security-Policy": policy(csp, ctype)}


def tag_end(ctype):
    """The end of the file's ETag: a browser that kept a video with the sandboxed policy keeps that policy with a 304,
    so a video and a sound have a tag it has not seen."""
    return '-p"' if plays(ctype) else '"'
