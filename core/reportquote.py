"""Bounded excerpts from the author's report. Never infer a decision from
tool output, another role's mail, or an unverified model paraphrase."""
import hashlib
import re

from core import notices, redact
from core.coordlang import REPORT as _RU


# These patterns and the incomplete heading are part of journal replay.
# Always include the original Russian forms, regardless of the current UI language.
LIMIT = 600
# These words only raise the priority of a whole source sentence. Neither
# permissions nor the truth of a status are derived from matching a word.
IMPORTANT = re.compile(
    r"\b(?:no|not|never|cannot|must|only|denied|blocked|forbidden|failed?|rejected|pending|"
    r"withdrawn|cancelled|superseded|unless|except|because|reason|stop|hold|accepted|"
    rf"{_RU['important']})\b", re.I)
# Keep standalone qualifications ahead of optional numbered evidence.
# Repeated table comments still follow the existing table budget.
QUALIFICATION = re.compile(
    r"\b(?:remain(?:s|ing)?|still|yet to|left to|outstanding|unfinished|unresolved|needs?|required|awaiting|"
    r"but|however|caveats?|subject to|provided that|on condition that|"
    rf"{_RU['qualification']})\b", re.I)
CODE = re.compile(r"\b[^\W\d_]+[-_.]?\d+\b")
FORMAT = r"(?:csv|tsv|json|jsonl|yaml|xml|toml|html|txt|pdf|png|jpeg|webp)"
GRANT = re.compile(rf"\b(?:permitted|allowed|approved|authorized|{_RU['grant']})\b", re.I)
DENIAL = re.compile(rf"\b(?:{_RU['cannot']}|forbidden|prohibited|not permitted|denied|{_RU['denial']})\b", re.I)
RECEIPT = re.compile(rf"\b(?:{_RU['receipt']}|received|read)\b", re.I)


def valid_state(st, d, review):
    if not d:
        return False
    if d["state"] == "replied":
        return True
    # A successful close by this reviewing turn precedes its final text.
    # Plain done is not acceptance, including when a newer hand-in exists.
    return bool(notices.once(st) and review and d["state"] == "done"
                and d.get("success_seq") == d.get("report_seq"))


def _units(report):
    for line in report.splitlines():
        if "|" in line:
            yield line
        else:
            yield from re.split(r"(?<=[.!]) +", line)


def _render(rows, selected, title):
    output = [title]
    last = -1
    for i in sorted(selected):
        if i != last + 1:
            output.append("…")
        output.append(rows[i])
        last = i
    if last < len(rows) - 1:
        output.append("…")
    return "\n".join(x for i, x in enumerate(output) if x != "…" or not i or output[i - 1] != "…")


def _required(rows, start):
    keep = {len(rows) - 1}
    if start:
        keep.add(0)
    for i, line in enumerate(rows):
        if IMPORTANT.search(line) or "|" in line or QUALIFICATION.search(line):
            keep.add(i)
    return keep


def _fit_table(rows, keep, title, header):
    # Drop a column heading before dropping any evidence. Only repeated
    # comments can be abbreviated. An exceptional row stays whole.
    table = [i for i in sorted(keep) if "|" in rows[i]]
    if not table or len(_render(rows, keep, title)) <= LIMIT:
        return
    if header and rows[table[0]] == header and not IMPORTANT.search(header):
        keep.discard(table[0])
    for i in table:
        if len(_render(rows, keep, title)) <= LIMIT:
            break
        cells = rows[i].split("|")
        if len(cells) == 3:
            sentences = list(_units(cells[2].strip()))
            if len(sentences) > 1 and len(set(sentences)) == 1 and not IMPORTANT.search(cells[2]):
                rows[i] = "|".join(cells[:2]) + "| …"


def _partial_rows(prior, report):
    # A permission without all its context is not authority to act.
    # A negative restriction must never be clipped into a positive one.
    result = []
    blocked = False
    for line in prior + list(_units(report)):
        if GRANT.search(line) and not re.search(rf"\b(?:not|{_RU['not']}) +(?:permitted|allowed|approved|{_RU['permit']})\b", line, re.I):
            if blocked or DENIAL.search(line):
                return []
            line = "…"
        blocked = blocked or DENIAL.search(line)
        result.append(line)
    return result


