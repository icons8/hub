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
// how many bytes of an answer pass before it stops: packed, the page's document is 2.4 KB, the hub's first state is more
const HALF_PAGE = "1500", HALF_STATE = "4000";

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

  /** The hub has the two servers and chose the US: the phone knows both, its window ended. */
  async function inTheUs() {
    names(us, eu);
    if (at("web") !== us || at("files") !== us || !kept().includes(route)) {
      await opened();
      await until("the list known, the page and Files by the US", () => kept().includes(route) && at("web") === us && at("files") === us, 40000);
      await toList();
    }
    await fresh();
  }

  /** The page's document in the stand's log: how it was asked of the hub by either server. */
  const documents = (lines, europe) => lines.filter((l) => / GET \/(\?\S*)? /.test(l) && byEurope(l) === europe);

  /** Every mark of a server off, the window closed, the hub of one server again. */
  async function over() {
    for (const f of fs.readdirSync(stand().tmp)) if (/^(down|hang|mute|stall|break|lose)-/.test(f)) fs.rmSync(file(f), { force: true });
    for (const f of ["servers", "whole-page"]) fs.rmSync(file(f), { force: true });
    await toList();
  }

  const home = () => adb("shell", "input", "keyevent", "KEYCODE_HOME");
  const icon = () => adb("shell", "monkey", "-p", "com.icons8.hub.mobile", "-c", "android.intent.category.LAUNCHER", "1");
  const push = (to) => adb("shell", "am", "start", "-a", "android.intent.action.VIEW", "-c", "android.intent.category.BROWSABLE",
    "-d", `'icons8-hub://open?hub=${route}&to=${to}'`);

  /** One more chat in the stand's hub, with its field. */
  const chat = (name) => execFileSync("python3", [path.join(core, "mobile", "test", "perf_seed.py"), path.join(stand().tmp, "state"), "--add", name], { cwd: core });

  /** That chat with its own field: the field of the chat before stays for a moment, and takes what is typed at once. */
  async function field(port, name) {
    await cdp(`127.0.0.1:${port}`, `(location.hash = '#/s/${name}', 1)`);
    await until("the field", () => cdp(`127.0.0.1:${port}`, `!!document.querySelector('label[for="msg"]')?.textContent.includes('${name}')`), 30000);
  }

  /** These words as they first came to the hub, in that order: its spool's names begin with the time (a file being written
   *  still has a dot before it). */
  function came(words) {
    const spool = file(path.join("state", "spool"));
    const all = fs.readdirSync(spool).filter((f) => !f.startsWith(".")).sort()
      .map((f) => { try { return JSON.parse(fs.readFileSync(path.join(spool, f), "utf8")).data; } catch { return null; } });
    return [...new Map(all.filter((d) => words.includes(d?.text)).map((d) => [d.client_id, d.text])).values()];
  }

  /** Each of these words is in one place: at the hub under one number, or — the page was gone before its request left — back
   *  in the field, said so (composer.js recoverSends); given back and typed on, it goes with the next one, in one message. */
  async function inPlace(port, words) {
    const spool = file(path.join("state", "spool"));
    let now = [];
    await until("every word in one place", async () => {
      const all = (fs.existsSync(spool) ? fs.readdirSync(spool) : [])
        .map((f) => { try { return JSON.parse(fs.readFileSync(path.join(spool, f), "utf8")).data; } catch { return null; } });
      const field = await cdp(`127.0.0.1:${port}`, "localStorage.getItem('hub.drafts') || ''");
      now = words.map((w) => new Set(all.filter((d) => String(d?.text).includes(w)).map((d) => d.client_id)).size + (field.includes(w) ? 1 : 0));
      return now.every((n) => n === 1);
    }, 60000).catch((e) => { throw new Error(`${e.message}: ${now} of ${words}; sent: ${log().filter((l) => l.includes("/api/send")).join(" | ")}`); });
  }

  const steps = {
    /** The owner chose Europe: a window that lives on goes there when it is shown again — from the background, from the list,
     *  by a push's tap — and back; its page is not loaded again, what is typed stays. */
    async moves() {
      chat("reef");
      const [port] = await opened();
      assert.equal(kept().includes(route), false, "a hub of one server: nothing is remembered");
      await field(port, "reef");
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

    /** The chosen server down, silent or breaking off, each in its way: the page comes by the other one, one document whole,
     *  and how long it took. */
    async without(what, text, atMost, chosen = eu) {
      const europe = chosen === eu;
      await (europe ? inEurope() : inTheUs());
      mark(`${what}-${europe ? e1 : s1}`, text);
      if (text === HALF_PAGE) mark("whole-page");
      const was = log().length;
      const [port, ms] = await opened();
      console.log(`HUBE2E servers: ${europe ? "Europe" : "the US"} ${what}: the list drawn in ${ms} ms`);
      assert.ok(ms < atMost, `${ms} ms`);
      const now = log().slice(was);
      assert.ok(now.some((l) => / GET \/api\/stream/.test(l) && l.startsWith("200") && byEurope(l) !== europe), now.join("\n"));
      assert.ok(await cdp(`127.0.0.1:${port}`, "document.styleSheets.length > 5"), "the page whole");
      assert.equal(at("web"), chosen, "it is still the server the phone goes by: the next time it has its turn");
      await until("no loading screen", () => !/Loading the hub|Try again/.test(screen()));
      if (text === HALF_PAGE) for (const by of [true, false]) assert.equal(documents(now, by).length, 1, `once by each:\n${now.join("\n")}`);
    },

    /** The hello failed at first beside the page kept on the phone and was answered when asked again: the hub shown again
     *  right after asks its own, and goes by the server chosen meanwhile. */
    async chosenAfterAFailure() {
      await inTheUs();
      mark(`down-${s1}`);
      mark(`down-${e1}`);
      const t0 = Date.now();
      await click();
      const port = await until("the page from the phone", portOf);
      await sleep(1500);
      const was = log().length;
      for (const s of [s1, e1]) fs.rmSync(file(`down-${s}`), { force: true });
      await until("the hello asked again", () => log().slice(was).some((l) => /^200 GET \/api\/app\/hello /.test(l)), 15000);
      await until("the list drawn", () => drawn(port), 20000);
      names(eu, us);
      home();
      await sleep(1000);
      icon();
      const shown = Date.now() - t0;
      assert.ok(shown < 28000, `shown again before the first hello's time is out, or this says nothing: ${shown} ms`);
      await until("by Europe", () => at("web") === eu, 12000);
      console.log(`HUBE2E servers: chosen after a failure: shown again at ${shown} ms, moved at ${Date.now() - t0} ms`);
    },

    /** The US down: a phone that knows the other server opens the hub. */
    async withoutUs() {
      await inEurope();
      mark(`down-${s1}`);
      const [port, ms] = await opened();
      console.log(`HUBE2E servers: the US down: the list drawn in ${ms} ms`);
      assert.equal(await get(port, "/api/app/hello"), 200);
    },

    /** Only Files is down at Europe, or broken off there: Files opens by the US, the page goes by Europe as it did. */
    async filesAlone(what, text = "") {
      await inEurope();
      const [port] = await opened();
      mark(`${what}-${e1}-f`, text);
      const was = log().length;
      const to = `/?e2e=${Date.now()}`;   // (an address of its own: nothing of it is in the cache)
      await cdp(`127.0.0.1:${port}`, `(setTimeout(() => { location.href = window.__hubFilesOrigin + '${to}'; }, 0), 1)`, 15000, true);
      await until("Files over the page", () => FILES_BAR.test(screen()), 20000);
      const docs = (europe) => log().slice(was).filter((l) => l.startsWith(`200 GET ${to} `) && byEurope(l) === europe);
      await until("Files' page asked of the hub by the US", () => docs(false).length, 30000)
        .catch((e) => { throw new Error(`${e.message}: ${log().slice(was).join(" | ")}`); });
      assert.equal(docs(true).length, what === "break" ? 1 : 0, "begun by Europe");
      const filesPort = await cdp(`127.0.0.1:${port}`, "new URL(window.__hubFilesOrigin).port");
      const whole = () => cdp(`127.0.0.1:${filesPort}`, "document.readyState === 'complete' && document.styleSheets.length > 0 && document.body.innerText", 3000);
      const said = await until("Files' page whole", whole, 20000);
      assert.doesNotMatch(said, /Bad (Request|Gateway)|HTTP\/1/, said.slice(0, 200));
      assert.equal(docs(false).length, 1, "asked for anew once");
      const mine = "/api/app/hello?page";
      assert.equal(await get(port, mine), 200);
      assert.ok(byEurope(log().find((l) => l.includes(mine))), "the page's requests go by Europe");
    },

    /** The hub did what was asked and its answer was lost: the owner's words reach it as one message. */
    async answerLost() {
      chat("lake");
      await inEurope();
      const [port] = await opened();
      await field(port, "lake");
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

    /** Europe takes the owner's words and says nothing: they reach the hub as they were written, each once. */
    async inOrder() {
      chat("bay");
      await inEurope();
      const [port] = await opened();
      await field(port, "bay");
      const words = [1, 2, 3, 4, 5].map((n) => `word ${n} of ${Date.now()}`);
      mark(`mute-${e1}`);
      for (const w of words) {
        await cdp(`127.0.0.1:${port}`, `(() => { const t = document.getElementById('msg'); t.focus(); document.execCommand('insertText', false, '${w}');
          t.closest('form').requestSubmit(); return 1; })()`);
        await sleep(2500);
      }
      await until("all of them at the hub", () => new Set(came(words)).size === words.length, 90000);
      assert.deepEqual(came(words), words);
    },

    /** The browser's connections all taken, words written meanwhile and let go at once: the later may come to the app first
     *  (before, about every second round), and they reach the hub as they were written. */
    async letGoAtOnce() {
      chat("cove");
      const [port] = await opened();
      await field(port, "cove");
      for (let round = 1; round <= 10; round++) {
        const words = [1, 2, 3, 4, 5].map((n) => `at once ${n} of ${round}`);
        await cdp(`127.0.0.1:${port}`, `(() => { const stop = new AbortController(), words = ${JSON.stringify(words)};
          for (let i = 0; i < 5; i++) fetch('/api/stream?taken=' + i + '-${round}', { signal: stop.signal }).catch(() => 0);
          const say = () => { if (!words.length) return setTimeout(() => stop.abort(), 700);
            const t = document.getElementById('msg'); t.focus(); document.execCommand('insertText', false, words.shift());
            t.closest('form').requestSubmit(); setTimeout(say, 60); };
          setTimeout(say, 700); return 1; })()`);
        await until(`all of round ${round} at the hub`, () => new Set(came(words)).size === words.length, 60000);
        assert.deepEqual(came(words), words, `round ${round}`);
      }
    },

    /** Europe silent inside TLS, the app started from nothing: the hub as last seen does not wait for the plugins' styles. */
    async lastSeen() {
      await inEurope();
      const [port] = await opened();   // its state and its files are on the phone
      await sleep(3000);
      await cdp(`127.0.0.1:${port}`, "1");
      mark(`hang-${e1}`);
      await relaunch();
      const now = await until("the window", portOf, 30000);
      const at = await until("the hub as last seen", () => cdp(`127.0.0.1:${now}`, "document.documentElement.dataset.hubState ? Math.round(performance.now()) : 0", 3000), 30000);
      console.log(`HUBE2E servers: Europe silent, started anew: ${await cdp(`127.0.0.1:${now}`, "document.documentElement.dataset.hubState")} at ${at} ms of the page`);
      const held = await cdp(`127.0.0.1:${now}`, `JSON.stringify([performance.getEntriesByType('navigation')[0].domContentLoadedEventEnd | 0,
        ...performance.getEntriesByType('resource').filter((r) => r.duration > 700).map((r) => [r.name.replace(location.origin, ''), r.startTime | 0, r.responseEnd | 0, r.responseStatus])])`);
      console.log(`HUBE2E servers: what the page waited for: ${held}`);
      // the page's own code may start once its styles are there; how long it then takes is the machine's
      assert.ok(JSON.parse(held)[0] < 4500, `the page waited for the server: ${held}`);
      await until("live by the US", () => cdp(`127.0.0.1:${now}`, "document.querySelector('#conn .dot')?.dataset.s").then((c) => c === "ok"), 40000);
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

    /** The window closed while the words wait for an answer, at one moment of the wait after another: the app lives on
     *  (its threads are interrupted then), and once the servers answer the words are at the hub, each under one number. */
    async closedWaiting() {
      chat("cove");
      await inEurope();
      const pid = () => adb("shell", "pidof", "com.icons8.hub.mobile").trim(), was = pid(), words = [];
      for (const [what, ms] of [["mute", 300], ["mute", 1500], ["mute", 4000], ["hang", 300], ["hang", 1500], ["hang", 4000]]) {
        const [port] = await opened();
        await field(port, "cove");
        await inPlace(port, words);   // the one before: this page asks the hub what became of it
        for (const s of [e1, s1]) mark(`${what}-${s}`);
        words.push(`${what} ${ms} of ${Date.now()}`);
        await cdp(`127.0.0.1:${port}`, `(() => { const t = document.getElementById('msg'); t.focus(); document.execCommand('insertText', false, '${words.at(-1)}');
          t.closest('form').requestSubmit(); return 1; })()`);
        await sleep(ms);
        await fresh();
        await sleep(2500);
        assert.equal(pid(), was, `${what}, closed after ${ms} ms: the app lives on`);
        for (const s of [e1, s1]) fs.rmSync(file(`${what}-${s}`), { force: true });
      }
      await inPlace((await opened())[0], words);
    },
  };

  const add = (name, step, run = (s) => s()) => test(name, { skip, timeout: 240000 }, () => run(async () => {
    try { await step(); } finally { await over(); }
  }));
  add("two servers: the phone goes by the one the hub chose when it is shown again, its page as it was", steps.moves);
  add("Europe refuses: the hub opens by the US", () => steps.without("down", "", 15000), nothingKept);
  add("Europe silent inside TLS: the hub opens by the US", () => steps.without("hang", "", 25000), nothingKept);
  add("Europe takes requests and never answers: the hub opens by the US", () => steps.without("mute", "", 25000), nothingKept);
  add("Europe stops halfway through the page: it is loaded whole by the US", () => steps.without("stall", HALF_PAGE, 45000), nothingKept);
  add("Europe stops halfway through the hub's state, the page kept on the phone: the state comes by the US",
    () => steps.without("stall", HALF_STATE, 45000));
  add("Europe breaks off in the hub's state: it comes by the US", () => steps.without("break", HALF_STATE, 15000), nothingKept);
  add("Europe breaks off in the page: it is loaded whole by the US", () => steps.without("break", HALF_PAGE, 15000), nothingKept);
  add("the US refuses: a phone that knows Europe opens the hub", steps.withoutUs, nothingKept);
  add("the US chosen and silent inside TLS: the hub opens by Europe", () => steps.without("hang", "", 25000, us), nothingKept);
  add("the US chosen and never answering: the hub opens by Europe", () => steps.without("mute", "", 25000, us), nothingKept);
  add("the US chosen and stopped halfway through the page: it is loaded whole by Europe", () => steps.without("stall", HALF_PAGE, 45000, us), nothingKept);
  add("another server chosen right after a hello that failed at first: taken when the hub is shown again", steps.chosenAfterAFailure);
  add("Files refused by Europe alone: Files by the US, the page by Europe", () => steps.filesAlone("down"));
  add("Files broken off by Europe: loaded whole by the US, the page by Europe", () => steps.filesAlone("break", "200"));
  add("the hub did it, the answer was lost: one message", steps.answerLost);
  add("Europe takes the words and never answers: they come in the order written, each once", steps.inOrder);
  add("words let go at once by the browser: they come in the order written, each once", steps.letGoAtOnce);
  add("the window closed while words wait: the app lives on, the words go once", steps.closedWaiting);
  add("Europe silent, the app started anew: the hub as last seen at once", steps.lastSeen);
  add("at home with Europe off: directly", steps.atHome);
  add("signed in by the US, by Europe the same: no password asked, the page kept", steps.signedIn);
  add("the hub went back to one server: by the US, the list forgotten", steps.rolledBack);
}
