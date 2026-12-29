// What the hub can do on its own page for the person, step by step, and take back: open a session or a section, search the
// list, go back, put words into a session's field. Every act is a step of the runner in
// modules/web/bundled/dive/plan.js: run it, ask the page whether it is done, undo it unless the person has changed it since.
// Nothing here sends, answers a card, deletes or saves: those acts do not exist, so no caller can ask for them.
import { $ } from "./dom.js";
import { S } from "./state.js";
import { boxes } from "./boxes.js";
import { go, goCard } from "./dialogs.js";

const session = (name) => (S.snap?.sessions || []).find((s) => s.name === name);
const seen = (n) => (n && n.getClientRects().length ? n : null);
const rowOf = (name) => seen(document.querySelector(`#list li:is([data-s="${CSS.escape(name)}"], [data-m="${CSS.escape(name)}"]) > .srow`));
const tabOf = (hash) => seen(document.querySelector(`[data-settings-tab="${CSS.escape(hash.split("/")[2] || "")}"]`)) || (hash.startsWith("#/x/") ? seen(document.querySelector(`#nav-extra [data-view="${CSS.escape(hash.slice(4))}"]`)) : null) || seen($("navmenu"));
// the page draws a new address a few frames later (a view transition): a step ends when what it asked for is there
async function until(ok, ms = 3000) {
  const end = performance.now() + ms;
  while (!ok()) {
    if (performance.now() > end) return;
    await new Promise((r) => setTimeout(r, 20));
  }
}

// the places of this page the person has been to, the present one last: the browser's own history may lead out of the hub
const place = () => ({ hash: location.hash, key: window.navigation?.currentEntry?.key || "" });
const trail = [place()];
addEventListener("hashchange", () => {
  const now = place();
  // the browser's own "back" comes to an entry it has been at: what lay after that place is no longer behind the person. By the
  // entry's key, not its number: the browser keeps fifty, and the last one's number stops growing
  const been = now.key ? trail.findIndex((x) => x.key === now.key) : -1;
  if (been >= 0) trail.length = been;
  if (trail.at(-1)?.hash === now.hash) trail.pop();
  trail.push(now);
  if (trail.length > 100) trail.shift();
});
const SETTINGS = /^#\/(settings|browsers|theme)\b/;
const before = () => trail.slice(0, -1).findLast(({ hash }) => hash !== location.hash && !(SETTINGS.test(location.hash) && SETTINGS.test(hash))) ?? null;
const over = () => [...document.querySelectorAll("dialog[open]")].at(-1) || document.querySelector('.menu-btn[aria-expanded="true"]') || seen(document.querySelector('.navmenu[aria-expanded="true"]'));
const stillOver = (n) => (n.matches("dialog") ? n.open : n.isConnected ? n.getAttribute("aria-expanded") === "true" : !!document.querySelector('.menu-btn[aria-expanded="true"]'));

const shown = (name) => S.cur?.name === name && $("main").dataset.for === name;

function move(id, to, ok, more = {}) {
  const from = location.hash;
  let at = null;
  return { id, ...more,
    async run() { to(); await until(ok); at = location.hash; },
    check: ok,
    // gone somewhere else since: that is the person's own move, it stays
    undo() { if (at === null || location.hash !== at) return "kept"; location.hash = from || "#/"; return "undone"; } };
}

export const acts = {
  open: (name) => move("open", () => go(name), () => shown(name),
    { name, target: () => rowOf(name), guard: () => !!session(name) }),
  // a session at its question card
  card: (name, id) => move("open", () => goCard(name, id), () => shown(name), { name, target: () => rowOf(name), guard: () => !!session(name),
    shown: () => [...document.querySelectorAll("#main .ask-card")].filter(seen).at(-1) }),
  // a section by its address: "#/schedule", "#/settings/general", "#/x/flow"
  view: (hash, title, go = () => { location.hash = hash; }) => move("view", go, () => location.hash.startsWith(hash), { name: title, target: () => tabOf(hash) }),
  // where the person was before this place, by the page's own trail; from any section of Settings — the place they were opened at
  back() {
    const to = before();
    // the trail ends there again: the next "back" goes further, not to and fro
    return to && move("back", () => { trail.length = trail.indexOf(to) + 1; location.hash = to.hash || "#/"; }, () => (location.hash || "#/") === (to.hash || "#/"));
  },
  // what lies over the page: a dialog (as its "Keep"), an open menu; null — nothing is open
  close() {
    const top = over();
    if (!top) return null;
    return { id: "close", undo: () => "cannot", target: () => (top.matches("dialog") ? null : top), check: () => !stillOver(top),
      async run() {
        if (top.matches("dialog")) { if (top.dispatchEvent(new Event("cancel", { cancelable: true }))) top.close(""); } else top.click();
        await until(() => !stillOver(top), 1000);
      } };
  },
  // the list's own search: the words stay in its field, where the person can go on typing
  find(text) {
    let was = "";
    const put = (v) => { const f = $("filter"); f.value = v; f.dispatchEvent(new Event("input", { bubbles: true })); };
    return { id: "find", text, target: () => seen($("filter")?.closest(".search")),
      run() { was = $("filter").value; put(text); },
      check: () => $("filter").value === text,
      undo() { if ($("filter").value !== text) return "kept"; put(was); return "undone"; } };
  },
  // the person's words into the open session's field, whole or not at all; a field with something in it is not touched
  write(name, text) {
    const box = () => boxes.get(name), put = (v) => { S.drafts[name] = v; box().refresh(); };
    return { id: "write", name, text, target: () => seen(document.querySelector("#main form.composer")),
      guard: () => shown(name) && !!box() && fieldFree(name),
      run() { put(text); S.dictated[name] = text; },
      check: () => S.drafts[name] === text && box()?.ta.value === text,
      undo() { if (S.drafts[name] !== text) return "kept"; put(""); delete S.dictated[name]; return "undone"; } };
  },
};

// nothing typed, attached or quoted in the session's field, and it is not aimed at a question card: words put there are a
// message of their own, not a tail of the person's text and not an answer
export function fieldFree(name) {
  return !(S.drafts[name] || "").trim() && !(S.pending[name] || []).length
    && S.replyTarget?.view !== name && S.cardAim?.view !== name;
}
