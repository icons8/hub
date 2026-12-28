"""An explicit executor pair is the owner's choice: `hub task run … --model M --effort E --for mN` of a session, and
`hub session model … --for mN` on another engine, take the model his own words name (core/modelrule.py unnamed).

By a core that says so (core/spoken.py WORD) the words name a model by its sound too, and only the model has to be named: a
level the session typed and he did not say is not taken and not refused — the usual one stays."""
from core import coretext, i18n, modelrule, spoken
from core.coretext import T
from core.tools import Rejected, card_answer

PAIR_FOR = T("core.reducer.pair_for",
             "an explicit --model/--effort is the owner's choice: add --for mN — his message to you that names this "
             "model (and the level, if you type one): hub task run <name> … --model M --effort E --for mN; otherwise "
             "only --work normal|risky (the pair from Settings → Executors)")
PAIR_UNNAMED = T("core.reducer.pair_unnamed",
                 "{ref}: the owner's words do not name {what} — type the model and level as he named them (the model "
                 "list: hub session model --help), or only --work normal|risky")
PAIR_MODEL = T("core.reducer.pair_model", "the model {model}")
PAIR_EFFORT = T("core.reducer.pair_effort", "the level {effort}")


def named(st, data, word, level="effort"):
    """The event's data, once the owner's words name its pair (owner 08.12: «why can't you raise it right away»: the
    session raises the executor at once on the model he named, without a launch on the pair's engine and a switch after);
    Rejected otherwise. word — tools.owner_word of --for (None: no --for). level "effort" — task.run_requested: only what
    the session typed counts (data["typed"]), the pair of the kind (--work, an agent's own pair) passes as before; "level" —
    session.model_set, where the model `default` (back to the settings) names none."""
    model, effort = (str(x) if x else None for x in _typed(data, level))
    if not (model or effort):
        return data
    if not word:
        raise Rejected(PAIR_FOR)
    msg = st["messages"].get(word.get("message") or "") or {}
    heard = bool(st.get(spoken.WORD))
    text = msg.get("text") or word.get("text") or ""
    missing = modelrule.unnamed(text, model, effort, heard=heard)
    if heard and _left_open(text, model, effort):
        return _usual(data, level)
    if missing:
        raise _refused(data.get("for"), missing[:1] if heard else missing, model, effort)
    return data


def _refused(ref, missing, model, effort):
    what = [PAIR_MODEL.format(model=model) if k == "model" else PAIR_EFFORT.format(effort=effort) for k in missing]
    return Rejected(PAIR_UNNAMED.format(ref=ref, what=coretext.join(*what[:1], *(p for w in what[1:] for p in (", ", w)))))


def _left_open(text, model, effort):
    """The words name the model and no level at all: another level than the typed one is a mistake to correct."""
    return modelrule.unnamed(text, model, effort, heard=True) == ["effort"] and not modelrule.level_said(text, model)


def _usual(data, level):
    """Without the level typed: the kind's own (data["usual"], pair), else none - a session stays on the one it has. For
    a session `default` is the usual one itself (reducer._effort_to), a run knows no such level."""
    if data[level] == "default" and level == "level":
        return data
    data = {k: v for k, v in data.items() if k != level}
    return {**data, level: data["usual"]} if data.get("usual") else data


def pair(kind, typed, session):
    """The pair of an executor (bin/hub pin_flags): the flags typed over the pair of the kind of work. A session's typed level
    goes with the kind's beside it (`usual`): the fold takes that one when the owner's words do not name the typed."""
    usual = kind.get("effort") if session and "effort" in typed else None
    return {**kind, **typed, **({"usual": usual} if usual else {})}


def _typed(data, level):
    """(model, level) the owner's words must name, None - not that one."""
    if level == "level":
        return data.get("model") if data.get("model") != "default" else None, data.get("level")
    typed = data["typed"] if isinstance(data.get("typed"), list) else ()
    return tuple(data.get(k) if k in typed else None for k in ("model", "effort"))


def put(send, current, refused, kind, name, data):
    """`hub task run`, `hub session model`: the event goes as any (send — bin/hub put, returns its number; refused —
    the numbers the core refused); a level typed with --for that the owner did not name was not taken — said at once, or the
    session would tell him of a level that is not set."""
    seq = send(kind, name, data)
    level = _typed(data, "level" if kind == "session.model_set" else "effort")[1]
    if seq and seq not in refused and level not in (None, "default") and data.get("for"):
        st = current()
        now = (st.get("runs") or {}).get(name) or st["sessions"].get(name) or {}
        text = (st["messages"].get(data["for"]) or card_answer(st, data["for"]) or {}).get("text") or ""
        # not taken, and by his words: the hub's pair needs no word, a budget lowers a level on its own (core/budget.py)
        if now.get("effort") != level and _left_open(text, data.get("model") if data.get("model") != "default" else None, level):
            print(i18n.t("cli.session.level_usual", ref=data["for"], level=level, name=name))
    return seq
