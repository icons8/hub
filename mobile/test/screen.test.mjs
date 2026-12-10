import assert from "node:assert/strict";
import { test } from "node:test";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { axis, offset, release, REVEAL, select, SLOP } from "../shell/gesture.mjs";
import * as screen from "../shell/screen.mjs";

const { APP_STORE_URL, PLAY_URL, platformOf, sections, storeOf, subOf } = screen;
import { ICONS } from "../shell/icons.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const app = fs.readFileSync(path.join(here, "..", "shell", "app.js"), "utf8");
const kinds = (s) => s.rows.map((r) => r.kind);
const home = { id: "alpha", name: "Home", channel: { s: "hub.example.test", k: "k" }, path: { web: "direct", files: "direct" } };
const work = { id: "beta", name: "Work", address: "https://hub.example.test" };

test("no hub yet: the empty list adds a hub, says where to get one and links the policy", () => {
  const s = sections({ hubs: [], scanner: true, platform: "ios" });
  assert.deepEqual(s.map((x) => x.id), ["add", "nohub", "privacy"]);
  assert.deepEqual(kinds(s[0]), ["scan", "address"]);
  assert.equal(s[0].footer, "mobile.shell.where", "iOS: \"Where is the code?\" is the group's footer link");
  assert.equal(s[1].rows[0].key, "mobile.shell.no_hub");
});

test("no hub yet: a gray note under \"Add a hub\" says what the app does, on iOS ending with \"Where is the code?\"", () => {
  for (const platform of ["ios", "android"]) {
    assert.equal(sections({ hubs: [], scanner: true, platform })[0].note, "mobile.shell.empty_note", platform);
    const withHub = sections({ hubs: [home], scanner: true, platform });
    assert.equal(withHub.find((g) => g.id === "add").note, "", `${platform}: with a hub the note goes`);
  }
  const ios = app.slice(app.indexOf("function list()"), app.indexOf("// ---- adding by address"));
  assert.match(ios, /class: "group-note"/, "the note is drawn");
  assert.match(ios, /g\.note && g\.footer/, "on iOS the footer link sits at the end of the note");
});

test("with a hub the question \"No hub yet?\" goes; the policy stays", () => {
  const s = sections({ hubs: [home], current: "alpha", scanner: true, platform: "ios" });
  assert.deepEqual(s.map((x) => x.id), ["hubs", "add", "privacy"]);
  assert.equal(s[0].rows[0].current, true);
});

test("Android: \"Where is the code?\" is a row of the group, M3 lists have no footer links", () => {
  const s = sections({ hubs: [], scanner: true, platform: "android" });
  assert.deepEqual(kinds(s[0]), ["scan", "address", "where"]);
  assert.equal(s[0].footer, "");
});

test("no scanner in the build: no scan row, adding by address stays", () => {
  assert.deepEqual(kinds(sections({ scanner: false })[0]), ["address"]);
});

test("a hub that did not answer says so in its row instead of the way it was reached", () => {
  assert.deepEqual(subOf(home, {}), { key: "mobile.shell.path_direct" });
  assert.deepEqual(subOf(home, { alpha: true }), { key: "mobile.shell.status_down", down: true });
  assert.equal(subOf(work, {}), null, "a hub by address: no line");
  const rows = sections({ hubs: [home, work], down: { alpha: true } })[0].rows;
  assert.equal(rows[0].sub.down, true);
  assert.equal(rows[1].name, "Work");
});

test("the platform: Capacitor's own word, else the browser's agent, else iOS", () => {
  assert.equal(platformOf({ getPlatform: () => "android" }), "android");
  assert.equal(platformOf({ getPlatform: () => "ios" }, "Android"), "ios");
  assert.equal(platformOf({ getPlatform: () => "web" }, "Mozilla/5.0 (Linux; Android 15)"), "android");
  assert.equal(platformOf(undefined, ""), "ios");
});

