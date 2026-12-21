"""Load the coordination rules with their readers, including during an in-place update."""
import json
import os

from core import langdata


def _rules():
    data = langdata.load("ru")
    # A running part may already have the previous release's language data.
    # Read the matching file once, without changing that process's shared cache.
    if not ({"report_language", "receipt_language"} <= data.keys()
            and {"task_ack", "fyi_ack"} <= data.get("words", {}).keys()):
        with open(os.path.join(langdata.ROOT, "ru.json"), encoding="utf-8") as source:
            data = json.load(source)
    words = data["words"]
    ack, fyi = words["task_ack"], words["fyi_ack"]
    if not isinstance(ack, str) or not ack or not isinstance(fyi, list) or not fyi:
        raise ValueError("Invalid task acknowledgements in ru.json")
    return data["report_language"], data["receipt_language"], ack, fyi


REPORT, RECEIPT, TASK_ACK, FYI_ACKS = _rules()
