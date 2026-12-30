// The watch over the page's elements (tests/test_page_steady.py): what a redraw does to every element a person can point at or
// press. Loaded into the page as text; window.__steady holds it. The hub's events are made here, on the snapshot the page
// holds, and drawn the way the hub's own are (state.js renderSoon): the same few events on every screen, with no waiting.
(() => {
  const PRESS = "button, a[href], input, select, textarea, summary, label, [role=button], [role=menuitem], [role=menuitemcheckbox], [role=tab], [role=switch], [role=option], [tabindex]";
  const HOVER = /:hover|:active/g;
  // what the styles light up or move under the mouse: the selectors with :hover, up to the element that is hovered
  const commas = (sel) => { const out = []; let at = 0, deep = 0; [...sel].forEach((c, i) => { if ("([".includes(c)) deep++; else if (")]".includes(c)) deep--; else if (c === "," && !deep) { out.push(sel.slice(at, i)); at = i + 1; } }); return [...out, sel.slice(at)]; };
  function hovered() {
    const found = new Set();
    const read = (rules) => { for (const r of rules || []) {
      if (r.selectorText && r.selectorText.search(HOVER) >= 0) for (const one of commas(r.selectorText)) {
        for (const m of one.matchAll(HOVER)) {
          if ((one.slice(0, m.index).match(/\(/g) || []).length !== (one.slice(0, m.index).match(/\)/g) || []).length) continue;   // inside :is(…), :not(…): the parts outside it say the same
          const rest = one.slice(m.index + m[0].length).match(/^[^\s>+~]*/)[0];
          const sel = (one.slice(0, m.index) + rest).replace(HOVER, "").replace(/::[\w-]+/g, "").trim();
          if (sel && !/[>+~]$/.test(sel)) found.add(sel);
        }
      }
      try { if (r.cssRules) read(r.cssRules); } catch { /* another origin */ }
    } };
    for (const s of document.styleSheets) { try { read(s.cssRules); } catch { /* another origin */ } }
    return [...found].filter((s) => { try { document.querySelector(s); return true; } catch { return false; } });
  }

  // an element's name in the record: where it is and what it is, by the core's own words (a theme's marks are not its name)
  const REGIONS = [[".menu", "menu"], ["main > .head", "head"], [".dock", "dock"], ["main > .top", "top"], [".board", "board"], [".feed .card", "card"],
    [".ext-view", "view"], ["main", "page"], ["#list", "list"], ["#aside-foot", "foot"], ["dialog", "dialog"], [".gpop", "pop"], ["#app > aside", "side"], ["#side", "panel"]];
  const classes = (n) => (n.getAttribute("class") || "").split(/\s+/).filter((c) => c && !/^(clean|th|vt|sk)-|^(on|open|enter|arrive|flash|ticks|from-left|spin)$/.test(c)).sort();
  const sig = (n) => n.localName + (n.getAttribute("role") ? `[${n.getAttribute("role")}]` : "") + classes(n).map((c) => "." + c).join("");
  const where = (n) => { const own = n.closest("[data-plugin]"); if (own) return "plugin " + own.dataset.plugin; const r = REGIONS.find(([s]) => n.closest(s)); return r ? r[1] : "app"; };
  const name = (n) => { let s = sig(n), p = n; while (!classes(p).length && !/^(main|aside|body)$/.test(p.parentElement?.localName || "body")) { p = p.parentElement; if (classes(p).length) s = sig(p) + " " + s; } return s; };
  const IDS = ["key", "s", "m", "f", "q", "id", "g", "sec", "sub", "hub", "view", "focus", "ext"];
  const own = (n) => { const out = []; for (let p = n; p && p !== document.body; p = p.parentElement) for (const k of IDS) if (p.dataset?.[k] !== undefined) out.push(k + "=" + p.dataset[k]); return out.join("|"); };
  const idOf = (n) => `${where(n)}: ${name(n)}` + "\0" + own(n);
  const seen = (n) => n.getClientRects().length > 0;
  let sels = null;
  function things() {
    sels ||= [PRESS, ...hovered()];
    const all = new Set();
    for (const s of sels) for (const n of document.querySelectorAll(s)) if (n !== document.body && n !== document.documentElement && !n.closest(".md svg") && seen(n)) all.add(n);
    return [...all];
  }

  // how many nodes a redraw makes, and which file of the page makes them
  const made = { on: false, files: {}, n: 0, where: true };
  const LOW = /\/(dom|reconcile|parts|menu)\.js|e2e|^[^/]*$/;
  function count(n) { if (!made.on) return; made.n += n; if (!made.where) return; const at = (new Error().stack || "").split("\n").map((l) => (l.match(/\/static\/(?:v\/[^/]+\/)?([\w./-]+\.js)|\/ext\/([\w./-]+\.js)/) || []).slice(1).find(Boolean)).filter(Boolean);
    const f = at.find((x) => !LOW.test("/" + x)) || at[0] || "?"; made.files[f] = (made.files[f] || 0) + n; }
  for (const k of ["createElement", "createElementNS", "createTextNode"]) { const was = Document.prototype[k]; Document.prototype[k] = function (...a) { count(1); return was.apply(this, a); }; }
  const clone = Node.prototype.cloneNode; Node.prototype.cloneNode = function (deep) { const c = clone.call(this, deep); count(1 + (deep && c.querySelectorAll ? c.querySelectorAll("*").length : 0)); return c; };

  // a listener put by hand on a node that parts.js has built: the node outlives the build, the listener does what it did then
  const listen = Element.prototype.addEventListener;
  Element.prototype.addEventListener = function (type, fn, o) { if (!/__acts/.test(String(fn))) (this.__raw ||= []).push(type); return listen.call(this, type, fn, o); };
  const byHand = () => [...document.querySelectorAll("*")].filter((n) => n.__put && n.__raw).map((n) => `${where(n)}: ${name(n)} ${n.__raw}`);
  // a screen that breaks stands still too: its errors are the walk's
  const errors = [];
  addEventListener("error", (e) => { if (e.error) errors.push(String(e.error.stack || e.error).slice(0, 300)); });
  addEventListener("unhandledrejection", (e) => { errors.push(String(e.reason?.stack || e.reason).slice(0, 300)); });
  // the hub's events, each on the snapshot the page holds
  let S = null, state = null, shift = 0, seq = 1e9;
  const now = Date.now.bind(Date); Date.now = () => now() + shift;
  const patch = (o) => { S.snap = { ...S.snap, seq: ++seq, ...o }; };
  const cur = () => S.cur?.name;
  const EVENTS = {
    nothing: () => patch({}),
    again: () => patch({}),   // what both of them built is built on every redraw, not once when an answer came
    another: () => { const o = S.snap.sessions.find((s) => s.name !== cur() && s.kind !== "hub"); if (o) patch({ sessions: S.snap.sessions.map((s) => (s === o ? { ...s, gist: "step " + seq, context: (s.context || 1000) + 700 } : s)) }); },
    said: () => { const n = cur(); if (n) patch({ timelines: { ...S.snap.timelines, [n]: [...(S.snap.timelines[n] || []), { kind: "out", seq: ++seq, ts: now() / 1000, text: "Noted: step " + seq }] } }); },
    // the answer goes on, and a step of the session starts, then ends
    grows: () => { const n = cur(), all = n && S.snap.timelines[n], last = all?.at(-1); if (last?.kind === "out") patch({ timelines: { ...S.snap.timelines, [n]: [...all.slice(0, -1), { ...last, text: last.text + "\n\nAnd more of it: " + seq }] } }); },
    step: () => { const n = cur(), all = n && S.snap.timelines[n], last = all?.at(-1); if (!n) return;
      patch({ timelines: { ...S.snap.timelines, [n]: last?.status === "running" ? [...all.slice(0, -1), { ...last, status: "ok", result: "done" }] : [...(all || []), { kind: "tool", id: "st" + seq, seq: ++seq, ts: now() / 1000, name: "Bash", input: { command: "ls" }, status: "running" }] } }); },
    ended: () => EVENTS.step(),
    own: () => { const n = cur(); if (n) patch({ sessions: S.snap.sessions.map((s) => (s.name === n ? { ...s, gist: "step " + seq, context: (s.context || 1000) + 1300 } : s)) }); },
    // the open session starts a turn, or its turn ends: the words of the core's label follow (views.py)
    turn: () => { const n = cur(), busy = S.cur?.state === "busy"; if (n && ["idle", "busy"].includes(S.cur.state)) patch({ sessions: S.snap.sessions.map((s) => (s.name === n ? { ...s, state: busy ? "idle" : "busy", status: busy ? "idle" : "working" } : s)) }); },
    minute: () => { shift += 61000; patch({}); },
    later: () => { shift += 660000; patch({}); },   // what a screen asked the hub for is old: it asks again
  };
  // the page's clock only goes on, and the jobs stay as far ahead of it as they were
  const ahead = () => patch({ schedule: (S.snap.schedule || []).map((j) => (j.next ? { ...j, next: Date.now() / 1000 + 19.5 * 60 } : j)) });
  const frame = () => new Promise((r) => { const t = setTimeout(r, 100); requestAnimationFrame(() => { clearTimeout(t); r(); }); });
  // a redraw goes in parts, each a task of its own (state.js inParts): drawn — two frames with no change of the page
  async function drawn() { let quiet = 0, at = 0; const mo = new MutationObserver(() => { quiet = 0; }); mo.observe(document.body, { subtree: true, childList: true, attributes: true, characterData: true });
    while (quiet < 3 && at++ < 60) { quiet++; await frame(); } mo.disconnect(); }
  // what one event did to the elements: replaced (another node like it stands there), moved (taken out and put back), blinked (an
  // attribute written over and written back)
  async function one(kind) {
    const had = things(), ids = new Map(had.map((n) => [n, idOf(n)])), out = new Set(), attrs = new Map(), taken = new Set();
    const mo = new MutationObserver((list) => { for (const m of list) {
      if (m.type === "childList") { for (const n of m.removedNodes) if (n.nodeType === 1) taken.add(n); }
      else if (ids.has(m.target)) { const k = m.attributeName; if (!attrs.has(m.target)) attrs.set(m.target, new Map()); const a = attrs.get(m.target); if (!a.has(k)) a.set(k, []); a.get(k).push(m.oldValue); }
    } });
    mo.observe(document.body, { subtree: true, childList: true, attributes: true, attributeOldValue: true });
    made.files = {}; made.n = 0; made.on = true;
    EVENTS[kind]();
    state.renderSoon();
    await drawn();
    made.on = false;
    mo.takeRecords(); mo.disconnect();
    const label = (n) => ids.get(n).split("\0")[0], came = new Map();
    for (const n of things()) if (!ids.has(n)) came.set(idOf(n), (came.get(idOf(n)) || 0) + 1);
    for (const n of had) {
      if (!n.isConnected) { const k = ids.get(n), c = came.get(k); if (c) { came.set(k, c - 1); out.add("replaced " + label(n)); } }
      else if ([...taken].some((t) => t.isConnected && t.contains(n))) out.add("moved " + label(n));
    }
    for (const [n, as] of attrs) if (n.isConnected) for (const [k, vs] of as) if (k !== "title" && vs.length > 1 && vs[0] === n.getAttribute(k) && vs.some((v) => v !== vs[0])) out.add(`blinked ${label(n)} ${k}`);
    return { found: [...out], made: { ...made.files }, n: made.n, things: had.length };
  }
  // what stands on the page after all the events says what a build from nothing says: another look puts every part in anew. PARTS —
  // the places drawn by parts (js/parts.js), one more with each screen that comes over to them
  const PARTS = ["main > .head", "#list", ".dock .status", ".dock .todos", "#setnav .setnav-groups", "main .set-page", "main .upd-list", "main .feed-inner"];
  // a theme's own marks are not compared: it puts them on when it gets to it
  const bare = (html) => html.replace(/ (?:data-clean[\w-]*|style|title|aria-description|data-tip[\w-]*)="[^"]*"/g, "").replace(/ class="([^"]*)"/g, (m, c) => ` class="${c.split(/\s+/).filter((x) => x && !/^clean-/.test(x)).sort().join(" ")}"`)
    .replace(/data-stay="\d+"/g, "").replace(/<use[^>]*>/g, "")
    .replace(/<([\w-]+)((?: [^\s=>]+(?:="[^"]*")?)+)>/g, (m, tag, at) => `<${tag}${at.match(/ [^\s=>]+(?:="[^"]*")?/g).sort().join("")}>`).replace(/(<span class="(?:elapsed|ago)[^"]*"[^>]*>)[^<]*/g, "$1");
  async function stale() {
    const read = () => PARTS.map((s) => document.querySelector(s)).filter((n) => n?.__parts).map((n) => bare(n.outerHTML));
    const kept = read();
    dispatchEvent(new Event("hub-theme"));
    await drawn();
    const anew = read();
    return kept.flatMap((x, i) => (x === anew[i] ? [] : [{ kept: x, anew: anew[i] }]));
  }
  // the screen as it opens, then with each of its menus opened
  async function walk(kinds, inMenu = []) {
    const r = {};
    ahead();
    await drawn();
    for (const k of kinds) r[k] = await one(k);
    if (inMenu.length) for (const key of [...document.querySelectorAll("main .menu-btn")].filter(seen).map((b) => b.dataset.key)) {
      const btn = () => document.querySelector(`main .menu-btn[data-key="${CSS.escape(key)}"]`);
      btn()?.click(); await drawn();
      for (const k of inMenu) r[`${key.split(":")[0]} menu, ${k}`] = await one(k);
      if (btn()?.getAttribute("aria-expanded") === "true") { btn().click(); await drawn(); }
    }
    r.stale = await stale();
    r.errors = [...errors.splice(0), ...byHand().map((x) => "a listener by hand: " + x)];
    return r;
  }

  // under the mouse that stands still: every frame its colours while the events come
  const LOOK = ["backgroundColor", "color", "opacity", "borderTopColor", "boxShadow", "transform"];
  async function under(kinds) {
    const box = rest;
    if (!box?.matches(":hover")) return { gone: true };
    ahead();
    await drawn();
    const read = () => { const c = getComputedStyle(box); return LOOK.map((k) => c[k]).join(" "); };
    const [x, y] = mid(box), id = idOf(box), looks = new Set([read()]); let on = true, lost = 0;
    // a new message moves the feed and takes the element from under the mouse, a turn that ended takes its row away: that is the
    // hub's news, not a redraw. Lost — the element is under the point and not lit, or another one like it stands in its place
    const here = () => { const r = box.getBoundingClientRect(); return x >= r.left && x < r.right && y >= r.top && y < r.bottom && box.contains(document.elementFromPoint(x, y)); };
    const tick = () => { if (!on) return; if (box.matches(":hover")) looks.add(read()); else if (box.isConnected && here()) lost++; requestAnimationFrame(tick); };
    requestAnimationFrame(tick);
    for (const k of kinds) { EVENTS[k](); state.renderSoon(); await drawn(); }
    on = false;
    return { lost, looks: looks.size, swapped: !box.isConnected && things().some((n) => idOf(n) === id) };
  }
  // the names on the screen that a mouse can reach, and the point of one of them for the mouse to rest on (null: it has gone since)
  let rest = null;
  const mid = (n) => { const r = n.getBoundingClientRect(); return [r.left + Math.min(40, r.width / 2), r.top + r.height / 2]; };
  const within = (n) => { const [x, y] = mid(n); return x >= 0 && y >= 0 && x < innerWidth && y < innerHeight && !n.disabled && n.contains(document.elementFromPoint(x, y)); };
  const names = () => [...new Set(things().filter(within).map((n) => idOf(n).split("\0")[0]))];
  const point = (k) => { rest = things().find((n) => within(n) && idOf(n).split("\0")[0] === k) || null; return rest && mid(rest); };
  const run = (p) => { window.__got = null; p.then((v) => { window.__got = { v }; }, (e) => { window.__got = { error: String(e.stack || e) }; }); return 1; };
  window.__steady = { ready: Promise.all([import("/static/js/state.js"), import("/static/js/routes.js").catch(() => null)]).then(([m, r]) => { state = m; S = m.S; window.__steady.tour = () => Object.fromEntries(r.ROUTES.map((x) => [x.name, x.tour()])); return true; }),
    walk: (k, m) => run(walk(k, m)), under: (k) => run(under(k)), names, point, things, drawn, EVENTS, one, made, draw: (k) => { EVENTS[k](); state.renderSoon(); return drawn(); } };
})();
