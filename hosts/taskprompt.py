"""Instructions for sessions which hand off assignments."""

# for sessions that hand work off (not executors, nor the liaison: no executors of their own), on Claude and Codex
# alike (owner decision 2026-11-18): a hub on Codex ran three reviews the owner asked for as Codex subagents after its
# `hub task run --model` was refused; they are not in the session list, and the owner took the work for stopped.
# evals/prompts/helpers-rule.json
_START = ("Work you hand off — one whose result the owner or whoever set it waits for (a task, an investigation, an "
          "edit, a review) — goes to the hub's executors (`hub task run`): the owner sees them in the session list. ")
_END = ("Your own helper agents (the Agent tool, Codex subagents) are for support work inside your turn — a search, "
           "reading, a parallel check — and you gather what they found yourself in the same turn. A refused `hub task "
           "run` is fixed as the refusal says, or reported to whoever set the task; its work does not move to helpers.")

_CONTRACT = ("For a new Git copy use `--hand-in branch` for separate integration or `--hand-in research` for no changes. "
           "Default is merge. To reuse declared outputs (`--steps tests:int --result files:int`), use "
           "`hub task after … --use d12.tests,d12.result`. Confirm with `hub task done d12 --success SEQ` only after independent review. ")
HELPERS = _START + _END


def helpers(host):
    """Match the task protocol that was selected for this launch."""
    if getattr(host, "model_recap", None) == "pair" or getattr(host, "coordination_efficiency", False) is True:
        return _START + _CONTRACT + _END
    return HELPERS
