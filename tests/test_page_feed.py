"""The rows of a chat stand on the page (static/js/keptturns.js): an event of another session builds none of them, a changed one is
written into the node that stands. What a person has under the hand in a row — an opened step, a selection, a picture that loads —
outlives the news, and what the row knows (its entry, the words "Reply" quotes) is that of the news."""
import json
import os
import unittest

import tests  # noqa: F401 — hide the machine's settings
from tests.fakes.steadyhub import MOUSE
from tests.test_web_e2e import PageInChrome
from tests.test_web_page_memory import PNG

# the page's own modules, and events made on the snapshot it holds, drawn as the hub's are (state.js renderSoon)
SETUP = r"""
Promise.all(['state', 'parts', 'feed'].map((n) => import(`/static/js/${n}.js`))).then(([m, P, F]) => {
  window.m = m; window.P = P; window.F = F; const S = window.S = m.S; let seq = 1e9;
  const name = () => S.cur.name, tl = () => S.snap.timelines[name()];
  window.put = (list) => { S.snap = { ...S.snap, timelines: { ...S.snap.timelines, [name()]: list } }; };
  window.say = (text, more = {}) => put([...tl(), { kind: 'out', seq: ++seq, ts: Date.now() / 1000, text, ...more }]);
  window.edit = (find, more) => put(tl().map((x) => (find(x) ? { ...x, ...more } : x)));
  window.last = () => tl().at(-1);
  // draws it, waits for the page to be still, -> the rows built
  window.draw = async (fn) => { P.builtParts(); fn(); m.renderSoon(); for (let i = 0; i < 6; i++) await new Promise((r) => requestAnimationFrame(r)); return P.builtParts().filter((k) => k.startsWith('msg:')); };
  window.rowOf = (text) => [...document.querySelectorAll('.feed-inner > .row')].find((r) => r.textContent.includes(text));
  window.ready = 1; }); 1"""


