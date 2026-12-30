// «Settings → Accounts», under Codex's row (it was a section of its own, "Codex", before the two engines met there). The
// hub's Codex sign-in: "Sign in" takes the one of this computer's Codex when there is one (core/codexshared.py: cx.shared),
// or gives a link and a code to enter on a phone or in a browser (into the hub's Codex folder); email and plan, whether the sign-in was lost, the account limits (the
// core: account.limits). The Codex account pool (core/codexslot.py): a row per account — its sign-in, limits, busy or
// lost, the active one; "Add a Codex account" and a row's "Sign in" give the same link and code.
import { el } from "./dom.js";
import { clock } from "./clock.js";
import { post } from "./api.js";
import { S, render } from "./state.js";
import { locale, t } from "./i18n.js";
import { pctText } from "./limitpct.js";
import { foldRow, group, row, rowButton } from "./setrows.js";
import { FOLD_AT } from "./accounts.js";
import { named, on } from "./parts.js";

const WIN = { five_hour: () => t("web.codex.win_five_hour"), seven_day: () => t("web.codex.win_week") };
// every reading here is Codex's: the share left, as its /status says ("47% left")
const left = (pct) => pctText(pct, true, t("web.limits.left"));

function when(ts) {
  return clock(ts, locale, { day: "numeric", month: "short" });
}

export function codeBox(url, code, account) {
  const box = el("div", "cx-code");
  const a = el("a", null, url);
  a.href = url;
  a.target = "_blank";
  a.rel = "noopener";
  if (account) box.append(el("p", "cx-for", t("web.codex.code_for", { name: account })));
  box.append(el("p", null, t("web.codex.open")), a, el("p", null, t("web.codex.enter_code")), el("code", "cx-usercode", code),
    el("p", "ac-muted", t("web.codex.waiting")));
  return box;
}

function windowsLine(windows, now) {
  const parts = [];
  for (const [name, w] of Object.entries(windows || {})) {
    if (typeof w?.used !== "number" || !WIN[name]) continue;
    const gone = w.resets && w.resets < now;
    parts.push(`${WIN[name]()} ${left(gone ? 0 : Math.round(w.used * 100))}`);
  }
  return parts.join(", ");
}

// what a press here said and what is under way: the section is drawn from it (parts.js). code — a link and a code the answer gave,
// until the core's own comes with the snapshot (cx.page); going — the sign-in on its way, by whose it is; before — what the
// core said of a sign-in as the press was made and answered: until it says something else, that is of an earlier one
let said = "", code = null, going = "", before = null;
const told = () => JSON.stringify(S.snap?.codex?.page ?? null);
const say = (text) => { said = text; render(); };
async function signIn(whose, path, body) {
  going = whose;
  code = null;
  before = told();
  say("…");
  const r = await post(path, body), d = r.data || {};
  going = "";
  const page = S.snap?.codex?.page;   // a snapshot may have come meanwhile: of this sign-in with its code — the core's word goes on
  const known = !!d.code && page?.code === d.code && (page.account ?? null) === (d.account ?? null);
  before = known ? null : told();
  if (d.code && !r.error && !known) code = d;
  say(r.error ? t("web.codex.failed", { why: r.error }) : d.code ? "" : t("web.codex.done"));
}
async function signOut() {
  going = "out";
  before = told();
  say("…");
  const r = await post("/api/codex/logout", {});
  going = "";
  say(r.error ? t("web.codex.failed", { why: r.error }) : t("web.codex.done"));
}
// the code to enter now and the words under it
function answer(page) {
  if (before !== null && told() !== before) before = code = null;
  const now = code || (page && page.code && !page.result ? page : null);
  return [now ? codeBox(now.url, now.code, now.account) : null, before === null && page && page.result && !page.result.ok ? t("web.codex.failed", { why: page.result.why || "" }) : said];
}

// the row's state is the core's (codexcli.pool_view: no | lost | busy | active | free) — here only its words
const STATE = { no: () => t("web.codex.row_no_login"), lost: () => t("web.codex.row_lost"),
  busy: (r) => t("web.codex.row_busy", { when: when(r.busy) }), active: () => t("web.codex.row_active"),
  free: () => t("web.codex.row_free") };

