// The shell: the app's own screens (the list of hubs, errors, adding a hub) in the WebView that has the Capacitor bridge.
// The hub's page never runs here — it opens in HubView, a window without a bridge. What decides is in hubs.mjs, pair.mjs,
// screen.mjs, gesture.mjs and texts.mjs (tested with node --test); this file only puts it on the screen.
//
// One screen, "Hubs", in the system's own look (iOS: large title and inset groups; Android: Material 3 lists): no hub
// yet — the groups "Add a hub" and "No hub yet?"; hubs — their group on top. Errors and messages are a card above the
// list. Pairing and removing ask as the system asks: Capacitor's Dialog plugin where the build has it, else a dialog
// drawn in the same look. Removing is a gesture: a swipe to the left (iOS), a long press (Android).
import { addAddress, lastHub, load, remove, save, setLast, startHub, withPath, withPorts } from "./hubs.mjs";
import { cameraRefused, firstTime, forgetOldLinks, pairError, pairedHub, parseOpen, parsePair } from "./pair.mjs";
import { axis, offset, PRESS, release, REVEAL, select, SLOP } from "./gesture.mjs";
import { platformOf, sections, storeOf, subOf } from "./screen.mjs";
import { icon } from "./icons.mjs";
import { pickLang, t as tr } from "./texts.mjs";

const Cap = window.Capacitor;
const HubView = Cap?.Plugins?.HubView;
const HubPair = Cap?.Plugins?.HubPair;
const Scanner = Cap?.Plugins?.CapacitorBarcodeScanner;
const App = Cap?.Plugins?.App;
const Dialog = Cap?.Plugins?.Dialog;   // @capacitor/dialog, when a build adds it: the system's own alert
const PLATFORM = platformOf(Cap, navigator.userAgent);
document.documentElement.classList.add(PLATFORM);
let catalog = {};
let lang = "en";
const t = (key, vars) => tr(catalog, lang, key, vars);

// what the screen shows besides the list itself
const ui = {
  note: null,      // the card above the list: {text, kind: "error" | "ok", action: {key, icon, href | run, id}}
  screen: "list",  // or "address"
  typed: "",       // the address typed, kept when it is refused
  addrError: "",   // why it was refused, under the field
  down: {},        // the hubs tried just now that did not answer: "Not responding" in their row
  selected: "",    // Android: the hub selected by a long press
  busy: false,     // a pairing on its way: a second tap does not pair twice
};

async function texts() {
  try {
    const all = await (await fetch("i18n.json")).json();
    lang = pickLang(Object.keys(all), navigator.languages);
    catalog = all;
  } catch {
    catalog = {};
  }
  document.documentElement.lang = lang;
}

function el(tag, attrs = {}, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v === undefined || v === null || v === false) continue;
    if (k === "onclick") e.addEventListener("click", v);
    else e.setAttribute(k, v === true ? "" : v);
  }
  for (const k of kids) if (k !== "" && k != null) e.append(k);
  return e;
}

const chevron = () => icon("chevron", "chev");

// ---- layers over the list (the address form, the sheet, a dialog, Android's selection): each is a step of the
// history, so Android's back closes the top one (the WebView goes back before it leaves the app)
const layers = [];
let ownBacks = 0;   // history.back() of a layer closed by its own button: its popstate is not the person's back
function layer(close) {
  const entry = { close, gone: false };
  layers.push(entry);
  history.pushState({ layer: layers.length }, "");
  return () => {
    if (entry.gone) return;
    entry.gone = true;
    layers.splice(layers.indexOf(entry), 1);
    ownBacks++;
    history.back();
    close();
  };
}
addEventListener("popstate", () => {
  if (ownBacks > 0) { ownBacks--; return; }
  const entry = layers.pop();
  if (entry && !entry.gone) { entry.gone = true; entry.close(); }
});