def _header(text):
    # The normalizer removes the separator. Only the original Markdown
    # table can prove that its first row was a heading.
    lines = text.splitlines()
    for i, line in enumerate(lines[:-1]):
        if line.startswith("|") and re.fullmatch(r"\|(?:[-: ]+\|)+", lines[i + 1]):
            return line.strip("|").strip()
    return None


def excerpt(report, decision, seq, *, partial=False, lang="en", header=None):
    """Keep the current attributed order, complete rows and closing status.
    If material evidence cannot fit, link to it without a positive headline."""
    whole = (decision + "\n" if decision else "") + report
    if not partial and len(whole) <= LIMIT:
        return whole
    title = (_RU["incomplete"] if lang == "ru" else "Incomplete") + f" … hub show m{seq} --full"
    prior = [decision] if decision else []
    rows = _partial_rows(prior, report) if report else []
    if not rows:
        return title
    keep = _required(rows, len(prior))
    _fit_table(rows, keep, title, header)
    if prior and len(_render(rows, keep, title)) > LIMIT:
        # A recorded decision is a separate, addressable source. Retain
        # attribution and its exact ID instead of clipping the order.
        match = re.match(r"^(d[0-9]+ (m[0-9]+) → [^:]+:)", decision)
        if match:
            rows[0] = f"{match[1]} … hub show {match[2]} --full"
    if len(_render(rows, keep, title)) > LIMIT:
        return title
    return _optional(rows, keep, title, len(prior))


def _optional(rows, keep, title, start):
    # Repeated sentences only save space in the optional portion. Keep
    # restrictions in their original places, never reorder.
    extra = sorted(set(range(len(rows))) - keep,
                   key=lambda i: (i != start, not CODE.search(rows[i]), i))
    seen = {rows[i] for i in keep}
    for i in extra:
        if rows[i] not in seen and len(_render(rows, keep | {i}, title)) <= LIMIT:
            keep.add(i)
            seen.add(rows[i])
    return _render(rows, keep, title)


def _literal(line):
    """Keep numeric, boolean and standard file format checks."""
    value = rf"(?:{FIELD}=(?:[0-9]{{1,6}}|true|false)|format={FORMAT})"
    if re.fullmatch(rf"\| [\w ]{{1,32}} \| ✅ `{value}`(?:, [\w ]{{1,24}})? \|", line):
        return line.strip("|").strip()
    return "" if IMPORTANT.search(line) else "…"


def _metadata(line):
    return re.fullmatch(r"(?:- )?\*\*(?:SHA|Revision)\*\* — `[a-f0-9]{40}`", line) or re.fullmatch(
        r"(?:- )?\*\*[^*]+\*\* — `[\w-]+/[\w-]+`", line.rstrip())


def _formatted(text):
    """A narrowly formatted disposition formerly sent to the model. Omit
    a standalone commit line, never reinterpret paths or code as prose."""
    if len(text) > 4000 or not text.endswith((".", "!")) or redact.mask(text) != text:
        return ""
    rows = []
    for line in text.split("\n"):
        if not line or re.fullmatch(r"\|(?:[-: ]+\|)+", line):
            continue
        if _metadata(line):
            rows.append("…")
            continue
        if not line.isprintable() or line.startswith((">", "#", "    ")):
            return ""
        line = re.sub(r"`([A-Za-z][A-Za-z0-9_-]{0,20}(?:[.]json)?|d[0-9]{1,9}[.]result)`", r"\1", line)
        if line.startswith("|") and line.endswith("|") and "=" in line:
            check = _literal(line)
            if not check:
                return ""
            rows.append(check)
            continue
        if re.search(r"[\\/`@?<>~{}\[\]=]|\S{40}|\d{10}", line):
            return ""
        rows.append(line.strip().strip("|").strip())
    return "\n".join(rows)


