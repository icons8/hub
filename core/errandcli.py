"""`hub errand`: the holder of an errand of the voice control closes it, names when to ask again or gives it to the hub
(core/errands.py; the help is in core/hubhelp.txt)."""
import os
import re

from core import errands, i18n

UNIT = {"m": 1, "h": 60, "d": 1440}


def _usage():
    raise SystemExit(i18n.t("cli.errand.usage"))


def _fact(verb, words):
    """(event type, data) of `hub errand <verb> eN <words…>`."""
    said = " ".join(words).strip()
    if verb == "drop":
        return _drop(words)
    if verb == "later":
        at = re.fullmatch(r"(\d{1,5})([mhd])", said)
        return ("errand.later_requested", {"minutes": int(at[1]) * UNIT[at[2]]}) if at else _usage()
    if verb == "pass":
        return "errand.pass_requested", {"text": said}
    if verb == "done" and said:
        return "errand.closed_requested", {"how": "done", "text": said}
    return _usage()


def _drop(words):
    meant = {"--no-errand": "no_errand", "--cancelled": "cancelled"}
    flags, said = [w for w in words if w in meant], " ".join(w for w in words if w not in meant).strip()
    if len(flags) > 1 or not (said or flags):
        _usage()
    return "errand.closed_requested", {"how": meant[flags[0]] if flags else "not_done", "text": said}


def _list(st, me):
    """The open ones: a session's own; the hub's and the owner's terminal see all."""
    everyone = not me or (st["sessions"].get(me) or {}).get("kind") == "hub"
    rows = [e for e in errands.records(st).values() if e["state"] not in errands.OVER and (everyone or e["to"] == me)]
    for e in rows:
        print(f"  {e['id']:<9} {i18n.t('cli.errand.state.' + e['state']):<14} {e['to']:<16} "
              f"{errands._cut(errands.text_of(st, e), 100)}")
    if not rows:
        print(i18n.t("cli.errand.none"))
    return 0


def main(rest, put, current, rejected):
    if rest in ([], ["list"]):
        return _list(current(), os.environ.get("HUB_SESSION"))
    if len(rest) < 2 or not re.fullmatch(r"e\d+", rest[1]):
        _usage()
    kind, data = _fact(rest[0], rest[2:])
    return 1 if put(kind, rest[1], data) in rejected else 0