// ---- the system's question: true — the person said yes
function ask({ title, text, yes, no, danger = false, yesId = "" }) {
  if (Dialog?.confirm) {
    return Dialog.confirm({ title, message: text, okButtonTitle: yes, cancelButtonTitle: no })
      .then((r) => !!r?.value).catch(() => false);
  }
  return new Promise((resolve) => {
    let dismiss = () => {};
    const done = (v) => { dismiss(); resolve(v); };
    const d = el("dialog", { class: "alert", "aria-labelledby": "alert-title", tabindex: "-1" },
      el("div", { class: "alert-body" },
        el("h2", { class: "ask", id: "alert-title" }, title),
        text ? el("p", {}, text) : ""),
      el("div", { class: "alert-buttons" },
        el("button", { type: "button", class: "alert-no", onclick: () => done(false) }, no),
        el("button", { type: "button", class: danger ? "alert-yes danger" : "alert-yes", id: yesId || undefined,
          onclick: () => done(true) }, yes)));
    d.addEventListener("cancel", (e) => { e.preventDefault(); done(false); });
    document.body.append(d);
    dismiss = layer(() => leave(d));
    d.showModal();
    // the dialog itself takes the focus (a screen reader reads its title), no button looks pressed before a choice
    d.focus();
  });
}

// a dialog or a sheet goes out with its own short fade, then leaves the page
function leave(d) {
  d.classList.add("out");
  const gone = () => { if (d.open) d.close(); d.remove(); };
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) return gone();
  setTimeout(gone, 160);
}

// ---- "Where is the code?": the pairing's steps, in the hub page's own words of this language
function where() {
  return [t("web.settings.tab.general"), t("web.settings.tab.main"), t("web.connect.title")].join(" → ");
}

function whereSheet() {
  let dismiss = () => {};
  const d = el("dialog", { class: "sheet", "aria-labelledby": "sheet-title", tabindex: "-1" },
    el("div", { class: "grabber", "aria-hidden": "true" }),
    el("h2", { id: "sheet-title" }, t("mobile.shell.where_title")),
    el("ol", { class: "steps" },
      el("li", {}, t("mobile.welcome.step1")),
      el("li", {}, t("mobile.shell.where_open", { where: where() })),
      el("li", {}, t("mobile.shell.where_pair", { pair: t("web.connect.pair") }))),
    // where to get a hub stays reachable with hubs on the list too (the stores' reviewers look for it); without hubs the
    // list itself shows it right under the sheet, so it is not said twice
    load(localStorage).length ? el("a", { class: "sheet-link", href: GET_HUB_URL }, icon("install"),
      el("span", { class: "rowtext" }, el("span", { class: "label" }, t("mobile.shell.no_hub")),
        el("span", { class: "sub" }, t("mobile.shell.no_hub_hint"))), chevron()) : "",
    el("button", { type: "button", class: "sheet-close", onclick: () => dismiss() }, t("mobile.shell.close")));
  d.addEventListener("cancel", (e) => { e.preventDefault(); dismiss(); });
  // a tap outside the sheet (on the dialog's backdrop: the dialog itself is the target) closes it
  d.addEventListener("click", (e) => { if (e.target === d) dismiss(); });
  document.body.append(d);
  dismiss = layer(() => leave(d));
  d.showModal();
  d.focus();   // the sheet, not its link, takes the focus: nothing looks chosen when it comes up
}

// ---- the card above the list
function say(text, { kind = "error", action = null } = {}) {
  ui.note = text ? { text, kind, action } : null;
  ui.screen = "list";
  render();
  scrollTo(0, 0);
}

function card(note) {
  const a = note.action;
  let act = "";
  if (a) {
    const label = el("span", { class: "label" }, t(a.key));
    const kids = PLATFORM === "android" ? [label] : [a.icon ? icon(a.icon) : "", label, chevron()];
    act = a.href
      ? el("a", { class: "card-action", id: a.id, href: a.href }, ...kids)
      : el("button", { type: "button", class: "card-action", id: a.id, onclick: a.run }, ...kids);
  }
  return el("section", { class: `card ${note.kind}`, role: note.kind === "error" ? "alert" : "status" },
    el("div", { class: "card-text" }, icon(note.kind === "ok" ? "ok" : "error", "mark"), el("p", { class: "note" }, note.text)),
    act);
}

