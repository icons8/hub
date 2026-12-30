import fs from "node:fs";
import assert from "node:assert/strict";
import { test } from "node:test";
import path from "node:path";
import { fileURLToPath } from "node:url";

import { addAddress, addressOrigin, lastHub, load, pathKey, remove, save, setLast, startHub, withPath, withPorts } from "../shell/hubs.mjs";
import { pickLang, t } from "../shell/texts.mjs";
import { collect } from "../tools/i18n.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));

function memory() {
  const m = new Map();
  return { getItem: (k) => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)) };
}

test("the app starts in its only hub; with none or several the list stays", () => {
  const a = { id: "alpha", web: "http://127.0.0.1:8787" };
  const b = { id: "beta", web: "http://127.0.0.1:8788" };
  assert.equal(startHub([a]), a);
  assert.equal(startHub([]), null);
  assert.equal(startHub([a, b]), null);
});

test("the app starts in the hub opened last; the last one removed — the list", () => {
  const a = { id: "alpha", web: "http://127.0.0.1:8787" };
  const b = { id: "beta", web: "http://127.0.0.1:8788" };
  assert.equal(startHub([a, b], "beta"), b);
  assert.equal(startHub([a, b], "alpha"), a);
  assert.equal(startHub([a, b], "gone"), null, "the last one is unpaired: the list, not another hub");
  assert.equal(startHub([b], "alpha"), null, "even with one hub left");
  assert.equal(startHub([a, b], ""), null, "none opened yet and several: the list");
});

test("the last hub is kept and read back; a storage that fails says none", () => {
  const s = memory();
  assert.equal(lastHub(s), "");
  setLast(s, "beta");
  assert.equal(lastHub(s), "beta");
  assert.equal(lastHub({ getItem() { throw new Error("blocked"); } }), "");
});

test("a hub's address: http or https, a host, no user; the rest of the link is dropped", () => {
  assert.equal(addressOrigin(" https://hub.example.test/ "), "https://hub.example.test");
  assert.equal(addressOrigin("http://203.0.113.7:8787/#/s/maps?x=1"), "http://203.0.113.7:8787");
  assert.equal(addressOrigin("http://hub.tailnet.example.test:8787"), "http://hub.tailnet.example.test:8787");
  assert.equal(addressOrigin("https://hub.example.test:443/"), "https://hub.example.test");
  assert.equal(addressOrigin("http://127.0.0.1:8787"), "http://127.0.0.1:8787");
  assert.equal(addressOrigin("hub.example.test"), "https://hub.example.test", "no scheme: https");
  assert.equal(addressOrigin("hub.example.test:8443"), "https://hub.example.test:8443");
  assert.equal(addressOrigin("https://localhost:8787"), "https://localhost:8787", "a scheme typed stays as typed");
  assert.equal(addressOrigin("http://hub.example.test"), "http://hub.example.test");
  for (const [typed, origin] of [["localhost", "http://localhost"], ["localhost:8787", "http://localhost:8787"],
    ["LocalHost:8787/#/s/x", "http://localhost:8787"], ["127.0.0.1", "http://127.0.0.1"], ["127.0.0.1:8787", "http://127.0.0.1:8787"],
    ["127.1.2.3:8787", "http://127.1.2.3:8787"], ["[::1]", "http://[::1]"], ["[::1]:8787", "http://[::1]:8787"]]) {
    assert.equal(addressOrigin(typed), origin, `${typed}: this computer itself answers over http`);
  }
  for (const typed of ["localhost.example.test", "localhost.example.test:8787", "127.0.0.1.example.test", "127.0.0.1.example.test:8787",
    "notlocalhost", "128.0.0.1"]) {
    assert.equal(addressOrigin(typed).startsWith("https://"), true, `${typed}: not this computer, https`);
  }
  for (const bad of ["ftp://hub.example.test", "javascript:alert(1)", "file:///etc/passwd", "mailto:x@example.test", "data:text/html,x",
    "https://user:pw@hub.example.test/", "https://:@", "http://", "https://hub example.test", "", "   ", null, undefined]) {
    assert.equal(addressOrigin(bad), null, String(bad));
  }
});