COUNT = rf"(?:[1-9][0-9]{{0,2}}|{_RU['count']})"
UNIT = rf"(?:{_RU['unit']}|days?|hours?|minutes?|seconds?)"
REVISION = r"[A-Z]{1,6}[0-9]{1,6}"
CHANGE = _RU["change"].format(unit=UNIT)
PASSED = rf"(?:{_RU['passed'].format(count=COUNT)}|all {COUNT} (?:checks|tests) passed)"
METRIC = re.compile(
    _RU["metric"].format(change=CHANGE, passed=PASSED, revision=REVISION), re.I)
FIELD = r"(?:days|duration|hours|minutes|seconds|timeout|retention|format|public|visible|enabled|readonly)"
VALUE = rf"(?:[0-9]{{1,6}}|true|false|{FORMAT})"
CHECK = rf"`{FIELD}={VALUE}`"
CELL = re.compile(
    _RU["cell"].format(field=FIELD, revision=REVISION, unit=UNIT, value=VALUE), re.I)


def _measurement(line):
    # Only complete data clauses, from a small vocabulary. No arbitrary
    # field names, values, commentary, command output or private inputs.
    if line.startswith("|"):
        cell = CELL.fullmatch(line)
        return cell[1] if cell else None
    if re.fullmatch(rf"- (?:{_RU['checks']}|Checks) (?:— )?{CHECK}(?: PASS)?(?:, {CHECK}(?: PASS)?)*(?: — PASS)?[.]", line):
        return line
    # Validate the entire assertion, including both sides of any gap in
    # a previous excerpt. Never extract a success from a larger clause.
    metric = METRIC.fullmatch(line)
    return " … ".join(filter(None, metric.groups())) if metric else None


def _worker_facts(text):
    """Quote only self-contained check results and restrictions."""
    if len(text) > 4000 or redact.mask(text) != text or re.search(r"(?m)^\s*>|```|~~", text):
        return []
    if GRANT.search(text) and DENIAL.search(text):
        return []
    selected = []
    quoted = re.search(r'["«»“”„‘’]', text)
    for sentence in _units(text):
        line = sentence.removeprefix("**").removesuffix("**")
        if not quoted and (metric := _measurement(line)):
            selected.append(metric)
            continue
        if not re.fullmatch(r"[\w ,`-]{5,200}[.!]", line) or re.search(r"\d|_|[A-Za-z]{20}", line):
            continue
        if re.search(rf"\b(forbidden|prohibited|not permitted|{_RU['worker_restriction']})\b", line, re.I):
            selected.append(line)
    return selected


# New fallback for reports which cannot go through the public prose path.
# All alternatives validate a complete source unit. Only the indicated
# spans are displayable, never the path or revision hash around a fact.
_PATH = r"(?:[\w.-]+[\\/]){1,6}[\w.-]+"
_DAYS = rf"[0-9]{{1,5}} {UNIT}"
_CHANGE = _RU["duration_change"].format(days=_DAYS)
_SETTING = _RU["setting"].format(days=_DAYS)
_STATUS = re.compile(
    _RU["status"].format(count=COUNT, passed=PASSED, revision=REVISION, days=_DAYS, path=_PATH, setting=_SETTING), re.I)
_FIELD_CHANGE = re.compile(
    _RU["field_change"].format(field=FIELD, unit=UNIT, path=_PATH))
_LIMIT_ROW = re.compile(
    _RU["limit_row"].format(field=FIELD, revision=REVISION, unit=UNIT, duration_change=_CHANGE), re.I)
_RESTRICTION = re.compile(
    rf"(?:(?:{_RU['actions']}|merge|push|release|publication|deployment)"
    rf"(?:, | {_RU['conjunction']} | and | )){{1,5}}(?:{_RU['restriction']}|"
    r"(?:are |is )?(?:forbidden|prohibited|not permitted))[.!]?|"
    rf"(?:Do not (?:merge|publish|ship)|{_RU['disposition']})[.]", re.I)