function rowState(r) {
  return [r.state, (STATE[r.state] || STATE.free)(r)];
}

function poolRows(pool, now) {
  const list = el("div", "cx-rows");
  for (const r of pool.rows) {
    const [kind, label] = rowState(r);
    const row = el("div", "cx-row");
    row.dataset.account = r.name;
    row.dataset.state = kind;
    const who = el("div", "cx-who");
    who.append(el("b", null, r.name), el("span", "ac-muted", [r.email, r.plan].filter(Boolean).join(", ") || (r.hub ? t("web.codex.row_hub") : "")));
    const lim = windowsLine(r.limits, now);
    row.append(who, el("span", "cx-state", label), el("span", "cx-lim", lim));
    if (!r.signed || r.lost) {
      const btn = el("button", "btn quiet small", t("web.codex.login"));
      btn.disabled = going === r.name;
      row.append(on(btn, "click", "login " + r.name, () => signIn(r.name, "/api/codex/login", { account: r.name })));
    }
    list.append(named(row, r.name));
  }
  return list;
}

// a page server before «Settings → Accounts» held the engines (no snap.engines): the section of its own, as it was
export function codexSection() {
  const cx = S.snap?.codex || {}, lim = S.snap?.limits || {}, now = Date.now() / 1000;
  const pool = cx.pool && cx.pool.rows && cx.pool.rows.length ? cx.pool : null;
  const wrap = el("div", "ac cx");
  if (pool) {
    wrap.append(el("p", "ac-sum", t(pool.on ? "web.codex.pool_on" : "web.codex.pool_off", { count: pool.rows.length })));
    if (pool.exhausted && pool.exhausted > now) wrap.append(el("p", "ac-stop", t("web.codex.pool_exhausted", { when: when(pool.exhausted) })));
    if (cx.lost) wrap.append(el("p", "ac-stop", t("web.codex.lost", { why: cx.lost.why || "" })));
    wrap.append(poolRows(pool, now));
  } else {
    const head = el("p", "ac-sum");
    head.textContent = cx.login ? t("web.codex.logged_in", { email: cx.login.email || "?", plan: cx.login.plan || "?" })
      : t("web.codex.logged_out");
    wrap.append(head);
    if (cx.lost) wrap.append(el("p", "ac-stop", t("web.codex.lost", { why: cx.lost.why || "" })));
    for (const [name, w] of Object.entries(lim.windows || {})) {
      if (typeof w.used !== "number" || !WIN[name]) continue;
      const gone = w.resets && w.resets < now;
      const pct = gone ? 0 : Math.round(w.used * 100);
      wrap.append(el("p", "cx-lim", `${WIN[name]()}: ${left(pct)}` + (w.resets && !gone ? `, ${t("web.codex.resets", { when: when(w.resets) })}` : "")));
    }
  }
  const page = cx.page;
  const [shown, words] = answer(page), note = el("p", "ac-note", words);
  if (shown) wrap.append(shown);
  const acts = el("div", "cx-acts");
  if (!pool) {
    const btn = el("button", "btn quiet ac-go", cx.login ? t("web.codex.logout") : t("web.codex.login"));
    btn.disabled = !!going;
    acts.append(on(btn, "click", cx.login ? "out" : "in", cx.login ? signOut : () => signIn("hub", "/api/codex/login", {})));
  }
  if (!(cx.pool && cx.pool.cut)) {   // cut: this hub's build has no Codex pool (the open flavor) — one sign-in
    const add = el("button", "btn quiet ac-go cx-add", t("web.codex.add"));
    add.disabled = going === "add";
    acts.append(on(add, "click", "add", () => signIn("add", "/api/codex/add", {})));
  }
  wrap.append(acts, note);
  wrap.append(el("p", "ac-muted", t(pool ? "web.codex.how_pool" : "web.codex.how")));
  return wrap;
}

