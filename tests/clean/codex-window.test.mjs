// Actual settings and session controls on an in-memory DOM. No browser, hub or model.
import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const all = node => [node, ...(node.children || []).flatMap(all)];
const element = tag => ({
  tagName: tag.toUpperCase(), dataset: {}, children: [], attrs: {}, classList: Object.assign([], { add() {} }),
  focus() {}, addEventListener(k, fn) { this["on" + k] = fn; }, setAttribute(k, v) { this.attrs[k] = v; if (k === "title") this.title = v; },
  append(...nodes) { for (const x of nodes) x.up = this; this.children.push(...nodes); }, replaceChildren(...nodes) { this.children = nodes; },
  querySelector(sel) { return all(this).slice(1).find(x => x.className?.split(" ").includes(sel.slice(1))); },
  // of a list of classes
  closest(sel) { let n = this; while (n && !sel.split(", ").some(c => n.className?.split(" ").includes(c.slice(1)))) n = n.up; return n; },
  get nextElementSibling() { return this.up.children[this.up.children.indexOf(this) + 1]; },
});
const messages = JSON.parse(readFileSync(new URL("../../i18n/en.json", import.meta.url)));
Object.assign(globalThis, {
  matchMedia: () => ({ matches: false, addEventListener() {} }), setInterval() {}, setTimeout() {}, BroadcastChannel: undefined,
  history: { state: {}, replaceState() {} }, location: { hash: "" }, addEventListener() {},
  window: { addEventListener() {} }, localStorage: { getItem() { return null; } },
  getComputedStyle: () => ({ getPropertyValue: () => "" }),
  document: { documentElement: element("html"), createElement: element, createTextNode: text => ({ textContent: text }),
    querySelector: () => null, addEventListener() {},
    getElementById(id) { return id === "banner" ? {dataset:{}, classList:{toggle(){}}, removeAttribute(){}, setAttribute(){}} : null; } },
  fetch: async () => ({ ok: true, json: async () => ({ lang: "en", fallback: {}, messages }) }),
});
const { modelControl } = await import("../../modules/web/static/js/modelpicker.js");
const { settingRow } = await import("../../modules/web/static/js/settingrow.js");
const { S } = await import("../../modules/web/static/js/state.js");
const words = node => all(node).map(x => x.textContent).join(" ").replace(/[\s,]/g, "");
const draw = r => settingRow(r);

function fixture() {
  const row = { key: "codex.context_window", kind: "enum", choices: ["default", "max", "manual"],
    label: "Window", value: "max", min: 50000, mid_turn: true, model: "sample",
    windows: { sample: { context_window: 100000, max_context_window: 200000,
      effective_context_window_percent: 95, auto_compact_token_limit: 70000 } } };
  S.snap = { settings: [row], context_limit: 140000, commands: { codex: true, models: ["codex/sample"] } };
  return row;
}

test("the manual field follows the minimum sent by the server", () => {
  const row = fixture();
  for (const min of [50000, 64000]) {
    row.min = min;
    assert.equal(Number(all(draw(row)).find(x => x.tagName === "INPUT").min), min);
  }
});

test("settings use the shared threshold for mid-turn, otherwise the model limit", () => {
  const row = fixture();
  const render = () => words(draw(row));
  assert.match(render(), /140000/);
  assert.doesNotMatch(render(), /180000|·/);
  S.snap.context_limit = 220000;
  assert.match(render(), /180000/);
  row.mid_turn = false;
  assert.match(render(), /70000/);
});

test("a failed maximum launch warns on the model button and shows the default window until recovery", () => {
  fixture();
  const session = { name: "lead", model: "codex/sample", engine: "codex", info: { context_window_fallback: true } };
  const button = () => modelControl(session).querySelector(".menu-btn");
  assert.match(words(button()), /⚠/);
  assert.match(button().title, /model default/);
  assert.match(button().title, /95,000/);
  assert.doesNotMatch(button().title, /190,000/);
  delete session.info.context_window_fallback;
  assert.doesNotMatch(words(button()), /⚠/);
  assert.match(button().title, /190,000/);
});

test("window after reserve, compaction ceiling, model switch and previous server", async () => {
  const writes = [];
  globalThis.fetch = async (url, opts) => {
    writes.push(JSON.parse(opts.body));
    return { ok: true, json: async () => ({}) };
  };
  const window = { key: "codex.context_window", kind: "enum", choices: ["default", "max", "manual"],
    label: "Window", value: 250000, mid_turn: true, model: "one",
    windows: { one: { context_window: 100000, max_context_window: 200000, effective_context_window_percent: 95 },
      two: { context_window: 100000, max_context_window: 300000, auto_compact_token_limit: 70000 } } };
  const group = { key: "compact_idle.main_min_tokens", kind: "num", value: 180000 };
  const shared = { key: "compact_idle.min_tokens", kind: "num", value: 180001 };
  S.snap = { settings: [window, group, shared], context_limit_for: { lead: 150000 }, context_limit: shared.value,
    commands: { codex: true, models: ["codex/one", "codex/two"] } };
  const node = draw(window), select = all(node).find(x => x.tagName === "SELECT");
  assert.equal(select.value, "manual");
  const input = all(node).find(x => x.tagName === "INPUT");
  assert.equal(Number(input.value), 250000);
  for (const n of ["200000", "190000", "180000"]) assert.ok(words(node).includes(n), words(node));
  select.value = "max";
  await select.onchange();
  assert.equal(input.hidden, true);
  window.value = "max";
  assert.doesNotMatch(words(draw(group)), /180000/);
  assert.match(words(draw(shared)), /180000/);
  window.value = "default";
  assert.match(words(draw(group)), /90000/);
  select.value = "manual";
  await select.onchange();
  input.value = "120000";
  await input.onchange();
  assert.deepEqual(writes, ["max", 120000].map(value => ({ key: window.key, value })));
  const title = () => modelControl({ name: "lead", engine: "codex", model: "codex/two" })
    .querySelector(".menu-btn").title.replace(/,/g, "");
  window.value = "max";
  assert.match(title(), /150000/);
  window.mid_turn = false;
  assert.match(title(), /70000/);
  window.model = "unknown";
  assert.doesNotMatch(words(draw(window)), /\d{4}/);
  S.snap.settings = [shared];
  assert.doesNotMatch(words(draw(shared)), /\d{4}/);
  assert.doesNotMatch(title(), /\d{4}/);
});
