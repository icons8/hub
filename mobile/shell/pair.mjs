// The links of the app (spec §3.3, §6): https://<hub-connect host>/pair#… from a hub's QR, icons8-hub://open?… —
// navigation only. Read here, without the screen; what the link asks is done only after the person confirms it.
// icons8-hub://pair?… is a hub's QR from before the https link (08.12): any app on the phone may claim that scheme, so
// it is read only off the app's own scanner (`legacy`), never when the system hands it over.

const ROUTE = /^[a-z2-7]{26}$/;
const PIN = /^[A-Za-z0-9_-]{43}$/;
const TOKEN = /^[A-Za-z0-9_-]{16,64}$/;
const HOST = /^(?=.{1,200}$)[a-z0-9]([a-z0-9-]*[a-z0-9])?(\.[a-z0-9]([a-z0-9-]*[a-z0-9])?)+$/;
const DIAL = /^127\.0\.0\.1:\d{1,5}$/;

function params(link) {
  let u;
  try {
    u = new URL(String(link || "").trim());
  } catch {
    return null;
  }
  // the QR: https://<any host>/pair#v=1&… — the host is only where a browser would find words (the code after "#",
  // the hub's key in it is what the pairing checks); http only to this phone's loopback (a test stand)
  if ((u.protocol === "https:" || u.protocol === "http:" && ["127.0.0.1", "localhost"].includes(u.hostname))
      && u.pathname === "/pair" && !u.search && !u.username && !u.password) {
    return { action: "pair", q: new URLSearchParams(u.hash.replace(/^#/, "")), legacy: false };
  }
  if (u.protocol !== "icons8-hub:") return null;
  // "icons8-hub://pair?…": the action is the host; some readers give "icons8-hub:pair?…"
  const action = (u.hostname || u.pathname.replace(/^\/+/, "")).toLowerCase();
  return { action, q: u.searchParams, legacy: true };
}

// a pairing link: {s, r, k, t, n[, dial], legacy} or {error}
export function parsePair(link) {
  const p = params(link);
  if (!p || p.action !== "pair") return { error: "not_pair" };
  const q = p.q;
  if (q.get("v") !== "1") return { error: "version" };
  const s = (q.get("s") || "").toLowerCase();
  const r = q.get("r") || "";
  const k = q.get("k") || "";
  const t = q.get("t") || "";
  const n = (q.get("n") || "").replace(/[\u0000-\u001f\u007f]/g, " ").trim().slice(0, 64);
  if (!HOST.test(s) || !ROUTE.test(r) || !PIN.test(k) || !TOKEN.test(t)) return { error: "bad" };
  const out = { s, r, k, t, n: n || r.slice(0, 8), legacy: p.legacy };
  const dial = q.get("dial");   // a test build's stand only (the native side refuses it in a release build)
  if (dial && DIAL.test(dial)) out.dial = dial;
  return out;
}

// a navigation link: {hub, to} — to is "s/<session>" or "s/<session>/qN", nothing else
export function parseOpen(link) {
  const p = params(link);
  if (!p || p.action !== "open") return null;
  const hub = p.q.get("hub") || "";
  const to = p.q.get("to") || "";
  if (!ROUTE.test(hub)) return null;
  if (to && !/^s\/[A-Za-z0-9._-]{1,80}(\/q\d{1,9})?$/.test(to)) return null;
  return { hub, to };
}

// A link is acted on once: a cold start from the recent apps hands the app the intent it was first opened with, and a
// pairing link used an hour ago must not come back over the screen. Kept as SHA-256 of the link, not the link: a
// pairing link carries a code, and one the person declined would lie in storage whole (the audit, 08.12).
// -> true — new (now recorded), false — seen.
export const LINKS = "links.v2";
const OLD_LINKS = ["links.v1"];   // whole links of earlier builds: dropped at the app's start (forgetOldLinks)

function seenOf(storage, key) {
  try {
    const seen = JSON.parse(storage.getItem(key) || "[]");
    return Array.isArray(seen) ? seen.filter((x) => typeof x === "string") : [];
  } catch {
    return [];
  }
}

// the whole links of an earlier build go into the hashed list (the launch intent a cold start replays stays seen),
// then the old list goes
export async function forgetOldLinks(storage) {
  for (const k of OLD_LINKS) {
    const old = seenOf(storage, k);
    if (old.length) {
      const now = seenOf(storage, LINKS);
      for (const u of old) {
        const h = await digest(u);
        if (!now.includes(h)) now.push(h);
      }
      storage.setItem(LINKS, JSON.stringify(now.slice(-20)));
    }
    storage.removeItem(k);
  }
}

// SHA-256 where the WebView has it (a secure context); else FNV-1a in 64 bits, twice over (no link either way)
async function digest(url) {
  const bytes = new TextEncoder().encode(String(url));
  if (globalThis.crypto?.subtle) {
    try {
      const d = await crypto.subtle.digest("SHA-256", bytes);
      return [...new Uint8Array(d)].map((b) => b.toString(16).padStart(2, "0")).join("");
    } catch { /* below */ }
  }
  const fnv = (seed) => {
    let h = 0xcbf29ce484222325n ^ seed;
    for (const b of bytes) h = BigInt.asUintN(64, (h ^ BigInt(b)) * 0x100000001b3n);
    return h.toString(16).padStart(16, "0");
  };
  return [1n, 2n, 3n, 4n].map(fnv).join("");
}

export async function firstTime(storage, url) {
  const h = await digest(url);
  const seen = seenOf(storage, LINKS);
  if (seen.includes(h)) return false;
  storage.setItem(LINKS, JSON.stringify([...seen.filter((x) => /^[0-9a-f]{64}$/.test(x)), h].slice(-20)));
  return true;
}

// the hub as the list keeps it after pairing
export function pairedHub(link, answer) {
  return {
    id: link.r,
    name: (answer?.hub || link.n || link.r).slice(0, 64),
    channel: { s: link.s, k: link.k, ...(link.dial ? { dial: link.dial } : {}) },
    device: answer?.device || "",
    status: typeof answer?.status === "string" && answer.status.startsWith("https://") ? answer.status : null,
  };
}

// the words of a pairing that failed, by the native side's code: a phone without network says so (not "the hub does
// not answer" — the hub is fine, the phone is not), anything unknown — try again with a new code
const PAIR_ERRORS = {
  pair_token: "mobile.pair.err_token",
  pair_rate: "mobile.pair.err_rate",
  key_changed: "mobile.shell.err_key_changed",
  offline: "mobile.shell.err_offline",
  unreachable: "mobile.shell.err_unreachable",
};
export function pairError(code) {
  return Object.hasOwn(PAIR_ERRORS, code || "") ? PAIR_ERRORS[code] : "mobile.pair.err_failed";
}

// the scanner's refusal of the camera: its own code (OS-PLUG-BARC-0007, the same on both platforms) or the camera and
// the permission named together in its words; another failure (cancelled, no camera) is not a refusal
export function cameraRefused(e) {
  if (e?.code === "OS-PLUG-BARC-0007") return true;
  const said = String(e?.message || e || "");
  return /camera.*(permission|access|denied)|(permission|access|denied).*camera/i.test(said);
}
