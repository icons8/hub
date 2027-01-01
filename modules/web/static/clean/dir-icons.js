// The picker of a direction's icon (Clean). A click on a direction's tile opens it instead of the emoji palette (clean.js): the popular
// icons of the Forma Regular pack first (their files are in dir-icons/), and a search in the whole pack through the page server
// (modules/web/iconsearch.py: the page may not reach Icons8 itself, and no key is needed). The choice is the core's (session.iconed,
// `picture`; own_picture in the snapshot), so every browser and the phone show the same icon.
// The picture is a mask in the text color, so it follows the theme, light and dark.
const BASE = new URL("dir-icons/", import.meta.url).href;
const ID = /^[A-Za-z0-9]{6,24}$/;
const FOUND_MAX = 48;
const FIRST = 24;             // the cells in sight before a scroll: 4 in a row, 6 rows
const FIRST_WAIT = 4000;      // ms: then the grid shows with the pictures it has, the rest come into their cells
const NO_PICTURE = "linear-gradient(transparent, transparent)";   // a mask that lets nothing through: without one the cell is a square

export const POPULAR = [
  ["VfUYnBLRi9Of", "briefcase"], ["EYd3SV43r9A9", "source-code"], ["Wa1oFO7l8LsC", "bug"], ["DaCKGvHIuIVn", "api"],
  ["X1EEVcyEUDmB", "database"], ["NOJ0iQWb2HDK", "server"], ["JbfrlkVVhI6D", "cloud"], ["wJO3t8ziqNsQ", "test-tube"],
  ["nPDSGnDmBUAl", "bot"], ["GcyGHhe4jiSM", "lightning-bolt"], ["TssS5qXZMUsq", "console"], ["Jis0gWRIEHEt", "paint-palette"],
  ["97Eyn5RMbKkS", "pencil-tip"], ["2g1Bd0nZyodu", "image"], ["RmEM2r5jxKNO", "edit-image"], ["i1X23Upy0m1u", "ruler"],
  ["SRy5WdgbeTPX", "layers"], ["yrMoG15stQ5p", "bar-chart"], ["tS8cFuW7iFRv", "doughnut-chart"], ["5g7ToTKK2Bic", "bullish"],
  ["IwtHxrFuX18I", "flow-chart"], ["3HEsLKKhFZl0", "money"], ["0Ux9mman9fMx", "coins"], ["HTtSIrro5nLW", "price-tag"],
  ["wQanjC9qJoEJ", "megaphone"], ["aNUNbiiXFFmE", "news"], ["Q4Boz9OJoT30", "goal"], ["1eDiOLd4QW0y", "rocket"],
  ["2Iqkj2l7vYcT", "new-post"], ["7KRWZoJhLyjR", "chat"], ["Iz2JopJvqiDR", "globe"], ["JzT3hQt4K6YH", "open-in-browser"],
  ["MnXJ8TCaeQLB", "calendar"], ["i0JZUzTEcNXe", "clock"], ["t48IL2i6rhOt", "document"], ["Qiyx2FY1hR9N", "opened-folder"],
  ["oUC7LPZmtJDi", "book"], ["kjG2qMr3wqIB", "notepad"], ["KuQXYVYhKuCb", "star"], ["7ATNUC3fsQle", "like"],
  ["KOdfQZHF4xRe", "flag"], ["5MgfVAYgOL01", "lock"], ["gdenjiCMzIXV", "shield"], ["HWCgA83ZikaE", "home"],
  ["ueKFiWxpVk1q", "shop"], ["0lQv0v3dk9no", "gift"], ["WhQWiIczgf5s", "trophy"], ["Or3Eb98tGbJL", "user"],
  ["Y8xKh6AtnQKM", "groups"], ["J3QyGFEWHWyp", "handshake"], ["kbYzjyZXeFT6", "microphone"], ["10jrsZhev8bB", "camera"],
  ["PAYisodV8MGU", "video"], ["b61rpJSGir4t", "map"], ["C09JPbdkQ56U", "search"], ["joMA2T1iP8wu", "settings"],
  ["GQ8so8UtecxA", "link"], ["QnbtYMfE78bg", "language"], ["S5ECXzU95MO9", "figma"], ["huNh7ogBs4wI", "plug"],
].map(([id, name]) => ({ id, name }));
const FILES = new Map(POPULAR.map((x) => [x.id, `${BASE}${x.name}.png`]));