_PENDING = re.compile(_RU["pending"], re.I)
_FAILURE = re.compile(
    rf"(?:{_RU['failure']}|"
    r"(?:build|check|tests?|release|deployment|upload|request|access) (?:failed|blocked|denied|rejected|stopped))[.!]?", re.I)
_FAILURE_MARK = re.compile(rf"\b(?:failed?|error|blocked|denied|rejected|stopped|{_RU['failure_mark']})\b", re.I)
# A list of amounts is only evidence together with its total, exclusion
# and reason. Do not copy the file name, user data or prose from lessons.
_ORDERS = re.compile(
    _RU["orders"].format(revision=REVISION))
_UNCERTAIN = re.compile(
    r"(?m)^\s*>|```|~~|[\"«»“”„‘’']|[?:]\s*$|"
    r"\b(?:if|unless|except|example|incorrect|wrong|false claim|subject to|not (?:true|correct|valid)|"
    r"withdrawn|superseded|revoked|lifted|rescinded|no longer|mistake|in error|"
    rf"{_RU['uncertain']})\b", re.I)


def _extra_check(line):
    if match := _STATUS.fullmatch(line) or _FIELD_CHANGE.fullmatch(line):
        return " … ".join(filter(None, match.groups()))
    if row := _LIMIT_ROW.fullmatch(line):
        return row[1]
    if re.fullmatch(_RU["checks_passed"].format(check=CHECK), line):
        return line
    if re.fullmatch(rf"\| {FIELD} \| {VALUE} \| PASS \|", line):
        return line.strip("|").strip()
    return _measurement(line)


def _safe_body(raw):
    if len(raw) > 4000 or redact.mask(raw) != raw or GRANT.search(re.sub(r"\bnot permitted\b", "", raw, flags=re.I)):
        return ""
    body = re.split(rf"(?m)^(?:### (?:Lessons|{_RU['lessons']})|\*\*(?:Lessons|{_RU['lessons']})\*\*)\s*$", raw)[0]
    if re.search(r"(?m)^(?: {4}| *\t)[ \t]*\S", body):
        return ""
    body = "\n".join(line.strip() for line in body.strip().splitlines())
    if _UNCERTAIN.search(body) or any(row.count("`") % 2 for row in body.splitlines()):
        return ""
    # Never split an inline command or quotation into apparent sentences.
    if any(re.search(r"[.!] +", code) for code in body.split("`")[1::2]):
        return ""
    return re.sub(r"\*\*([^*\n]+[.!])\*\*(?= |$)", r"\1", body, flags=re.M)


def _plain_unit(line):
    line = re.sub(r"^[-*•] +", "", line)
    return re.sub(r"^(\*\*|__)([^*_]+)\1([.!]?)$", r"\2\3", line)


def _negative(line):
    if any(pattern.fullmatch(line) for pattern in (_RESTRICTION, _FAILURE, _PENDING)):
        return line
    error = re.fullmatch(_RU["file_error"], line, re.I)
    return error[1] + " …" if error else None


def _unresolved(line):
    # An unchanged checkout is not an outstanding action.
    line = re.sub(_RU["separate"], "", line, flags=re.I)
    return QUALIFICATION.search(line) or DENIAL.search(line) or re.search(
        rf"\b(?:pending|exceptions?|not|{_RU['unresolved']})\b", line, re.I)


_NUMBER = dict(zip(_RU["numbers"].split(), range(2, 11)))
_DURATION = r"(?:days|duration|hours|minutes|seconds|timeout|retention)"
_CHANGE_RESULT = re.compile(
    _RU["change_result"].format(count=COUNT, revision=REVISION, unit=UNIT), re.I)
_FIELDS_RESULT = re.compile(
    _RU["fields_result"].format(count=COUNT), re.I)
_BOUND = re.compile(
    _RU["bound"].format(revision=REVISION, unit=UNIT, duration=_DURATION), re.I)
