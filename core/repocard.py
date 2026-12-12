"""The card "make this folder a git repository" (core cards of the owner: the answer is a fact, the work is the core's).

A specialist or direction in a folder that is not git works by itself: executors there would share one folder and could
overwrite each other's files, and the core gives an executor its own copy only of a repo with a commit (core/minihub.py).
The owner who gives such a session a number of executors (`session.parallel_set`, N >= 1) gets a card instead of a
silent "solo": make the folder a repository now (git init and a first commit of its files), so each executor works in its
own copy. «Yes» — the core does it (hosts/worktree.make_repo, in the background; the result is the fact
session.repo_made, and a failure goes to the owner as a notice with git's own line), and the next folder check turns the
session into a mini-hub as for any git folder. «Not now», closing the card or words — nothing changes: the session stays
alone.

The card is an ask of the hub (the owner reads it there; the session itself when the hub has none) with the mark
hubbus.kind "repo", the way the bus cards are (core/busstate.card_answered): only the owner's buttons answer it, never
words, and the hub does not answer it for an owner who is away. One card per session at a time; setting the number
again asks again. The text is in the owner's language (the fold keeps what it formats, as the bus cards do).

Never offered: for the liaison and a hub (they are no mini-hubs), for a folder git cannot read (folder_error), for a
repo without commits (a first commit is the owner's), and for a folder inside a repository (git sees that repo, there
is nothing to make: the executors get copies of it, as always). The folder is checked once more when the core makes the
repository, with the same refusals, and a size limit (hosts/worktree.REPO_FILES, REPO_BYTES).
"""
from core import executors, i18n, minihub, questions

KIND = "repo"
YES, NO = "yes", "no"


def wanted(st, sess):
    """The owner's number of executors for this session is a reason to ask: a specialist or direction whose folder the
    core found not to be git (solo_auto), git answers for it, and no card is open for it."""
    sess = sess or {}
    return bool(sess.get("cwd")) and sess.get("state") not in minihub.GONE and minihub.lead(sess) \
        and minihub.auto_code(sess.get("solo_auto")) == "none" and not sess.get("folder_error") \
        and not sess.get("repo_ask")


def others(st, sess):
    """The other live sessions of the hub that work in this folder or inside it (one way, like the daemon's
    uncommitted(): a session whose folder is above does not use this one). Its own executors and a critic are not
    among them."""
    top, me = sess.get("cwd"), sess["name"]
    return sorted(n for n, s in st["sessions"].items()
                  if n != me and s.get("cwd") and s["state"] not in minihub.GONE and executors._inside_text(s["cwd"], top)
                  and not executors.reader(st, s) and not (s.get("role") == "executor" and s.get("raised_by") == me))


def form(lang, name, cwd, also):
    """The ask's input and the labels by which the answer is told: {"input": …, "labels": {"yes": …, "no": …}}."""
    t = lambda key, **p: i18n.tr(lang, key, **p)  # noqa: E731
    question = t("core.minihub.repo_question", name=name, cwd=cwd)
    if also:
        question += " " + t("core.minihub.repo_others", who=", ".join(also))
    labels = {YES: t("core.minihub.repo_yes"), NO: t("core.minihub.repo_no")}
    options = [{"label": labels[YES], "description": t("core.minihub.repo_yes_why", name=name)},
               {"label": labels[NO], "description": t("core.minihub.repo_no_why", name=name)}]
    return {"input": {"questions": [{"question": question, "header": t("core.minihub.repo_header"),
                                     "multiSelect": False, "options": options}]}, "labels": labels}


def ask(st, ev, sess):
    """Open the card for sess (wanted checked by the caller)."""
    from core import reducer
    carrier = st["sessions"].get(reducer._hub(st) or "") or sess
    card = form(i18n.state_lang(st) or i18n.SOURCE, sess["name"], sess["cwd"], others(st, sess))
    request_id = f"repo:{sess['name']}:{ev['seq']}"
    carrier.setdefault("asks", []).append({
        "id": f"q{ev['seq']}", "request_id": request_id, "tool": "AskUserQuestion", "input": card["input"],
        "interactive": True, "since": ev["ts"],
        "hubbus": {"kind": KIND, "labels": card["labels"], "session": sess["name"], "of": carrier["name"]}})
    questions.asked(st, ev, carrier, carrier["asks"][-1])
    sess["repo_ask"] = request_id


def withdraw(st, name):
    """The card of session name is not needed any more (it moved, git sees a repo there now): it goes, nothing is asked."""
    sess = (st.get("sessions") or {}).get(name)
    if not sess or not sess.get("repo_ask"):
        return
    for holder in st["sessions"].values():
        for a in list(holder.get("asks") or []):
            if a.get("request_id") == sess["repo_ask"]:
                holder["asks"].remove(a)
                st["owner"]["reminders"].pop(f"q:{holder['name']}:{a['request_id']}", None)
    sess.pop("repo_ask", None)


def answered(st, ev, ask, pick, actions):
    """The owner pressed a button of the card, closed it or wrote words (busstate.card_answered has already taken the card
    off its holder). Only «Yes» does something, and only while it still holds: the session lives, its folder is the one
    asked about and still not git."""
    name = ask["hubbus"].get("session")
    sess = st["sessions"].get(name or "")
    if sess is None:
        return
    sess.pop("repo_ask", None)
    if pick != YES or sess["state"] in minihub.GONE or minihub.auto_code(sess.get("solo_auto")) != "none" \
            or sess.get("folder_error") or not sess.get("cwd"):
        return
    actions.append({"do": "repo_make", "session": None, "name": name, "cwd": sess["cwd"], "of": ev["seq"]})


def made(st, ev, data):
    """session.repo_made (the core, after the background work): ok — the repository stands (or git saw one already: the
    next folder check says so and the session switches); not ok — git's line or the size refusal in why, told to the
    owner; the session stays alone. Actions for the daemon."""
    sess = st["sessions"].get(ev.get("entity") or "")
    if sess is None or data.get("ok"):
        return []
    lang, name = i18n.state_lang(st) or i18n.SOURCE, sess["name"]
    why = str(data.get("why") or "")[:300]
    return [{"do": "owner_notice", "session": None, "source": "minihub", "about": name, "id": f"repo:{name}",
             "title": i18n.tr(lang, "core.minihub.repo_failed_title", name=name),
             "text": i18n.tr(lang, "core.minihub.repo_failed_text", name=name, why=why)}]