// «Settings → Accounts», under Codex's row: its sign-in as a row of the section — who, or «Sign in», its limits under it
// (lim: Codex's own reading, snap.engines — on a hub with two engines snap.limits is Claude's) — a sign-in's link and
// code, the pool's rows (a long pool opens on a press), «Add a Codex account» (not in a build without the pool), the
// critic, and how the hub signs in
export function codexBlock(lim, prog) {
  const cx = S.snap?.codex || {}, now = Date.now() / 1000;
  const pool = cx.pool && cx.pool.rows && cx.pool.rows.length ? cx.pool : null;
  const wrap = el("div", "ac cx eng-cx");
  const acts = [];
  // its program not there or not working yet (prog: «Setup»'s check; none read yet — as before): the row above says
  // «Install», and no sign-in is offered that would only fail
  const ready = !prog || prog.state === "ok";
  if (!pool && ready) {
    const out = cx.login && !cx.lost, b = rowButton(out ? t("web.codex.logout") : t("web.codex.login"), out ? signOut : () => signIn("hub", "/api/codex/login", {}), out ? "quiet" : "primary");
    b.disabled = ["out", "hub"].includes(going);
    acts.push(b);
  }
  if (!(cx.pool && cx.pool.cut) && ready) {   // cut: this hub's build has no Codex pool (the open flavor) — one sign-in
    const add = rowButton(t("web.codex.add"), () => signIn("add", "/api/codex/add", {}), pool ? "primary cx-add" : "quiet cx-add");
    add.disabled = going === "add";
    acts.push(add);
  }
  const rows = [];
  if (pool) {
    rows.push(row({ label: t("web.engines.pool_rows"), hint: t(pool.on ? "web.codex.pool_on" : "web.codex.pool_off", { count: pool.rows.length }),
      actions: acts, cls: "eng-signin" }));
  } else {
    const who = cx.login ? [cx.login.email, cx.login.plan].filter(Boolean).join(", ") : "";
    // the limits under it, a line per window: "5 hours: 37% left, resets …"
    const lims = el("span", "sp-h cx-lims");
    for (const [name, w] of Object.entries(lim?.windows || {})) {
      if (typeof w?.used !== "number" || !WIN[name]) continue;
      const gone = w.resets && w.resets < now;
      lims.append(el("span", "cx-lim", `${WIN[name]()}: ${left(gone ? 0 : Math.round(w.used * 100))}`
        + (w.resets && !gone ? `, ${t("web.codex.resets", { when: when(w.resets) })}` : "")));
    }
    const r = row({ label: t("web.engines.sign_in_label"), hint: lims.childNodes.length ? lims : "",
      value: cx.lost ? t("web.codex.row_lost") : who || t("web.engines.signed_out"), actions: acts, cls: "eng-signin" });
    r.dataset.state = cx.lost ? "lost" : cx.login ? "ok" : "todo";
    rows.push(r);
    if (cx.shared && ready) {   // by a code: the sign-in of this computer's Codex stays until it is done
      const other = rowButton(t("web.codex.other"), () => signIn("other", "/api/codex/login", { other: true }), "quiet");
      other.disabled = going === "other";
      rows.push(row({ label: t("web.codex.shared"), hint: t("web.codex.shared_hint"), cls: "cx-shared", actions: [other] }));
    }
  }
  wrap.append(group(null, rows));
  if (pool && pool.exhausted && pool.exhausted > now) wrap.append(el("p", "ac-stop", t("web.codex.pool_exhausted", { when: when(pool.exhausted) })));
  if (cx.lost) wrap.append(el("p", "ac-stop", t("web.codex.lost", { why: cx.lost.why || "" })));
  if (pool) {
    const list = poolRows(pool, now);
    wrap.append(pool.rows.length > FOLD_AT ? foldRow(t("web.engines.pool_rows"), list, "cx:pool", String(pool.rows.length)) : list);
  }
  const page = cx.page;
  const [shown, words] = answer(page), note = el("p", "ac-note", words);
  if (shown) wrap.append(shown);
  wrap.append(note);
  if (pool || !cx.shared || cx.lost)
    wrap.append(el("p", "sp-h eng-how", t(pool ? "web.codex.how_pool" : cx.login && !cx.lost ? "web.codex.how" : "web.codex.how_in")));
  return wrap;
}