_CHECK_PAIR = rf"`(?:{_DURATION}=[0-9]{{1,6}}|format={FORMAT}|(?:public|visible|enabled|readonly)=(?:true|false))`"
_CHECK_TOTAL = re.compile(
    rf"(?:{_RU['checks']}|Checks) (?:— )?({_CHECK_PAIR}(?:, {_CHECK_PAIR})*) [—–-] PASS \(([1-9][0-9]?)/\2\)[.!]?")


def _quantity(unit):
    for pattern in (f"{_RU['day']}|day", f"{_RU['hour']}|hour", f"{_RU['minute']}|minute", f"{_RU['second']}|second"):
        if re.match(pattern, unit, re.I):
            return pattern
    return None  # duration, retention and timeout do not assert a unit


def _consistent(counts, values):
    return (len(set(map(int, counts))) <= 1 and len({n for n, _ in values}) <= 1
            and len({unit for _, unit in values if unit}) <= 1)


def _counted(line, counts, values):
    match = _CHECK_TOTAL.fullmatch(line)
    if not match:
        return None
    fields = [pair.strip("`").split("=") for pair in match[1].split(", ")]
    if len(fields) != int(match[2]) or len(dict(fields)) != len(fields):
        return None
    counts.add(len(fields))
    values.update((int(value), _quantity(key)) for key, value in fields if re.fullmatch(_DURATION, key))
    return line


def _result_units(body, lines, warnings):
    """Keep the omission of an action attached to the explicit prohibition.
    A standalone negation may refer to the checks and must still veto success."""
    offset = 0
    for row in body.splitlines():
        end = offset + sum(1 for part in _units(row) if part)
        for i in range(offset, end - 1):
            if (lines[i].endswith(_RU["forbidden_end"]) and lines[i + 1] == _RU["not_done"]
                    and _RESTRICTION.fullmatch(lines[i])):
                warnings[i] += " " + lines[i + 1]
                warnings[i + 1] = "…"
        offset = end


def _results(lines, plain, warnings):
    counts, values, results = set(), set(), []
    for raw, line, warning in zip(lines, plain, warnings):
        if warning:
            results.append(warning)
        elif change := _CHANGE_RESULT.fullmatch(line):
            counts.add(_NUMBER.get(change[4].lower(), change[4]))
            values.add((int(change[2]), _quantity(change[3])))
            results.append(_extra_check(raw) or change[1])
        elif fields := _FIELDS_RESULT.fullmatch(line):
            counts.add(_NUMBER.get(fields[2].lower(), fields[2]))
            results.append(fields[1])
        elif bound := _BOUND.fullmatch(line):
            actual = int(bound["actual"])
            if int(bound["target"]) <= actual or _quantity(bound["unit"]) != _quantity(bound["requested"]):
                return warnings
            values.update((actual, _quantity(bound[key])) for key in ("field", "unit"))
            results.append(bound[1] + " … " + bound["reason"])
        elif re.search(r"\bPASS\s*\(", line, re.I):
            counted = _counted(line, counts, values)
            if not counted:
                return warnings
            results.append(counted)
        else:
            results.append(_extra_check(raw))
    return results if _consistent(counts, values) else warnings


def _unsafe_result(body, plain, warnings):
    return _FAILURE_MARK.search(body) or GRANT.search(body) or any(
        not warn and _unresolved(line) for line, warn in zip(plain, warnings))


def _fact_rows(raw, extract, extended=False):
    """Keep independent restrictions even on failure. Never print a
    successful check without a following caveat we cannot safely quote."""
    body = _safe_body(raw)
    if orders := _ORDERS.fullmatch(body):
        return [orders[1] + " … " + orders[2]]
    if re.search(rf"\b(?:cancelled|canceled|{_RU['cancelled']})\b", body, re.I):
        return []
    lines = [line for line in _units(body) if line]
    plain = [_plain_unit(line) for line in lines]
    warnings = [_negative(line) for line in plain]
    if extended:
        _result_units(body, plain, warnings)
        if re.search(rf"\b(?:{_RU['hypothetical']}|suppose|hypothetical|disputed)\b", body, re.I):
            return []
    if _unsafe_result(body, plain, warnings):
        return warnings
    if extended:
        return _results(lines, plain, warnings)
    return [warn or extract(line) for line, warn in zip(lines, warnings)]