// the picture of an icon {id} as a CSS mask: its file if it is a popular one, else from the page server, which kept the picked one; "" — no icon
export const maskOf = (icon) => (ID.test(icon?.id || "") ? `url("${FILES.get(icon.id) || `/api/icons/picture?id=${icon.id}`}")` : "");

// The picker, into the popup the core opened (its place, Esc and a click outside are the core's). now: the picture the direction
// has, or null; pick(icon) and auto() close the popup and tell the core.
// lead: the direction's session names an icon when asked (hub.json directions.auto_icon, core/diricon.py): the button works with no icon picked too
// words: {search, loading, none, failed, retry, auto, lead}, el: hub.el; ask, load — the search and its pictures (search, pictures below)
// emoji: the direction's own one, which "Pick automatically" takes off when there is no picture
export function fill(p, { now, emoji, pick, auto, lead, el, words, ask = search, load = pictures }) {
  const grid = el("div", "pal-grid dir-grid");
  let told = false;
  const once = (tell) => { if (!told) { told = true; tell(); } };   // the popup closes a moment later: a double click is one choice
  const cell = (icon, mask = maskOf(icon)) => {
    const b = el("button", "pal-e dir-e" + (now?.id === icon.id ? " on" : ""));
    b.type = "button";
    b.title = icon.name;
    b.setAttribute("aria-label", icon.name);
    if (now?.id === icon.id) b.setAttribute("aria-pressed", "true");
    const g = el("span", "pal-av dir-ic");
    g.style.setProperty("--dir-ic", mask);
    b.append(g);
    b.addEventListener("click", () => once(() => pick(icon)));
    return b;
  };
  const first = now && !FILES.has(now.id) ? [now] : [];   // the one found by a search stays in view the next time
  const popular = () => [...first, ...POPULAR].map((icon) => cell(icon));
  const find = el("div", "pal-find dir-find");
  const q = el("input");
  q.placeholder = words.search;
  q.setAttribute("aria-label", words.search);
  q.setAttribute("enterkeyhint", "search");
  q.autocomplete = "off";
  q.spellcheck = false;
  find.append(q);
  let turn = 0, abort = null, wait = 0, best = () => null, going = null;   // best(): the first found for the word in the field whose picture is seen; going: the word being searched
  const show = (nodes) => { grid.replaceChildren(...nodes); grid.scrollTop = 0; };
  const note = (text, retry) => {
    const n = el("div", "pal-none", text);
    n.setAttribute("role", "status");
    if (retry) {
      const b = el("button", "dir-retry", words.retry);
      b.type = "button";
      b.addEventListener("click", () => { q.focus({ preventScroll: true }); draw(); });   // the button goes with the note: the focus stays in the popup
      n.append(b);
    }
    return n;
  };
  // the pictures of what was found come into its cells; resolves when the first screen has them (or they failed), or by the time;
  // none(): it is over and there is no picture at all
  const arrived = (list, cells, seen, signal, none) => new Promise((go) => {
    const at = new Map(list.map((icon, i) => [icon.id, i])), first = new Set(list.slice(0, FIRST).filter((x) => !FILES.has(x.id)).map((x) => x.id));
    setTimeout(go, FIRST_WAIT);
    const came = (id, url) => {
      if (url && at.has(id)) seen.add(id), cells[at.get(id)].children[0].style.setProperty("--dir-ic", `url("${url}")`);
      first.delete(id);
      if (!first.size) go();
    };
    if (!first.size) go();
    load(list.filter((x) => !FILES.has(x.id)).map((x) => x.id), came, signal).catch(() => {}).then(() => {
      go();
      if (!seen.size && !list.some((x) => FILES.has(x.id))) return none();
      list.forEach((x, i) => { cells[i].hidden = !FILES.has(x.id) && !seen.has(x.id); });   // over: a cell whose picture did not come is a button nobody sees
    });
  });
  const draw = async () => {
    const mine = ++turn, text = q.value.trim();
    clearTimeout(wait);
    abort?.abort();
    best = () => null;
    going = text;
    if (!text) { show(popular()); return; }
    const failed = () => { if (mine === turn && p.isConnected) { best = () => null; going = null; show([note(words.failed, true), ...popular()]); } };
    show([note(words.loading)]);
    abort = new AbortController();
    try {
      const list = await ask(text, abort.signal);
      if (mine !== turn || !p.isConnected) return;
      if (!list.length) { show([note(words.none)]); return; }
      const cells = list.map((icon) => cell(icon, FILES.has(icon.id) ? undefined : NO_PICTURE));
      const seen = new Set();
      let blank = false;
      await arrived(list, cells, seen, abort.signal, () => { blank = true; failed(); });
      if (mine === turn && p.isConnected && !blank) { best = () => list.find((x) => FILES.has(x.id) || seen.has(x.id)) || null; show(cells); }
    } catch { failed(); }
  };
  // typing waits a moment: one request for a word, not for every letter; what was found for the word before is not Enter's any more
  q.addEventListener("input", () => { best = () => null; clearTimeout(wait); wait = setTimeout(draw, 250); });
  q.addEventListener("keydown", (e) => {
    if (e.key !== "Enter" || e.isComposing || e.keyCode === 229) return;
    e.preventDefault();
    const icon = best();
    if (icon) once(() => pick(icon)); else if (q.value.trim() !== going) draw();   // on its way already: a second Enter does not start it again
  });
  p._stop = () => { turn++; clearTimeout(wait); abort?.abort(); };   // the popup is gone (clean.js): nobody waits for the rest
  p._esc = () => { if (!q.value) return false; q.value = ""; draw(); return true; };
  const reset = el("button", "pal-reset", words.auto);
  reset.type = "button";
  reset.disabled = !now && !emoji && !lead;
  if (lead) reset.title = words.lead;
  reset.addEventListener("click", () => once(auto));
  show(popular());
  p.replaceChildren(find, grid, reset);
  p._place?.();
  if (!matchMedia("(pointer: coarse)").matches) q.focus({ preventScroll: true });   // a finger: the keyboard would cover the sheet
}

