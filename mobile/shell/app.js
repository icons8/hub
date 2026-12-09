// The shell: the app's own screens (the list of hubs, errors, settings) in the WebView that has the Capacitor bridge.
// The hub's page never runs here — it opens in HubView, a window without a bridge. What decides is in hubs.mjs and
// texts.mjs (tested with node --test); this file only puts it on the screen.
import { addAddress, lastHub, load, pathKey, remove, save, setLast, startHub, withPath, withPorts } from "./hubs.mjs";
import { cameraRefused, firstTime, forgetOldLinks, pairError, pairedHub, parseOpen, parsePair } from "./pair.mjs";
import { icon } from "./icons.mjs";
import { pickLang, t as tr } from "./texts.mjs";

const Cap = window.Capacitor;
const HubView = Cap?.Plugins?.HubView;
const HubPair = Cap?.Plugins?.HubPair;
const Scanner = Cap?.Plugins?.CapacitorBarcodeScanner;
const App = Cap?.Plugins?.App;
let catalog = {};
let lang = "en";
const t = (key, vars) => tr(catalog, lang, key, vars);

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
    if (k === "onclick") e.addEventListener("click", v);
    else e.setAttribute(k, v);
  }
  for (const k of kids) e.append(k);
  return e;
}

// where on the hub's page the pairing code is, in the page's own words of this language (tools/i18n.mjs copies them)
function where() {
  return [t("web.settings.tab.general"), t("web.settings.tab.main"), t("web.connect.title")].join(" → ");
}

// the steps of pairing: the first screen tells them in full, the list of hubs in one line under its button
function steps() {
  return el("ol", { class: "steps" },
    el("li", {}, t("mobile.welcome.step1")),
    el("li", {}, t("mobile.welcome.step2", { where: where(), pair: t("web.connect.pair") })),
    el("li", {}, t(Scanner ? "mobile.welcome.step3" : "mobile.welcome.step3_camera")));
}

function scanButton(cls) {
  return Scanner ? el("button", { class: cls, id: "scan", onclick: scan }, icon("qr"), t("mobile.pair.scan")) : "";
}

// a hub by its address, as a browser of the phone would open it: no channel of ours, no key check, no notifications —
// the page's own sign-in (the hub's password, Cloudflare Access) does the rest. Folded at the bottom, for the experienced
function byAddress() {
  return el("details", { class: "dev" },
    el("summary", {}, t("mobile.shell.address_title")),
    el("form", { class: "local", id: "local" },
      el("label", { for: "addr" }, t("mobile.shell.address_label")),
      // text with the URL keyboard, not type=url: the WebView's own check would refuse a host without a scheme
      // ("hub.example.test"), which addressOrigin takes as https, and say so in the system's words
      el("input", { id: "addr", type: "text", inputmode: "url", autocomplete: "off", autocapitalize: "none", spellcheck: "false",
        placeholder: "https://hub.example.test" }),
      el("p", { class: "hint" }, t("mobile.shell.address_warning")),
      el("button", { type: "submit" }, t("mobile.shell.add"))));
}

// the stores ask for the policy inside the app too: the same page the listings name (mobile/store/privacy.md)
export const PRIVACY_URL = "https://icons8.github.io/hub/privacy/";
function privacy() {
  return el("p", { class: "legal" }, el("a", { href: PRIVACY_URL }, t("mobile.shell.privacy")));
}

// no hub yet: what the app is, what it gives and how to pair — the screen a person sees first, and a store's reviewer
function welcome(note, action) {
  const feature = (name, key) => el("li", {}, icon(name), el("span", {}, t(key)));
  return [
    el("header", { class: "hero" },
      el("img", { class: "logo", src: "icon.png", alt: "", width: "72", height: "72" }),
      el("h1", {}, t("mobile.welcome.title"))),
    note ? el("p", { class: "note", role: "status" }, note) : "",
    action,
    el("section", { class: "card" },
      el("h2", {}, t("mobile.welcome.how")),
      steps(),
      scanButton("primary")),
    el("ul", { class: "features" },
      feature("chat", "mobile.welcome.feature_answer"),
      feature("board", "mobile.welcome.feature_watch"),
      feature("bell", "mobile.welcome.feature_push")),
    el("p", { class: "foot" }, t("mobile.welcome.no_hub"), " ",
      el("a", { href: "https://github.com/icons8/hub#readme" }, t("mobile.welcome.get_hub"))),
    byAddress(),
    privacy(),
  ];
}

