// The shell's list of hubs: what it keeps and checks, without the screen (node --test checks it).
// A hub: {id, name, web, files} — web and files are loopback origins the window loads (a debug build's stand). Paired
// hubs (spec §4) add their route and key. A hub by address: {id, name, address} — its page opened by that http(s)
// address as a browser would, with no channel of ours.

export const KEY = "hubs.v1";

export function load(storage) {
  try {
    const list = JSON.parse(storage.getItem(KEY) || "[]");
    return Array.isArray(list) ? list.filter((h) => h && typeof h.id === "string" &&
      (typeof h.web === "string" || typeof h.address === "string" ||
        (h.channel && typeof h.channel.s === "string" && typeof h.channel.k === "string"))) : [];
  } catch {
    return [];
  }
}

export function save(storage, hubs) {
  storage.setItem(KEY, JSON.stringify(hubs));
}

export function remove(hubs, id) {
  return hubs.filter((h) => h.id !== id);
}

// the hub the window showed last (its id): the app opens it again by itself, the list marks it as the current one
export const LAST = "hubs.last";

export function lastHub(storage) {
  try {
    return storage.getItem(LAST) || "";
  } catch {
    return "";
  }
}

export function setLast(storage, id) {
  storage.setItem(LAST, id);
}

// the hub the app opens by itself when it starts with nothing else asked (no link, no push): the one opened last; none
// opened yet — the only one paired. The last one removed or unpaired — nothing: the list, to choose from
export function startHub(hubs, last = "") {
  if (last) return hubs.find((h) => h.id === last) || null;
  return hubs.length === 1 ? hubs[0] : null;
}

// the proxy's two ports of a hub, kept with it: the WebView's cache is per origin (spec §5.1)
export function withPorts(hubs, id, ports) {
  const ok = (p) => Number.isInteger(p) && p > 1023 && p < 65536;
  if (!ports || !ok(ports.web) || !ok(ports.files)) return hubs;
  return hubs.map((h) => (h.id === id ? { ...h, ports: { web: ports.web, files: ports.files } } : h));
}

// how the hub was reached last (hub spec d3212826 §7): the window's ways of its page and its Files ("unknown",
// "trying", "direct", "relay") and whether the local network is allowed — kept with the hub, no address of it
const WAYS = ["unknown", "trying", "direct", "relay"];
export function withPath(hubs, id, path) {
  if (!path || !WAYS.includes(path.web) || !WAYS.includes(path.files)) return hubs;
  const kept = { web: path.web, files: path.files, allowed: path.allowed !== false };
  return hubs.map((h) => (h.id === id ? { ...h, path: kept } : h));
}

// the key of the line under a hub's name in the list, or null (not known yet): directly — the page directly (Files
// too, or not opened yet); Files through the server; through the server — with the hint where to allow the local
// network when the phone said no
export function pathKey(path) {
  if (!path || !WAYS.includes(path.web) || path.web === "unknown" || path.web === "trying") return null;
  if (path.web === "direct") return path.files === "relay" ? "mobile.shell.path_files_relay" : "mobile.shell.path_direct";
  return path.allowed === false ? "mobile.shell.path_denied" : "mobile.shell.path_relay";
}

// the origin of a hub's address typed by a person: http or https, a host, nothing else of the link's (no user, no
// password; a path, a query and a fragment are dropped: the page is the origin's); no scheme — https, but http for this
// computer itself (localhost, 127.x.x.x, [::1]): a hub there answers only over http. A bad one: null
const LOOPBACK = /^(localhost|\[::1\]|127(\.\d{1,3}){3})$/;
export function addressOrigin(text) {
  let raw = String(text || "").trim();
  if (!raw || /\s/.test(raw)) return null;
  if (!/^[a-z][a-z0-9+.-]*:\/\//i.test(raw)) {
    if (/^[a-z][a-z0-9+.-]*:/i.test(raw) && !/^[^/]+:\d+(\/|$)/.test(raw)) return null;   // "javascript:…", "mailto:…" — not a host:port
    let host = null;
    try {
      host = new URL(`https://${raw}`).hostname;   // the same reading of the host as below ("127.1" is 127.0.0.1)
    } catch {
      return null;
    }
    raw = `${LOOPBACK.test(host) ? "http" : "https"}://${raw}`;
  }
  let u;
  try {
    u = new URL(raw);
  } catch {
    return null;
  }
  if ((u.protocol !== "http:" && u.protocol !== "https:") || !u.hostname || u.username || u.password) return null;
  return u.origin;
}

// a stable mark of an origin (the id of a hub by address, and so its own store of cookies in the window): two 32-bit
// hashes side by side
function mark(text) {
  let a = 5381, b = 0;
  for (const c of text) {
    a = ((a * 33) ^ c.codePointAt(0)) >>> 0;
    b = (Math.imul(b, 65599) + c.codePointAt(0)) >>> 0;
  }
  return a.toString(36) + b.toString(36);
}

// add a hub by its address: {hubs} or {error: "address" | "exists"}; the hub is named by the address's host
export function addAddress(hubs, text) {
  const address = addressOrigin(text);
  if (!address) return { error: "address" };
  const id = `addr-${mark(address)}`;
  if (hubs.some((h) => h.address === address || h.id === id)) return { error: "exists" };   // the id is its store: never shared
  return { hubs: [...hubs, { id, name: new URL(address).host, address }] };
}