// has any session another picture than in the snapshot before? (true for the first one with a picture)
let last = "";
export function changed(snap) {
  const now = (snap?.sessions || []).filter((s) => s.own_picture).map((s) => `${s.name} ${s.own_picture.id}`).sort().join("\n");
  return now !== last && (last = now, true);
}

// The core's popup `pop` becomes the picker, when the session it is for (data-name, js/groups.js) is a direction: direction(name) — it, or null
export function pickIn(pop, { direction, el, T, features = [] }) {
  const d = direction(pop.dataset.name);
  if (!d) return;
  const set = (icon) => import("../js/groups.js").then((m) => { m.closePop(); m.setPicture(d.name, icon); });
  const lead = features.includes("auto_icon") && !!d.backlog;   // null then asks its session for another icon
  const noEmoji = () => import("../js/groups.js").then((m) => { m.closePop(); m.setIcon(d.name, ""); });
  fill(pop, {
    now: d.own_picture || null, emoji: d.own_icon, lead, el, pick: set, auto: () => (d.own_picture || lead ? set(null) : noEmoji()),
    words: {
      search: T("web.clean.dir_icon_search", "Search Icons8"),
      loading: T("web.clean.dir_icon_loading", "Searching…"), none: T("web.clean.dir_icon_none", "Nothing found"),
      failed: T("web.clean.dir_icon_failed", "The search did not work, check the connection"), retry: T("web.clean.dir_icon_retry", "Try again"),
      auto: T("web.clean.dir_icon_auto", "Pick automatically"),
      lead: T("web.clean.dir_icon_lead", "The direction's session names an icon with its next message; until then this one stays"),
    },
  });
}

// the search through the page server: [{id, name}]; a failure of the server or the network throws
async function search(text, signal) {
  const r = await fetch(`/api/icons/search?q=${encodeURIComponent(text)}`, { signal });
  if (!r.ok) throw new Error(`icon search: ${r.status}`);
  const d = await r.json();
  return (Array.isArray(d.icons) ? d.icons : []).filter((x) => ID.test(x?.id || "")).slice(0, FOUND_MAX);
}

// the pictures of the found icons, all over one connection to the hub: came(id, data URL or "") for each as it comes
async function pictures(ids, came, signal) {
  if (!ids.length) return;
  const r = await fetch(`/api/icons/pictures?ids=${ids.join(",")}`, { signal });
  if (!r.ok) throw new Error(`icon pictures: ${r.status}`);
  const from = r.body.getReader(), text = new TextDecoder();
  for (let rest = ""; ;) {
    const { done, value } = await from.read();
    if (done) return;
    const lines = (rest + text.decode(value, { stream: true })).split("\n");
    rest = lines.pop();
    for (const line of lines) { const x = JSON.parse(line); came(x.id, x.png ? `data:image/png;base64,${x.png}` : ""); }
  }
}
