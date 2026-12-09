// The address of "Files" for this page (spec d3121692 §3.6). As a rule — the same host on its own port. Inside the
// phone app the page and "Files" come from the app's own proxy, and the app says where "Files" is by
// window.__hubFilesOrigin before the page's code runs; only https or http://127.0.0.1 (the app's proxy) are taken —
// any other value is a mistake or someone else's, and the usual address stands.
import { S } from "./state.js";

const APP = /^(https:\/\/[A-Za-z0-9.-]+(:\d{1,5})?|http:\/\/127\.0\.0\.1(:\d{1,5})?)$/;

// "Files" is another origin and cannot read this page's localStorage: a link into it carries the page's chosen theme as
// theme=<id> (files/static/theme.js takes it from the address, remembers it and removes it); nothing chosen on the page —
// theme=system, which clears an earlier choice in "Files" (it follows the system, Clean, as the page does)
export function themeParam() {
  try {
    const id = JSON.parse(localStorage.getItem("hub.theme") || "null")?.id;
    return `theme=${typeof id === "string" && id ? encodeURIComponent(id) : "system"}`;
  } catch { return "theme=system"; }
}

export function filesOrigin() {
  const o = window.__hubFilesOrigin;
  if (typeof o === "string" && APP.test(o)) return o;
  return `${location.protocol}//${location.hostname}:${S.snap?.files_port || 8788}`;
}
