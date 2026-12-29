"""A stand-in until the branch of the first screen brings the real module (its names are agreed)."""


def new(st):
    return bool(st.get("first_run"))


def on(st):
    return bool((st.get("first_run") or {}).get("on"))


def end(st, ts, why):
    if on(st):
        st["first_run"]["on"] = False