class Rows(PageInChrome):
    CHROME_FLAGS = MOUSE
    maxDiff = None

    def chat(self, *steps, turns=3, look="core:clean", feed="compact", letters=0, picture=False):
        self.ev("session.requested", "maps", session_id="s-maps", cwd="/w", channel="cli", owner=True)
        self.ev("session.started", "maps", session_id="s-maps")
        self.ev("session.requested", "docs", session_id="s-docs", cwd="/w", channel="cli", owner=True)
        for i in range(turns):
            m = self.j.append("message.received", None, {"to": "maps", "text": f"Look at bay {i}", "channel": "web", "owner": True})
            self.ev("turn.started", "maps", marker=f"m{m['seq']}", prompt_head="x")
            self.ev("turn.tool", "maps", id=f"t{i}", name="Bash", input={"command": f"ls bay-{i}"})
            self.ev("turn.tool_result", "maps", id=f"t{i}", ok=True, text=f"the output of {i}\nline two")
            self.ev("session.said", "maps", text=f"Bay {i} is on the map.\n\nIts depth is `{i} m`.")
            self.ev("turn.result", "maps", text=f"Bay {i} is on the map.\n\nIts depth is `{i} m`.")
            self.ev("turn.stopped", "maps")
        for i in range(letters):
            m = self.j.append("message.received", None, {"to": "maps", "text": f"Word {i} of docs", "channel": "session", "sender": "docs", "owner": False})
            self.ev("turn.started", "maps", marker=f"m{m['seq']}", prompt_head="x")
            self.ev("turn.stopped", "maps")
        if picture:
            path = os.path.join(self.state, "pier.png")
            with open(path, "wb") as f:
                f.write(PNG)
            self.ev("owner.file", None, path=path, caption="the pier", channel="session", owner=False, sender="maps")
        self.settle()
        # awaited steps: an answer comes when the page has drawn it
        calls = [{"eval": "window.__out = [], 1"}]
        for i, s in enumerate(steps):
            if isinstance(s, dict):
                calls.append(s)
                continue
            calls += [{"eval": f"(async () => ({s}))().then((v) => {{ __out[{i}] = v ?? null; }}, (e) => {{ __out[{i}] = String(e.stack || e); }}), 1"}, {"until": f"__out[{i}] !== undefined", "ms": 6000}]
        got = self.page({"local": {"hub.theme": json.dumps({"id": look})}}, {"go": f"http://127.0.0.1:{self.port}/#/s/maps", "init": "window.__hubHoldMs = 700;", "feed": feed},
                        {"until": f"document.querySelector('main .feed')?.textContent.includes('Bay {turns - 1} is on')", "ms": 15000}, {"eval": SETUP}, {"until": "window.ready === 1", "ms": 8000},
                        {"sleep": 400}, *calls, {"eval": "__out.filter((x) => x !== null)"}, {"errors": 300})
        self.assertEqual(got[-1]["errors"], [])
        return got[-2]["eval"]

    def built(self, feed):
        nothing, other, said, grew, react, delivered, minute, step = self.chat(
            "draw(() => {})", "draw(() => { S.snap = {...S.snap, sessions: S.snap.sessions.map((s) => s.name === 'docs' ? {...s, gist: 'more'} : s)}; })",
            "draw(() => say('One more.'))", "draw(() => edit((x) => x === last(), { text: 'One more, and on.' }))",
            "draw(() => { const it = S.snap.timelines.maps.find((x) => x.kind === 'out'); S.snap = {...S.snap, reactions: {...S.snap.reactions, badges: {[it.seq]: '\u2705'}}}; })",
            "draw(() => { const it = S.snap.timelines.maps.find((x) => x.kind === 'in'), d = m.msgOf(it.id); S.snap = {...S.snap, messages: {...S.snap.messages, [it.id]: {...d, state: 'delivered'}}}; })",
            "(Date.now = ((n) => () => n() + 61000)(Date.now.bind(Date)), draw(() => {}))",
            "draw(() => put([...S.snap.timelines.maps, {kind: 'tool', seq: 2e9, id: 'f1', ts: Date.now() / 1000, name: 'Read', input: {file_path: '/w/nothing-names-it.md'}, status: 'ok', result: 'x'}]))",
            feed=feed)
        self.assertEqual((nothing, other, minute), ([], [], []))
        self.assertLessEqual(len(said), 2, said)   # it, and the steps before it, that go above it
        self.assertEqual((len(grew), len(react)), (1, 1), (grew, react))
        self.assertEqual(len(delivered), 1, delivered)
        self.assertLessEqual(len(step), 1, step)

    def test_an_event_builds_the_rows_it_changed_and_no_other(self):
        self.built("compact")

    def test_an_event_builds_the_rows_it_changed_and_no_other_in_full(self):
        self.built("full")

    def test_a_growing_answer_keeps_its_row_and_the_selection_in_what_did_not_change(self):
        got = self.chat("draw(() => say('First words, `a/b`.\\n\\nSecond.'))",
                        "(window.r = rowOf('First words'), window.p = r.querySelector('.md > p'), getSelection().setBaseAndExtent(p.firstChild, 0, p.firstChild, 5), String(getSelection()))",
                        # the hub's news wait for a selection (state.js selecting), here for a moment
                        "(draw(() => edit((x) => x === last(), { text: last().text + '\\n\\nThird.' })), new Promise((ok) => setTimeout(ok, 1500)).then(() => "
                        "[rowOf('Third.') === r, r.querySelector('.md > p') === p, String(getSelection()), r.querySelectorAll('.md > p').length]))")
        self.assertEqual(got[1:], ["First", [True, True, "First", 3]])

    def test_what_a_row_knows_is_that_of_the_news(self):
        # the entry (hub.messageAt), the words a reply quotes, "Copy" and "Reply": of the text that is there now
        got = self.chat("draw(() => say('Draft of it.'))",
                        "(window.r = rowOf('Draft of it.'), F.messageOf(r).text)",
                        "draw(() => edit((x) => x === last(), { text: 'The final words.' })).then(() => [rowOf('The final words.') === r, F.messageOf(r).text, P.carried(r).quote.reply.session])",
                        "(r.querySelector('.reply-btn').click(), S.replyTarget.quote)")
        self.assertEqual(got[1:], ["Draft of it.", [True, "The final words.", "maps"], "The final words."])

    def test_a_step_opens_and_folds_by_the_mouse_and_by_the_key_while_it_works(self):
        steps = "(() => { const h = document.querySelector('.steps:last-of-type .steps-head, .steps .steps-head'); return h; })()"
        got = self.chat("draw(() => put([...S.snap.timelines.maps, {kind: 'tool', seq: 2e9, id: 'live', ts: Date.now() / 1000, name: 'Bash', input: {command: 'make pier'}, status: 'running'}]))",
                        "(window.r = document.querySelector('.row.tool[aria-label*=Bash]:last-of-type') && [...document.querySelectorAll('.row.tool')].at(-1), r.click(), r.getAttribute('aria-expanded'))",
                        "draw(() => edit((x) => x.id === 'live', { status: 'ok', result: 'built it' })).then(() => [[...document.querySelectorAll('.row.tool')].at(-1) === r, r.getAttribute('aria-expanded'), r.textContent.includes('built it')])",
                        "(r.click(), [r.isConnected, r.getAttribute('aria-expanded'), !!r.querySelector('.full')])",
                        "(r.focus(), r.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true})), [document.activeElement === r, r.getAttribute('aria-expanded')])",
                        "(r.dispatchEvent(new KeyboardEvent('keydown', {key: 'Enter', bubbles: true})), r.getAttribute('aria-expanded'))", feed="full")
        self.assertEqual(got[1:], ["true", [True, "true", True], [True, "false", False], [True, "true"], "false"])

    def test_the_working_line_stands_while_the_steps_go(self):
        self_busy = "S.snap = {...S.snap, sessions: S.snap.sessions.map((s) => s.name === 'maps' ? {...s, state: 'busy', status: 'working', since: 5} : s)}"
        got = self.chat(f"draw(() => {{ {self_busy}; }})", "(window.w = document.querySelector('.row.working'), window.g = w.querySelector('.g'), !!w)",
                        f"draw(() => {{ {self_busy}; say('A step of it.'); }}).then((rows) => [document.querySelector('.row.working') === w, w.querySelector('.g') === g, rows.includes('msg:working')])")
        self.assertEqual(got[1:], [True, [True, True, False]])

    def test_a_message_just_folded_opens_whole_at_the_first_press(self):
        long = "'Line of it.\\n\\n'.repeat(60)"
        got = self.chat("draw(() => { const it = S.snap.timelines.maps.find((x) => x.kind === 'in'); put([...S.snap.timelines.maps, {...it, id: 'long', seq: 2e9, sender: 'docs', channel: 'session', owner: false, agent: 'Ann', text: 1 && " + long + "}]); })",
                        "draw(() => put(S.snap.timelines.maps.map((x) => x.id === 'long' ? {...x, agent: null, task: 'd1', brief: null} : x)))",
                        "(window.more = [...document.querySelectorAll('.feed .clamp-more')].at(-1), window.box = more.previousElementSibling, [box.className, box.style.maxHeight !== '', more.hidden])",
                        "(more.click(), [box.isConnected, box.className, box.style.maxHeight, getComputedStyle(box).maxHeight])",
                        "(more.click(), [box.className, box.style.maxHeight !== ''])", feed="full")
        self.assertEqual(got[2:], [["clamp", True, False], [True, "", "", "none"], ["clamp", True]])

    def test_a_row_built_ahead_brings_what_it_knows_to_the_row_that_says_the_same(self):
        # a part every row may be made of changes: the rows are built ahead of the redraw (ahead.js); the text says the same in other marks
        got = self.chat("draw(() => say('It is **done**.'))", "(window.r = rowOf('It is done.'), F.messageOf(r).text)",
                        "draw(() => { edit((x) => x === last(), { text: 'It is __done__.' }); S.snap = {...S.snap, a_new_part: {}}; }).then(() => new Promise((ok) => setTimeout(ok, 500))).then(() => [r.isConnected, F.messageOf(r).text, P.carried(r.querySelector('.reply-btn')).reply.quote])",
                        "(r.querySelector('.reply-btn').click(), S.replyTarget.quote)")
        self.assertEqual(got[1:], ["It is **done**.", [True, "It is __done__.", "It is __done__."], "It is __done__."])

    def test_a_picture_stays_where_it_is_when_the_rows_are_built_again(self):
        got = self.chat("new Promise((ok) => setTimeout(ok, 400)).then(() => 1)", "(window.i = document.querySelector('.feed .sent-file img'), window.box = i.parentElement, window.took = 0, "
                        "new MutationObserver((l) => { for (const x of l) for (const n of x.removedNodes) if (n.contains?.(i)) took++; }).observe(document.querySelector('.feed'), {childList: true, subtree: true}), !!i)",
                        "(m.renderPane(), new Promise((ok) => setTimeout(ok, 50)).then(() => (m.renderPane(), [i.parentElement === box, i.isConnected, i.naturalWidth, took])))", picture=True)
        self.assertEqual(got[1:], [True, [True, True, 1, 0]])   # the first redraw after the chat has opened too

    def test_a_picture_that_is_not_there_stands_as_it_is(self):
        got = self.chat("draw(() => say('See file:///w/none/shot.png'))", "new Promise((ok) => setTimeout(ok, 2500)).then(() => { m.renderPane(); })",
                        "new Promise((ok) => setTimeout(ok, 400)).then(() => { window.i = document.querySelector('.feed .thumbs img'); m.renderPane(); return i?.className; })",
                        "new Promise((ok) => setTimeout(ok, 400)).then(() => { m.renderPane(); return [i.isConnected, document.querySelectorAll('.feed .thumbs img').length]; })")
        self.assertEqual(got[1:], ["broken", [True, 1]])

    def test_an_animation_under_way_is_not_moved_on_by_a_redraw(self):
        got = self.chat("Promise.all([import('/static/js/outgoing.js')]).then(([o]) => { window.o = o; o.typed('c1', {session: 'maps', text: 'Send it'}); m.render(); window.w = document.querySelector('.outgoing-sending'); return !!w; })",
                        "(window.d = w.style.animationDelay, new Promise((ok) => setTimeout(ok, 200)).then(() => { m.renderPane(); return [w.isConnected, w.style.animationDelay === d]; }))",
                        "(o.settled('c1'), 1)",
                        "(window.r = rowOf('Bay 2 is on'), F.jump.arrive = r.dataset.key, F.jump.arriveAt = Date.now(), m.renderPane(), window.d = r.style.animationDelay, r.classList.contains('arrive'))",
                        "new Promise((ok) => setTimeout(ok, 200)).then(() => { m.renderPane(); return [r.isConnected, r.style.animationDelay === d]; })",
                        "(F.jump.arrive = null, m.renderPane(), [r.classList.contains('arrive'), r.style.animationDelay])")
        self.assertEqual(got, [True, [True, True], 1, True, [True, True], [False, ""]])

    def test_a_helpers_step_opens_with_the_keyboard_and_keeps_the_focus(self):
        got = self.chat("(window.f0 = fetch, window.fetch = (u, o) => String(u).includes('/api/subagent') ? Promise.resolve(new Response(JSON.stringify({items: [1, 2].map((i) => ({kind: 'tool', id: 'sub' + i, name: 'Bash', input: {command: 'ls ' + i}, status: 'ok', result: 'out ' + i}))}), {headers: {'Content-Type': 'application/json'}})) : f0(u, o), "
                        "draw(() => put([...S.snap.timelines.maps, {kind: 'tool', seq: 2e9, id: 'ag', ts: Date.now() / 1000, name: 'Agent', input: {description: 'look'}, status: 'ok', result: 'done'}])))",
                        "(window.r = [...document.querySelectorAll('.row.tool')].at(-1), r.click(), r.querySelector('.sub-steps button').click(), new Promise((ok) => setTimeout(ok, 700)).then(() => r.querySelectorAll('details.sub-step').length))",
                        "(window.s = r.querySelector('details.sub-step > summary'), s.focus(), s.parentElement.open = true, new Promise((ok) => setTimeout(ok, 300)).then(() => [document.activeElement === s, s.isConnected, s.parentElement.open, r.textContent.includes('out 1')]))",
                        "(s.parentElement.open = false, new Promise((ok) => setTimeout(ok, 300)).then(() => [document.activeElement === s, s.parentElement.open, r.textContent.includes('out 1')]))", feed="full")
        self.assertEqual(got[1:], [2, [True, True, True, True], [True, False, False]])

    def test_the_names_and_labels_of_clean_follow_a_row_written_into(self):
        got = self.chat("draw(() => put([...S.snap.timelines.maps, {kind: 'reply', from: 'docs', seq: 2e9, ts: Date.now() / 1000 - 5, text: 'Here it is.'}]))",
                        "(window.r = rowOf('Here it is.'), r.querySelector('.clean-who')?.textContent)",
                        "draw(() => edit((x) => x === last(), { text: 'Here it is, all.', ts: last().ts - 600 })).then(() => [rowOf('Here it is, all.') === r, r.querySelector('.clean-who')?.textContent])",
                        "(window.h = document.querySelector('.chat-head'), h.click(), new Promise((ok) => setTimeout(ok, 200)).then(() => [h.isConnected, h.getAttribute('aria-expanded'), h.hasAttribute('data-clean-label')]))",
                        "(h.click(), new Promise((ok) => setTimeout(ok, 200)).then(() => [h.isConnected, h.getAttribute('aria-expanded'), h.hasAttribute('aria-label'), h.title]))", letters=2)
        self.assertEqual([got[1], got[2]], ["docs", [True, "docs"]])
        self.assertEqual(got[3:], [[True, "true", True], [True, "false", False, ""]])


def load_tests(loader, standard, pattern):   # only its own tests, not the ones inherited from the page
    return unittest.TestSuite(Rows(n) for n in Rows.__dict__ if n.startswith("test_"))