function list(hubs, note, action) {
  const current = lastHub(localStorage);
  return [
    el("header", { class: "bar" },
      el("img", { class: "logo", src: "icon.png", alt: "", width: "32", height: "32" }),
      el("h1", {}, t("mobile.shell.title"))),
    note ? el("p", { class: "note", role: "status" }, note) : "",
    action,
    el("ul", { class: "hubs" }, ...hubs.map((h) => el("li", {},
      el("div", { class: "hubbox" }, el("button", { class: h.id === current ? "hub current" : "hub", onclick: () => open(h),
        ...(h.id === current ? { "aria-current": "true", "aria-label": `${h.name || h.id}, ${t("mobile.shell.current")}` } : {}) },
        h.name || h.id, ...(h.id === current ? [icon("check")] : [])),
        ...(pathKey(h.path) ? [el("span", { class: "path", onclick: () => open(h) }, t(pathKey(h.path)))] : [])),
      el("button", { class: "remove", "aria-label": t("mobile.shell.remove", { name: h.name || h.id }),
        onclick: (e) => askForget(h, e.currentTarget.closest("li")) }, icon("remove"))))),
    el("section", { class: "add" },
      el("h2", {}, t("mobile.shell.add_hub")),
      el("p", { class: "hint" }, t("mobile.pair.hint", { where: where(), pair: t("web.connect.pair") })),
      scanButton("secondary wide")),
    byAddress(),
    privacy(),
  ];
}

function render(note = "", action = "") {
  const app = document.getElementById("app");
  const hubs = load(localStorage);
  app.classList.toggle("noted", !!note);   // a note on the first screen: the three points give way, the scan button stays in view
  app.replaceChildren(...(hubs.length ? list(hubs, note, action) : welcome(note, action)));
  document.getElementById("local").addEventListener("submit", (e) => {
    e.preventDefault();
    const typed = document.getElementById("addr").value;
    const r = addAddress(load(localStorage), typed);
    if (r.error) {
      // the reason on top, the form left open with what was typed: drawn anew it came folded and empty
      render(r.error === "exists" ? t("mobile.shell.err_exists") : t("mobile.shell.address_err"));
      document.querySelector("details.dev").open = true;
      document.getElementById("addr").value = typed;
      return scrollTo(0, 0);
    }
    save(localStorage, r.hubs);
    render();
    open(r.hubs.at(-1));   // added — its window at once, as after a pairing
  });
}

async function open(hub, to = "") {
  if (!HubView) return render(t("mobile.shell.err_no_window"));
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
    // opened: the next start opens this one, the list marks it as the current one (a hub that failed to open is not)
    try {
      setLast(localStorage, hub.id);
    } catch { /* storage refused: the page is open all the same */ }
  } catch (e) {
    const code = e?.code || "";
    if (code === "hub_old") return render(t("mobile.shell.err_hub_old"));
    // Android's WebView without profiles, two hubs or more: one store for all of them — not opened (the audit, 08.12)
    if (code === "webview_old") {
      return render(t("mobile.shell.err_webview_old"), el("a", { class: "primary button", id: "update-webview",
        href: "https://play.google.com/store/apps/details?id=com.google.android.webview" }, t("mobile.shell.update_webview")));
    }
    // the channel's own failures and an unpairing are said by their events ("failed", "revoked") or the window's
    // loading screen; "closed" — the person left the window before its page came
    if (["key_changed", "offline", "unreachable", "tls", "channel", "revoked", "closed"].includes(code)) return;
    render(t("mobile.shell.err_open", { why: String(e?.message || e) }));
  }
}

