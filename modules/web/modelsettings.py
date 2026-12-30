"""Session defaults and executor choices from the engines' existing model lists; which rows this hub does not show."""
from core import catalog, engines, modelrule
from core.catalog import EFFORTS
from modules.voice import draft

CODEX = ("codex.model", "codex.effort")
CLEAR_ON_EMPTY = ("model", *CODEX)


def hidden(key, cfg, allowed):
    """Only show the session defaults of engines available on this hub, and the words of a dictation where its recognition
    can give them."""
    if key == "voice.live":
        return not draft.opener(cfg)
    if key in CODEX:
        return engines.CODEX not in allowed
    return key in ("model", "effort") and modelrule.codex_only(cfg)


def session_choices(key, models=None):
    if key == "codex.model":
        if models is None:
            models = [m.removeprefix(engines.CODEX_PREFIX) for m in listed_of(engines.CODEX)[0]]
        return ["", *models]
    return ["", *listed_of(engines.CODEX)[1]]


def validate_choice(key, value, limits, cfg, t):
    """Check a settings enum against its row or the engine's model and effort choices."""
    if key in CODEX:
        if not engines.allows(cfg, engines.CODEX):
            return None, t("web.settings.err_not_allowed")
        limits = session_choices(key)
    if listed_model(key, cfg):
        return (value, None) if modelrule.model_ok(value, cfg) else (None, t("web.settings.cx_e_codex_model"))
    if key.startswith("executors.") and key.endswith(".model") and catalog.known_model(value):
        return value, None   # a full Claude model id
    if key.startswith("executors.") and key.endswith(".effort") and catalog.effort_formed(value):
        valid = known_level(value)
    else:
        valid = value in limits
    if valid:
        return value, None
    return None, t("web.settings.err_choice", choices=", ".join(v or t("web.settings.default") for v in limits))


def choices(cfg, row, value, codex_models):
    """The displayed value and choices, keeping a saved string even if it is no longer listed."""
    key, listed = row[0], row[8]
    if row[2] != "enum":
        return value, None
    if key in CODEX:
        listed = session_choices(key, codex_models)
        value = value if isinstance(value, str) else row[3]
    elif key.startswith("executors."):
        if listed_model(key, cfg):
            listed = codex_choices(cfg, row, codex_models)
        else:
            engine = engines.CODEX if modelrule.codex_only(cfg) else engines.CLAUDE
            listed = [""] + listed_of(engine)[key.endswith(".effort")]
    if isinstance(value, str) and value not in listed:
        listed = [*listed, value]
    return value, listed


def listed_model(key, cfg):
    """An executor model row on a hub entirely on Codex: it offers the Codex models (codex_choices)."""
    return modelrule.codex_only(cfg) and key.startswith("executors.") and key.endswith(".model")


def listed_of(engine):
    """(models, levels) of an engine for the executor rows, as the engine lists them (core/modellist, d3193556): Claude
    Code's models only those the fold takes (catalog.known_model); before its list — its families (modelrule.MODELS);
    the levels — every one a listed model takes (the core's before the list)."""
    from core import modellist, runtime
    state = runtime.state_dir()
    got = (modellist.read(state, engine)[0] if state else None) or []
    order = lambda e: (modellist.ORDER.index(e) if e in modellist.ORDER else len(modellist.ORDER), e)   # noqa: E731
    levels = sorted({e for m in got for e in m["efforts"]}, key=order) or list(EFFORTS)
    if engine == engines.CODEX:
        return [f"codex/{m['id']}" for m in got], levels
    return [m["id"] for m in got if catalog.known_model(m["id"])] or list(modelrule.MODELS), levels


def known_level(value):
    """An executor's level: empty (none of its own) or one a listed model of either engine takes."""
    from core import modellist, runtime
    state = runtime.state_dir()
    return value == "" or value in (modellist.known_levels(state) if state else EFFORTS)


def codex_choices(cfg, row, codex_models):
    """Codex (experimental): the choices of an executor model row on a hub entirely on Codex — its Codex models
    (core/codexcli.models), not Claude's; any other row or hub — its own."""
    if not listed_model(row[0], cfg):
        return row[8]
    return [""] + [f"codex/{m}" for m in codex_models or []]
