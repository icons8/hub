"""What an event means for the parts of the state that watch the others, read once the event is folded (reducer.reduce)."""
from core import errands, questions, resume


def follow(st, ev):
    questions.settle(st, ev)   # the cards that left their session: answered or closed (core/questions.py)
    errands.follow(st, ev)     # what it means for the errands of the voice (core/errands.py)
    resume.follow(st, ev)      # and for the matters chosen on "What should we continue?" (core/resume.py)
