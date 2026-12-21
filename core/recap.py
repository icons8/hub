"""Proofs and source references for summaries and reviewed results."""
import hashlib
import re
from core import chain, forms, notices, owner, ownerlang, redact, tools
from core import modelrecap, reportquote


def _overtaken(current, turn):
    return current.get("input_turn") and turn != current["input_turn"] and (
        current["state"] in chain.BUSY or any(t[0] == turn for t in current.get("task_turns", ())))


def service_facts(st):
    """A snapshot carried by an older binary can contain the previous start's marker."""
    return bool(st and st.get("started_seq") and st.get("service_facts_seq") == st["started_seq"])


def _line_hash(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _decision_source(text, lang, mid, m):
    if (not text
            or not text.endswith((".", "!")) or text.endswith("...") or redact.mask(text) != text
            or re.search(r"[\\/`@?<>|~{}\[\]=]|\S{40}|\d{10}", text)
            or not lang or ownerlang.detect(text) != ("latin" if lang == "en" else lang)):
        return None
    return [mid, m["read_seq"], _line_hash(text)]


def _recap_decision(st, sess, d, review):
    """Only a public, addressed answer taken by this worker, on this attempt.
    A review may quote it as a prior instruction, never as a new decision."""
    from core import reducer
    mid = modelrecap.delivered_order(st, sess, d, review)
    if not mid:
        return None
    m = st["messages"][mid]
    text = m["text"]
    lang = reducer.known_lang(st)
    if notices.guarded(st):
        # A long private tail must never be copied on the strength of the
        # projected prefix. The shared row contains at most 700 characters.
        if len(" ".join((mid + " " + text).split())) > 700 or len(text) > reducer.MD_SCAN:
            return None
        lines = text.split("\n")
        if any(not line.isprintable() or reducer.NOT_GIST.match(line) for line in lines):
            return None
    elif len(text) > 240 or not text.isprintable() or reducer.NOT_GIST.match(text):
        return None
    return _decision_source(text, lang, mid, m)


def _decision_line(st, decision):
    m = st["messages"][decision[0]]
    return f"{m['mail_task']} {m['id']} → {m['session']}: {m['text']}"


def _guarded_recap(st, sess, ev, data, ready, due):
    from core import reducer
    if data.get("cut") and not notices.once(st):
        return ready
    report = ready or _report_recap(st, sess, data, ev["ts"])
    line = _decision_line(st, due["decision"]) if due.get("decision") else ""
    if notices.once(st):
        ready = reportquote.prepare(st, sess, data, due, report, line, reducer.known_lang(st))
    elif report:
        ready = _public_excerpt(report, line, sess["name"], ev["seq"])
    if ready:
        due["prepared"] = _line_hash(ready)
    return ready


def _include_prior_review(prior, keep, lines):
    if prior:
        keep.update((0, len(prior) - 1))
    keep.update(i for i, line in enumerate(lines) if "|" in line)


def _fallback_reference(lines, link, prior):
    last = lines[-1]
    if len(last) + len(link) + 1 > 600:
        last = "…" + last[-(598 - len(link)):]
    first = lines[len(prior)]
    if first != last and len(first) + len(last) + len(link) + 2 <= 600:
        return f"{first}\n{link}\n{last}"
    return f"{link}\n{last}"


def _public_excerpt(report, decision, name, seq):
    """Stay within the host's 600 characters. Quote only whole source units,
    keep table rows together and make each omitted run visible."""
    whole = (decision + "\n" if decision else "") + report
    if len(whole) <= 600:
        return whole
    # One paragraph can be longer than the entire budget. Preserve its
    # sentence boundaries, including the author's final disposition.
    def units(text):
        parts = text.split("\n")
        for i, line in enumerate(parts):
            if "|" not in line and (len(line) > 240 or 0 < i < len(parts) - 1):
                yield from re.split(r"(?<=[.!]) +", line)
            else:
                yield line

    prior = list(units(decision)) if decision else []
    lines = [*prior, *units(report)]

    def render(indices):
        out = []
        last = -1
        for i in sorted(indices):
            if i != last + 1:
                out.append("…")
            out.append(lines[i])
            last = i
        if last != len(lines) - 1:
            out.append("…")
        return "\n".join(out)

    # The first and last lines of each source, all rows of any table, then
    # other complete facts. Never turn a later order into part of a report.
    keep = {len(prior), len(lines) - 1}
    _include_prior_review(prior, keep, lines)
    if len(render(keep)) > 600:
        # A long commentary column need not displace a row's identity
        # and value. Omit only trailing cells and explicitly mark the gap.
        for i in sorted(keep, key=lambda n: (-len(lines[n]), n)):
            cells = lines[i].split("|")
            if len(cells) >= 3:
                lines[i] = "|".join(cells[:2]) + "| …"
                if len(render(keep)) <= 600:
                    break
    if len(render(keep)) > 600:
        # Explicit source reference when even the table and endpoints exceed
        # the bound. Never cut the last words off to make a row look complete.
        link = f"… #{seq} hub show {name} --full"
        return _fallback_reference(lines, link, prior)
    # Give identifiers priority over other prose, without interpreting a
    # code or assigning it an outcome. Render selected quotes in source order.
    distinct = dict.fromkeys(lines[i] for i in keep)
    codes = [set(re.findall(r"\b[^\W\d_]+[-_.]?\d+\b", line)) for line in lines]
    included = set().union(*(codes[i] for i in keep))
    priority = sorted(reversed(range(len(lines))), key=lambda i: (-len(codes[i] - included), not codes[i]))
    for i in priority:
        if lines[i] in distinct:
            continue
        distinct[lines[i]] = None
        if len(render(keep | {i})) <= 600:
            keep.add(i)
    return render(keep)


def review_excerpt(lines, choices):
    """Keep the original order, attribution, author's gist and final outcome.
    The model only prioritises additional complete lines. Mark every gap."""
    def render(indices):
        parts = []
        for i in sorted(indices):
            if i and i - 1 not in indices:
                parts.append("…")
            parts.append(lines[i])
        return "\n".join(parts)

    keep = {0, 1, len(lines) - 1}
    for i in choices:
        if 1 < i < len(lines) - 1 and i not in keep and len(render(keep | {i})) <= 600:
            keep.add(i)
    return render(keep)


def _quoted_review(text, quotes):
    """Every visible block is contiguous. A gap must be visible, even
    between identical rows. Check both ends of the report independently."""
    if not isinstance(text, str) or len(text) > 600:
        return False
    blocks = [[_line_hash(line) for line in block.split("\n")] for block in text.split("\n…\n")]
    if blocks[0][:2] != quotes[:2] or blocks[-1][-1] != quotes[-1]:
        return False
    if len(blocks) == 1:
        return blocks[0] == quotes
    if blocks[0] != quotes[:len(blocks[0])] or blocks[-1] != quotes[-len(blocks[-1]):]:
        return False
    start = len(blocks[0]) + 1
    end = len(quotes) - len(blocks[-1])
    for block in blocks[1:-1]:
        while start < end and quotes[start:start + len(block)] != block:
            start += 1
        start += len(block) + 1
    return start <= end


def _recap_source(st, sess, seq, task):
    source, d = modelrecap.context(st, sess, seq, task)
    if modelrecap.enabled(st):
        modelrecap.revision(st, source, sess, d)
    elif notices.evidence(st) and len(source.get("orders", {})) <= 1:
        decision = _recap_decision(st, sess, d, task)
        if decision:
            source["decision"] = decision
    if notices.guarded(st) and d:
        reportquote.revision(st, source, d, sess)
    return source


def _recap_identity(sess):
    due = dict(sess.get("recap_due") or {})
    return due


def current_recap(st, name, data, now):
    """Before journal publication and on replay. A stale answer must not
    appear as a fresh line in the timeline, even for an instant."""
    sess = st["sessions"].get(name) or {}
    due = _recap_identity(sess)
    prepared, quotes = due.pop("prepared", None), due.pop("quotes", None)
    text = data.get("text") or ""
    if not modelrecap.matches(st, prepared, text):
        return False
    if quotes and not _quoted_review(text, quotes):
        return False
    return bool(service_facts(st) and due and due["seq"] == data.get("recap_of") and sess["state"] == "idle"
                and not sess.get("pending") and not owner.open_asks(sess, now)
                and not any(m["session"] == name and m["state"] in ("queued", "typing") for m in st["messages"].values())
                and due == _recap_source(st, sess, due["seq"], due["task"]))


def _task_under_review(sess, ev, data, review, d, msg):
    if review:
        if d["by"] == sess["name"] and msg.get("report_turn") == d["attempt_seq"] \
                and msg.get("state") == "delivered" and msg["id"] == f"m{d['report_seq']}x1" \
                and (forms.sender(msg) or {}).get("name") == d["session"]:
            return d["id"]
    elif d["session"] == sess["name"] and d["attempt_seq"] == sess["turn_seq"] and d["report_seq"] == ev["seq"] \
            and d["reply"] == data.get("text"):
        return d["id"]
    return None


def _report_task(st, sess, ev, data):
    """Only the author's own hand-in, or the direct setter's turn on that exact report."""
    if not notices.mail(st) or ev.get("src") != "host" or not data.get("turns") \
            or (sess.get("turn_seq") or 0) <= st["started_seq"]:
        return None
    msg = st["messages"].get(sess.get("turn_marker")) or {}
    review = msg.get("cause") == forms.RESULT
    d = st["delegations"].get(msg.get("task") if review else msg.get("delegation"))
    if not reportquote.valid_state(st, d, review) or not d.get("report_seq") or d["report_seq"] != d.get("replied_seq") \
            or not notices.assignment(st, d, d.get("by")) or not d.get("attempt_seq") \
            or not d.get("setter_sid") or d["setter_sid"] != st["sessions"][d["by"]].get("session_id"):
        return None
    return _task_under_review(sess, ev, data, review, d, msg)


def _review_table(st, rule, reducer, lines, redact):
    if any(i != rule and reducer.MD_TABLE_RULE.fullmatch(line) for i, line in enumerate(lines)):
        return None
    summary = "\n".join(reducer.strip_markup(line).strip() for i, line in enumerate(lines) if i != rule)
    lang = reducer.known_lang(st)
    if not lang or ownerlang.detect(summary) != ("latin" if lang == "en" else lang) or not summary.endswith((".", "!")) \
            or summary.endswith("...") or redact.mask(summary) != summary:
        return None
    return summary


def _summarize_report(st, table, lines, reducer, redact):
    rule = None
    if table:
        width = lines[table[0]].count("|")
        if len(table) < 3 or not table[0] or table[-1] - table[0] + 1 != len(table) or width < 3 \
                or not reducer.MD_TABLE_RULE.fullmatch(lines[table[1]]) or any(lines[i].count("|") != width for i in table):
            return None
        rule = table[1]
    return _review_table(st, rule, reducer, lines, redact)


def _unsuitable_report(sess, data, now, text, reducer, redact):
    return (data.get("cut") or sess["state"] != "idle" or sess.get("pending") or sess.get("background") \
            or tools.waiting_now(sess) or owner.open_asks(sess, now) or len(text) > reducer.MD_SCAN \
            or not reducer.result_gist(text) or redact.mask(text) != text)


def _malformed_result(line, reducer):
    return (not line.isprintable() or line != line.strip() or (reducer.NOT_GIST.match(line) and not line.startswith("|")))


def _report_recap(st, sess, data, now):
    """The author's own gist with all supporting details if they fit.
    Never crop a result, infer approval or replace the watchdog's check."""
    from core import reducer
    from core import redact
    text = (data.get("text") or "").strip()
    if _unsuitable_report(sess, data, now, text, reducer, redact):
        return None
    plain = re.sub(r"`([A-Za-z][A-Za-z0-9_-]{0,20})`", r"\1", text)
    if re.search(r"[\\/`@?<>~{}\[\]=]|\S{40}|\d{10}", plain):
        return None
    lines = [line for line in plain.split("\n") if line]
    if not lines or lines[-1].startswith("|"):
        return None
    for line in lines:
        if _malformed_result(line, reducer):
            return None
        if "|" in line and not (line.startswith("|") and line.endswith("|")):
            return None
    # A row can hold the only warning. Keep headers and cells as well as
    # prose, dropping only the presentation rule of a well-formed table.
    table = [i for i, line in enumerate(lines) if line.startswith("|")]
    return _summarize_report(st, table, lines, reducer, redact)


def _combine_status(step, report, reducer, redact, lang):
    if len(step) >= 200 or len(report) + len(step) > 380:
        return None
    for text in (report, step):
        if not text or not text.isprintable() or reducer.NOT_GIST.match(text) or text.endswith((":", "…", "...")) \
                or re.search(r"[\\/`@?<>|{}\[\]=]|\S{40}|\d{10}", text) or redact.mask(text) != text \
                or not lang or ownerlang.detect(text) != ("latin" if lang == "en" else lang):
            return None
    return report if step in report else report + "\n" + step


def _waiting_summary(st, sess, reducer, i18n, report, redact):
    lang = reducer.known_lang(st)
    w = tools.waiting_now(sess)
    if w and w.get("turn") == sess["turn_seq"]:
        step = w["text"].strip()
    elif not w and lang:
        d = notices.pending_executor(st, sess)
        if not d:
            return None
        step = i18n.tr(lang, "cli.task.show_with_executors", names=f"{d['id']} {d['session']}")
    else:
        return None
    return _combine_status(step, report, reducer, redact, lang)


def _waiting_recap(st, sess, data, now):
    """A coordinator can already have supplied both the complete status and the
    next step to the owner. Never excerpt a report or use tool or inbox text.
    The independent check for an owner decision still sees the entire result."""
    from core import reducer
    if not notices.dispatch(st) or not notices.coordinator(sess) or data.get("engine") != "codex" \
            or not data.get("turns") or sess.get("state") != "idle" or sess.get("pending") \
            or sess.get("background") or owner.open_asks(sess, now):
        return None
    if (sess.get("turn_seq") or 0) <= st["started_seq"]:
        return None
    from core import i18n, redact
    report = (data.get("text") or "").strip()
    if notices.mail(st):
        # A single formatted identifier is plain text. Never strip code spans
        # containing arguments, expressions, paths or additional lines.
        report = re.sub(r"`([A-Za-z][A-Za-z0-9_-]{0,20})`", r"\1", report)
    if not report or len(report) > 240:
        return None
    return _waiting_summary(st, sess, reducer, i18n, report, redact)
