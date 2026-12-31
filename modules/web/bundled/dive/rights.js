// What a press by voice may write to the hub at once, and what stands on the plate first (spec d4704025:
// whatever can be pressed can be said). The voice is the person's: nothing is refused for what it does. But the hub
// does not tell voices apart, so what the same control cannot take back, what stops work, lets another's code in or gives rights
// waits five seconds on the plate, where it can be kept back (hold.js, held.js); so does whatever the page itself asks about first
// (guard.js). A switch is a setting, one of the hub's own modules and an engine too; a module of another hand is another's code, and its
// switch waits as an install does. A press is looked at by what it writes, so a new button is the voice's from its first day.
//
// Every path of the core is known to tests/test_dive_rights.py as one or the other: a new one makes that test ask which.
const WAITS = new Set([
  // gone for good, or away
  "session/remove", "session/fire", "schedule/remove", "plugins/remove", "modules/forget", "queue/cancel", "question/dismiss", "codex/logout", "signout",
  // work stops
  "interrupt", "session/close", "session/stop", "session/reload", "session/compact", "restart", "accounts/use", "setup/host",
  // somebody gets rights, or a session its work
  "tools", "tools/grant", "tools/revoke", "permission", "session/role", "session/train", "resume", "page-key", "plugins/fix", "plugins/review", "update/fix",
  // another's code comes in, or another version of it
  "tools/add", "plugins/update", "update/install", "update/rollback", "update/local-edits", "app/restore", "app/undo",
  // another hub or a device
  "bus/start", "connect/pair", "connect/revoke", "connect/off", "connect/install",
].map((x) => `/api/${x}`));

const when = (waits) => (b) => (waits(b) ? "wait" : "");
// the same path does both: told by what is sent
const TOLD = {
  "/api/spec": when((b) => b.action !== "peek"), "/api/away": when((b) => !!b.deputies),   // (the deputies answer for the person)
  "/api/plugins/install": when((b) => b.preview !== true), "/api/voice/local": when((b) => b.remove === true),   // (a model's files)
  "/api/modules/enable": when((b) => b.enabled !== false),   // a module from outside runs once it is on
  "/api/engines": when((b) => ["main", "deny"].includes(b.do)),   // the hub starts anew; the sessions of an engine turned off fall asleep, or go over to another
  "/api/mcp/login": when((b) => b.confirmed === true),   // it runs a command of a repo's: the page asks about it too
  "/api/instances": when((b) => b.op !== "clear"),
  "/api/teach": when((b) => !["shown", "no", "undo"].includes(b.action)),   // "yes" gives a role or a tool; "Not needed" has its own "Undo"
  "/api/bus/act": when((b) => (b.op === "mode" ? b.mode === "remote" : !["people", "view", "preview", "history", "link_text", "cancel", "rename", "name", "person", "files"].includes(b.op))),
  // the page's own words to a session, behind a button ("Fix", "Ask the hub"). What the person says goes by its own ways (send.js,
  // reply.js, main.js pass), marked so by the page and checked by the core: it has stood on the plate already
  "/api/send": when((b) => b.spoken !== "sent"), "/api/answer": (b) => (b.spoken === "voice" ? "" : "words"),
  // a value is typed by hand alone (controls.js); what is typed so may be saved by a word
  "/api/secrets/copy": () => "", "/api/secrets/pin": when((b) => !["open", "lock"].includes(b.op)),
};
const UNDER = ["/api/secrets"];   // this and all beneath it, where TOLD says nothing

// a path the core does not know is a module's or a plugin's own: it waits by the word in it, or in what it is told to do
const VERB = /(?:^|[/_.:-])(?:remove|delete|del|drop|erase|clear|purge|wipe|forget|reset|uninstall|install|revoke|grant|allow|approve|permit|stop|kill|interrupt|restart|reboot|shutdown|deploy|publish|release|merge|pay|payment|buy|order|charge|refund|send|post|mail|invite|token|secrets?|password|login|logout|signin|signout)(?=$|[/_.:-])/i;

// the core's own paths that are done at once: any setting, switch and choice, what is put on by a switch and off by the same one,
// a sign-in's beginning (the rest of it is on another site, by hand)
const NOW = new Set(["first/task", "first/drop", "first/sign", "seen", "hold", "paths", "dismiss", "layout", "react", "errand", "backlog", "upload", "upload/raw", "voice", "voice/draft", "voice/raw", "voice/failed", "send/receipt", "owner/back", "inject", "fyi/send",
  "dive", "dive/start", "dive/sound", "dive/ask", "dive/tool", "dive/drop", "dive/stop", "dive/log", "dive/trace", "dive/read", "dive/model", "bus/job", "mcp/dismiss", "mcp/link", "mcp/callback", "tools/link", "tools/suggest", "accounts/probe",
  "session/icon", "session/model", "session/effort", "session/parallel", "session/solo", "session/spec", "session/resume", "session/kit", "schedule/retarget", "settings/title", "settings/set", "modules/toggle", "modules/model", "modules/reset",
  "plugins/toggle", "update/check", "feed/post", "app/hello", "module-model", "stats", "push/register", "setup/run", "setup/cancel", "setup/input", "connect", "connect/use", "connect/direct", "connect/switch",
  "codex/login", "codex/add", "signin"].map((x) => `/api/${x}`));

// body - as it is sent; what is no text (a file) is judged by the path alone
// → "" - at once, "wait" - it stands on the plate first, "words" - an answer to a card, which has a line of its own (reply.js)
export function weigh(path, body = "") {
  let b;
  try { b = typeof body === "string" ? JSON.parse(body || "{}") || {} : null; } catch { b = null; }
  if (TOLD[path]) return TOLD[path](b || {});
  if (WAITS.has(path) || UNDER.some((p) => path === p || path.startsWith(`${p}/`))) return "wait";
  if (NOW.has(path)) return "";
  const told = b ? ["op", "do", "action", "act", "cmd", "command", "method", "what"].map((k) => (typeof b[k] === "string" ? b[k] : "")) : [];
  return [path, ...told].some((x) => VERB.test(x)) ? "wait" : "";
}
