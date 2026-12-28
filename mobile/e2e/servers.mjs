// Steps of the device test (android.e2e.mjs): a hub at two servers (hub spec d4690251), the phone going by the one the hub
// chose. The stand (test/fakehub.py --also) answers for both on one port, told apart by the name the phone asked for; its
// marks take a server down before TLS is done, hold it inside TLS, silence it, or stop its answers halfway.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { test } from "node:test";

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const FILES_BAR = /content-desc="Back to the hub"/;

export function serversTests({ skip, nothingKept, fresh, core, cdp, until, windowPage, screen, adb, sh, route, servers: [us, eu], stand, relaunch }) {
  const file = (n) => path.join(stand().tmp, n);
  const mark = (n, text = "") => fs.writeFileSync(file(n), text);
  const e1 = eu.split(".")[0], s1 = us.split(".")[0];
  const log = () => fs.readFileSync(file("requests.log"), "utf8").split("\n").filter(Boolean);
  const byEurope = (l) => l.endsWith(` ${e1}`);
  const names = (...list) => mark("servers", JSON.stringify(list));
  const kept = () => { try { return sh("cat shared_prefs/hub-servers.xml 2>/dev/null").replace(/&quot;/g, '"').replace(/\\\//g, "/"); } catch { return ""; } };
  const at = (dest) => new RegExp(`"${dest}":"([^"]+)"`).exec(kept())?.[1] || us;
  const click = () => cdp("localhost", "[...document.querySelectorAll('.hub')].find(b => b.textContent === 'Stand hub').click()");
  const portOf = async () => (await windowPage()).split(":")[2]?.replace(/\D.*$/, "");
  const drawn = (port) => cdp(`127.0.0.1:${port}`, "document.documentElement.dataset.snap", 3000).then((s) => s === "1");
  const get = (port, p) => cdp(`127.0.0.1:${port}`, `fetch(${JSON.stringify(p)}, { headers: { "X-Hub": "1" }, cache: "no-store" }).then((r) => r.status)`, 60000);

  /** The hub opened from the list; -> its port and how many ms until its list was drawn. */
  async function opened(ms = 60000) {
    const t0 = Date.now();
    await click();
    const port = await until("the window", portOf);
    await until("the list drawn", () => drawn(port), ms);
    return [port, Date.now() - t0];
  }

  async function toList() {
    // as the back gesture leaves it, but for the page's own history (Back walks that first: the chat would be left)
    await cdp("localhost", "Capacitor.Plugins.HubView.close().then(() => 1)");
    await until("back in the list", async () => !(await windowPage()), 30000);
  }

  /** The phone goes by Europe already, its window ended: the next open is a new one. */
  async function inEurope() {
    names(eu, us);
    if (at("web") !== eu || at("files") !== eu) {
      await opened();
      await until("the page and Files by Europe", () => at("web") === eu && at("files") === eu, 40000);
      await toList();
    }
    await fresh();
  }

  /** Every mark of a server off, the window closed, the hub of one server again. */
  async function over() {
    for (const f of fs.readdirSync(stand().tmp)) if (/^(down|hang|mute|stall|lose)-/.test(f)) fs.rmSync(file(f), { force: true });
    fs.rmSync(file("servers"), { force: true });
    await toList();
  }

  const home = () => adb("shell", "input", "keyevent", "KEYCODE_HOME");
  const icon = () => adb("shell", "monkey", "-p", "com.icons8.hub.mobile", "-c", "android.intent.category.LAUNCHER", "1");
  const push = (to) => adb("shell", "am", "start", "-a", "android.intent.action.VIEW", "-c", "android.intent.category.BROWSABLE",
    "-d", `'icons8-hub://open?hub=${route}&to=${to}'`);

  /** One more chat in the stand's hub, with its field. */
  const chat = (name) => execFileSync("python3", [path.join(core, "mobile", "test", "perf_seed.py"), path.join(stand().tmp, "state"), "--add", name], { cwd: core });

  const steps = {
    /** The owner chose Europe: a window that lives on goes there when it is shown again — from the background, from the list,
     *  by a push's tap — and back; its page is not loaded again, what is typed stays. */
    async moves() {
      chat("reef");
      const [port] = await opened();
      assert.equal(kept().includes(route), false, "a hub of one server: nothing is remembered");
      await cdp(`127.0.0.1:${port}`, "(location.hash = '#/s/reef', 1)");
      await until("the field", () => cdp(`127.0.0.1:${port}`, "!!document.getElementById('msg')"), 30000);
      await cdp(`127.0.0.1:${port}`, "(() => { const t = document.getElementById('msg'); t.focus(); t.select(); document.execCommand('insertText', false, 'half a word'); return 1; })()");
      const born = await cdp(`127.0.0.1:${port}`, "performance.timeOrigin");
      const same = async (how) => {
        assert.equal(await until("the window", portOf), port, how);
        assert.equal(await cdp(`127.0.0.1:${port}`, "performance.timeOrigin"), born, `${how}: the same page`);
        assert.equal(await cdp(`127.0.0.1:${port}`, "document.getElementById('msg')?.value"), "half a word", `${how}: the draft`);
      };
      const goes = async (where, how) => {
        const t0 = Date.now(), was = log().length;
        await until(`by ${where} (${how})`, () => at("web") === where && at("files") === where, 40000);
        await until("the page's stream too", () => log().slice(was).some((l) => / GET \/api\/stream/.test(l) && byEurope(l) === (where === eu)), 30000);
        console.log(`HUBE2E servers: ${how}: moved in ${Date.now() - t0} ms`);
        const mine = `/api/app/hello?${Math.random().toString(36).slice(2)}`;
        assert.equal(await get(port, mine), 200);
        assert.equal(byEurope(log().find((l) => l.includes(mine))), where === eu, `${how}: a new request goes by ${where}`);
        await same(how);
      };
      names(eu, us);
      home();
      await sleep(1500);
      icon();
      await goes(eu, "back from the background");
      names(us, eu);
      await toList();
      await click();
      await goes(us, "shown again from the list");
      names(eu, us);
      home();
      await sleep(1500);
      push("s/reef");
      await goes(eu, "a push's tap");
      await cdp(`127.0.0.1:${port}`, "(() => { const t = document.getElementById('msg'); t.focus(); t.select(); document.execCommand('delete'); return 1; })()");
    },

    /** Europe down or silent, each in its way: the page comes by the US, one document whole, and how long it took. */
    async without(what, text, atMost) {
      await inEurope();
      mark(`${what}-${e1}`, text);
      const was = log().length;
      const [port, ms] = await opened();
      console.log(`HUBE2E servers: Europe ${what}: the list drawn in ${ms} ms`);
      assert.ok(ms < atMost, `${ms} ms`);
      assert.ok(log().slice(was).some((l) => / GET \/api\/stream/.test(l) && l.startsWith("200") && !byEurope(l)), log().slice(was).join("\n"));
      assert.ok(await cdp(`127.0.0.1:${port}`, "document.styleSheets.length > 5"), "the page whole");
      assert.equal(at("web"), eu, "it is still the server the phone goes by: the next time it has its turn");
      await until("no loading screen", () => !/Loading the hub|Try again/.test(screen()));
    },

    /** The US down: a phone that knows the other server opens the hub. */
    async withoutUs() {
      await inEurope();
      mark(`down-${s1}`);
      const [port, ms] = await opened();
      console.log(`HUBE2E servers: the US down: the list drawn in ${ms} ms`);
      assert.equal(await get(port, "/api/app/hello"), 200);
    },

    /** Only Files is down at Europe: Files opens by the US, the page goes by Europe as it did. */
    async filesAlone() {
      await inEurope();
      const [port] = await opened();
      mark(`down-${e1}-f`);
      const was = log().length;
      await cdp(`127.0.0.1:${port}`, "(setTimeout(() => { location.href = window.__hubFilesOrigin + '/'; }, 0), 1)", 15000, true);
      await until("Files over the page", () => FILES_BAR.test(screen()), 20000);
      const doc = await until("Files' page asked of the hub", () => log().slice(was).find((l) => /^(200|304) GET \/ /.test(l)), 30000)
        .catch((e) => { throw new Error(`${e.message}: ${log().slice(was).join(" | ")}`); });
      assert.equal(byEurope(doc), false, doc);
      const mine = "/api/app/hello?page";
      assert.equal(await get(port, mine), 200);
      assert.ok(byEurope(log().find((l) => l.includes(mine))), "the page's requests go by Europe");
    },

    /** The hub did what was asked and its answer was lost: the owner's words reach it as one message. */
    async answerLost() {
      chat("lake");
      await inEurope();
      const [port] = await opened();
      await cdp(`127.0.0.1:${port}`, "(location.hash = '#/s/lake', 1)");
      await until("the field", () => cdp(`127.0.0.1:${port}`, "!!document.getElementById('msg')"), 30000);
      const words = `words with an answer lost ${Date.now()}`;
      const was = log().length;
      mark(`lose-${e1}`);
      await cdp(`127.0.0.1:${port}`, `(() => { const t = document.getElementById('msg'); t.focus(); document.execCommand('insertText', false, '${words}');
        t.closest('form').requestSubmit(); return 1; })()`);
      const sends = () => log().slice(was).filter((l) => l.includes("POST /api/send "));
      await until("sent, the answer lost", () => sends().some((l) => l.includes(" lost")), 20000);
      fs.rmSync(file(`lose-${e1}`), { force: true });
      await until("sent again by itself", () => sends().some((l) => /^2\d\d /.test(l)), 60000);
      const spool = file(path.join("state", "spool"));
      const ids = fs.readdirSync(spool).map((f) => { try { return JSON.parse(fs.readFileSync(path.join(spool, f), "utf8")); } catch { return null; } })
        .filter((e) => e?.data?.text === words).map((e) => e.data.client_id);
      assert.ok(ids.length >= 1, "it reached the hub");
      assert.equal(new Set(ids).size, 1, `one message: ${ids}`);
    },

    /** At home the hub is reached directly, whatever became of Europe. */
    async atHome() {
      await inEurope();
      await until("the phone's Wi-Fi", () => /ni\{WIFI CONNECTED/.test(adb("shell", "dumpsys", "connectivity")), 60000);
      adb("shell", "pm", "grant", "com.icons8.hub.mobile", "android.permission.ACCESS_LOCAL_NETWORK");
      fs.rmSync(file("no-direct"), { force: true });
      mark(`down-${e1}`);
      try {
        const was = log().length;
        const [port] = await opened();
        await until("the page's stream by the direct port", () => log().slice(was).some((l) => / GET \/api\/stream.* direct$/.test(l)), 30000);
        const mine = "/api/app/hello?home";
        assert.equal(await get(port, mine), 200);
        assert.match(log().find((l) => l.includes(mine)), / direct$/);
      } finally {
        mark("no-direct");
        await fresh();
      }
    },

    /** The hub went back to a version of one server: it is not at Europe any more and hello names no servers — the phone goes
     *  by the US and forgets the list. */
    async rolledBack() {
      await inEurope();
      mark(`down-${e1}`);
      fs.rmSync(file("servers"), { force: true });
      await opened();
      await until("the list is forgotten", () => !kept().includes(route), 20000);
    },

    /** A hub with a password: signed in by the US, the phone goes by Europe signed in, the page it keeps still there. */
    async signedIn() {
      mark("password", "a horse at two servers");
      try {
        names(us, eu);
        await fresh();
        const first = log().length;
        await click();
        const port = await until("the sign-in form", async () => {
          const p = await portOf();
          return p && await cdp(`127.0.0.1:${p}`, `!!document.querySelector('form[action="/signin"]')`) && p;
        }, 30000);
        await cdp(`127.0.0.1:${port}`, `(() => { const f = document.querySelector('form[action="/signin"]');
          f.querySelector('input[type=password]').value = "a horse at two servers"; f.requestSubmit(); return 1; })()`);
        await until("the hub's page", () => drawn(port), 30000).catch(async (e) => {
          const p = await cdp(`127.0.0.1:${port}`, "[location.href, document.title, !!document.querySelector('form'), document.body.innerText.slice(0, 200)]", 3000).catch(String);
          throw new Error(`${e.message}: ${JSON.stringify(p)}; ${log().slice(first).join(" | ")}`);
        });
        names(eu, us);
        home();
        await sleep(1500);
        icon();
        await until("by Europe", () => at("web") === eu, 40000);
        await toList();
        const page = () => sh(`ls files/hubs/${route}/page`).includes("doc");
        assert.ok(page(), "the page is kept on the phone");
        await relaunch();   // the app started again: its hub opens by itself, by Europe
        const was = log().length;
        const now = await until("the window", portOf, 30000);
        await until("the list drawn", () => drawn(now), 40000);
        assert.equal(await cdp(`127.0.0.1:${now}`, `!!document.querySelector('form[action="/signin"]')`), false, "still signed in");
        assert.ok(log().slice(was).every((l) => !l.startsWith("401")), log().slice(was).filter((l) => l.startsWith("401")).join("\n"));
        assert.ok(log().slice(was).some((l) => / GET \/api\/stream/.test(l) && byEurope(l)), "by Europe");
      } finally {
        fs.rmSync(file("password"), { force: true });
      }
    },
  };

  const add = (name, step, run = (s) => s()) => test(name, { skip, timeout: 240000 }, () => run(async () => {
    try { await step(); } finally { await over(); }
  }));
  add("two servers: the phone goes by the one the hub chose when it is shown again, its page as it was", steps.moves);
  add("Europe refuses: the hub opens by the US", () => steps.without("down", "", 15000), nothingKept);
  add("Europe silent inside TLS: the hub opens by the US", () => steps.without("hang", "", 25000), nothingKept);
  add("Europe takes requests and never answers: the hub opens by the US", () => steps.without("mute", "", 25000), nothingKept);
  add("Europe stops halfway through the page: it is loaded whole by the US", () => steps.without("stall", "4000", 45000), nothingKept);
  add("Europe stops halfway through the hub's state, the page kept on the phone: the state comes by the US",
    () => steps.without("stall", "4000", 45000));
  add("the US refuses: a phone that knows Europe opens the hub", steps.withoutUs, nothingKept);
  add("Files refused by Europe alone: Files by the US, the page by Europe", steps.filesAlone);
  add("the hub did it, the answer was lost: one message", steps.answerLost);
  add("at home with Europe off: directly", steps.atHome);
  add("signed in by the US, by Europe the same: no password asked, the page kept", steps.signedIn);
  add("the hub went back to one server: by the US, the list forgotten", steps.rolledBack);
}