test("a hub by address is added once, named by its host, and kept", () => {
  const s = memory();
  let r = addAddress(load(s), "https://hub.example.test/");
  assert.equal(r.hubs.length, 1);
  assert.deepEqual({ ...r.hubs[0], id: "x" }, { id: "x", name: "hub.example.test", address: "https://hub.example.test" });
  assert.match(r.hubs[0].id, /^addr-[a-z0-9]+$/);
  save(s, r.hubs);
  assert.equal(load(s).length, 1, "a hub by address passes the loader");
  assert.deepEqual(addAddress(load(s), "https://hub.example.test"), { error: "exists" });
  assert.deepEqual(addAddress(load(s), "hub.example.test"), { error: "exists" }, "the same hub without the scheme");
  assert.deepEqual(addAddress(load(s), "nonsense:"), { error: "address" });
  r = addAddress(load(s), "http://hub.example.test:8787");   // another origin: another hub, another store
  assert.equal(r.hubs.length, 2);
  assert.notEqual(r.hubs[0].id, r.hubs[1].id);
  save(s, remove(r.hubs, r.hubs[0].id));
  assert.equal(load(s)[0].address, "http://hub.example.test:8787");
});

test("the list: added once, removed by id, a broken store reads as empty", () => {
  const s = memory();
  assert.deepEqual(load(s), []);
  const r = addAddress(load(s), "http://127.0.0.1:18911");
  save(s, r.hubs);
  assert.equal(load(s)[0].address, "http://127.0.0.1:18911");
  assert.deepEqual(addAddress(load(s), "http://127.0.0.1:18911/"), { error: "exists" });
  assert.deepEqual(addAddress(load(s), "nonsense:"), { error: "address" });
  save(s, remove(load(s), r.hubs[0].id));
  assert.deepEqual(load(s), []);
  s.setItem("hubs.v1", "{not json");
  assert.deepEqual(load(s), []);
  s.setItem("hubs.v1", JSON.stringify([{ id: 1 }, null, { id: "a", web: "http://127.0.0.1:1" }]));
  assert.deepEqual(load(s), [{ id: "a", web: "http://127.0.0.1:1" }]);
});

test("the proxy's ports stay with their hub, nonsense is not kept", () => {
  const hubs = [{ id: "a", web: "x" }, { id: "b", web: "y" }];
  assert.deepEqual(withPorts(hubs, "b", { web: 41001, files: 41002 })[1].ports, { web: 41001, files: 41002 });
  assert.equal(withPorts(hubs, "b", { web: 41001, files: 41002 })[0].ports, undefined);
  for (const bad of [null, { web: 80, files: 41002 }, { web: "41001", files: 41002 }, { web: 41001 }]) {
    assert.deepEqual(withPorts(hubs, "b", bad), hubs);
  }
});

test("how a hub was reached is kept with it and named under its name; no address of it is kept", () => {
  const hubs = [{ id: "a", web: "x" }, { id: "b", web: "y" }];
  const got = withPath(hubs, "b", { id: "b", web: "direct", files: "relay", allowed: true, addrs: ["somewhere"] });
  assert.deepEqual(got[1].path, { web: "direct", files: "relay", allowed: true });
  assert.equal(got[0].path, undefined);
  for (const bad of [null, { web: "sideways", files: "relay" }, { web: "direct" }]) assert.deepEqual(withPath(hubs, "b", bad), hubs);
  assert.equal(pathKey({ web: "direct", files: "direct" }), "mobile.shell.path_direct");
  assert.equal(pathKey({ web: "direct", files: "unknown" }), "mobile.shell.path_direct");     // Files not opened yet
  assert.equal(pathKey({ web: "direct", files: "relay" }), "mobile.shell.path_files_relay");
  assert.equal(pathKey({ web: "relay", files: "relay", allowed: true }), "mobile.shell.path_relay");
  assert.equal(pathKey({ web: "relay", files: "unknown", allowed: false }), "mobile.shell.path_denied");
  for (const unknown of [undefined, { web: "unknown", files: "unknown" }, { web: "trying", files: "unknown" }]) {
    assert.equal(pathKey(unknown), null);
  }
});

test("the language:the exact catalog, then its first part, else English; a missing key falls back", () => {
  assert.equal(pickLang(["en", "ru", "pt-BR", "zh-CN"], ["ru-RU"]), "ru");
  assert.equal(pickLang(["en", "ru", "pt-BR"], ["pt-br"]), "pt-BR");
  assert.equal(pickLang(["en", "zh-CN"], ["zh-Hans-CN"]), "zh-CN");
  assert.equal(pickLang(["en", "ru"], ["el-GR"]), "en");
  const cat = { en: { "mobile.a": "Remove {name}", "mobile.b": "B" }, el: { "mobile.a": "Αφαίρεση {name}" } };
  assert.equal(t(cat, "el", "mobile.a", { name: "maps" }), "Αφαίρεση maps");
  assert.equal(t(cat, "el", "mobile.b"), "B");
  assert.equal(t(cat, "el", "mobile.none"), "mobile.none");
});