// ---- the screen "Hubs"
function rowOf(r) {
  const kids = [r.icon ? icon(r.icon) : "", el("span", { class: "rowtext" }, el("span", { class: "label" }, t(r.key)),
    r.sub ? el("span", { class: "sub" }, t(r.sub)) : ""), PLATFORM === "android" ? "" : chevron()];
  if (r.kind === "privacy") return el("li", {}, el("a", { class: "face", href: PRIVACY_URL }, ...kids));
  if (r.kind === "nohub") return el("li", {}, el("a", { class: "face two", href: GET_HUB_URL }, ...kids));
  const run = { scan, address: addressScreen, where: whereSheet }[r.kind];
  return el("li", {}, el("button", { type: "button", class: "face", id: r.kind === "scan" ? "scan" : undefined, onclick: run }, ...kids));
}

function hubRow(r, hub) {
  const selected = ui.selected === r.id;
  const sub = r.sub ? el("span", { class: r.sub.down ? "path down" : "path" }, r.sub.down ? icon("error") : "", t(r.sub.key)) : "";
  const face = el("button", { type: "button", class: "face hubrow", "aria-current": r.current ? "true" : undefined,
    "aria-pressed": PLATFORM === "android" && ui.selected ? String(selected) : undefined },
    selected ? el("span", { class: "picked" }, icon("check")) : el("img", { class: "hubicon", src: "icon.png", alt: "" }),
    el("span", { class: "hubbox" }, el("span", { class: "hub" }, r.name), sub),
    r.current && !selected ? icon("check", "tick") : PLATFORM === "android" ? "" : chevron());
  if (r.current) face.setAttribute("aria-label", `${r.name}, ${t("mobile.shell.current")}`);
  const li = el("li", { class: selected ? "hubline selected" : "hubline", "data-id": r.id });
  if (PLATFORM === "ios") {
    // the red button behind the row: the swipe shows it; Tab reaches it too, and then the row opens by itself
    const out = el("button", { type: "button", class: "swipe-remove", "aria-label": t("mobile.shell.remove", { name: r.name }),
      onclick: () => askRemove(hub, li) }, t("mobile.shell.remove_yes"));
    out.addEventListener("focus", () => openRow(li));
    out.addEventListener("blur", () => setTimeout(() => { if (!li.contains(document.activeElement)) closeRow(li); }, 0));
    li.append(out);
    swipe(li, face, hub);
  } else {
    press(li, face, hub);
  }
  face.addEventListener("click", () => {
    if (face.dataset.eaten) { delete face.dataset.eaten; return; }
    if (PLATFORM === "android" && ui.selected) return choose(hub);
    open(hub);
  });
  li.append(face);
  return li;
}

function list() {
  const hubs = load(localStorage);
  const current = lastHub(localStorage);
  const groups = sections({ hubs, current, down: ui.down, scanner: !!Scanner, platform: PLATFORM });
  const top = ui.selected && PLATFORM === "android"
    ? el("header", { class: "top picking" },
      el("button", { type: "button", class: "icon-btn", "aria-label": t("mobile.shell.close"), onclick: () => endSelect() }, icon("close")),
      el("h1", { class: "picked-count" }, t("mobile.shell.selected", { n: 1 })),
      el("button", { type: "button", class: "icon-btn", id: "remove-picked",
        "aria-label": t("mobile.shell.remove", { name: hubs.find((h) => h.id === ui.selected)?.name || ui.selected }),
        onclick: () => { const h = hubs.find((x) => x.id === ui.selected); if (h) askRemove(h); } }, icon("trash")))
    : el("header", { class: "top" }, el("h1", {}, t("mobile.shell.title")));
  return [top, ui.note ? card(ui.note) : "", ...groups.map((g) => el("section", { class: `group ${g.id}` },
    g.title ? el("h2", { class: "group-title" }, t(g.title)) : "",
    el("ul", { class: "rows" }, ...g.rows.map((r) => (r.kind === "hub" ? hubRow(r, hubs.find((h) => h.id === r.id)) : rowOf(r)))),
    g.footer ? el("button", { type: "button", class: "where-link", onclick: whereSheet }, t(g.footer)) : ""))];
}

