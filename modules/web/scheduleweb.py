"""GET /api/schedule/runs?from=YYYY-MM-DD&to=YYYY-MM-DD: the runs of the schedule's jobs over up to six weeks, by day of
the owner's time zone (core/schedspan.py) — the calendar of the schedule page (static/js/schedcal.js). The page asks for
a new period and after the jobs changed, not at every snapshot. 400: not a period."""
import json
from urllib.parse import parse_qs, urlsplit

from core import schedspan


def runs(web, handler):
    asked = parse_qs(urlsplit(handler.path).query)
    try:
        first, last = (asked.get(k, [""])[0] for k in ("from", "to"))
        schedspan.span(first, last)   # before the lock: a wrong address waits for nobody
    except schedspan.Bad as e:
        return 400, json.dumps({"error": str(e)})
    with handler.reading():
        jobs, tz = schedspan.picked(web.tail.reader.state)
    return 200, json.dumps(schedspan.rows(jobs, first, last, tz), separators=(",", ":"))
