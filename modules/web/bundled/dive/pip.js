// The small window over other programs (spec d4041261, Document Picture-in-Picture): the same cloud and line as the strip,
// next to them the picture taken last, and before the first one the chosen window itself.
import { createCloud } from "./cloud.js";

const SIZE = { width: 360, height: 72 };

export const supported = () => "documentPictureInPicture" in window && !!navigator.mediaDevices?.getDisplayMedia;

// the page's look in the window's own document: its sheets, and the root's class, theme marks and variables
function dress(doc) {
  const from = document.documentElement, to = doc.documentElement;
  for (const { name, value } of from.attributes) to.setAttribute(name, value);
  to.classList.remove("dive-on", "dive-up");
  to.classList.add("dive-small");
}
// Chrome tells this window that the system is dark whatever it is (seen in 156): the sheets' own question about it gets the
// page's answer
const DARK = matchMedia("(prefers-color-scheme: dark)"), ASKS = /\(\s*prefers-color-scheme\s*:\s*(dark|light)\s*\)/g;
const asked = new WeakMap();   // a rule → its own words
function tint(sheet) {
  let rules = [];
  try { rules = sheet?.cssRules || []; } catch {}   // a sheet of another origin does not show its rules
  for (const r of rules) {
    if (!r.media || !(asked.has(r) || r.media.mediaText.match(ASKS))) continue;
    if (!asked.has(r)) asked.set(r, r.media.mediaText);
    r.media.mediaText = asked.get(r).replace(ASKS, (_, want) => ((want === "dark") === DARK.matches ? "(min-width: 0px)" : "(max-width: 0px)"));
  }
}
const tintAll = (doc) => { for (const s of doc.styleSheets) tint(s); };
function sheets(doc) {
  for (const n of document.querySelectorAll("link[rel=stylesheet], style")) {
    const copy = doc.importNode(n, true);
    if (n.href) {
      copy.href = n.href;   // whole: the window's document has an address of its own
      copy.addEventListener("load", () => tint(copy.sheet));
    }
    doc.head.append(copy);
  }
  tintAll(doc);
}

export function createLittle({ el, t, onStop, onOff, onName, onSeen, onClose }) {
  let win = null, cloud = null, face = null, video = null, still = null;
  const look = new MutationObserver(() => win && dress(win.document));
  DARK.addEventListener("change", () => win && tintAll(win.document));
  const isOpen = () => !!win && !win.closed;

  function build() {
    const doc = win.document;
    sheets(doc); dress(doc);
    doc.title = t("web.dive.strip");
    cloud = createCloud({ el, t, onStop, onClose: onOff, onName: (name) => { window.focus(); onName(name); }, doc });
    face = el("div", "dive-face"); face.hidden = true;
    video = el("video"); video.muted = true; video.playsInline = true;
    video.setAttribute("aria-label", t("web.dive.shot_view"));
    still = el("canvas"); still.hidden = true;
    still.setAttribute("role", "img"); still.setAttribute("aria-label", t("web.dive.shot_last"));
    face.append(video, still);
    doc.body.replaceChildren(cloud.root, face);
    doc.addEventListener("visibilitychange", onSeen);
    // Esc in this window is a stop as on the page: the page does not hear it
    doc.addEventListener("keydown", (e) => { if (e.key === "Escape") { e.preventDefault(); onStop(); } });
    look.observe(document.documentElement, { attributes: true });
  }
  function gone() {
    if (!win) return;
    win = cloud = face = video = still = null;
    look.disconnect();
    onClose();
    onSeen();
  }

  return {
    get open() { return isOpen(); },
    get video() { return video; },
    get window() { return win; },
    seen: () => isOpen() && win.document.visibilityState === "visible",
    // from a press only: the browser opens it for nothing else
    async show() {
      if (isOpen()) return;
      const w = await window.documentPictureInPicture.requestWindow(SIZE);
      win = w;
      w.addEventListener("pagehide", () => { if (win === w) gone(); });
      build();
      onSeen();
    },
    close() { const w = win; gone(); w?.close(); },
    say(view) {
      if (!cloud) return;
      cloud.show(view);
    },
    // null — nothing to show; "live" — the chosen window; a frame — that very picture. pale — the last try took nothing
    picture(what, { pale = false } = {}) {
      if (!face) return;
      face.hidden = !what;
      still.hidden = !what || what === "live";
      face.toggleAttribute("data-pale", pale);
      if (still.hidden) return;
      still.width = Math.round(what.width / what.height * 88); still.height = 88;   // twice the 44 px it stands in
      still.getContext("2d").drawImage(what, 0, 0, still.width, still.height);
    },
  };
}
