// What the section "Files" and a chat's "Files" panel share: the requests to /api/library (modules/web/library.py),
// a tile, and opening a file the way its feed row opens — a picture or a video in the page's own viewer, anything else
// in "Files" (the same /open link a path in the feed has), or a download when only the page serves it.
import { on } from "/static/js/parts.js";
import { filesOrigin, themeParam } from "/static/js/origin.js";   // where "Files" is for this page, and the page's theme
import { view } from "./viewer.js";   // pictures and videos one after another (from the "Media" plugin)

export const TABS = ["image", "doc", "code", "table", "media", "other"];
const TAB_KEY = { all: "web.library.tab_all", image: "web.library.tab_image", doc: "web.library.tab_doc",
  code: "web.library.tab_code", table: "web.library.tab_table", media: "web.library.tab_media", other: "web.library.tab_other" };
const HOW_KEY = { sent: "web.library.how_sent", attached: "web.library.how_attached", linked: "web.library.how_linked",
  written: "web.library.how_written" };
const EXT_SHORT = 4;   // letters of an extension on a tile's badge

export const tabName = (hub, k) => hub.t(TAB_KEY[k] || TAB_KEY.other);
export function howName(hub, it) {
  if (it.how === "member") return it.by || hub.t("web.library.how_member");
  return hub.t(HOW_KEY[it.how] || HOW_KEY.linked);
}

// one request: {snap, page, expired, items, more, counts, groups, changed, progress} or {error}
export async function load(q) {
  const p = new URLSearchParams();
  for (const [k, v] of Object.entries(q)) {
    if (v == null || v === "" || v === 0 || (k === "group" || k === "type") && v === "all") continue;   // the defaults
    p.set(k, v);
  }
  try {
    const r = await fetch("/api/library?" + p.toString(), { headers: { "X-Hub": "1" } });
    if (r.status === 404) return { off: true, items: [] };
    if (!r.ok) return { error: r.status };
    return await r.json();
  } catch (e) {
    return { error: String(e) };
  }
}

const enc = encodeURIComponent;
// a preview: /api/file scales a picture and gives a video's frame (?w=); "Files" gives the file itself. The address carries which
// writing of the file it is: a browser keeps a picture by its address, one written over at the same path stayed the old one
const version = (it) => `&v=${enc(`${it.ts}-${it.size ?? ""}`)}`;
const inFiles = (it) => it.source || it.path;   // of a sent file: its source while "Files" shows it (path is the kept copy)
export const thumbOf = (it, w = 360) => it.api ? `/api/file?path=${enc(it.api)}&w=${w}${version(it)}`
  : it.files ? `${filesOrigin()}/raw?path=${enc(inFiles(it))}${version(it)}` : null;
export const fileOf = (it) => it.api ? `/api/file?path=${enc(it.api)}` : `${filesOrigin()}/raw?path=${enc(inFiles(it))}`;

export const filesHome = () => `${filesOrigin()}/?${themeParam()}`;   // "Files" on its list of project folders

// the link a path in the feed has (markdown.js fileLink): the source, and the sent copy when the source is gone
export function openInFiles(it, session) {
  const q = [`path=${enc(it.copy && !it.files ? it.copy : inFiles(it))}`];
  if (it.copy && it.files) q.push(`alt=${enc(it.copy)}`);
  if (session || it.session) q.push(`session=${enc(session || it.session)}`);
  return `${filesOrigin()}/open?${q.join("&")}&${themeParam()}`;
}

const VIDEO = /\.(mp4|mov|webm|mkv|m4v)$/i;
const viewable = (x) => (x.api || x.files) && (x.kind === "image" && !/\.svg$/i.test(x.name) || x.kind === "media" && VIDEO.test(x.name));

// a picture or a video opens over the page with the others of the list (← →); a document — "Files"
export function open(it, list, hub) {
  if (viewable(it)) {
    const seq = list.filter(viewable);
    return view(hub, seq.map((x) => ({ name: x.name, url: fileOf(x), video: x.kind === "media",
      poster: x.kind === "media" && x.api ? thumbOf(x) : null })), seq.indexOf(it));
  }
  const url = it.files && it.kind !== "media" ? openInFiles(it) : fileOf(it);
  // a link pressed, as a path in the feed is: the phone app takes such a link into its sheet of "Files" (its link
  // policy), where a script's window.open would go nowhere
  const a = document.createElement("a");
  a.href = url;
  a.target = "_blank";
  a.rel = "noopener";
  document.body.append(a);
  a.click();
  a.remove();
}

