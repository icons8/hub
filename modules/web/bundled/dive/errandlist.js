// The list of errands under the voice plate (errands.css): a row an errand, the newest first - the person's words, how it
// stands with who does it and since when, what came of it, and "Remove". One that has stalled has a press instead of a result.
// Only the nodes are made here; what a press does is errands.js.
import { stamp } from "/static/js/dom.js";

// the state of the core → its mark for the styles, its word
const STATE = { open: ["open", "web.dive.errand_s_open"], waiting: ["wait", "web.dive.errand_s_wait"], done: ["done", "web.dive.errand_s_done"],
  dropped: ["failed", "web.dive.errand_s_failed"], stalled: ["stuck", "web.dive.errand_s_stuck"] };
const node = (tag, cls, text = "") => {
  const n = document.createElement(tag);
  if (cls) n.className = cls;
  if (text) n.textContent = text;
  if (tag === "button") n.type = "button";
  return n;
};

export function listNode() {
  const ul = node("ul", "dive-errands dive-list");   // dive-list: what the plate takes away with the line it stood under (cloud.js)
  ul.id = "dive-errands";
  ul.setAttribute("role", "list");   // without the markers some screen readers stop calling it a list
  return ul;
}

// e - an errand of the snapshot; hub - the name of the hub's own session; why - the hub did not take it when asked: the reason
export function row(e, t, hub, why = "") {
  const li = node("li"), asked = node("span", "dive-asked", e.text), fate = node("span", "dive-fate");
  const [mark, word] = STATE[e.state] || STATE.open, state = node("span", "dive-state", t(word));
  const who = node("span", "dive-who"), name = node("button", "dive-name"), does = e.by || e.to;
  li.dataset.id = e.id;
  asked.title = e.text;   // the whole of a line that may be cut
  state.dataset.s = mark;
  name.dataset.name = does;
  name.append(node("span", "", does));
  who.append(name, ", ");
  fate.append(state, node("span", "", ", "), who, stamp(e.since));
  li.append(asked, fate);
  const came = e.how === "cancelled" ? t("web.dive.errand_cancelled") : e.result;
  if (e.state === "stalled") {   // the hub takes it over; the hub itself stalled - it is opened
    const next = node("span", "dive-next"), press = node("button", "dive-press", t(e.to === hub ? "web.dive.errand_open_hub" : "web.dive.errand_to_hub"));
    press.setAttribute("aria-label", `${press.textContent}: ${e.text}`);
    next.append(press);
    if (why) { const said = node("span", "dive-result", why); said.title = why; li.append(said); }   // refused: the press stays, with the reason
    li.append(next);
  } else if (came && ["done", "dropped"].includes(e.state)) {
    const result = node("span", "dive-result", came);
    result.title = came;
    li.append(result);
  }
  const drop = node("button", "dive-drop", t("web.dive.errand_drop"));
  drop.setAttribute("aria-label", `${drop.textContent}: ${e.text}`);
  li.append(drop);
  return li;
}