test("the direction: Arabic and the core's other right-to-left languages turn the page, set with its language and on a change", async () => {
  const { dirOf, RTL } = await import("../shell/texts.mjs");
  const fs = await import("node:fs");
  assert.equal(dirOf("ar"), "rtl");
  assert.equal(dirOf("he-IL"), "rtl");
  for (const ltr of ["en", "ru", "pt-BR", "zh-CN", "", undefined]) assert.equal(dirOf(ltr), "ltr", String(ltr));
  const core = fs.readFileSync(path.join(here, "..", "..", "core", "i18n.py"), "utf8");
  const theirs = core.match(/^RTL = \{([^}]*)\}/m)[1].match(/"([a-z]+)"/g).map((x) => x.slice(1, -1)).sort();
  assert.deepEqual([...RTL].sort(), theirs, "the same list as core/i18n.py");
  const app = fs.readFileSync(path.join(here, "..", "shell", "app.js"), "utf8");
  const texts = app.match(/async function texts\(\)[\s\S]*?\n\}/)?.[0] || "";
  assert.match(texts, /document\.documentElement\.dir = dirOf\(lang\);/);
  assert.match(app, /addEventListener\("languagechange", async \(\) => \{\s*await texts\(\);\s*render\(\);/);
});

test("every key the shell asks for is in the core's English and Russian catalogs", async () => {
  const fs = await import("node:fs");
  const src = ["app.js", "pair.mjs", "screen.mjs"].map((f) => fs.readFileSync(path.join(here, "..", "shell", f), "utf8")).join("\n");
  // every key literal, also those passed on (feature("chat", "mobile.welcome…")) or picked (t(x ? "a" : "b"))
  const used = new Set([...src.matchAll(/"((?:mobile|web)\.[\w.]+)"/g)].map((m) => m[1]));
  assert.ok(used.size > 5);
  const all = collect(path.join(here, "..", "..", "i18n"));
  for (const lang of ["en", "ru"]) {
    for (const k of used) assert.ok(all[lang]?.[k], `${lang}: ${k}`);
  }
  // the launch screens' words are in every language the app speaks (a store's reviewer may read any of them)
  for (const k of ["mobile.shell.by_address", "mobile.shell.where", "mobile.shell.no_hub", "mobile.shell.open_app_store",
    "mobile.shell.open_play", "mobile.shell.remove_title", "mobile.shell.selected", "mobile.shell.status_down"]) {
    for (const [lang, texts] of Object.entries(all)) assert.ok(texts[k], `${lang}: ${k}`);
  }
});

test("the hub page's words of the pairing path come with the shell's texts in every language", () => {
  const all = collect(path.join(here, "..", "..", "i18n"));
  for (const [lang, texts] of Object.entries(all)) {
    for (const k of ["web.settings.tab.general", "web.settings.tab.main", "web.connect.title", "web.connect.pair"]) {
      assert.ok(texts[k], `${lang}: ${k}`);
    }
    // a language the app does not speak is not offered for the page's four words alone: a phone would pick it and
    // see English
    assert.ok(Object.keys(texts).some((k) => k.startsWith("mobile.")), `${lang}: no mobile.* of its own`);
  }
  assert.ok(!Object.keys(all.en).some((k) => k.startsWith("web.") && !k.startsWith("web.connect.") && !k.startsWith("web.settings.tab.")));
});

test("the address field takes what addressOrigin takes: no browser check of its own stops \"hub.example.test\"", async () => {
  const fs = await import("node:fs");
  const src = fs.readFileSync(path.join(here, "..", "shell", "app.js"), "utf8");
  const field = src.match(/el\("input", \{ id: "addr",[^}]*\}/)?.[0] || "";
  assert.ok(field, "the address field is there");
  // type=url makes the WebView refuse a host without a scheme before the form's own check (and in the system's words)
  assert.doesNotMatch(field, /type: "url"/);
  assert.match(field, /inputmode: "url"/, "the URL keyboard stays");
  assert.equal(addressOrigin("hub.example.test"), "https://hub.example.test");
});

test("the sheet's Close is seen, a finger's size, not only found by a keyboard", () => {
  const css = fs.readFileSync(new URL("../shell/index.html", import.meta.url), "utf8");
  const rule = /\.sheet-close \{([^}]*)\}/.exec(css)[1];
  assert.doesNotMatch(rule, /opacity:\s*0/);
  assert.match(rule, /min-height:\s*44px/);
});
