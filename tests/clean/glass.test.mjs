// Liquid glass in the phone app (clean.css, the section "Liquid glass"): one material for the controls that float over content. Read as
// text: the fills are tokens (no color written into a rule), every rule sits behind html.th-clean.in-app (a browser and Classic are not
// touched), the blur goes on small capsules and the field only (never a layer that scrolls — the "blinking" suspect), "reduce
// transparency" makes the fills solid, and the head's status words are moved under the name in the app only.
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";

const dir = path.join(import.meta.dirname, "..", "..", "modules", "web", "static", "clean");
const css = fs.readFileSync(path.join(dir, "clean.css"), "utf8"), js = fs.readFileSync(path.join(dir, "clean.js"), "utf8");
const start = css.indexOf("/* ---- Liquid glass in the phone app");
const block = css.slice(start);
const tokensEnd = block.indexOf("@media (max-width: 760px)");
const rulesText = block.slice(tokensEnd).replace(/\/\*[^]*?\*\//g, "");
// [selector, body] of every rule of the block (it has no nested rules but the @media wrappers)
const rules = [...rulesText.matchAll(/^\s*([^{}@/][^{}]*?)\s*\{([^{}]*)\}/gm)].map((m) => [m[1].replace(/\s+/g, " "), m[2]]);

test("the section exists and its rules are all behind the app's class", () => {
  assert.ok(start > 0 && rules.length > 20, `${rules.length} rules`);
  for (const [sel] of rules) {
    // every top-level selector of the list (a comma at depth 0) starts at the app's class
    let depth = 0, from = 0;
    const parts = [];
    for (let i = 0; i <= sel.length; i++) {
      const c = sel[i];
      if (c === "(") depth++; else if (c === ")") depth--;
      else if (i === sel.length || (c === "," && depth === 0)) { parts.push(sel.slice(from, i).trim()); from = i + 1; }
    }
    for (const one of parts) assert.match(one, /^html(\[dir="rtl"\])?\.th-clean\.in-app\b/, `a rule outside the app: ${one}`);
  }
});

test("the tokens: the dark fill is one value for the list and the chat, the light ones are the layout's, 70% each", () => {
  const t = block.slice(0, tokensEnd);
  const val = (name) => new RegExp(`--${name}:\\s*light-dark\\(([^;]*)\\);`).exec(t)?.[1];
  assert.equal(val("c-glass-list"), "rgb(255 255 255 / 0.7), rgb(41 41 43 / 0.7)");
  assert.equal(val("c-glass-chat"), "rgb(240 240 240 / 0.7), rgb(41 41 43 / 0.7)");
  assert.match(t, /--c-glass-filter: blur\(20px\) saturate\(1\.6\)/);
  assert.match(t, /--c-glass: var\(--c-glass-chat\)/);
  assert.match(rulesText, /html\.th-clean\.in-app aside \{ --c-glass: var\(--c-glass-list\); \}/);
});

test("no color is written into a rule: fills, rims and shadows are tokens", () => {
  for (const [sel, body] of rules) {
    assert.ok(!/#[0-9a-f]{3,8}\b|\brgba?\(|\bhsla?\(|(?<![-\w])(white|black)(?![-\w])/i.test(body), `a bare color in ${sel}: ${body}`);
  }
});

test("the blur is on the small capsules and the field only, always through the one token", () => {
  const blurred = rules.filter(([, body]) => /backdrop-filter/.test(body));
  assert.ok(blurred.length >= 1);
  for (const [sel, body] of blurred) {
    assert.match(body, /backdrop-filter: (var\(--c-glass-filter\)|none)/, sel);   // none: a row that gave its plate to a pseudo-element
    assert.ok(!/(^|[ ,(>])(main|\.feed|#list|aside|\.dock|\.app)\s*[,)]/.test(sel.replace(/\.navmenu/g, "")), `a big layer is blurred: ${sel}`);
  }
  const wanted = ["navmenu", "active-bar", ".back", ".head-name", ".fs-lupa", ".clean-queue", "form.composer"];
  const joined = blurred.map(([s]) => s).join(" ");
  for (const w of wanted) assert.ok(joined.includes(w), `${w} is not glass`);
  assert.ok(!/\.feed|#list/.test(joined), "the feed or the list is blurred");
});

test("reduce transparency: the fills go solid and the blur goes off", () => {
  const m = /@media \(prefers-reduced-transparency: reduce\) \{([^]*?)\n\}/.exec(block);
  assert.ok(m, "no reduced-transparency block");
  assert.match(m[1], /--c-glass-list: var\(--c-glass-solid-list\)/);
  assert.match(m[1], /--c-glass-chat: var\(--c-glass-solid-chat\)/);
  assert.match(m[1], /--c-glass-filter: none/);
});

test("the chat head: floats over the feed, the feed leaves room, the band never takes a tap, only a chat's head (the one with the name box) is changed", () => {
  const head = rules.find(([s]) => /^html\.th-clean\.in-app main > \.head:has\(> \.head-name\)$/.test(s));
  assert.ok(head, "the head rule");
  assert.match(head[1], /position: absolute/);
  assert.match(head[1], /pointer-events: none/);
  assert.ok(rules.some(([s, b]) => /main > \.head:has\(> \.head-name\) > \*$/.test(s) && /pointer-events: auto/.test(b)), "the capsules take taps");
  const fade = rules.find(([s]) => /\.head:has\(> \.head-name\)::before$/.test(s));
  assert.ok(fade && /height: max\(84px,/.test(fade[1]) && /85%/.test(fade[1]) && /55%/.test(fade[1]), "the 84 px fade (more under a taller head): 100% → 85% at .55 → 0");
  const feed = rules.find(([s]) => /~ \.feed$/.test(s));
  assert.ok(feed && /padding-top: calc\(var\(--lg-head, 64px\) \+ 4px\)/.test(feed[1]), "the room at the top is the head's measured height");
  assert.match(head[1], /min-height: 64px; padding: 4px 12px 0; gap: 8px/);   // the layout's row: 4/12/0/12, gap 8
  assert.match(head[1], /flex-wrap: nowrap/);                                   // one row, whatever stands in it
  assert.match(head[1], /align-items: center/);
});

test("the chat's bottom: the field and the queue lie on the feed — no backing, no fade, the feed's room is measured", () => {
  const dock = rules.find(([s]) => /^html\.th-clean\.in-app main > \.dock$/.test(s));
  assert.ok(dock && /grid-row: 4; grid-column: 1; align-self: end; pointer-events: none/.test(dock[1]), "the dock stands in the feed's cell");
  assert.ok(rules.some(([s, b]) => /main > \.dock::before$/.test(s) && /content: none/.test(b)), "no fade behind the field");
  const feed = rules.find(([s]) => /main > \.feed:has\(~ \.dock > \.dock-inner\)$/.test(s));
  assert.ok(feed && /padding-bottom: calc\(var\(--lg-dock, 96px\) \+ 8px\)/.test(feed[1]), "the room at the bottom is the dock's measured height");
  assert.ok(rules.some(([s, b]) => /main > \.btn\.jumpnew/.test(s) && /var\(--lg-dock/.test(b)), "\"To the latest\" stands above the field");
  assert.match(js, /--lg-dock/);
  assert.match(js, /--lg-head/);
  assert.match(js, /moved && feed\?\.__pinned\) lgPin\(feed\)/);   // a feed at its end stays there when the dock grows
});

test("the glass has no shadow and no rim: the lit top edge is all it keeps (the layout hides its stroke)", () => {
  assert.ok(!/--c-glass-drop|--c-glass-edge/.test(block), "a shadow or rim token is back");
  for (const [sel, body] of rules) {
    const shadow = /box-shadow:\s*([^;]*)/.exec(body)?.[1];
    if (!shadow || !/var\(--c-glass-shine\)/.test(shadow)) continue;
    assert.ok(!/\d+px \d+px \d+px -?\d+px/.test(shadow), `a drop shadow in ${sel}`);   // x y blur spread
    assert.ok(!/inset 0 0 0 1px/.test(shadow.replace(/,\s*inset 0 0 0 1px var\(--c-line-strong\)/, "")), `a rim in ${sel}`);   // the field's focus ring is a state, not the glass
  }
});

test("the head's capsules: back 44, the name box 48 with the avatar 32, the actions one capsule of 88 by 44", () => {
  const body = (re) => rules.find(([s]) => re.test(s))?.[1] || "";
  assert.match(body(/> \.head-name$/), /flex: 1 1 0[^;]*;[^}]*min-height: 48px/);   // fills the room between "back" and the actions; a long name wraps whole, the capsule grows
  assert.match(body(/\.head-name \.head-av$/), /width: 32px; height: 32px/);
  assert.match(body(/> \.fs-lupa\.btn$/), /width: 88px; height: 44px/);
  assert.match(body(/> :is\(\.fs-lupa, \.stop-turn\) ~ \.menu-wrap$/), /margin-inline-start: -52px/, "More lies over the second half of the actions capsule");
  assert.match(body(/> \.head-name:has\(\.head-av\)$/), /padding-inline-start: 50px/);   // the avatar's room only with an avatar
  // "Stop" takes the magnifier's place while the agent works: the same capsule, the Forma stop-circled 24, the words kept for a screen reader
  assert.match(body(/> \.btn\.stop-turn$/), /width: 88px; height: 44px/);
  assert.match(body(/> \.btn\.stop-turn$/), /font-size: 0/);
  assert.match(body(/> \.btn\.stop-turn::before$/), /i\/stop-circled\.svg/);
  assert.match(body(/:has\(> \.stop-turn\) > \.fs-lupa$/), /display: none/);
  assert.ok(fs.existsSync(path.join(dir, "i", "stop-circled.svg")));
});

test("the list's chips capsule on a head with the limits is a plate anchored to the two chips, the row itself has no plate", () => {
  const row = /html\.th-clean\.in-app\.hub-row #active-bar \{([^}]*)\}/.exec(rulesText)?.[1] || "";
  assert.match(row, /backdrop-filter: none/);
  assert.match(rulesText, /#active-bar:has\(> button:nth-child\(2\)\)::after \{[^}]*anchor\(--lg-chip-a start\)[^}]*anchor\(--lg-chip-b end\)/);
  // the top and the bottom come from both chips: a taller or moved second chip is inside the plate
  assert.match(rulesText, /inset-block-start: calc\(min\(anchor\(--lg-chip-a start\), anchor\(--lg-chip-b start\)\) - 3px\)/);
  assert.match(rulesText, /inset-block-end: calc\(min\(anchor\(--lg-chip-a end\), anchor\(--lg-chip-b end\)\) - 3px\)/);
});

test("the material skips the early track of the hub-switching app: it is no capsule, the live row's plate is", () => {
  // the early track's glass would be a flat bar of 355 by 30 until the first snapshot; the generic early capsule (no hub switching) keeps it
  assert.match(rulesText, /html\.th-clean\.in-app :is\(\.navmenu, \.active-bar:not\(\.app-switch \.sk-tabs\),/);
});

test("without anchor positioning each chip of the hub row is a glass pill, the chosen one keeps the fill over the glass", () => {
  assert.match(css, /@supports not \(anchor-name: --a\) \{\s*@media \(max-width: 760px\) \{\s*html\.th-clean\.in-app\.hub-row #active-bar > button:not\(\.bar-find\) \{[^}]*background: var\(--c-glass\)[^}]*backdrop-filter: var\(--c-glass-filter\)/);
  assert.match(css, /@supports not \(anchor-name: --a\)[^]*?hub-row #active-bar > button\[aria-pressed="true"\]:not\(\.bar-find\) \{ background: linear-gradient\(var\(--c-fill\), var\(--c-fill\)\), var\(--c-glass\)/);
});

test("the queue capsule stands over the status tab when the field is in use, and the feed re-pins through the page's setScroll", () => {
  const over = rules.find(([s]) => /:has\(\.status > \.stat-left > :is\(\.stat-ctx, \.stat-dir, \.stat-main:not\(:empty\)\)\) > \.strip-host:has\(> \.clean-queue > \.strip-sum:only-child\)$/.test(s) && /:not\(\.clean-rest\)/.test(s));
  assert.ok(over, "no rule lifts the queue capsule over the tab");
  assert.match(over[1], /margin-bottom: calc\(4px \+ 24px \* var\(--c-rel\)\)/);   // the capsule's 10 + the tab's 24 over the card
  assert.match(js, /lgLoad \|\|= import\("\.\.\/js\/state\.js"\)\.then\(\(m\) => m\.setScroll, \(\) => \(el, y\) => \{ el\.scrollTop = y; \}\)/);   // one load in flight; a failed one leaves the plain scrollTop
  assert.ok(!/feed\.scrollTop = feed\.scrollHeight/.test(js), "the feed is put back by assigning scrollTop: the page takes it for the reader's scroll");
});
