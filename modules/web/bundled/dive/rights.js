// What the voice does not do by itself (spec d4704025: whatever can be pressed or written by hand can be said; the dangerous -
// only by the owner's own voice, and the hub does not tell voices apart yet). A list of what is refused, not of what is
// allowed: a press by voice is looked at by what it writes to the hub, so a new button is the voice's from its first day.
// Refused is what cannot be taken back by the same control, what gives somebody rights or brings in code, secrets, sign-ins,
// a restart, money. The place is opened and the button shown; the press is the person's.
//
// Every path of the core is known to tests/test_dive_rights.py as refused or open: a new one makes that test ask which.
const any = (kind) => () => kind;
// a session's answer and a message have their own ways by voice (reply.js, send.js, main.js pass), marked so by the page and
// checked by the core: a button that would write one is not taken for the person's words
const words = (mark) => (b) => (b.spoken === mark ? "" : "words");

const PATHS = {
  // gone for good
  "/api/session/remove": any("delete"), "/api/session/fire": any("delete"), "/api/schedule/remove": any("delete"), "/api/plugins/remove": any("delete"),
  "/api/modules/forget": any("delete"), "/api/modules/reset": any("delete"), "/api/queue/cancel": any("ask"), "/api/question/dismiss": any("ask"),
  "/api/session/compact": any("ask"),
  // work stops
  "/api/interrupt": any("ask"), "/api/session/close": any("ask"), "/api/session/stop": any("stop"), "/api/session/reload": any("stop"),
  "/api/restart": any("restart"), "/api/accounts/use": any("restart"),   // (every session starts anew under another account)
  // somebody or something gets rights
  "/api/tools": any("right"), "/api/tools/grant": any("right"), "/api/tools/revoke": any("right"), "/api/session/role": any("right"),   // (an agent is made no agent again only by dismissing it)
  "/api/tools/add": any("install"), "/api/permission": any("right"),
  "/api/tools/suggest": (b) => (b.action === "dismiss" ? "" : "right"), "/api/modules/model": any("right"),
  "/api/spec": (b) => (b.action === "peek" ? "" : "right"), "/api/away": (b) => (b.deputies ? "right" : ""),
  "/api/bus/act": (b) => (["people", "view", "preview", "history", "rename", "name"].includes(b.op) ? "" : "right"), "/api/bus/start": any("right"),
  "/api/push/register": any("right"), "/api/resume": any("right"), "/api/page-key": any("secret"), "/api/instances": any("right"),
  // code comes in, or another version of it
  "/api/plugins/install": (b) => (b.preview === true ? "" : "install"), "/api/plugins/update": any("install"), "/api/plugins/fix": any("install"),
  "/api/plugins/review": any("install"), "/api/modules/enable": (b) => (b.enabled === false ? "" : "install"),   // a module from outside runs once it is on
  "/api/setup/run": (b) => (b.step === "doctor" ? "" : "install"),   // the check that "About" starts by itself
  "/api/setup/host": any("install"), "/api/voice/local": any("install"),
  "/api/dive/model": (b) => (b.cancel === true ? "" : "install"),   // the model the voice hears with: "Download" is the person's press, a cancel may be said
  "/api/update/install": any("install"), "/api/update/rollback": any("install"), "/api/update/fix": any("install"), "/api/update/local-edits": any("install"),
  "/api/app/restore": any("install"), "/api/app/undo": any("install"),
  // sign-ins
  "/api/setup/input": any("secret"), "/api/engines": any("signin"), "/api/codex/login": any("signin"), "/api/codex/logout": any("signin"), "/api/codex/add": any("signin"),
  "/api/signin": any("signin"), "/api/signout": any("signin"), "/api/mcp/login": any("signin"), "/api/mcp/callback": any("signin"),
  // words in the person's name
  "/api/send": words("sent"), "/api/answer": words("voice"), "/api/session/train": any("words"),
};
const UNDER = [["/api/secrets", "secret"], ["/api/connect", "right"]];   // these and all beneath them

// settings that open the hub, give the sessions more rights, send data out, spend or delete by themselves
const SETTINGS = new Set(["permissions.auto_allow", "setting_sources", "connectors", "admit.mode", "claude_source", "codex_source", "update.branch",
  "budget.owner_gate", "budget.until_limit", "executors.remove_after_hours", "secrets.enabled", "tailnet.enabled", "gateway.enabled", "stats.enabled"]);
const MODULES = new Set(["tailnet", "gateway", "stats", "secrets"]);

// a path the core does not know is a module's or a plugin's own: refused by the word in it, or in what it is told to do
const VERB = /(?:^|[/_.:-])(?:remove|delete|del|drop|erase|clear|purge|wipe|forget|reset|uninstall|install|revoke|grant|allow|approve|permit|stop|kill|interrupt|restart|reboot|shutdown|deploy|publish|release|merge|pay|payment|buy|order|charge|refund|send|post|mail|invite|token|secrets?|password|login|logout|signin|signout)(?=$|[/_.:-])/i;

// the core's own paths that are open (layout - "undo" puts the arrangement back whole, deeds.js; plugins/toggle - a plugin is let in when
// it is installed, with its rights read: on and off is the person's everyday; a module of another hand is let in by its switch; feed/post - a plugin's own channel on this hub: its settings are kept there too)
const OPEN = new Set(["first/task", "first/drop", "first/sign", "seen", "hold", "paths", "dismiss", "layout", "react", "errand", "backlog", "upload", "upload/raw", "voice", "voice/draft", "voice/raw", "voice/failed", "send/receipt", "owner/back", "inject", "fyi/send",
  "dive", "dive/start", "dive/sound", "dive/ask", "dive/tool", "dive/drop", "dive/stop", "dive/log", "dive/trace", "dive/read", "bus/job", "mcp/dismiss", "mcp/link", "tools/link", "accounts/probe", "setup/cancel",
  "session/icon", "session/model", "session/effort", "session/parallel", "session/solo", "session/spec", "session/resume", "session/kit", "schedule/retarget", "settings/title", "modules/toggle", "settings/set",
  "plugins/toggle", "update/check", "feed/post", "app/hello", "module-model", "stats"].map((x) => `/api/${x}`));

// body - as it is sent; what is no text (a file) is judged by the path alone
// "ask" - by the line "act" alone, which gives it five seconds on the plate to be kept back (asks.js): not by a press of its button
// → why the voice does not do it: "delete" | "stop" | "restart" | "right" | "install" | "secret" | "signin" | "words" | "verb"; "" - it may
export function danger(path, body = "") {
  let b;
  try { b = typeof body === "string" ? JSON.parse(body || "{}") || {} : null; } catch { b = null; }
  const own = PATHS[path], under = UNDER.find(([p]) => path === p || path.startsWith(`${p}/`));
  if (under) return under[1];
  if (own) return own(b || {});
  if (path === "/api/settings/set") return !b?.key || SETTINGS.has(b.key) ? "right" : "";
  if (path === "/api/modules/toggle") return !b?.id || MODULES.has(b.id) ? "right" : "";
  if (OPEN.has(path)) return "";
  const told = b ? ["op", "do", "action", "act", "cmd", "command", "method", "what"].map((k) => (typeof b[k] === "string" ? b[k] : "")) : [];
  return [path, ...told].some((x) => VERB.test(x)) ? "verb" : "";
}