def _checks(raw, extended=True):
    return [value for value in _fact_rows(raw, _extra_check, extended) if value and value != "…"]


def started(st, version):
    st.pop("report_facts_seq", None)
    st.pop("report_checks_seq", None)
    if version in (1, 2):
        st["report_facts_seq"] = st["started_seq"]
    if version == 2:
        st["report_checks_seq"] = st["started_seq"]


def _worker_report(st, raw):
    if not _fresh(st):
        return _worker_facts(raw)
    return _checks(raw, st.get("report_checks_seq") == st["started_seq"])


def _fresh(st):
    # Old publications were hashed over the previous excerpt. Use the
    # startup event, including when replay begins from a rotated snapshot.
    return bool(st.get("started_seq") and st.get("report_facts_seq") == st["started_seq"])


_REVIEW = re.compile(
    _RU["review"].format(passed=PASSED, revision=REVISION, duration_change=_CHANGE, days=_DAYS), re.I)


def _review_piece(line):
    plain = _plain_unit(line)
    if match := re.fullmatch(_RU["path_change"].format(duration_change=_CHANGE, path=_PATH), plain):
        return "… " + match[1]
    if match := re.fullmatch(_RU["qa_request"], plain):
        return match[1] + " …"
    if _REVIEW.fullmatch(plain):
        return plain
    line = line.replace("**", "")
    if line.startswith("|"):
        if re.fullmatch(_RU["review_label"].format(check=CHECK, format=FORMAT, days=_DAYS), line):
            return line.strip("|").strip()
        if re.fullmatch(_RU["review_value"].format(field=FIELD, value=VALUE, days=_DAYS), line):
            return line.strip("|").strip()
    return _extra_check(line)


def _review_facts(raw):
    rows = _fact_rows(raw, _review_piece)
    kept = {i for i, line in enumerate(rows) if line}
    return _render(rows, kept, "").strip().replace("`main`", "main") if kept else ""


def _current_review(report, raw):
    # _waiting_recap may have appended a wait recorded before acceptance.
    # A review quotes only the author's current statement.
    own = re.sub(r"`([A-Za-z][A-Za-z0-9_-]{0,20})`", r"\1", raw.strip())
    if report.startswith(own + "\n"):
        report = own
    if ".result" not in report and RECEIPT.search(report) and re.search(rf"\b(?:SHA|{_RU['receipt_field']}|inputs?)\b", report, re.I):
        return "\n".join(_without_receipt(unit) for unit in _units(report)), True
    return report, False


def _without_receipt(unit):
    if not RECEIPT.search(unit):
        return unit
    assignment = re.match(_RU["assigned"], unit)
    return assignment[0] + " …" if assignment else "…"


def _prior_checks(st, due, text):
    """Only reuse check clauses already published for the accepted version.
    Never read the values of a dependent task's private inputs."""
    did = due.get("task")
    if not due.get("published") or f"{did}.result" not in text:
        return ""
    d = st["delegations"][did]
    published = st["sessions"][d["session"]]["away"]["text"]
    clauses = [fact.replace(" … ", "\n") for line in published.splitlines() if (fact := _measurement(line))]
    if not clauses:
        return ""
    return f"{did} #{d['success_seq']}\n" + "\n".join(clauses) + "\n…\n"


def _review_text(st, text, decision, due, lang, raw, partial=False):
    # An assignment binding proves availability, not that a tool returned
    # the values. The author may have written before the read completed.
    if re.search(r"\bd[0-9]+[.]result\b", text) and RECEIPT.search(text):
        prior = _prior_checks(st, due, text)
        text = "\n".join(_without_receipt(unit) for unit in _units(text))
        if len(prior) + len(text) + len(decision) < LIMIT - 60:
            text = prior + text
        partial = True
    return excerpt(text, decision, due["seq"], lang=lang, partial=partial, header=_header(raw))


