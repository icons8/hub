"""A redraw the hub asks for on a long chat: whether anything else gets a turn while it goes. Counters, not times: a loaded
machine changes the times and not the counts."""
import tests  # noqa: F401
import unittest
from tests.test_web_e2e import PageInChrome

ROWS = 40


class FeedRedraw(PageInChrome):
    STATE = {"eval": "import('/static/js/state.js').then((m) => { window.__st = m; }), 1"}

    def chat(self):
        self.ev("session.requested", "maps", session_id="s-maps", cwd="/w")
        self.ev("session.started", "maps", session_id="s-maps")
        for i in range(ROWS):
            self.ev("turn.started", "maps", marker=f"m{i}")
            self.ev("session.said", "maps", text=f"answer-{i:02d}\n\n" + "\n\n".join(f"Point {n} to read." for n in range(50)))
            self.ev("turn.result", "maps", text=f"answer-{i:02d}", is_error=False)
        return ({"go": f"http://127.0.0.1:{self.port}/#/s/maps"}, {"wait": f"answer-{ROWS - 1}"}, self.STATE,
                {"until": "window.__st ? 1 : 0"}, {"sleep": 1000})

    def test_input_gets_a_turn_while_the_hubs_redraw_goes(self):
        # the clock of the page moves 20 ms at every look: a portion of the rows is one row, however fast the machine is
        go = r"""(() => {
          const w = window, st = w.__st, real = performance.now.bind(performance); let ahead = 0;
          performance.now = () => real() + (ahead += 20);
          w.__turns = 0; w.__done = 0; w.__late = null;
          const ch = new MessageChannel();
          const until = Date.now() + 1500;
          ch.port1.onmessage = () => { w.__turns++; if (Date.now() < until) ch.port2.postMessage(0); else { performance.now = real; w.__done = 1; } };
          const was = document.createElement.bind(document);
          // the turns the page gives between two rows of one redraw
          w.__between = 0; let at = -1;
          document.createElement = (...a) => { if (at >= 0 && w.__turns > at) w.__between++; at = w.__turns; return was(...a); };
          st.S.snap = {...st.S.snap, a_new_part: {}};   // what every row may be made of: the turns are not kept (keptturns.js)
          (st.renderSoon || st.renderLive)();
          ch.port2.postMessage(0);
          return 1;
        })()"""
        # (a redraw with nothing new goes first: the turns it kept are built in portions too when a later one needs them all)
        still = "(window.__st.S.snap = {...window.__st.S.snap}, window.__st.renderSoon(), 1)"
        got = self.page(*self.chat(), {"eval": still}, {"sleep": 600}, {"eval": still}, {"sleep": 600}, {"eval": go}, {"until": "window.__done"}, {"eval": "window.__between"},
                        {"eval": "document.querySelectorAll('main .feed [data-key]').length"})
        self.assertGreaterEqual(got[-2]["eval"], ROWS // 2, got[-2:])
        self.assertGreaterEqual(got[-1]["eval"], ROWS)

    def test_an_action_in_the_middle_of_the_hubs_redraw_is_drawn_at_once_and_nothing_is_lost(self):
        # a session appears, the redraw of it has begun, and the owner presses something that draws the chat only: the chat is
        # drawn at once, and the list still gets what the hub sent
        self.page(*self.chat())
        go = r"""(() => {
          const st = window.__st, s = st.S.snap.sessions.find((x) => x.name === 'maps');
          st.S.snap = {...st.S.snap, sessions: [...st.S.snap.sessions, {...s, name: 'fresh-one', session_id: 's-fresh'}]};
          st.renderSoon();
          requestAnimationFrame(() => { st.renderPane(); window.__rows = document.querySelectorAll('main .feed [data-key]').length; });
          return 1;
        })()"""
        got = self.page({"eval": go}, {"until": "document.querySelector('#list').textContent.includes('fresh-one')", "ms": 5000},
                        {"eval": "document.querySelector('#list').textContent.includes('fresh-one')"}, {"eval": "window.__rows"})
        self.assertTrue(got[-2]["eval"], got)
        self.assertGreaterEqual(got[-1]["eval"], ROWS)

    def test_a_row_that_fails_while_it_is_built_ahead_does_not_stop_the_updates(self):
        # the first node a row built ahead asks for is refused, once: the next update of the hub is drawn with no click
        self.page(*self.chat())
        go = r"""(() => {
          const st = window.__st, was = document.createElement; window.__failed = 0;
          document.createElement = function (...a) {
            if (!window.__failed && new Error().stack.includes('/ahead.js')) { window.__failed = 1; throw new Error('a row that fails once'); }
            return was.apply(this, a);
          };
          st.S.snap = {...st.S.snap, a_new_part: {}};   // what every row may be made of: the turns are not kept (keptturns.js)
          (st.renderSoon || st.renderLive)();
          setTimeout(() => {
            document.createElement = was;
            const s = st.S.snap.sessions.find((x) => x.name === 'maps');
            st.S.snap = {...st.S.snap, sessions: [...st.S.snap.sessions, {...s, name: 'fresh-one', session_id: 's-fresh'}]};
            (st.renderSoon || st.renderLive)();
          }, 700);
          return 1;
        })()"""
        got = self.page({"eval": go}, {"until": "document.querySelector('#list').textContent.includes('fresh-one')", "ms": 5000},
                        {"eval": "document.querySelector('#list').textContent.includes('fresh-one')"}, {"eval": "window.__failed"},
                        {"eval": "document.querySelectorAll('main .feed [data-key]').length"})
        self.assertEqual(got[-2]["eval"], 1, got)
        self.assertTrue(got[-3]["eval"], got)
        self.assertGreaterEqual(got[-1]["eval"], ROWS)

    def test_a_session_that_the_redraw_puts_on_the_page_gets_its_feed(self):
        # which session is open is settled by the draw: at an empty address it is the hub once there is one. Its feed is asked
        # for with that same update - on a quiet hub no other one comes, and "Loading the feed" stayed
        self.ev("session.requested", "maps", session_id="s-maps", cwd="/w")
        self.ev("session.started", "maps", session_id="s-maps")
        self.page({"go": f"http://127.0.0.1:{self.port}/#/"}, self.STATE, {"until": "window.__st?.S.snap?.sessions.length ? 1 : 0"},
                  {"sleep": 500})
        for e in (("session.requested", dict(session_id="s-hub", cwd="/h", kind="hub")), ("session.started", dict(session_id="s-hub")),
                  ("turn.started", dict(marker="h1")), ("session.said", dict(text="the hub is here")),
                  ("turn.result", dict(text="the hub is here", is_error=False))):
            self.j.append(e[0], "hub", e[1])
        feed = "document.querySelector('main .feed')?.textContent.includes('the hub is here') ? 1 : 0"
        got = self.page({"until": feed, "ms": 6000}, {"eval": feed}, {"eval": "window.__st.S.cur?.name"})
        self.assertEqual((got[-2]["eval"], got[-1]["eval"]), (1, "hub"), got)

    def test_a_redraw_held_by_a_press_is_not_lost_when_a_part_is_drawn_before_its_timer(self):
        # the rows are being built ahead, the owner presses, something else changes and its redraw is held by the press. The
        # button is up and the chat's part comes a moment before the held redraw's timer: the row built before the change is
        # drawn, and the held redraw is still to come
        self.page(*self.chat())
        go = r"""(() => {
          const st = window.__st, items = st.S.snap.timelines.maps.filter((x) => x.kind === 'out'), was = items[8].text;
          const now = Date.now.bind(Date), later = window.setTimeout.bind(window); let fired = 0;
          window.setTimeout = (f, ms, ...a) => later(f, fired && ms > 100 && ms < 130 ? 1500 : ms, ...a);
          Object.defineProperty(items[8], 'text', {configurable: true, get() {
            if (!fired && new Error().stack.includes('/ahead.js')) {
              fired = window.__fired = 1;
              document.dispatchEvent(new PointerEvent('pointerdown'));
              items[0].text = 'changed-row';
              st.renderLive();
              document.dispatchEvent(new PointerEvent('pointerup'));
              Date.now = () => now() + 105;
            }
            return was;
          }});
          st.S.snap = {...st.S.snap, a_new_part: {}};   // what every row may be made of: the turns are not kept (keptturns.js)
          (st.renderSoon || st.renderLive)();
          return 1;
        })()"""
        row = "document.querySelector('main .feed').textContent.includes('changed-row') ? 1 : 0"
        got = self.page({"eval": go}, {"until": row, "ms": 6000}, {"eval": row}, {"eval": "window.__fired"})
        self.assertEqual((got[-2]["eval"], got[-1]["eval"]), (1, 1), got)

    def test_what_came_while_the_rows_were_built_ahead_is_drawn_by_the_next_redraw(self):
        # the session's own feed arrives between two portions, on the same snapshot: the rows begun before it must not be kept as
        # if they knew of it. The row that changes is one already built; and the redraw after it goes in portions as well
        self.page(*self.chat())
        go = r"""(() => {
          const st = window.__st, items = st.S.snap.timelines.maps.filter((x) => x.kind === 'out'), was = items[8].text;
          window.__fired = 0; window.__ahead = 0;
          Object.defineProperty(items[8], 'text', {configurable: true, get() {
            const from = new Error().stack.includes('/ahead.js');
            if (from) window.__ahead++;
            if (!window.__fired && from) {
              window.__fired = 1;
              st.S.snap.timelines = {...st.S.snap.timelines, maps: [...st.S.snap.timelines.maps]};   // what sync() does: a new list
              window.__where = 'changed-around';
              items[0].text = 'changed-around';
              st.renderSoon();
            }
            return was;
          }});
          st.S.snap = {...st.S.snap, a_new_part: {}};
          st.renderSoon();
          return 1;
        })()"""
        row = "document.querySelector('main .feed').textContent.includes('changed-around') ? 1 : 0"
        got = self.page({"eval": go}, {"until": row, "ms": 6000}, {"eval": f"[{row}, window.__fired]"})
        self.assertEqual(got[-1]["eval"], [1, 1], got)

    def test_a_pixel_the_browser_moves_after_the_pages_own_scroll_is_not_the_owners(self):
        # a layout between two parts of a redraw (a font has arrived, the text above is 2 px shorter) moves the feed before the
        # event of the page's own scroll comes: nobody has touched the page, so the "Last read" line keeps its place
        self.unread_session(steps=3, before=6)
        self.settle()
        moved = ("import('/static/js/state.js').then((m) => { const f = document.querySelector('main .feed'), top = f.scrollTop; m.setScroll(f, top + 40);"
                 " requestAnimationFrame(() => requestAnimationFrame(() => { m.setScroll(f, top); f.scrollTop = top - 2; window.__moved = 1; })); }), 1")
        got = self.page({"go": f"http://127.0.0.1:{self.port}/#/s/a", "feed": "compact"}, {"wait": "New result about the beacon", "ms": 15000},
                        {"until": "!!document.querySelector('.feed .row.newdiv')", "ms": 8000}, {"sleep": 700},
                        {"eval": moved}, {"until": "window.__moved"}, {"sleep": 200}, {"eval": self.GROW % "1.5"}, {"sleep": 400},
                        {"eval": self.DIVIDER})
        self.assertTrue(0.45 <= got[-1]["eval"]["at"] <= 0.55, got[-1]["eval"])

    def test_a_guessed_picture_that_failed_after_its_row_was_built_ahead_stays_out(self):
        # the row is built with a marker for the picture on the page; before it is put in, the picture turns out not to be there
        # and goes (feed.js thumbs): the marker and its empty box go too, and a picture that is there takes its place
        go = r"""Promise.all([import('/static/js/lent.js'), import('/static/js/parts.js')]).then(([m, P]) => {
          const make = (html) => { const n = document.createElement('div'); n.innerHTML = html; document.body.append(n); return n; };
          const feed = make('<div class="thumbs"><img alt="gone"></div><div class="thumbs"><img alt="here"></div>'), [gone, here] = feed.querySelectorAll('img');
          const row = document.createElement('div');
          m.lending(feed, () => { for (const i of [gone, here]) { const box = document.createElement('div'); box.className = 'thumbs'; box.append(m.lent(i)); row.append(box); } });
          gone.dataset.gone = '1'; gone.remove();
          P.written(null, m.withoutGone(row));
          window.__row = [...row.children].map((b) => [...b.children].map((x) => x.tagName + ' ' + (x.alt ?? 'marker')).join());
        }), 1"""
        got = self.page({"go": f"http://127.0.0.1:{self.port}/#/"}, {"until": "!!document.documentElement.dataset.snap"},
                        {"eval": go}, {"until": "!!window.__row"}, {"eval": "window.__row"})
        self.assertEqual(got[-1]["eval"], ["IMG here"])

    def test_a_scrollbar_held_and_moved_by_a_pixel_or_two_is_the_owners(self):
        # the button is down for longer than the input counts as fresh, the page sets the place, and the hand moves on by 2 px:
        # the "Last read" line lets go, the next growth of the feed does not pull the view back to it
        self.unread_session(steps=3, before=6)
        self.settle()
        moved = ("import('/static/js/state.js').then((m) => { const f = document.querySelector('main .feed'), top = f.scrollTop;"
                 " document.dispatchEvent(new PointerEvent('pointerdown')); m.setScroll(f, top + 40);"
                 " setTimeout(() => { m.setScroll(f, top); f.scrollTop = top - 2; window.__moved = 1; }, 700); }), 1")
        got = self.page({"go": f"http://127.0.0.1:{self.port}/#/s/a", "feed": "compact"}, {"wait": "New result about the beacon", "ms": 15000},
                        {"until": "!!document.querySelector('.feed .row.newdiv')", "ms": 8000}, {"sleep": 700},
                        {"eval": moved}, {"until": "window.__moved"}, {"sleep": 200}, {"eval": self.GROW % "1.5"}, {"sleep": 400},
                        {"eval": self.DIVIDER})
        self.assertFalse(0.45 <= got[-1]["eval"]["at"] <= 0.55, got[-1]["eval"])


def load_tests(loader, standard, pattern):   # only its own tests, not the ones inherited from the page
    return unittest.TestSuite(FeedRedraw(name) for name in FeedRedraw.__dict__ if name.startswith("test_"))
