"""What an event means for the parts of the state that watch the others, read once the event is folded (reducer.reduce)."""
from core import errands, questions, resume, teach


def follow(st, ev):
    questions.settle(st, ev)   # the cards that left their session: answered or closed (core/questions.py)
    errands.follow(st, ev)     # what it means for the errands of the voice (core/errands.py)
    resume.follow(st, ev)      # and for the matters chosen on "What should we continue?" (core/resume.py)
    teach.follow(st, ev)       # and for the offers of a direction and of a specialist (core/teach.py)


def renamed(st, old, new):
    """A session has another name now (reducer._rename: at once, or when a busy one is free, with no event of its own)."""
    links = (*(st.get("badge_links") or {}).values(), *(st.get("questions") or {}).values())
    for x in links:   # the thumb's row, a card's link
        if x["session"] == old:
            x["session"] = new
    errands.renamed(st, old, new)
    resume.renamed(st, old, new)
    teach.renamed(st, old, new)