def _review_source(st, report, raw):
    if report:
        return _current_review(report, raw) if _fresh(st) else (report, False)
    text = _formatted(raw.strip())
    if not text and _fresh(st):
        text = _review_facts(raw)
    return text, True


def prepare(st, sess, data, due, report, decision, lang):
    task = st["delegations"].get(due.get("task"))
    raw = data.get("text") or ""
    if data.get("cut"):
        return excerpt("", "", due["seq"], partial=True, lang=lang)
    if task and task["by"] == sess["name"] and (report or lang in ("ru", "en")):
        text, partial = _review_source(st, report, raw)
        return _review_text(st, text, decision, due, lang, raw, partial=partial)
    if report:
        return _review_text(st, report, decision, due, lang, raw)
    if not task:
        return None
    # Never widen the publishing rules for a private worker submission.
    result = _review_text(st, "", decision, due, lang, raw, partial=True)
    if task["session"] == sess["name"] and task.get("report_seq") == due["seq"]:
        heading = f"{task['id']} {task['state']} #{due['seq']}\n" + result
        parts = _worker_report(st, raw)
        whole = "\n…\n".join([heading, *parts])
        return whole if len(whole) <= LIMIT else heading
    return result


def remember(st, sess, due):
    """Retain the source identity across compaction, not the source text.
    Merely preparing a summary never grants another session access."""
    if not notices.once(st) or not due.get("prepared") or not sess.get("session_id"):
        return
    refs = sess.setdefault("report_refs", {})
    refs[f"m{due['seq']}"] = sess["session_id"]
    sess["published_report"] = [due.get("task"), due["seq"], due["prepared"]]
    if len(refs) > 100:
        del refs[next(iter(refs))]


def _published(st, d, sess):
    from core import taskflow
    seq = d.get("success_seq")
    if not seq or d["state"] != "done" or d["by"] != sess["name"] or seq != d.get("report_seq"):
        return None
    worker = st["sessions"].get(d["session"]) or {}
    if not worker.get("session_id") or (worker.get("report_refs") or {}).get(f"m{seq}") != worker["session_id"]:
        return None
    text = (worker.get("away") or {}).get("text") or ""
    proof = [d["id"], seq, hashlib.sha256(text.encode("utf-8")).hexdigest()]
    if worker.get("published_report") == proof and taskflow.verified(st, d, taskflow.recorded_proof(d)):
        return proof


def revision(st, source, d, sess):
    from core import taskmail
    marker = st["messages"].get(sess.get("turn_marker")) or {}
    source["revision"] = taskmail.token([
        d.get("replied_seq"), d.get("last_order"), taskmail.orders(st, d["id"]),
        taskmail.parties(st, d["by"], d["session"]), marker.get("id"), marker.get("report_turn"),
        marker.get("read_seq"), marker.get("state"), sess.get("card_epoch")])
    if notices.once(st):
        source["review"] = [d.get("success_seq"), sess.get("session_id")]
        if proof := _published(st, d, sess):
            source["published"] = proof


def original(st, d):
    """A clipped automatic row cannot reconstruct a full worker report."""
    seq = d.get("report_seq")
    if not notices.once(st) or not seq or d.get("replied_seq") != seq:
        return None
    msg = st["messages"].get(f"m{seq}x1") or {}
    sid = (st["sessions"].get(d["session"]) or {}).get("session_id")
    if (msg.get("task") == d["id"] and msg.get("report_turn") == d.get("attempt_seq")
            and msg.get("session") == d.get("by") and d.get("brief_context") and sid
            and d["brief_context"].get("worker", [])[:2] == [d["session"], sid]):
        return f"m{seq}"


def recovery_command(st, d):
    ref = original(st, d)
    return f"hub show {ref} --full" if ref else f"hub show {d['id']}"


def author(st, sess, ref):
    if sess.get("session_id") and (sess.get("report_refs") or {}).get(ref) == sess["session_id"]:
        return True
    marker = st["messages"].get(ref + "x1") or {}
    job = st["delegations"].get(marker.get("task"))
    return job and job["session"] == sess.get("name") and original(st, job) == ref