// ---- adding by address: its own screen, "Add" in the bar
let leaveAddress = () => {};
function addressScreen() {
  ui.screen = "address";
  ui.typed = "";
  ui.addrError = "";
  leaveAddress = layer(() => { ui.screen = "list"; render(); });
  render();
  document.getElementById("addr")?.focus();
}

function addressForm() {
  const bad = !!ui.addrError;
  return [
    el("header", { class: "nav" },
      el("button", { type: "button", class: "back", "aria-label": t("mobile.shell.title"), onclick: () => leaveAddress() },
        icon("chevron", "chev back-chev"), el("span", { class: "back-label" }, t("mobile.shell.title"))),
      el("h1", { class: "nav-title" }, t("mobile.shell.address_screen")),
      el("button", { type: "submit", form: "local", class: "nav-add", id: "add-go" }, t("mobile.shell.add"))),
    el("form", { class: bad ? "local bad" : "local", id: "local", novalidate: true },
      el("label", { for: "addr", class: "group-title" }, t("mobile.shell.address_label")),
      el("div", { class: "field" },
        // text with the URL keyboard, not type=url: the WebView's own check would refuse a host without a scheme
        // ("hub.example.test"), which addressOrigin takes as https, and say so in the system's words
        el("input", { id: "addr", type: "text", inputmode: "url", autocomplete: "off", autocapitalize: "none", spellcheck: "false",
          enterkeyhint: "go", placeholder: "https://hub.example.test", "aria-invalid": bad ? "true" : undefined,
          "aria-describedby": bad ? "addr-err addr-hint" : "addr-hint" }),
        bad && PLATFORM === "android" ? icon("error", "field-mark") : ""),
      bad ? el("p", { class: "field-error", id: "addr-err", role: "alert" }, PLATFORM === "ios" ? icon("error") : "", ui.addrError) : "",
      el("p", { class: "hint", id: "addr-hint" }, t("mobile.shell.address_warning"))),
  ];
}

function submitAddress(e) {
  e.preventDefault();
  const typed = document.getElementById("addr").value;
  const r = addAddress(load(localStorage), typed);
  if (r.error) {
    // the reason under the field, the form left open with what was typed
    ui.typed = typed;
    ui.addrError = r.error === "exists" ? t("mobile.shell.err_exists") : t("mobile.shell.address_err");
    render();
    const f = document.getElementById("addr");
    f.value = typed;
    f.focus();
    return;
  }
  save(localStorage, r.hubs);
  ui.note = null;
  leaveAddress();
  open(r.hubs.at(-1));   // added — its window at once, as after a pairing
}

// the stores ask for the policy inside the app too: the same page the listings name (mobile/store/privacy.md)
export const PRIVACY_URL = "https://icons8.github.io/hub/privacy/";
const GET_HUB_URL = "https://github.com/icons8/hub#readme";

function render() {
  const app = document.getElementById("app");
  app.dataset.screen = ui.screen;
  app.replaceChildren(...(ui.screen === "address" ? addressForm() : list()));
  if (ui.screen === "address") {
    document.getElementById("local").addEventListener("submit", submitAddress);
    document.getElementById("addr").value = ui.typed;
  }
}

// ---- iOS: a swipe to the left shows "Remove"; a full swipe asks at once
let openLine = null;
function openRow(li) {
  if (openLine && openLine !== li) closeRow(openLine);
  openLine = li;
  li.classList.add("open");
  li.style.removeProperty("--reveal");   // the button settles at its own width, however far the finger went
  li.querySelector(".face").style.transform = `translateX(${-REVEAL}px)`;
}
function closeRow(li) {
  if (!li) return;
  li.classList.remove("open");
  const face = li.querySelector(".face");
  face.style.transform = "";
  li.style.removeProperty("--reveal");
  if (openLine === li) openLine = null;
}