test("\"the hub is newer\" leads to this platform's store", () => {
  assert.deepEqual(storeOf("android"), { key: "mobile.shell.open_play", href: PLAY_URL });
  assert.deepEqual(storeOf("ios"), { key: "mobile.shell.open_app_store", href: APP_STORE_URL });
  assert.match(PLAY_URL, /id=com\.icons8\.hub\.mobile$/);
  assert.match(APP_STORE_URL, /^https:\/\/apps\.apple\.com\/app\/id\d+$/);
});

test("a swipe: the axis decides past the slop, a vertical drag stays the list's scroll", () => {
  assert.equal(axis(3, 2), "");
  assert.equal(axis(-SLOP - 2, 3), "x");
  assert.equal(axis(4, SLOP + 5), "y");
});

test("a swipe moves the row only to the left, from where it was", () => {
  assert.equal(offset(30, false), 0, "to the right of closed: stays");
  assert.equal(offset(-40, false), -40);
  assert.equal(offset(20, true), -REVEAL + 20, "an open row follows the finger back");
  assert.equal(offset(-300, false), -300, "past the button the row keeps following");
});

test("a swipe's release: back, open, or a full swipe that asks at once", () => {
  const w = 358;
  assert.equal(release(-20, w), "close");
  assert.equal(release(-REVEAL / 2 - 1, w), "open");
  assert.equal(release(-20, w, -0.8), "open", "a quick flick opens it");
  assert.equal(release(-w / 2 - 1, w), "ask");
  assert.equal(release(-REVEAL + 20, w, 0.8), "close", "a quick flick to the right closes an open row");
  assert.equal(release(-REVEAL + 20, w, 0.1), "open", "a slow drag back a little leaves it open");
  assert.equal(release(-250, 390, 1.0), "close", "a flick to the right closes even from past half the row");
});

test("Android: one row selected at a time; a tap on it ends the selection", () => {
  assert.equal(select("", "a"), "a");
  assert.equal(select("a", "b"), "b");
  assert.equal(select("a", "a"), "");
});

test("removing always asks first, in the system's words, with \"Remove\" in red; rows carry no cross", () => {
  const ask = app.match(/async function askRemove[\s\S]*?\n}\n/)?.[0] || "";
  assert.match(ask, /await ask\(/);
  assert.match(ask, /danger: true/);
  assert.match(ask, /remove_title/);
  assert.ok(ask.indexOf("await ask(") < ask.indexOf("forget(hub)"), "forgotten only after the answer");
  assert.doesNotMatch(app, /icon\("remove"\)/);
});

