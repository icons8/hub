// What the catalog shows: the controls the page has today, built from the classes it already styles. Nothing here is a new
// component: a story is a function that returns a node the way the core's own code builds it, so the catalog can only show
// what exists. A component is { group, name, about, wide?, props: [{ prop, note?, values: [{ value, make }] }] }: one story for
// every value of every prop; "state" is a prop too. The groups and the names follow the Icons8 design system's catalog.
const LONG = "A label of two hundred characters, longer than any control is drawn for: it must wrap or be cut, not push the page apart. ".repeat(2).slice(0, 200);

export function components(hub) {
  const el = hub.el, ic = hub.icon;
  const by = (cls, text, tag = "button") => { const n = el(tag, cls, text); if (tag === "button") n.type = "button"; return n; };
  const each = (list, make, none = "default") => list.map((raw) => ({ value: String(raw) || none, make: () => make(raw) }));
  const round = (cls, name) => { const b = by(`btn ${cls}`); b.setAttribute("aria-label", cls); b.append(ic(name)); return b; };
  const wrap = (cls, ...kids) => { const n = el("div", cls); n.append(...kids); return n; };
  const check = (cls, on, off) => { const i = el("input", cls); i.type = "checkbox"; i.checked = on; i.disabled = off; i.setAttribute("aria-label", "switch"); return i; };
  const row = (text, input) => { const l = el("label", "opt"); l.append(el("span", null, text), input); return l; };
  const menuItems = (list) => list.map((it) => { const b = by(`gpop-i${it.danger ? " danger" : ""}`); b.append(el("span", "gi-l", it.label)); return b; });

  return [
    { group: "common", name: "Button", about: "`.btn`: a kind is a class next to it; a size is `small`; an icon button is `round`.", props: [
      { prop: "kind", note: "plain, primary, quiet, danger, action", values: each(["", "primary", "quiet", "danger", "action"], (k) => by(`btn ${k}`.trim(), k || "plain"), "plain") },
      { prop: "size", values: each(["", "small"], (s) => by(`btn ${s}`.trim(), s || "default")) },
      { prop: "shape", note: "round: an icon only, drawn as the composer draws it", values: [
        ...each(["round", "round quiet", "round send", "round mic", "round stop"], (c) => round(c, c.includes("send") ? "send" : c.includes("mic") ? "mic" : c.includes("stop") ? "stop" : "plus")),
        { value: "round stop (held)", make: () => round("round stop", "mic") },
      ] },
      { prop: "state", values: [
        { value: "disabled", make: () => { const b = by("btn primary", "disabled"); b.disabled = true; return b; } },
        { value: "with an icon", make: () => { const b = by("btn"); b.append(ic("plus"), el("span", null, "New")); return b; } },
        { value: "label of 200 characters", make: () => by("btn", LONG) },
      ] },
    ] },
    { group: "common", name: "Badge", about: "`.pill` is a state of a session (the colour comes from `data-s`); `.tag` is a counter or a mark in a row.", props: [
      { prop: "pill data-s", values: each(["busy", "dialog", "idle", "failed", "stopped"], (s) => { const p = el("span", "pill", s); p.dataset.s = s; return p; }) },
      { prop: "tag", values: each(["", "soft", "dismiss", "soft dismiss"], (c) => el("span", `tag ${c}`.trim(), c || "3"), "plain") },
      { prop: "state", values: [{ value: "label of 200 characters", make: () => wrap("cat-narrow", el("span", "tag", LONG)) }] },
    ] },
    { group: "data-entry", name: "Switch", wide: true, about: "`input.switch` inside `.set-page` is a switch; outside it the same input is a plain checkbox.", props: [
      { prop: "checked", values: each([false, true], (on) => wrap("set-page", check("switch", on, false))) },
      { prop: "state", values: [
        { value: "disabled, off", make: () => wrap("set-page", check("switch", false, true)) },
        { value: "disabled, on", make: () => wrap("set-page", check("switch", true, true)) },
        { value: "a row with a label", make: () => wrap("set-page sp-group", row("Show the preview under a message", check("switch", true, false))) },
        { value: "a row of 200 characters", make: () => wrap("set-page sp-group", row(LONG, check("switch", false, false))) },
        { value: "plain checkbox", make: () => check("", true, false) },
      ] },
    ] },
    { group: "data-entry", name: "Dropdown", wide: true, about: "`.gpop` is the page's menu (a title, items, a separator); `.sp-menu` is the “…” menu of a settings row.", props: [
      { prop: "menu", values: [
        { value: ".gpop", make: () => wrap("gpop menu", el("div", "gpop-t", "A session"), ...menuItems([{ label: "Move to a group" }, { label: "Stop" }]), el("hr"), ...menuItems([{ label: "Remove", danger: true }])) },
        { value: ".sp-menu (open)", make: () => {
          const d = el("details", "sp-menu"); d.open = true; const s = el("summary", "btn small quiet sp-menu-btn"); s.setAttribute("aria-label", "More"); s.append(ic("more"));
          const l = el("div", "sp-menu-list"); l.append(by("sp-menu-item", "Open"), by("sp-menu-item danger", "Remove")); d.append(s, l); return wrap("set-page cat-menu", d); } },
      ] },
      { prop: "state", values: [{ value: "item of 200 characters", make: () => wrap("gpop menu", ...menuItems([{ label: LONG }])) }] },
    ] },
    { group: "data-display", name: "Empty", wide: true, about: "`.empty` is a section with nothing in it; `.error-text` is a line of what went wrong.", props: [
      { prop: "view", values: [
        { value: ".empty", make: () => wrap("empty", el("h2", null, "Nothing here yet"), el("p", null, "Answers from your sessions will appear here.")) },
        { value: ".error-text", make: () => { const p = el("p", "error-text", "The hub did not answer."); p.setAttribute("role", "alert"); return p; } },
      ] },
      { prop: "state", values: [{ value: "text of 200 characters", make: () => wrap("empty", el("h2", null, LONG), el("p", null, LONG)) }] },
    ] },
    { group: "feedback", name: "Alert", wide: true, about: "`.sp-alert` is a band on top of a settings section. The class after it (`warn`, `ok`, `bad`, `info`) is passed today and changes nothing: every band is red.", props: [
      { prop: "tone", values: each(["warn", "ok", "bad", "info"], (tone) => alert(tone, "Something needs you", "One line of what and why.", [])) },
      { prop: "actions", values: each([0, 1, 2], (n) => alert("warn", "Something needs you", "One line of what and why.", [by("btn small primary", "Fix"), by("btn small", "Later")].slice(0, n))) },
      { prop: "state", values: [{ value: "text of 200 characters", make: () => alert("warn", LONG, LONG, [by("btn small", "Fix")]) }] },
    ] },
  ];

  function alert(tone, title, text, actions) {
    const b = el("div", `sp-alert ${tone}`), at = el("div", "sp-at");
    b.setAttribute("role", "status");
    const i = el("span", "sp-aic"); i.append(ic("warn"));
    at.append(el("p", "sp-atl", title), el("p", "sp-h", text));
    b.append(i, at, ...actions);
    return b;
  }
}
