// Why the voice is off, as the plate says it: the reason, what to do about it, and a press where the page can help.
const settings = () => { location.hash = "#/settings/accounts"; };   // Codex and its sign-in stand there
const plugins = () => { location.hash = "#/settings/plugins"; };   // turned off there while this page was open
const voice = () => { location.hash = "#/settings/modules"; };   // the hub's dictation is set up there: the voice hears with it
const DO = {
  disabled: ["", "to_connect", plugins], no_voice: ["", "to_connect", voice],
  no_codex: ["", "to_connect", settings], no_login: ["", "to_connect", settings],
  mic_denied: ["mic_denied", "again"], mic_none: ["mic_none", "again"], browser: ["browser"], https: [], no_wall: [], no_ears: [],
  other_tab: ["", "here"], limit: ["", "again"], quiet: ["", "again"], network: ["", "again"], failed: ["", "again"],
};
// again — turns the voice on anew. A code without words of its own is a lost connection
export function trouble(t, code, { again }) {
  const key = Object.hasOwn(DO, code) ? code : "network", [how = "", label = "", go = again] = DO[key];
  return { mode: "off", word: t("web.dive.off"), sign: "none", line: t(`web.dive.why_${key}`), more: how ? t(`web.dive.fix_${how}`) : "",
    ...(label ? { press: go, label: t(`web.dive.do_${label}`) } : {}), stay: true };
}