test("the sheet \"Where is the code?\" offers \"No hub yet?\" only with hubs: without, the list shows it under the sheet", () => {
  const sheet = app.match(/function whereSheet\(\)[\s\S]*?\n\}/)?.[0] || "";
  assert.match(sheet, /load\(localStorage\)\.length \? el\("a", \{ class: "sheet-link"/);
});

test("an opened row settles its red button at its own width, however far the finger went", () => {
  const rows = fs.readFileSync(path.join(here, "..", "shell", "rows.mjs"), "utf8");
  const open = rows.match(/function openRow\([\s\S]*?\n  \}/)?.[0] || "";
  assert.match(open, /removeProperty\("--reveal"\)/);
});

test("errors and messages are a card above the list, not a screen of their own", () => {
  assert.match(app, /ui\.note \? card\(ui\.note\)/);
  assert.doesNotMatch(app, /function welcome\(/, "no separate welcome screen");
  const done = app.match(/say\(t\("mobile\.pair\.done"[^;]*;/)?.[0] || "";
  assert.match(done, /kind: "ok"/, "\"Paired\" is the green card");
});

test("every icon the shell draws is one of its Forma set", () => {
  for (const [, name] of app.matchAll(/icon\("([a-z]+)"/g)) assert.ok(ICONS.includes(name), name);
  for (const [, name] of app.matchAll(/icon: "([a-z]+)"/g)) assert.ok(ICONS.includes(name), name);
  const screen = fs.readFileSync(path.join(here, "..", "shell", "screen.mjs"), "utf8");
  for (const [, name] of screen.matchAll(/icon: "([a-z]+)"/g)) assert.ok(ICONS.includes(name), name);
});

test("the list drawn anew forgets the row that was open: it left the page", () => {
  const render = app.match(/function render\(\)[\s\S]*?\n\}/)?.[0] || "";
  assert.ok(render.indexOf("rows.forget()") >= 0 && render.indexOf("rows.forget()") < render.indexOf("replaceChildren"));
});

test("\"Where is the code?\": a tap inside the sheet (its padding, between the steps) keeps it, a tap on the backdrop closes it", () => {
  assert.equal(typeof screen.outside, "function");
  const sheet = { left: 0, right: 390, top: 420, bottom: 844 };
  assert.equal(screen.outside(sheet, 20, 600), false, "the sheet's own padding");
  assert.equal(screen.outside(sheet, 200, 300), true, "the backdrop above it");
  const where = app.match(/function whereSheet\(\)[\s\S]*?\n\}/)?.[0] || "";
  assert.match(where, /outside\(frame\(d\), e\.clientX, e\.clientY\)/);
});

test("a card that comes while \"By address\" is open closes that screen as its own back does (Android's back is not lost)", () => {
  const say = app.match(/function say\([\s\S]*?\n\}/)?.[0] || "";
  assert.match(say, /if \(ui\.screen === "address"\) leaveAddress\(\);/);
  assert.ok(say.indexOf("leaveAddress()") < say.indexOf("render()"));
});

test("a tap on the top of the sheet still sliding in counts against where it settles, not where it is now", async () => {
  const screen = await import("../shell/screen.mjs");
  // a 338-high sheet at the bottom of a 900-high screen, 300 px short of its place (translateY of the slide-in)
  const d = { offsetLeft: 0, offsetTop: 562, offsetWidth: 390, offsetHeight: 338,
    getBoundingClientRect: () => ({ left: 0, top: 862, right: 390, bottom: 1200 }) };
  assert.equal(screen.outside(screen.frame(d), 200, 600), false, "its own top is inside");
  assert.equal(screen.outside(screen.frame(d), 200, 400), true, "the backdrop above it is outside");
});

test("contrast of 4.5:1 at least: \"Remove\" on Clean's alert red, the address hint in the secondary gray", () => {
  const page = fs.readFileSync(path.join(here, "..", "shell", "index.html"), "utf8");
  const tokens = (scope) => Object.fromEntries([...scope.matchAll(/--([\w-]+):\s*([^;]+);/g)].map((m) => [m[1], m[2].trim()]));
  const light = tokens(page.slice(page.indexOf(":root {"), page.indexOf("@media (prefers-color-scheme: dark)")));
  const darkAt = page.indexOf("@media (prefers-color-scheme: dark) { :root {");
  const dark = tokens(page.slice(darkAt, page.indexOf("} }", darkAt)));
  assert.equal(light["fill-danger"], "#c92a2a", "light: white on #c92a2a, 5.46:1");
  assert.equal(dark["fill-danger"], "#cf3a3a", "dark: white on #cf3a3a, 4.86:1 (#f0565a gave 3.40:1)");
  assert.match(page, /\.swipe-remove \{[^}]*background: var\(--fill-danger\)/);
  assert.match(page, /\.field input::placeholder \{ color: var\(--t2\); \}/, "the hint at 55 % / 60 %, not --t3's 28 % / 30 %");
});

test("the page takes the platform's look before its first paint, by the rule app.js uses", () => {
  const page = fs.readFileSync(path.join(here, "..", "shell", "index.html"), "utf8");
  const head = page.slice(0, page.indexOf("<style>"));
  assert.match(head, /<script src="platform\.js"><\/script>/);   // classic, in <head>: it runs before the body paints
  const code = fs.readFileSync(path.join(here, "..", "shell", "platform.js"), "utf8");
  const look = (cap, agent) => {
    const classes = new Set();
    new Function("window", "navigator", "document", code)({ Capacitor: cap }, { userAgent: agent },
      { documentElement: { classList: { add: (c) => classes.add(c) } } });
    return [...classes];
  };
  for (const [cap, agent] of [[{ getPlatform: () => "android" }, ""], [{ getPlatform: () => "ios" }, "Android"],
    [{ getPlatform: () => "web" }, "Mozilla/5.0 (Linux; Android 15)"], [undefined, ""], [undefined, "iPhone"]]) {
    assert.deepEqual(look(cap, agent), [platformOf(cap, agent)]);
  }
});

test("right-to-left: no padding with different left and right sides is written physically", () => {
  const page = fs.readFileSync(path.join(here, "..", "shell", "index.html"), "utf8");
  // the safe area is physical by nature: env(safe-area-inset-left) is the screen's left, so it stays as is
  for (const [rule, top, right, bottom, left] of page.matchAll(/padding: ([\d.]+px) ([\d.]+px) ([\d.]+px) ([\d.]+px);/g)) {
    assert.equal(right, left, `${rule}: use padding-inline (${top} ${bottom})`);
  }
  assert.doesNotMatch(page, /(padding|margin)-(left|right):/);
  assert.match(page, /\.android \.group-note \{[^}]*padding-block: 4px 8px; padding-inline: 16px 24px;/);
});

test("contrast of 4.5:1 at least: a destructive answer's words on the drawn alert, in the dark too", () => {
  const page = fs.readFileSync(path.join(here, "..", "shell", "index.html"), "utf8");
  const tokens = (scope) => Object.fromEntries([...scope.matchAll(/--([\w-]+):\s*([^;]+);/g)].map((m) => [m[1], m[2].trim()]));
  const light = tokens(page.slice(page.indexOf(":root {"), page.indexOf("@media (prefers-color-scheme: dark)")));
  const darkAt = page.indexOf("@media (prefers-color-scheme: dark) { :root {");
  const dark = tokens(page.slice(darkAt, page.indexOf("} }", darkAt)));
  const lum = (hex) => {
    const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255)
      .map((c) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
    return 0.2126 * r + 0.7152 * g + 0.0722 * b;
  };
  const ratio = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); };
  // iOS dark: rgb(44 44 48 / .96) over the dimmed page, about #2b2b2e; a light row behind the blur lifts it to #2f2f33
  for (const surface of ["#2b2b2e", "#2f2f33", "#2a2a2e"]) {
    assert.ok(ratio(dark["alert-danger"], surface) >= 4.5, `dark ${dark["alert-danger"]} on ${surface}: ${ratio(dark["alert-danger"], surface).toFixed(2)}`);
  }
  assert.ok(ratio(light["alert-danger"], "#fafafc") >= 4.5, "light");
  assert.match(page, /\n {2}\.alert-yes\.danger \{ color: var\(--alert-danger\);/);
  assert.match(page, /\.android \.alert-yes\.danger \{ color: var\(--alert-danger\); \}/);
});

test("a hub's row: the name's first line sits in the icon's middle, the marks with it, a one-line row is even", () => {
  const page = fs.readFileSync(path.join(here, "..", "shell", "index.html"), "utf8");
  // the px of a property in the one rule with this exact selector
  const px = (selector, prop) => {
    const rule = page.match(new RegExp(`\\n {2}${selector.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")} \\{([^}]*)\\}`));
    assert.ok(rule, `no rule ${selector}`);
    const m = rule[1].match(new RegExp(`(?:^|[ ;])${prop}: (\\d+)px`));
    assert.ok(m, `${selector} has no ${prop}`);
    return Number(m[1]);
  };
  assert.match(page, /\n {2}\.hubrow \{ align-items: flex-start; min-height: 0;/, "the icon, not a fixed height, sets the row");
  assert.match(page, /\n {2}\.android \.hubrow \{ min-height: 0;/);
  const kinds = {
    ios: { pad: px(".hubrow", "padding-block"), box: px(".hubrow > .hubbox", "padding-block"), line: 22,
      icon: px(".hubicon, .picked", "width"), marks: [["chevron", 20], ["tick", px(".tick", "width")]],
      markTop: px(".hubrow > .chev, .hubrow > .tick", "margin-top") },
    android: { pad: px(".android .hubrow", "padding-block"), box: px(".android .hubrow > .hubbox", "padding-block"),
      line: 24, icon: px(".android .hubicon, .android .picked", "width"),
      marks: [["tick", px(".android .face > .tick", "width")]], markTop: px(".android .hubrow > .tick", "margin-top") },
  };
  assert.match(page, /\n {2}body \{[^}]*font: 17px\/22px/, "iOS: the 22 line");
  assert.match(page, /\.android body \{ font-size: 16px; line-height: 24px; \}/, "Android: the 24 line");
  for (const [os, k] of Object.entries(kinds)) {
    for (const lines of [1, 2, 3]) {
      // every child stands at the top (flex-start); the row is as tall as its tallest child
      const text = k.box * 2 + lines * k.line;
      const row = k.pad * 2 + Math.max(k.icon, text);
      const iconMid = k.pad + k.icon / 2;
      const firstLine = k.pad + k.box + k.line / 2;
      assert.equal(firstLine, iconMid, `${os}, ${lines} line(s): the first line in the icon's middle`);
      for (const [name, size] of k.marks) {
        assert.equal(k.pad + k.markTop + size / 2, firstLine, `${os}, ${lines} line(s): the ${name} with the first line`);
      }
      const above = k.pad + k.box, below = row - above - lines * k.line;
      if (lines === 1) {
        assert.equal(above, below, `${os}: a one-line row is even above and below the name`);
        assert.equal(row - k.pad * 2, k.icon, `${os}: a one-line row is as tall as its icon and its padding`);
      } else {
        assert.equal(below, above, `${os}, ${lines} lines: as much under the last line as over the first`);
      }
    }
  }
  // the design's heights: iOS 52 and Android 80 for a one-line row
  assert.equal(kinds.ios.pad * 2 + kinds.ios.icon, 52);
  assert.equal(kinds.android.pad * 2 + kinds.android.icon, 80);
});

test("the page scrolls, and the list fades out at its edges under a fixed veil of the page's color that takes no taps", () => {
  const page = fs.readFileSync(path.join(here, "..", "shell", "index.html"), "utf8");
  // the root scrolls: a tap on iOS's status bar takes the list back to the top
  assert.doesNotMatch(page, /\n {2}(html|body) \{[^}]*overflow(-y)?: (hidden|auto|scroll)/, "neither html nor body is a scroller of its own");
  assert.doesNotMatch(page, /mask-image/, "no mask on a scroller");
  assert.match(app, /\n {2}scrollTo\(0, 0\);/, "the card above the list scrolls the page back to the top");
  const veil = page.match(/body::before, body::after \{([^}]*)\}/)[1];
  assert.match(veil, /position: fixed;/);
  assert.match(veil, /pointer-events: none;/, "the veil takes no taps");
  assert.match(page, /body::before \{ top: 0; height: env\(safe-area-inset-top\); background: linear-gradient\(var\(--bg\), transparent\); \}/,
    "under the status bar, in the page's own color");
  assert.match(page, /body::after \{ bottom: 0; height: calc\(env\(safe-area-inset-bottom\) \+ 32px\); background: linear-gradient\(transparent, var\(--bg\) 32px\); \}/,
    "32 px above the home indicator, solid under it");
  // the veil is in the page's stacking, so the dialogs and the sheet (showModal, the top layer) stay above it
  const body = (name) => app.match(new RegExp(`\\nfunction ${name}\\([^)]*\\) \\{[\\s\\S]*?\\n\\}\\n`))[0];
  assert.match(body("ask"), /const d = el\("dialog", \{ class: "alert"[\s\S]*\n {4}d\.showModal\(\);/, "the question and the dialog");
  assert.match(body("whereSheet"), /const d = el\("dialog", \{ class: "sheet"[\s\S]*\n {2}d\.showModal\(\);/, "the sheet");
});
