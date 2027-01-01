"""The calendar of the schedule page in Chrome (static/js/schedcal.js): a day, a week, a month; what survives the redraws of the
snapshots; the way back; a phone; a failed answer; a page read from right to left. The runs themselves — tests/test_schedspan.py."""
import tests  # noqa: F401 — hide the machine's settings (~/.config/hub-core), see tests/__init__.py
import datetime
import json
import os
import time
import unittest
from unittest import mock

from tests.test_web_e2e import PageInChrome

DAY = 86400


class Calendar(PageInChrome):
    lang = "en"

    def setUp(self):
        super().setUp()
        cfg = os.path.join(self.state, "hub-lang.json")
        with open(cfg, "w") as f:
            json.dump({"update": {"enabled": False}, "language": self.lang}, f)
        env = mock.patch.dict(os.environ, {"HUB_CONFIG": cfg})
        env.start()
        self.addCleanup(env.stop)
        # noon of the day after tomorrow, UTC (the owner's zone of a new hub): the tests stand on a day that is not today
        self.day = datetime.datetime.now(datetime.timezone.utc).date() + datetime.timedelta(days=2)
        self.noon = datetime.datetime.combine(self.day, datetime.time(12), datetime.timezone.utc).timestamp()
        for name in ("maps", "docs"):
            self.ev("session.requested", name, session_id=f"s-{name}", cwd="/w", channel="cli", owner=True)
            self.ev("session.started", name, session_id=f"s-{name}")
        self.hub_speaks(self.lang)

    def job(self, jid, session="maps", prompt=None, **when):
        self.ev("schedule.set", jid, session=session, prompt=prompt or f"Task {jid}", channel="cli", owner=True, **when)

    def url(self, query=""):
        return {"go": f"http://127.0.0.1:{self.port}/#/schedule{query}"}

    def ready(self, sel=".cal-job"):
        return {"until": f"!!document.querySelector({json.dumps('main ' + sel)})", "ms": 15000}

    def all_ok(self, got):
        self.assertEqual([s for s in got if s.get("until") is False or s.get("until") is None and "until" in s], [], got)
        return [s["eval"] for s in got if "eval" in s]

    COUNT = ("{ const real = window.fetch; window.__asked = []; window.fetch = (u, i) => {"
             " if (String(u).includes('/api/schedule/runs')) { window.__asked.push(String(u));"
             "  if (window.__busy) return Promise.resolve(new Response('busy', { status: 503 })); } return real(u, i); }; }")

    def test_a_press_opens_the_day_with_the_row_and_back_returns_the_week(self):
        self.job("maps-1", at=self.noon, prompt="Check the tiles. The whole story of the tiles")
        for i in range(9):   # the week does not hold them by name: one line above the grid
            self.job(f"daily-{i}", cron=f"{i} 9 * * *")
        self.job("often", every="10m")
        self.job("docs-1", session="docs", at=self.noon + 3600)
        got = self.page(self.url(), {"until": "!!document.querySelector('main .sched-view')", "ms": 15000},
                        {"eval": "[document.querySelector('.sched-view [aria-pressed=true]').textContent, !!document.querySelector('.sched-cal')]"},
                        self.url(f"?view=week&date={self.day}"), self.ready(),
                        {"eval": "[...document.querySelectorAll('.cal-job')].map((n) => n.title)"},
                        {"eval": "[...document.querySelectorAll('.cal-fold')].map((n) => n.textContent)"},
                        {"eval": "document.querySelector('main .feed').scrollTop = 40; document.querySelector('.cal-job').focus(); document.querySelector('.cal-job').click()"},
                        {"until": "document.activeElement?.matches('.job summary')", "ms": 5000},
                        {"eval": "[location.hash.split('?')[1], document.activeElement.closest('details').open, document.querySelector('.sched-view [aria-pressed=true]').textContent, document.querySelectorAll('main .job').length]"},
                        {"eval": "history.back()"}, {"until": "document.activeElement?.matches('.cal-job')", "ms": 5000},
                        {"eval": "[location.hash.split('?')[1], document.activeElement.title.includes('Check the tiles')]"})
        first, names, folds, day, back = self.all_ok(got)
        self.assertEqual(first, ["List", False], "the menu's address opens the list")
        self.assertEqual([n.split(" ", 2)[2] for n in names], ["Check the tiles", "Task docs-1"])
        self.assertEqual(folds, ["Every day (9)", "Many times a day (1)"])
        self.assertEqual(day, [f"view=day&date={self.day}", True, "Day", 11])
        self.assertEqual(back, [f"view=week&date={self.day}", True])

    def test_the_snapshots_keep_what_is_open_and_ask_nothing(self):
        # the page is redrawn about once a second: the nodes stay (a hover, a tooltip), the runs are asked for once,
        # and once more when the jobs changed
        self.job("maps-1", at=self.noon)
        self.job("maps-2", at=self.noon + 3600)
        redraw = ("(async () => { const s = await import('/static/js/state.js'); for (let i = 0; i < 20; i++) { s.render(); await new Promise((r) => setTimeout(r, 10)); }"
                  " window.__drawn = (window.__drawn || 0) + 1; })(), 1")
        got = self.page({"go": "about:blank"}, {**self.url(f"?view=week&date={self.day}"), "init": self.COUNT}, self.ready(),
                        {"eval": "window.__n = [...document.querySelectorAll('.cal-cell, .cal-job, .cal-top, .sched-view')]; document.querySelectorAll('.cal-job')[1].focus(); 1"},
                        {"eval": redraw}, {"until": "window.__drawn === 1", "ms": 5000},
                        {"eval": "[window.__n.every((n) => n.isConnected), document.activeElement === document.querySelectorAll('.cal-job')[1], window.__asked.length]"})
        self.assertEqual(self.all_ok(got)[-1], [True, True, 1])
        got = self.page(self.url(f"?view=day&date={self.day}"), self.ready(".sched-cal .job"),
                        {"eval": "document.querySelectorAll('main .job summary')[1].click(); document.querySelectorAll('main .job summary')[1].focus(); window.__row = document.activeElement; 1"},
                        {"eval": redraw}, {"until": "window.__drawn === 2", "ms": 5000},
                        {"eval": "[document.activeElement === window.__row, window.__row.parentNode.open, window.__asked.length]"})
        self.assertEqual(self.all_ok(got)[-1], [True, True, 2])
        self.job("maps-3", at=self.noon + 7200)
        got = self.page({"until": "document.querySelectorAll('main .job').length === 3", "ms": 15000},
                        {"eval": "[document.activeElement === window.__row, window.__row.parentNode.open, window.__asked.length]"})
        self.assertEqual(self.all_ok(got)[-1], [True, True, 3])

    def test_the_session_and_the_steps_keep_the_view(self):
        self.job("maps-1", at=self.noon)
        self.job("docs-1", session="docs", at=self.noon)
        where = {"eval": "[location.hash, history.length]"}
        after = str(self.day + datetime.timedelta(days=1))
        got = self.page(self.url(f"?view=day&date={self.day}"), self.ready(".sched-cal .job"), where,
                        {"eval": "document.querySelector('.cal-step.next').click(); 1"}, where, {"wait": "Nothing is scheduled for this day"},
                        {"eval": "document.querySelector('.cal-step.prev').click(); 1"}, self.ready(".sched-cal .job"),
                        {"eval": "[...document.querySelectorAll('.job .who')].find((a) => a.hash.includes('docs')).click(); 1"},
                        {"until": "document.querySelectorAll('.sched-cal .job').length === 1", "ms": 5000}, where,
                        {"eval": "document.querySelector('.sched-pick-x').click(); 1"},
                        {"until": "document.querySelectorAll('.sched-cal .job').length === 2", "ms": 5000}, where)
        start, _, turned, _, _, mine, _, cleared = self.all_ok(got)
        self.assertEqual(start[0], f"#/schedule?view=day&date={self.day}")
        self.assertEqual(turned, [f"#/schedule?view=day&date={after}", start[1]], "a step replaces the entry of the history")
        self.assertEqual(mine, [f"#/schedule/docs?view=day&date={self.day}", start[1] + 1])
        self.assertEqual(cleared[0], start[0])

    def test_today_folds_what_has_passed_and_draws_the_line_of_now(self):
        now = time.time()
        self.j.append("schedule.set", "maps-1", {"session": "maps", "prompt": "Task maps-1", "every": 4 * 3600 * 2, "channel": "cli", "owner": True}, ts=now - 3 * DAY)
        got = self.page(self.url("?view=day"), {"until": "!!document.querySelector('main .cal-now')", "ms": 15000},
                        {"eval": "(() => { const ul = document.querySelector('.sched-cal ul.jobs'), l = [...ul.children], i = l.findIndex((n) => n.matches('.cal-now'));"
                                 " const fold = ul.querySelector('.cal-passed button'); fold?.click(); return [l.slice(0, i).every((n) => n.matches('.cal-passed')), l.slice(i + 1).every((n) => !n.matches('.past')), !!fold]; })()"},
                        {"eval": "[...document.querySelectorAll('.sched-cal li')].map((n) => n.className)"})
        above, order = self.all_ok(got)
        self.assertEqual(above[:2], [True, True])
        if above[2]:   # just after midnight nothing has passed yet
            self.assertEqual(order[:2], ["cal-passed", "job past"])

    def test_a_phone_has_dots_and_the_rows_of_the_chosen_day(self):
        self.job("maps-1", at=self.noon)
        for i in range(4):
            self.job(f"docs-{i}", session="docs", at=self.noon + 60 * i + 60)
        self.job("daily", cron="0 9 * * *")
        other = self.day + datetime.timedelta(days=1)
        if other.month != self.day.month:
            other = self.day - datetime.timedelta(days=1)
        got = self.page({"size": [390, 844]}, self.url(f"?view=month&date={other}"), self.ready(".cal-dots i"),
                        {"eval": f"document.querySelector('[data-focus=\"d:{self.day}\"]').querySelectorAll('.cal-dots i').length"},
                        {"eval": f"document.querySelector('[data-focus=\"d:{self.day}\"]').click(); 1"},
                        {"until": "document.querySelectorAll('.sched-cal .job').length === 5", "ms": 5000},
                        {"eval": f"[document.querySelector('.cal-cell.on .cal-date').dataset.focus === 'd:{self.day}', document.querySelector('.cal-to').textContent,"
                                 " document.documentElement.scrollWidth <= innerWidth, getComputedStyle(document.querySelector('.sched-view [data-v=week]')).display]"},
                        self.url(f"?view=week&date={self.day}"), {"until": "document.querySelectorAll('.sched-cal .job').length === 6", "ms": 8000},
                        {"eval": "document.querySelector('.sched-view [aria-pressed=true]').textContent"})
        dots, _, chosen, view = self.all_ok(got)
        self.assertEqual(dots, 3)
        self.assertEqual(chosen, [True, "1 more daily job", True, "none"])
        self.assertEqual(view, "Day", "a week of a link opens its day on a phone")

    def test_a_failed_answer_is_told_and_asked_again(self):
        self.job("maps-1", at=self.noon)
        got = self.page({"go": "about:blank"}, {**self.url(f"?view=week&date={self.day}"), "init": self.COUNT + "window.__busy = 1;"},
                        {"wait": "The runs of these days did not load", "ms": 15000},
                        {"eval": "[document.querySelectorAll('.cal-cell').length, document.querySelectorAll('.cal-fold').length]"},
                        {"eval": "window.__busy = 0; [...document.querySelectorAll('main button')].find((b) => b.textContent === 'Try again').click(); 1"}, self.ready(),
                        {"eval": "document.querySelector('main .cal-none')"})
        self.assertEqual(self.all_ok(got), [[7, 0], 1, None], got)

    def test_the_arrows_walk_the_days(self):
        self.job("maps-1", at=self.noon)
        at = "document.activeElement.dataset.focus"
        got = self.page(self.url(f"?view=month&date={self.day}"), self.ready(),
                        {"eval": f"document.querySelector('[data-focus=\"d:{self.day}\"]').focus(); [...document.querySelectorAll('.cal-grid button')].filter((b) => b.tabIndex === 0).length"},
                        {"key": "ArrowDown"}, {"eval": at}, {"key": "ArrowUp"}, {"key": "ArrowRight"}, {"eval": at}, {"key": "Home"}, {"eval": at})
        stops, job, right, home = self.all_ok(got)
        self.assertEqual((stops, job), (1, f"r:maps-1:{self.day}"))
        self.assertEqual(right, f"d:{self.day + datetime.timedelta(days=1 if self.lang == 'en' else -1)}" )
        self.assertTrue(home.startswith("d:"), home)


    def test_the_first_day_is_the_hubs_not_the_browsers(self):
        # the switch wrote the browser's day into the address before the hub's zone was known: a browser half a day away opened
        # the day before or after; entered again (Settings may have changed the zone), the runs are asked for anew
        self.job("maps-1", at=self.noon)
        self.job("often", every="10m")
        far = "Pacific/Kiritimati" if time.gmtime().tm_hour >= 12 else "Pacific/Pago_Pago"   # +14 and -11: another date than UTC now
        today = datetime.datetime.now(datetime.timezone.utc).date()
        got = self.page({"tz": far}, {"go": "about:blank"}, {**self.url(), "init": self.COUNT}, {"until": "!!document.querySelector('main .sched-view')", "ms": 15000},
                        {"eval": "document.querySelector('.sched-view [data-v=month]').click(); 1"}, self.ready('[data-focus="fold:often"]'),
                        {"eval": "[document.querySelector('.cal-cell.today .cal-date').dataset.focus, document.querySelectorAll('.cal-cell.today').length]"},
                        {"eval": "document.querySelector('.sched-view [data-v=day]').click(); 1"}, {"until": "!!document.querySelector('main .cal-now')", "ms": 5000},
                        {"eval": "window.__was = window.__asked.length; location.hash = '#/s/maps'; 1"}, {"until": "!document.querySelector('.sched-cal')", "ms": 5000},
                        {"eval": "location.hash = '#/schedule?view=day'; 1"}, {"until": "window.__asked.length === window.__was + 1", "ms": 5000})
        self.assertEqual(self.all_ok(got)[1], [f"d:{today}", 1])

    def test_midnight_leaves_the_day_on_the_screen(self):
        # an address without a day: a session picked after midnight turned the page to the next day
        self.job("maps-1", at=self.noon)
        self.job("daily", every="1d")
        day = "document.querySelector('.cal-title').textContent"
        got = self.page({"go": "about:blank"}, {**self.url("?view=day"), "init": "{ const now = Date.now; window.__skip = 0; Date.now = () => now() + window.__skip; }"},
                        {"until": "!!document.querySelector('main .cal-now')", "ms": 15000}, {"eval": day},
                        {"eval": f"window.__skip = {DAY * 1000}; location.hash = '#/schedule/maps?view=day'; 1"},
                        {"until": "document.querySelector('.sched-pick-in')?.value === 'maps' && !document.querySelector('main .cal-now')", "ms": 5000}, {"eval": day},
                        {"eval": "document.querySelector('[data-focus=today]').click(); 1"}, {"until": "!!document.querySelector('main .cal-now')", "ms": 5000}, {"eval": day})
        before, _, after, _, turned = self.all_ok(got)
        today = self.day - datetime.timedelta(days=2)
        turned_year = (today + datetime.timedelta(days=1)).year != today.year   # 31 December: the day is of last year then, and says so
        self.assertEqual(before + (f", {today.year}" if turned_year else ""), after)
        self.assertNotEqual(after, turned)

    def test_a_phone_opens_the_sessions_under_their_field(self):
        # the switch took a row of its own under the field, and the list of the sessions opened below it
        self.job("maps-1", at=self.noon)
        got = self.page({"size": [390, 844]}, self.url(), {"until": "!!document.querySelector('main .sched-view')", "ms": 15000},
                        {"mclick": ".sched-pick-in"}, {"until": "!document.querySelector('.sched-pick-list').hidden", "ms": 3000},
                        {"eval": "(() => { const b = (s) => document.querySelector(s).getBoundingClientRect(); return Math.round(b('.sched-pick-list').top - b('.sched-pick-in').bottom); })()"})
        self.assertLessEqual(self.all_ok(got)[-1], 8)

    def test_the_list_fits_a_narrow_phone_and_big_text(self):
        # a paused job's "Hand over to a session..." made the list wider than a 320 px phone; with big text "in 20 min" ran into the
        # job's name: the column of the time did not grow with the text
        self.job("maps-1", at=time.time() + 1230)
        self.job("maps-2", session="docs", at=time.time() + 1230, prompt="Look at the map")
        self.ev("schedule.set", "gone-1", session="nobody", every="1d", prompt="Watch the tiles", channel="cli", owner=True)
        self.j.append("schedule.due", "gone-1", {"slot": time.time() + 30, "channel": "core"}, ts=time.time() + 30)
        fits = ("[!!document.querySelector('main .retarget'), document.querySelector('main .feed').scrollWidth <= document.querySelector('main .feed').clientWidth,"
                " [...document.querySelectorAll('main .job')].every((j) => { const a = j.querySelector('.rel'), b = j.querySelector('.prompt');"
                "  if (!a) return true; const r = document.createRange(); r.selectNodeContents(a); return r.getBoundingClientRect().right <= b.getBoundingClientRect().left; })]")
        for width, scale in ((320, "1.0667"), (390, "1.3333"), (1300, "1.3333")):
            got = self.page({"size": [width, 800]}, {"go": "about:blank"}, {"local": {"hub.textScale": scale}}, self.url(), self.ready(".retarget"), {"eval": fits})
            self.assertEqual(self.all_ok(got), [[True, True, True]], (width, scale))


class RightToLeft(Calendar):
    lang = "ar"

    def test_the_arrows_follow_the_text(self):
        self.test_the_arrows_walk_the_days()


def load_tests(loader, standard, pattern):
    """Only its own tests: a PageInChrome subclass would otherwise run all of PageInChrome's too."""
    return unittest.TestSuite(c(n) for c in (Calendar, RightToLeft) for n in sorted(vars(c)) if n.startswith("test_"))


if __name__ == "__main__":
    unittest.main()
