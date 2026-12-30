// Why the voice is off, as the plate says it: the reason, what to do about it, and a press where the page can help.
const settings = () => { location.hash = "#/settings/accounts"; };   // Codex and its sign-in stand there
const plugins = () => { location.hash = "#/settings/plugins"; };   // turned off there while this page was open
const DO = {
  disabled: ["", "to_connect", plugins],
  no_codex: ["", "to_connect", settings], no_login: ["", "to_connect", settings],
  mic_none: ["mic_none", "again"], browser: ["browser"], https: [], no_wall: [], no_ears: [],
  other_tab: ["", "here"], limit: ["", "again"], quiet: ["", "again"], network: ["", "again"], failed: ["", "again"],
};
// ChatGPT, chosen to hear the talk, gave no text (modules/voice/cloudears.py): the reason in the words of the voice's settings
const REFUSED = { cloud_login: "cloud_lost", cloud_limit: "cloud_limit", cloud_blocked: "cloud_blocked" };
export const refusedBy = (t, code) => t(`web.voicehelp.${Object.hasOwn(REFUSED, code) ? REFUSED[code] : "cloud_failed"}`);
const phone = () => matchMedia("(pointer: coarse)").matches;
// The microphone is not given. Where it is allowed depends on where the hub is open, and the plate names that place: the
// page's own permission next to its address, the Hub app's in the phone's settings, a hub on an iPhone's home screen (asked
// again only at its next start), a window of its own without an address bar, or the browser itself shut out by the system
export function micPlace(system = false) {
  if (document.documentElement.classList.contains("in-app")) return "mic_app";
  if (system) return phone() ? "mic_phone" : "mic_system";
  if (navigator.standalone) return "mic_home";
  if (matchMedia("(display-mode: standalone)").matches) return "mic_window";
  return "mic_page";
}
// again — turns the voice on anew. A code without words of its own is a lost connection
export function trouble(t, code, { again }) {
  if (code === "mic_denied" || code === "mic_system")   // one line, and the press that asks for the microphone again
    return { mode: "off", word: t("web.dive.off"), sign: "none", line: t(`web.dive.${micPlace(code === "mic_system")}`), more: "", press: again, label: t("web.dive.mic_on"), stay: true, small: true };
  const key = Object.hasOwn(DO, code) ? code : "network", [how = "", label = "", go = again] = DO[key];
  return { mode: "off", word: t("web.dive.off"), sign: "none", line: t(`web.dive.why_${key}`), more: how ? t(`web.dive.fix_${how}`) : "",
    ...(label ? { press: go, label: t(`web.dive.do_${label}`) } : {}), stay: true };
}