export function ago(hub, ts) {
  const s = Math.max(0, Date.now() / 1000 - ts);
  if (s < 3600) return hub.t("web.library.ago_minutes", { count: Math.max(1, Math.round(s / 60)) });
  if (s < 86400) return hub.t("web.library.ago_hours", { count: Math.round(s / 3600) });
  return hub.t("web.library.ago_days", { count: Math.round(s / 86400) });
}

function badge(hub, it) {
  const dot = it.name.lastIndexOf(".");
  const ext = dot > 0 ? it.name.slice(dot + 1, dot + 1 + EXT_SHORT) : "";   // README, Dockerfile: no extension to show
  const b = hub.el("span", "flib-badge", ext ? ext.toUpperCase() : null);
  if (!ext) b.append(hub.icon("file"));
  b.dataset.kind = it.kind;
  return b;
}

function preview(hub, it, w) {
  const video = it.kind === "media" && it.api && /\.(mp4|mov|webm|mkv|m4v)$/i.test(it.name);   // its frame; sound — a badge
  const src = (it.kind === "image" || video) && thumbOf(it, w);
  if (!src || it.name.toLowerCase().endsWith(".svg")) return null;   // svg: a script may be in it, it stays a badge
  const im = hub.el("img", "flib-img");
  im.loading = "lazy";
  im.decoding = "async";
  im.alt = "";
  if (it.w && it.h) {   // its proportions before it arrives: the tiles stand in columns, a box that grew moves the ones below it
    im.classList.add("flib-sized");
    im.style.aspectRatio = `auto ${it.w} / ${it.h}`;   // auto: the arrived picture's own proportions win over a stale size
  }
  im.src = src;
  im.addEventListener("error", () => im.replaceWith(badge(hub, it)), { once: true });   // a video without a poster
  return im;
}

// a tile: the preview (a picture, a video's frame) or a badge, the name, the caption, "who, when, how"
export function tile(hub, it, { list, row = false, agent = true, onMenu, onOpen } = {}) {
  const b = hub.el("button", row ? "flib-row" : "flib-tile");
  b.type = "button";
  b.dataset.kind = it.kind;
  const pic = preview(hub, it, row ? 120 : 480);
  const head = hub.el("span", "flib-head");
  head.append(pic && row ? pic : badge(hub, it));
  if (pic && !row) b.append(pic);
  const txt = hub.el("span", "flib-txt");
  txt.append(hub.el("span", "flib-name", it.name));
  const why = it.caption || it.folder;
  if (why) txt.append(hub.el("span", it.caption ? "flib-why" : "flib-why flib-folder", why));
  const meta = hub.el("span", "flib-meta");
  if (agent) meta.append(hub.el("span", "flib-agent", it.by && it.by !== it.agent ? it.by : it.agent));
  meta.append(hub.el("span", null, ago(hub, it.ts)), hub.el("span", "flib-how", howName(hub, it)));
  txt.append(meta);
  if (row || !pic) head.append(txt); else b.append(txt);
  if (row || !pic) b.prepend(head);
  b.title = inFiles(it);
  on(b, "click", "open", () => (onOpen ? onOpen(it) : open(it, list(), hub)));
  if (onMenu) on(b, "contextmenu", "menu", (n, e) => { e.preventDefault(); onMenu(it, n); });
  return b;
}

// grey boxes in the place of the tiles while there are none to show (the server is still reading, a query is asked):
// one node kept, so that the page's redraws do not restart its pulse
let skel = null;
export function skeleton(hub) {
  if (!skel) {
    skel = hub.el("div", "flib-skel");
    skel.setAttribute("aria-busy", "true");
    for (let i = 0; i < 9; i++) skel.append(hub.el("i"));
  }
  return skel;
}

// the tabs with their counts: a tab with nothing is not shown; "all" always
export function tabs(hub, counts, current, pick) {
  const box = hub.el("div", "flib-tabs");   // filter buttons (pressed or not), not a tab list: Tab walks them as buttons
  for (const k of ["all", ...TABS]) {
    const n = counts?.[k] || 0;
    if (k !== "all" && !n) continue;
    const b = hub.el("button", "flib-tab");
    b.type = "button";
    b.setAttribute("aria-pressed", String(k === current));
    b.append(hub.el("span", null, tabName(hub, k)), hub.el("b", null, String(n)));
    box.append(on(b, "click", "type:" + k, () => pick(k)));
  }
  return box;
}