// removing asks first, in the hub's own row: pairing again needs the computer and a new code
function askForget(hub, row) {
  row.replaceChildren(el("div", { class: "confirm" },
    el("p", {}, t("mobile.shell.remove_ask", { name: hub.name || hub.id })),
    el("div", { class: "row" },
      el("button", { class: "danger", id: "remove-yes", onclick: () => forget(hub) }, t("mobile.shell.remove_yes")),
      el("button", { class: "secondary", onclick: () => render() }, t("mobile.pair.no")))));
}

// a hub is forgotten here: its keys and cookies go too (the hub's own "Unpair" is on its page)
async function forget(hub) {
  if (hub.channel && HubPair) await HubPair.forget({ r: hub.id }).catch(() => {});
  save(localStorage, remove(load(localStorage), hub.id));
  render();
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
    render(t("mobile.pair.err_camera"), HubPair?.openSettings
      ? el("button", { class: "secondary wide", id: "camera-settings", onclick: () => HubPair.openSettings().catch(() => {}) },
        t("mobile.pair.open_settings")) : "");
  }
}

// a link from the scanner ("scan"), the camera app or another app ("os"): pairing asks first, open only navigates
function link(url, from) {
  const open1 = parseOpen(url);
  if (open1) {
    const hub = load(localStorage).find((h) => h.id === open1.hub);
    return hub ? open(hub, open1.to) : render(t("mobile.pair.unknown_hub"));
  }
  const p = parsePair(url);
  if (p.error) return render(p.error === "version" ? t("mobile.pair.err_version") : t("mobile.pair.err_link"));
  // a pairing link of the app's own scheme handed over by the system: any app may claim the scheme, so its code may
  // have been seen elsewhere — only the https link (Universal Links, App Links) or the app's own scanner pair
  if (p.legacy && from !== "scan") return render(t("mobile.pair.err_scheme"));
  confirmPair(p);
}

// "Pair with <name>?" on the screen: a link never pairs by itself (spec §7-6)
function confirmPair(p) {
  const app = document.getElementById("app");
  app.replaceChildren(
    el("header", { class: "bar" },
      el("img", { class: "logo", src: "icon.png", alt: "", width: "32", height: "32" }),
      el("h1", {}, t("mobile.pair.title"))),
    el("p", { class: "ask" }, t("mobile.pair.ask", { name: p.n })),
    el("p", { class: "hint" }, t("mobile.pair.via", { host: p.s })),
    el("div", { class: "row" },
      el("button", { class: "primary", id: "pair-yes", onclick: () => doPair(p) }, t("mobile.pair.yes")),
      el("button", { class: "secondary", onclick: () => render() }, t("mobile.pair.no"))),
  );
}

async function doPair(p) {
  document.getElementById("pair-yes")?.setAttribute("disabled", "");
  try {
    const answer = await HubPair.pair(p);
    const hub = pairedHub(p, answer);
    save(localStorage, [...remove(load(localStorage), hub.id), hub]);
    render(t("mobile.pair.done", { name: hub.name }));   // under the window: the list, back from it, says so
    open(hub);   // paired — its window at once (spec §4: the last step is the hub's window)
  } catch (e) {
    render(t(pairError(e?.code)));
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
  // the line of that hub in the list now, without drawing the list anew (a note on the screen stays)
  const i = hubs.findIndex((h) => h.id === e.id);
  const box = document.querySelectorAll(".hubs .hubbox")[i];
  if (!box) return;
  box.querySelector(".path")?.remove();
  const key = pathKey(hubs[i].path);
  if (key) box.append(el("span", { class: "path", onclick: () => open(hubs[i]) }, t(key)));
});
HubView?.addListener("failed", async (e) => {
  await HubView.close();
  // the window's proxy lost a port in the background (iOS): the window stopped; the hub opens anew — a new proxy and
  // a new launch secret (the audit, 08.12)
  const hub = e.reason === "lost" && load(localStorage).find((h) => h.id === e.id);
  if (hub) return open(hub);
  render(failure(e.reason));
});
HubView?.addListener("revoked", async (e) => {
  const hubs = load(localStorage);
  const gone = hubs.find((h) => h.id === e.id);
  save(localStorage, remove(hubs, e.id));
  await HubPair?.forget({ r: e.id }).catch(() => {});
  await HubView.close();
  render(t("mobile.shell.revoked", { name: gone?.name || e.id }));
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