function swipe(li, face, hub) {
  let g = null;
  face.addEventListener("pointerdown", (e) => {
    if (e.button !== 0) return;
    // a tap anywhere while another row is open only closes it
    if (openLine && openLine !== li) { closeRow(openLine); face.dataset.eaten = "1"; return; }
    g = { x: e.clientX, y: e.clientY, t: e.timeStamp, open: li.classList.contains("open"), ax: "", off: 0, id: e.pointerId };
  });
  face.addEventListener("pointermove", (e) => {
    if (!g || e.pointerId !== g.id) return;
    const dx = e.clientX - g.x;
    if (!g.ax) {
      g.ax = axis(dx, e.clientY - g.y);
      if (g.ax === "x") { face.setPointerCapture(e.pointerId); li.classList.add("dragging"); }
      if (g.ax === "y") { g = null; return; }
    }
    if (g.ax !== "x") return;
    g.off = offset(dx, g.open);
    g.speed = (e.clientX - (g.lx ?? g.x)) / Math.max(1, e.timeStamp - (g.lt ?? g.t));
    g.lx = e.clientX; g.lt = e.timeStamp;
    face.style.transform = `translateX(${g.off}px)`;
    li.style.setProperty("--reveal", `${Math.max(REVEAL, -g.off)}px`);
  });
  const end = (e) => {
    if (!g || e.pointerId !== g.id) return;
    const was = g;
    g = null;
    li.classList.remove("dragging");
    if (!was.ax) {
      if (was.open) { closeRow(li); face.dataset.eaten = "1"; }
      return;
    }
    face.dataset.eaten = "1";   // the click a drag ends with does not open the hub
    if (e.type === "pointercancel") return closeRow(li);
    const what = release(was.off, li.clientWidth, was.speed || 0);
    if (what === "close") return closeRow(li);
    openRow(li);
    if (what === "ask") askRemove(hub, li);
  };
  face.addEventListener("pointerup", end);
  face.addEventListener("pointercancel", end);
}

// ---- Android: a long press selects the row; the top bar offers the bin
function press(li, face, hub) {
  let p = null;
  const stop = () => { if (p) clearTimeout(p.timer); p = null; };
  face.addEventListener("pointerdown", (e) => {
    if (e.button !== 0 || ui.selected) return;
    p = { x: e.clientX, y: e.clientY };
    p.timer = setTimeout(() => {
      p = null;
      if (!ui.selected) { face.dataset.eaten = "1"; choose(hub); }
    }, PRESS);
  });
  face.addEventListener("pointermove", (e) => { if (p && Math.hypot(e.clientX - p.x, e.clientY - p.y) >= SLOP) stop(); });
  face.addEventListener("pointerup", stop);
  face.addEventListener("pointercancel", stop);
  // the system's own long press (and a right click, Shift+F10): the same selection, no menu of the WebView
  face.addEventListener("contextmenu", (e) => {
    e.preventDefault();
    stop();
    if (!ui.selected) { face.dataset.eaten = "1"; choose(hub); }
  });
}

let endSelectLayer = () => {};
function choose(hub) {
  const was = ui.selected;
  ui.selected = select(ui.selected, hub.id);
  if (!was && ui.selected) endSelectLayer = layer(() => { ui.selected = ""; render(); });
  if (was && !ui.selected) return endSelect();
  render();
  document.getElementById("remove-picked")?.focus();
}
function endSelect() {
  endSelectLayer();
  endSelectLayer = () => {};
  ui.selected = "";
  render();
}

// ---- removing asks first: pairing again needs the computer and a new code
async function askRemove(hub, li) {
  const name = hub.name || hub.id;
  const yes = await ask({ title: t("mobile.shell.remove_title", { name }), text: t("mobile.shell.remove_text"),
    yes: t("mobile.shell.remove_yes"), no: t("mobile.pair.no"), danger: true, yesId: "remove-yes" });
  if (!yes) return li ? closeRow(li) : undefined;
  if (ui.selected) { endSelectLayer(); endSelectLayer = () => {}; ui.selected = ""; }
  forget(hub);
}

