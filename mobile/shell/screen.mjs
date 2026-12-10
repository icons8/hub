// What the screen "Hubs" holds, without the screen (node --test checks it); app.js draws it. One screen for everything:
// no hub yet — the empty list with "Add a hub" and "No hub yet?", the way the phone's Settings look; hubs — their group
// on top. A message or an error is a card above the list, its action a line of it.
import { pathKey } from "./hubs.mjs";

// the look the system expects: Android's (Material 3) or iOS's; a browser (a test page) — by its agent, else iOS
export function platformOf(cap, agent = "") {
  const p = cap?.getPlatform?.();
  if (p === "android" || p === "ios") return p;
  return /android/i.test(agent) ? "android" : "ios";
}

// the store of this app, for "the hub is newer than the app"
export const PLAY_URL = "https://play.google.com/store/apps/details?id=com.icons8.hub.mobile";
// the App Store's page of the app is known once it is published (its numeric id): until then the store's search
export const APP_STORE_URL = "https://apps.apple.com/search?term=Icons8%20Hub";
export function storeOf(platform) {
  return platform === "android"
    ? { key: "mobile.shell.open_play", href: PLAY_URL }
    : { key: "mobile.shell.open_app_store", href: APP_STORE_URL };
}

// a hub's line under its name: "does not answer" (it was tried just now and did not), else how it was reached
export function subOf(hub, down) {
  if (down?.[hub.id]) return { key: "mobile.shell.status_down", down: true };
  const key = pathKey(hub.path);
  return key ? { key } : null;
}

// the groups of the screen, top to bottom:
// - "hubs": the hubs, the current one marked (a tick instead of the chevron)
// - "add": scan (where the app has a scanner), by address; on iOS "Where is the code?" is the group's footer link, on
//   Android a row of its own (M3 lists have no footer links); while there is no hub a gray note under it says what
//   the app does (on iOS the link ends it, as the system's Settings word a group's footer)
// - "nohub": "No hub yet?" — only while there is none: with a hub the question is answered
// - "privacy"
export function sections({ hubs = [], current = "", down = {}, scanner = false, platform = "ios" } = {}) {
  const out = [];
  if (hubs.length) {
    out.push({ id: "hubs", rows: hubs.map((h) => ({ kind: "hub", id: h.id, name: h.name || h.id, current: h.id === current,
      sub: subOf(h, down) })) });
  }
  const add = [];
  if (scanner) add.push({ kind: "scan", icon: "qr", key: "mobile.pair.scan" });
  add.push({ kind: "address", icon: "link", key: "mobile.shell.by_address" });
  if (platform === "android") add.push({ kind: "where", icon: "help", key: "mobile.shell.where" });
  out.push({ id: "add", title: "mobile.shell.add_hub", rows: add, footer: platform === "android" ? "" : "mobile.shell.where",
    note: hubs.length ? "" : "mobile.shell.empty_note" });
  if (!hubs.length) {
    out.push({ id: "nohub", rows: [{ kind: "nohub", icon: "install", key: "mobile.shell.no_hub", sub: "mobile.shell.no_hub_hint" }] });
  }
  out.push({ id: "privacy", rows: [{ kind: "privacy", icon: "lock", key: "mobile.shell.privacy" }] });
  return out;
}

// a tap on a sheet's backdrop closes it: the backdrop is the dialog element itself, and so is every bit of the sheet
// not covered by a child (its padding, the gaps between the steps) — only where the finger is tells them apart
export function outside(rect, x, y) {
  return x < rect.left || x > rect.right || y < rect.top || y > rect.bottom;
}

// where an element settles: its layout box, which a transform (the sheet's slide-in) does not move — a tap on the top of
// a sheet still coming up is a tap inside it
export function frame(el) {
  const left = el.offsetLeft, top = el.offsetTop;
  return { left, top, right: left + el.offsetWidth, bottom: top + el.offsetHeight };
}
