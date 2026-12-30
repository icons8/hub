"""The snapshot's plugin records with their main files as in the manifests: the tag of the address (core/pluginver.py) checked
and taken off."""
import re


def plain(extensions):
    out = []
    for e in extensions:
        main, _, tag = e["main"].partition("?v=")
        if not re.fullmatch(r"[0-9a-f]+-[0-9a-f]+", tag):
            raise AssertionError(f"no tag in the address of {e}")
        out.append({**e, "main": main})
    return out