// a hub is forgotten here: its keys and cookies go too (the hub's own "Unpair" is on its page)
async function forget(hub) {
  if (hub.channel && HubPair) await HubPair.forget({ r: hub.id }).catch(() => {});
  save(localStorage, remove(load(localStorage), hub.id));
  delete ui.down[hub.id];
  openLine = null;
  render();
}

async function open(hub, to = "") {
  if (!HubView) return say(t("mobile.shell.err_no_window"));
  try {
    // the hubs of this phone go with it: the strip's list in the window offers them (the current one marked)
    const hubs = load(localStorage).map((h) => ({ id: h.id, name: h.name || h.id }));
    const r = hub.address
      ? await HubView.open({ id: hub.id, name: hub.name || "", address: hub.address, hubs })
      : hub.channel
      ? await HubView.open({ id: hub.id, name: hub.name || "", channel: hub.channel, ports: hub.ports || undefined,
        to: to || undefined, hubs })
      : await HubView.open({ id: hub.id, name: hub.name || "", web: hub.web, files: hub.files || undefined, hubs });
    if (r?.ports) save(localStorage, withPorts(load(localStorage), hub.id, r.ports));   // the same origins next time: the cache stays
    delete ui.down[hub.id];
    // opened: the next start opens this one, the list marks it as the current one (a hub that failed to open is not)
    try {
      setLast(localStorage, hub.id);
    } catch { /* storage refused: the page is open all the same */ }
  } catch (e) {
    const code = e?.code || "";
    if (code === "hub_old") return say(t("mobile.shell.err_hub_old"));
    // Android's WebView without profiles, two hubs or more: one store for all of them — not opened (the audit, 08.12)
    if (code === "webview_old") {
      return say(t("mobile.shell.err_webview_old"), { action: { key: "mobile.shell.update_webview", icon: "update", id: "update-webview",
        href: "https://play.google.com/store/apps/details?id=com.google.android.webview" } });
    }
    // the channel's own failures and an unpairing are said by their events ("failed", "revoked") or the window's
    // loading screen; "closed" — the person left the window before its page came
    if (["key_changed", "offline", "unreachable", "tls", "channel", "revoked", "closed"].includes(code)) return;
    say(t("mobile.shell.err_open", { why: String(e?.message || e) }));
  }
}

async function scan() {
  try {
    const r = await Scanner.scanBarcode({ hint: 0, scanInstructions: " ", scanButton: false, scanText: " ",
      cameraDirection: 1, scanOrientation: 3 });
    if (r?.ScanResult) link(r.ScanResult, "scan");
  } catch (e) {
    // closed without a code: the list as it was; the camera refused: the reason in words and the way to the phone's
    // settings (the system asks only once — after "Don't allow" the person must go there)
    if (!cameraRefused(e)) return render();
    say(t("mobile.pair.err_camera"), HubPair?.openSettings ? { action: { key: "mobile.pair.open_settings", icon: "settings",
      id: "camera-settings", run: () => HubPair.openSettings().catch(() => {}) } } : {});
  }
}

// a link from the scanner ("scan"), the camera app or another app ("os"): pairing asks first, open only navigates
function link(url, from) {
  const open1 = parseOpen(url);
  if (open1) {
    const hub = load(localStorage).find((h) => h.id === open1.hub);
    return hub ? open(hub, open1.to) : say(t("mobile.pair.unknown_hub"));
  }
  const p = parsePair(url);
  if (p.error === "version") return say(t("mobile.pair.err_version"), { action: { ...storeOf(PLATFORM), icon: "update", id: "open-store" } });
  if (p.error) return say(t("mobile.pair.err_link"));
  // a pairing link of the app's own scheme handed over by the system: any app may claim the scheme, so its code may
  // have been seen elsewhere — only the https link (Universal Links, App Links) or the app's own scanner pair
  if (p.legacy && from !== "scan") return say(t("mobile.pair.err_scheme"));
  confirmPair(p);
}

// "Pair with <name>?" as the system asks: a link never pairs by itself (spec §7-6)
async function confirmPair(p) {
  if (ui.busy) return;
  if (ui.screen === "address") leaveAddress();
  const yes = await ask({ title: t("mobile.pair.ask", { name: p.n }), text: t("mobile.pair.via", { host: p.s }),
    yes: t("mobile.pair.yes"), no: t("mobile.pair.no"), yesId: "pair-yes" });
  if (yes) doPair(p);
}

