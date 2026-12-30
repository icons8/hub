// "Usage" on a phone: the same report as the wide page, laid out as the sections of Settings — a heading, thin lines, rows. On the
// first screen are all the limits (Claude's and Codex's, a row each: the name and the percent, the bar, the reset and where the
// pace leads; a press opens the rest) and the spend by day; under it the sessions, the biggest first, eight until "Show all", and
// the costliest turns in a line each. tools — main.js: what both layouts share.
import { keptOpen, on } from "/static/js/parts.js";

const FIRST = 8;
const all = new Set();      // blocks whose every session is shown
const details = new Set();  // "<block>:<window>" opened

export function phonePage(page, data, tools) {
  const { hub, el } = tools, two = data.other ? [["main", data], ["other", data.other]] : [["main", data]];
  const engine = (v) => hub.t(v.unit === "tokens" ? "web.usage.cx_f_codex_title" : "web.usage.cx_f_claude_title");
  for (const [key, v] of two) {
    if (v.status === "rejected") page.append(el("p", "us-stop", hub.t("web.usage.limit_hit")));
    const sec = section(el, two.length > 1 ? engine(v) : "", "us-lims");
    if (v.windows.length) sec.append(...v.windows.map((w) => limit(w, v.unit, `${key}:${w.name}`, tools)));
    else sec.append(el("p", "us-empty", hub.t("web.usage.no_limits")));
    page.append(sec);
  }
  two.forEach(([key, v], i) => {
    if (i) page.append(el("h2", "us-codex-h", engine(v)));
    page.append(tools.daysChart(v, key), sessions(v, key, tools), turns(v, tools));
  });
}

function section(el, title, cls) {
  const s = el("section", "us-sec " + cls);
  if (title) s.append(el("h3", "us-h", title));
  return s;
}

function limit(w, unit, id, { hub, el, money, pct, winName, when }) {
  const used = Math.round(w.used * 100), box = el("details", "us-lim"), sum = el("summary");
  box.dataset.level = used >= 90 ? "high" : used >= 75 ? "warn" : "ok";
  box.open = details.has(id);
  on(keptOpen(box), "toggle", "limit:" + id, (n) => { if (n.open) details.add(id); else details.delete(id); });
  const head = el("span", "us-lim-h");
  head.append(el("span", "us-lim-n", winName(w.name)), el("span", "us-lim-p", w.gone ? "—" : `${used}%`));
  sum.append(head);
  if (!w.gone) {
    const bar = el("span", "us-bar"), fill = el("span");
    bar.setAttribute("role", "img");
    bar.setAttribute("aria-label", hub.t("web.usage.aria_used", { name: winName(w.name), used }));
    fill.style.width = `${Math.min(used, 100)}%`;
    bar.append(fill);
    if (w.at_reset != null && w.at_reset > w.used) {
      const mark = el("span", "us-bar-proj");
      mark.style.insetInlineStart = `${Math.min(w.at_reset * 100, 100)}%`;
      bar.append(mark);
    }
    sum.append(bar);
  }
  const soon = w.eta && w.resets && w.eta < w.resets, line = el("span", "us-lim-l");
  line.append(el("span", null, w.gone ? hub.t("web.accounts.window_reset") : w.resets ? hub.t("web.usage.reset", { when: when(w.resets) }) : ""));
  if (soon) line.append(el("span", "us-warn", hub.t("web.usage.ends", { when: when(w.eta) })));
  else if (!w.gone && w.at_reset != null) line.append(el("span", null, hub.t("web.usage.by_reset", { share: pct(Math.min(w.at_reset, 1)) })));
  sum.append(line);
  box.append(sum);
  const more = el("div", "us-lim-more"), rate = (n) => n.toLocaleString(hub.locale, { minimumFractionDigits: 1, maximumFractionDigits: 1 });
  if (w.at_reset != null) more.append(el("div", null, hub.t("web.usage.pace", { rate: rate(w.rate_h), share: pct(Math.min(w.at_reset, 1)) })));
  else if (!w.gone && w.used > 0) more.append(el("div", null, hub.t("web.usage.no_pace")));
  if (!w.gone) {
    more.append(el("div", null, hub.t("web.usage.since_start", { cost: money(w.total, unit, true) })));
    if (w.per_pct) more.append(el("div", null, hub.t("web.usage.per_pct", { cost: money(w.per_pct, unit, true) })));
  }
  box.append(more);
  return box;
}

