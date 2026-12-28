// Steps of the device test (android.e2e.mjs): the hub's page on its way in a window already shown, and what becomes of the
// wait — a page whose process hangs goes anew by itself, once; a slow one is waited for with "Try again" beside; the
// chat it was at, or the one asked for meanwhile (a push's tap, a link), opens.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

import { endsTests } from "./ends.mjs";

const core = path.join(path.dirname(fileURLToPath(import.meta.url)), "..", "..");
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

export function askedTests({ skip, nothingKept, cdp, until, windowPage, loadingUp, screen, shot, tapText, adb, sh, route, stand, pairLink }) {
  const targets = async () => (await (await fetch(`http://127.0.0.1:${stand().devtools}/json`, { signal: AbortSignal.timeout(5000) })).json())
    .filter((x) => x.type === "page");
  const mark = (n) => path.join(stand().tmp, n);
  const tell = async (at, method, params) => {   // not answered by a page that hangs: nothing is waited for
    const ws = new WebSocket((await targets()).find((x) => x.url.includes(/^\d+$/.test(at) ? `127.0.0.1:${at}` : at)).webSocketDebuggerUrl);
    try {
      await new Promise((r, j) => { ws.onopen = r; ws.onerror = j; });
      ws.send(JSON.stringify({ id: 1, method, params }));
      await sleep(300);
    } finally {
      ws.close();
    }
  };
  // the shell opens the hub at these places as a push's tap does, `gap` ms apart
  const ask = (gap, ...to) => cdp("localhost", `(async () => { const h = JSON.parse(localStorage.getItem("hubs.v1")).find((x) => x.id === "${route}");
    for (const to of ${JSON.stringify(to)}) { Capacitor.Plugins.HubView.open({ id: h.id, name: "Stand hub", channel: h.channel, ports: h.ports, to });
      await new Promise((r) => setTimeout(r, ${gap})); } return 1; })()`);
  const drawn = (port) => cdp(`127.0.0.1:${port}`, "document.documentElement.dataset.snap", 3000).then((s) => s === "1");

  async function shownPage() {
    await cdp("localhost", "[...document.querySelectorAll('.hub')].find(b => b.textContent === 'Stand hub').click()");
    const port = await until("the window", async () => (await windowPage()).split(":")[2]?.replace(/\D.*$/, ""));
    await until("the list drawn", () => drawn(port), 30000);
    await until("no loading screen", () => !loadingUp());
    return port;
  }

  // reloaded with the hub holding what `hold` names; back once the new document is in
  async function reloaded(port, hold) {
    await cdp(`127.0.0.1:${port}`, "(window.__was = 1, localStorage.removeItem('hub.first_screen.v2'), 1)");
    fs.writeFileSync(mark(hold), "");
    await tell(port, "Page.reload", { ignoreCache: true });
    await until("the new document", () => cdp(`127.0.0.1:${port}`, "window.__was !== 1 && !!document.documentElement", 3000));
  }

  // the first screen that matches, and how many seconds after `t0` it came
  async function says(what, re, t0, ms) {
    const x = await until(what, () => { const s = screen(); return re.test(s) && s; }, ms);
    const took = (Date.now() - t0) / 1000;
    console.log(`HUBE2E ${what}: ${took.toFixed(1)} s`);
    return [x, took];
  }
  const AGAIN = /text="Try again"/, WAITS = /text="Loading the hub…"/, HUNG = /text="[^"]*stopped answering/;
  const log = () => adb("logcat", "-d", "-v", "epoch", "-s", "HubWindow:I");
  // the seconds between two lines of the window's own log (the first of each)
  const between = (a, b) => { const l = log().split("\n"), at = (re, from = 0) => { const i = l.findIndex((x, n) => n >= from && re.test(x)); return [i, parseFloat(l[i])]; };
    const [i, x] = at(a), [, y] = at(b, i + 1); return y - x; };
  const hang = (port) => tell(port, "Runtime.evaluate", { expression: "setTimeout(() => { for (;;); }, 0)" });
  const waiting = (port) => until("its files are in, its state is not", () => cdp(`127.0.0.1:${port}`,
    "document.readyState === 'complete' && document.documentElement.dataset.snap === '' && performance.timeOrigin", 3000), 30000);

  async function opensAt(place) {
    let url = "";
    await until(`the chat asked for (${place})`, async () => { const u = await windowPage(); url = u || url; return u.endsWith(place); }, 30000)
      .catch((e) => { throw new Error(`${e.message}; the window is at ${url}`); });
    await sleep(1500);   // and it stays there
    const u = await windowPage();
    assert.ok(u.endsWith(place), `the chat asked for last (${place}), not ${u}`);
    return u.split(":")[2].replace(/\D.*$/, "");
  }

  async function left() {
    for (const n of ["hold-files", "hold-page", "hold-stream"]) fs.rmSync(mark(n), { force: true });
    await until("back in the list", async () => {
      if (await windowPage()) adb("shell", "input", "keyevent", "KEYCODE_BACK");
      await sleep(800);
      return !(await windowPage());
    }, 30000);
  }

  const steps = {
    /** Two pushes tapped during one reload: the chat of the last one opens, whenever the page comes. */
    async twoAsked() {
      try {
        const port = await shownPage();
        for (const [i, gap] of [140, 120, 135].entries()) {
          await reloaded(port, "hold-files");
          await until("the loading screen over the page that is on its way", loadingUp);
          await ask(gap, `s/maps-${i}1`, `s/maps-${i}2`);
          fs.rmSync(mark("hold-files"), { force: true });
          await until("the list drawn again", () => drawn(port), 30000);
          await opensAt(`#/s/maps-${i}2`);
        }
      } finally {
        await left();
      }
    },

    /** The hub's state does not come for the reloaded page: "Try again" stands on the loading screen in some 10 s, the loading
     *  goes on under it; pressed, it opens the chat asked for meanwhile. */
    async askedThenPressed() {
      try {
        const port = await shownPage();
        await reloaded(port, "hold-stream");
        const t0 = Date.now();
        await ask(0, "s/maps-31");
        const [x, took] = await says("Try again beside the loading", AGAIN, t0, 30000);
        assert.ok(took > 8 && took < 20, `about 10 s, the dump of the screen takes its own: ${took}`);
        assert.match(x, WAITS, "still loading, not failed");
        assert.match(x, /text="Back to hubs"/);
        shot("slow-try-again");
        fs.rmSync(mark("hold-stream"), { force: true });
        tapText(x, "Try again");
        const now = await opensAt("#/s/maps-31");
        await until("its state", () => drawn(now), 30000);
      } finally {
        await left();
      }
    },

    /** A hub that starts for 18 s (its page's document, then its state): waited for to the end, nothing is loaded again and
     *  nothing is called a failure. */
    async slowButAlive() {
      try {
        fs.writeFileSync(mark("hold-page"), "");
        fs.writeFileSync(mark("hold-stream"), "");
        adb("logcat", "-c");
        const docs = () => fs.readFileSync(mark("requests.log"), "utf8").split("\n").filter((l) => /GET \/(\?\S*)? HTTP/.test(l)).length;
        const before = docs(), t0 = Date.now();
        await ask(0, "s/maps-61");
        const [x] = await says("Try again beside a hub that starts", AGAIN, t0, 30000);
        assert.match(x, WAITS, "still loading, not failed");
        fs.rmSync(mark("hold-page"), { force: true });
        const port = await until("the page", async () => (await windowPage()).split(":")[2]?.replace(/\D.*$/, ""));
        const born = await waiting(port);
        await sleep(Math.max(0, 18000 - (Date.now() - t0)));
        fs.rmSync(mark("hold-stream"), { force: true });
        await opensAt("#/s/maps-61");
        await until("its state", () => drawn(port), 30000);
        await until("the loading screen gone by itself", () => !loadingUp());
        assert.equal(await cdp(`127.0.0.1:${port}`, "performance.timeOrigin"), born, "the same page");
        assert.equal(docs() - before, 1, "loaded once");
        assert.doesNotMatch(log(), /hangs|state not in/);
      } finally {
        await left();
      }
    },

    /** Left for the list while it waits for the hub's state: the hidden window sees the state come, and one hidden longer
     *  than the whole wait has not failed (its page lets its stream go after a while): shown again, the page is as it was. */
    async leftWaiting() {
      try {
        const port = await shownPage();
        sh("rm -f files/e2e-nothing-kept");   // a window left lives on hidden
        for (const [place, hidden] of [["s/maps-51", 0], ["s/maps-52", 55000]]) {
          await reloaded(port, "hold-stream");
          const born = await until("its files are in, its state is not", () => cdp(`127.0.0.1:${port}`,
            "document.readyState === 'complete' && document.documentElement.dataset.snap === '' && performance.timeOrigin", 3000), 30000);
          await sleep(1000);
          adb("logcat", "-c");
          await cdp("localhost", "Capacitor.Plugins.HubView.close().then(() => 1)");   // the list, as the back gesture leaves
          await until("the window off the screen", async () => !(await windowPage()));
          await sleep(hidden);
          fs.rmSync(mark("hold-stream"), { force: true });
          if (!hidden) await until("the hidden window saw the state", () => /state \(ok\) in/.test(log()), 15000);
          assert.doesNotMatch(log(), /state not in/, "no failure of a window nobody looks at");
          await ask(0, place);
          await opensAt(`#/${place}`);
          assert.equal(await cdp(`127.0.0.1:${port}`, "performance.timeOrigin"), born, "the same page, not loaded again");
        }
      } finally {
        await left();
      }
    },

    /** The reloaded page's process hangs before its state is in: the hub opens anew by itself in seconds, at the chat it was
     *  at, what was typed there kept; another hub's window, hidden, and the list of hubs live on. */
    async hung() {
      const other = String(stand().web), typed = "the tiles wait for a word";
      execFileSync("python3", [path.join(core, "mobile", "test", "perf_seed.py"), path.join(stand().tmp, "state"), "--feed", "pier", "--turns", "10"], { cwd: core });
      adb("reverse", `tcp:${other}`, `tcp:${other}`);
      try {
        const port = await shownPage();
        sh("rm -f files/e2e-nothing-kept");   // from here on a window left for another hub lives on hidden
        await cdp("localhost", `(window.__stay = 7, Capacitor.Plugins.HubView.open({ id: "other", name: "Other hub", web: "http://127.0.0.1:${other}" }).then(() => 1))`);
        await until("the other hub's page", () => drawn(other), 30000);
        await cdp(`127.0.0.1:${other}`, "window.__stay = 7");
        await ask(500, "s/pier");
        await until("the first hub again, at its chat", async () => (await windowPage()).endsWith(":" + port + "/#/s/pier"));
        sh("touch files/e2e-nothing-kept");
        await until("the field", () => cdp(`127.0.0.1:${port}`, "!!document.getElementById('msg')"));
        await cdp(`127.0.0.1:${port}`, `(() => { const t = document.getElementById('msg'); t.focus(); t.select(); document.execCommand('insertText', false, '${typed}'); return 1; })()`);
        await sleep(1500);
        await reloaded(port, "hold-stream");
        await waiting(port);
        // a window the page opened and gave no address yet ("Sign in to Claude" does) lives in its process too
        await cdp(`127.0.0.1:${port}`, "(window.open('', '_blank'), 1)", 15000, true);
        adb("logcat", "-c");
        adb("shell", "log", "-t", "HubWindow", "e2e: hangs");
        await hang(port);
        fs.rmSync(mark("hold-stream"), { force: true });
        const now = await opensAt("#/s/pier");   // nobody pressed anything
        await until("its state", () => drawn(now), 30000);
        console.log(`HUBE2E hung: seen in ${between(/e2e: hangs/, /process hangs/).toFixed(1)} s, a new load in ${between(/e2e: hangs/, /a wait starts/).toFixed(1)} s, the hub there in ${between(/e2e: hangs/, /state \(ok\)/).toFixed(1)} s`);
        assert.ok(between(/e2e: hangs/, /a wait starts/) < 9, "in seconds");
        assert.equal(await until("the field", () => cdp(`127.0.0.1:${now}`, "document.getElementById('msg')?.value")), typed);
        assert.equal(await cdp("localhost", "window.__stay"), 7, "the list of hubs was not loaded anew");
        assert.equal(await cdp(`127.0.0.1:${other}`, "window.__stay"), 7, "the other hub's page was not loaded anew");
        await cdp(`127.0.0.1:${now}`, `(() => { const t = document.getElementById('msg'); t.select(); document.execCommand('delete'); return 1; })()`);
      } finally {
        await left();
        await cdp("localhost", `Capacitor.Plugins.HubView.close({ id: "other", drop: true }).then(() => 1)`).catch(() => {});
        adb("reverse", "--remove", `tcp:${other}`);
      }
    },

    /** The page opened anew hangs too: not a third try by itself — the window says so, and "Try again" opens the hub. */
    async hungTwice() {
      try {
        const port = await shownPage();
        await reloaded(port, "hold-stream");
        await waiting(port);
        await ask(0, "s/maps-41");
        adb("logcat", "-c");
        adb("shell", "log", "-t", "HubWindow", "e2e: hangs");
        const t0 = Date.now();
        await hang(port);
        await until("the hub opens anew", () => /process hangs: the hub opens anew[^]*a wait starts/.test(log()), 20000);
        const second = await until("the second page", async () => (await targets()).find((x) => x.url.endsWith("#/s/maps-41"))?.url.split(":")[2].replace(/\D.*$/, ""), 20000);
        await waiting(second);
        await hang(second);
        const [x] = await says("stopped answering, with Try again", HUNG, t0, 40000);
        console.log(`HUBE2E hung twice: said ${between(/e2e: hangs/, /process hangs: said/).toFixed(1)} s after the first`);
        shot("hung-twice");
        assert.match(x, AGAIN);
        await sleep(6000);
        assert.match(screen(), AGAIN, "no third try by itself");
        fs.rmSync(mark("hold-stream"), { force: true });
        tapText(x, "Try again");
        const now = await opensAt("#/s/maps-41");
        await until("its state", () => drawn(now), 30000);
      } finally {
        await left();
      }
    },
  };

  test("two pushes tapped while the page reloads: the last one's chat opens", { skip, timeout: 180000 },
    () => nothingKept(steps.twoAsked));
  test("a push tapped, the reloaded page's state held: Try again beside the loading opens its chat", { skip, timeout: 180000 },
    () => nothingKept(steps.askedThenPressed));
  test("a hub that starts for 18 s: waited for, loaded once", { skip, timeout: 180000 }, () => nothingKept(steps.slowButAlive));
  test("left for the list while the reloaded page waits for its state: the hidden window lives on", { skip, timeout: 240000 },
    () => nothingKept(steps.leftWaiting));
  test("the reloaded page's process hangs: the hub opens anew by itself, at its chat, the draft kept",
    { skip, timeout: 240000 }, () => nothingKept(steps.hung));
  test("the page opened anew hangs too: the window says so, with Try again", { skip, timeout: 240000 }, () => nothingKept(steps.hungTwice));
  endsTests({ skip, nothingKept, core, cdp, until, screen, adb, stand, targets, tell, ask, mark, shownPage, opensAt, drawn, left, route, pairLink });
}