async function doPair(p) {
  if (ui.busy) return;
  ui.busy = true;
  try {
    const answer = await HubPair.pair(p);
    const hub = pairedHub(p, answer);
    save(localStorage, [...remove(load(localStorage), hub.id), hub]);
    say(t("mobile.pair.done", { name: hub.name }), { kind: "ok" });   // under the window: the list, back from it, says so
    open(hub);   // paired — its window at once (spec §4: the last step is the hub's window)
  } catch (e) {
    say(t(pairError(e?.code)));
  } finally {
    ui.busy = false;
  }
}

// why the channel could not bring the page, in words (spec §5.1)
function failure(reason) {
  if (reason === "key_changed") return t("mobile.shell.err_key_changed");
  if (reason === "offline") return t("mobile.shell.err_offline");
  if (reason === "unreachable") return t("mobile.shell.err_unreachable");
  return t("mobile.shell.err_channel");
}

await texts();
// the window closed; its strip's list may have asked for another hub ("switch:<id>") or for a new one ("add")
HubView?.addListener("closed", (e) => {
  const why = String(e?.why || "");
  const next = why.startsWith("switch:") && load(localStorage).find((h) => h.id === why.slice(7));
  if (next) return open(next);
  render();
  if (why === "add" && Scanner) scan();
});
// the window's way to its hub changed (directly at home, through the server): the list says it under the hub's name
HubView?.addListener("path", (e) => {
  const hubs = withPath(load(localStorage), e.id, e);
  save(localStorage, hubs);
  // the line of that hub in the list now, without drawing the list anew (a note, an open row stay)
  const hub = hubs.find((h) => h.id === e.id);
  const box = [...document.querySelectorAll(".hubline")].find((li) => li.dataset.id === e.id)?.querySelector(".hubbox");
  if (!hub || !box) return;
  box.querySelector(".path")?.remove();
  const sub = subOf(hub, ui.down);
  if (sub) box.append(el("span", { class: sub.down ? "path down" : "path" }, sub.down ? icon("error") : "", t(sub.key)));
});
HubView?.addListener("failed", async (e) => {
  await HubView.close();
  // the window's proxy lost a port in the background (iOS): the window stopped; the hub opens anew — a new proxy and
  // a new launch secret (the audit, 08.12)
  const hub = e.reason === "lost" && load(localStorage).find((h) => h.id === e.id);
  if (hub) return open(hub);
  if (e.reason === "unreachable" && e.id) ui.down[e.id] = true;   // which one did not answer: its row says so
  say(failure(e.reason));
});
HubView?.addListener("revoked", async (e) => {
  const hubs = load(localStorage);
  const gone = hubs.find((h) => h.id === e.id);
  save(localStorage, remove(hubs, e.id));
  await HubPair?.forget({ r: e.id }).catch(() => {});
  await HubView.close();
  say(t("mobile.shell.revoked", { name: gone?.name || e.id }));
});
// a new intent is always acted on (a second tap on the same push opens it again) and remembered, so that only the
// launch intent a cold start replays is skipped
let fresh = false;   // a new intent came while starting: it is the one the person just gave, the launch one is older
App?.addListener("appUrlOpen", (e) => { fresh = true; firstTime(localStorage, e.url).catch(() => {}); link(e.url, "os"); });
await forgetOldLinks(localStorage).catch(() => {});   // before the launch link is looked at: it may be among them
render();
const launched = await App?.getLaunchUrl?.().catch(() => null);
if (launched?.url && await firstTime(localStorage, launched.url).catch(() => true) && !fresh) link(launched.url, "os");
// nothing asked (no link, no push's tap; a launch link replayed again is not asked): the hub opened last (the only one
// paired, when none was) opens by itself, the list is one step back from it
else if (!fresh) {
  const first = startHub(load(localStorage), lastHub(localStorage));
  if (first) open(first);
}