function sessions(v, key, t) {
  const { hub, el, money, open, repaint } = t, sec = section(el, hub.t("web.usage.sessions"), "us-sess");
  sec.append(t.periods(v, key));
  sec.dataset.block = key;
  queueMicrotask(() => {
    const tabs = document.querySelector(`.us-sess[data-block="${key}"] .us-tabs`), it = tabs?.querySelector('[aria-selected="true"]');
    if (it) tabs.scrollLeft = it.offsetLeft - tabs.offsetLeft - (tabs.clientWidth - it.offsetWidth) / 2;
  });   // the chosen one in sight after a redraw
  const { list, sum } = t.groups(v, key), share = (n) => (sum ? `${Math.round((n / sum) * 100)}%` : "");
  if (!list.length) { sec.append(el("p", "us-empty", hub.t("web.usage.no_spend"))); return sec; }
  const row = (link, n, cls = "") => {
    const r = el("div", "us-prow" + cls), side = el("span", "us-pr");
    side.append(el("span", "us-usd", money(n, v.unit)), el("span", "us-share", share(n)));
    const left = el("span", "us-pl");
    link.title = link.textContent;   // one line, cut by an ellipsis: the whole name in the session's own header
    left.append(link);
    r.append(left, side);
    return [r, left];
  };
  for (const g of all.has(key) ? list : list.slice(0, FIRST)) {
    const [r, left] = row(t.nameLink(g.name), g.total), id = `${key}:${g.name}`;
    sec.append(r);
    if (!g.kids.length) continue;
    const more = el("button", "us-kids", hub.t("web.usage.executors", { count: g.kids.length }));
    more.prepend(hub.icon("chevron"));
    more.type = "button";
    more.setAttribute("aria-expanded", String(open.has(id)));
    on(more, "click", "kids:" + id, () => { if (!open.delete(id)) open.add(id); repaint(); });
    left.append(more);
    if (open.has(id)) {
      for (const [k, n] of [[g.name, g.own], ...g.kids.sort((a, b) => b[1] - a[1])]) {
        sec.append(row(t.nameLink(k, k === g.name ? hub.t("web.usage.self", { name: k }) : k), n, " us-psub")[0]);
      }
    }
  }
  const foot = el("div", "us-pfoot");
  if (list.length > FIRST && !all.has(key)) {
    const b = el("button", "us-all", hub.t("web.usage.show_all", { count: list.length }));
    b.type = "button";
    on(b, "click", "all:" + key, () => { all.add(key); repaint(); });
    foot.append(b);
  }
  foot.append(el("span", "us-total", hub.t("web.usage.total", { sum: money(sum, v.unit, true) })));
  sec.append(foot, ...t.unpriced(key));
  return sec;
}

// a turn: who and how much, then one line — when and what it was about, without the addresses of its text
function turns(v, { hub, el, money, when, gist }) {
  const sec = section(el, hub.t("web.usage.top_title"), "us-top");
  if (!v.top.length) { sec.append(el("p", "us-empty", hub.t("web.usage.top_empty"))); return sec; }
  for (const x of v.top) {
    const a = el("a", "us-prow us-pturn"), left = el("span", "us-pl");
    a.href = "#/s/" + encodeURIComponent(x.session);
    const text = gist(x).replace(/https?:\/\/\S+/g, "").replace(/\s+/g, " ").trim();
    left.append(el("span", "us-name", x.session), el("span", "us-what", [when(x.ts), text].filter(Boolean).join(", ")));
    a.append(left, el("span", "us-usd", money(x.usd, v.unit)));
    sec.append(a);
  }
  return sec;
}
