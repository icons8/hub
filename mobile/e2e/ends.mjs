// Steps of the device test (android.e2e.mjs): the process of a page of the app ends — the system takes it for memory, or it
// crashes. The WebView of every page that lived in it must answer for that, or the system ends the whole app: the hub's
// page, its Files over it, the list of hubs. The app lives on, the hub opens anew at its chat.
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { test } from "node:test";

const PKG = "com.icons8.hub.mobile";
const SHEET = /content-desc="Back to the hub"/;   // Files' layer over the page

export function endsTests({ skip, nothingKept, core, cdp, until, screen, adb, stand, targets, tell, ask, mark, shownPage, opensAt, drawn, left, route, pairLink }) {
  const pid = () => adb("shell", "pidof", PKG).trim();
  const py = (code, ...args) => execFileSync("python3", ["-c", `import sys; sys.path.insert(0, sys.argv[1])\n${code}`, core, ...args], { cwd: core, encoding: "utf8" }).trim();

  async function atPier() {
    execFileSync("python3", [path.join(core, "mobile", "test", "perf_seed.py"), path.join(stand().tmp, "state"), "--feed", "pier", "--turns", "5"], { cwd: core });
    const port = await shownPage();
    await ask(500, "s/pier");
    await opensAt("#/s/pier");
    return port;
  }

  // the page at `match` crashes; the app is the same one after it, and the hub is there at its chat
  async function ends(match) {
    const was = pid();
    const seen = new Set((await targets()).map((x) => x.id));
    await tell(match, "Page.crash");
    await until("the hub opens anew at its chat", async () => (await targets()).some((x) => x.url.endsWith("#/s/pier") && !seen.has(x.id)), 40000)
      .catch((e) => { throw new Error(`${e.message}; the app was ${was}, now ${(() => { try { return pid(); } catch { return "gone"; } })()}`); });
    await until("its state", async () => drawn(await opensAt("#/s/pier")), 40000);
    assert.equal(pid(), was, "the same app");
    assert.doesNotMatch(screen(), SHEET, "no layer of Files left");
  }

  const files = async (port) => {
    await cdp(`127.0.0.1:${port}`, "(setTimeout(() => { location.href = window.__hubFilesOrigin + '/'; }, 0), 1)", 15000, true);
    await until("Files over the page", () => SHEET.test(screen()), 20000);
    const origin = await cdp(`127.0.0.1:${port}`, "window.__hubFilesOrigin");
    await until("Files' page", async () => (await targets()).some((x) => x.url.startsWith(origin)));
    return origin.replace("http://", "");
  };

  const steps = {
    /** With Files over the page, then with Files closed (their WebView stays for the next time). */
    async filesOpen() {
      try { await ends(await files(await atPier())); } finally { await left(); }
    },
    async filesClosed() {
      try {
        const port = await atPier();
        await files(port);
        for (let i = 0; i < 4 && SHEET.test(screen()); i++) adb("shell", "input", "keyevent", "KEYCODE_BACK");
        await until("the layer gone", () => !SHEET.test(screen()), 10000);
        await ends(`127.0.0.1:${port}`);
      } finally {
        await left();
      }
    },

    /** The list of hubs under the window: made anew, the hub opens by itself. */
    async shell() {
      try {
        await atPier();
        await new Promise((r) => setTimeout(r, 3000));   // the page's writes: where it was read
        await ends("localhost");
        assert.ok(await cdp("localhost", "document.querySelector('h1')?.textContent"), "the list is there");
      } finally {
        await left();
      }
    },

    /** The same with the app started by a link to another chat and left for the home screen: nothing opens while nobody is
     *  there, and on the return the hub is at the chat it was left at, not at the link's. */
    async shellAway() {
      const link = (to) => adb("shell", "am", "start", "-a", "android.intent.action.VIEW", "-c", "android.intent.category.BROWSABLE", "-d", `'icons8-hub://open?hub=${route}&to=${to}'`);
      const lists = async () => (await targets()).filter((x) => x.url.includes("localhost")).map((x) => x.id);
      // the list's process ends with the app in the background: nothing is made anew until `back` brings the app to the front
      const away = async (was, back, place) => {
        const dead = await lists();
        adb("shell", "input", "keyevent", "KEYCODE_HOME");
        await new Promise((r) => setTimeout(r, 2000));
        await tell("localhost", "Page.crash");
        await new Promise((r) => setTimeout(r, 5000));
        assert.equal(pid(), was, "the same app");
        assert.ok((await lists()).every((x) => dead.includes(x)), "the list is made anew only on the return");
        back();
        await until("the list made anew", async () => (await lists()).some((x) => !dead.includes(x)), 20000);
        await until("its state", async () => drawn(await opensAt(place)), 40000);
        assert.equal(pid(), was, "the same app");
      };
      try {
        await atPier();
        await new Promise((r) => setTimeout(r, 6000));   // what the pages write reaches the disk
        adb("shell", "am", "force-stop", PKG);
        link("s/maps-81");
        const was = await until("the app's process", pid);
        try { adb("forward", "--remove", `tcp:${stand().devtools}`); } catch { /* none */ }
        adb("forward", `tcp:${stand().devtools}`, `localabstract:webview_devtools_remote_${was}`);
        await opensAt("#/s/maps-81");
        await ask(500, "s/pier");
        await opensAt("#/s/pier");
        await new Promise((r) => setTimeout(r, 3000));
        await away(was, () => adb("shell", "monkey", "-p", PKG, "-c", "android.intent.category.LAUNCHER", "1"), "#/s/pier");
        await new Promise((r) => setTimeout(r, 31000));   // twice in half a minute the app would end (MainActivity.ANEW_EVERY)
        await away(was, () => link("s/maps-82"), "#/s/maps-82");   // a push's tap brings it to the front
      } finally {
        await left();
      }
    },

    /** A pairing link starts the app, the list's process ends before it has read the link, the app is left for the home screen:
     *  back by the app's icon, the list made anew asks about that link. */
    async linkUnread(pairLink) {
      const log = () => adb("logcat", "-d", "-s", "HubWindow:I");
      try {
        for (let i = 1; ; i++) {   // the end must come before the list has read the link: a fast device takes a few tries
          adb("shell", "am", "force-stop", PKG);
          adb("logcat", "-c");
          adb("shell", "am", "start", "-a", "android.intent.action.VIEW", "-c", "android.intent.category.BROWSABLE", "-d",   // a new code: one seen before is not asked about
            `'${pairLink(Buffer.from(crypto.getRandomValues(new Uint8Array(16))).toString("base64url"))}'`);
          const was = await until("the app's process", pid);
          try { adb("forward", "--remove", `tcp:${stand().devtools}`); } catch { /* none */ }
          adb("forward", `tcp:${stand().devtools}`, `localabstract:webview_devtools_remote_${was}`);
          const t0 = Date.now();
          let there = false;
          while (!there && Date.now() - t0 < 20000) there = await tell("localhost", "Page.crash").then(() => true, () => false);
          adb("shell", "input", "keyevent", "KEYCODE_HOME");
          await until("the list's process gone", () => /the shell's process gone/.test(log()));
          await new Promise((r) => setTimeout(r, 2000));
          if (/link still to be read/.test(log())) break;
          assert.ok(i < 6, "the list had read the link each time");
        }
        adb("shell", "monkey", "-p", PKG, "-c", "android.intent.category.LAUNCHER", "1");
        await until("the question of the link", () => /Pair this phone with the hub/.test(screen()), 30000)
          .catch((e) => { throw new Error(`${e.message}: ${log().split("\n").slice(-6).join(" | ")}; ${screen().match(/ (?:text|content-desc)="[^"]+"/g)?.join("")}`); });
      } finally {
        adb("shell", "input", "keyevent", "KEYCODE_BACK");
        await new Promise((r) => setTimeout(r, 1000));
      }
    },

    /** A push tapped after the page began to reload itself, its new document not there yet: the new one goes to that chat. */
    async askedBeforeTheDocument() {
      try {
        const port = await atPier();
        await cdp(`127.0.0.1:${port}`, "(window.__was = 1, 1)");
        fs.writeFileSync(mark("hold-page"), "");
        await tell(port, "Page.reload", { ignoreCache: true });
        await ask(0, "s/maps-71");
        await until("the page of before went to it", async () => (await targets()).some((x) => x.url.endsWith(`127.0.0.1:${port}/#/s/maps-71`)), 5000);
        fs.rmSync(mark("hold-page"), { force: true });
        await until("the new document", () => cdp(`127.0.0.1:${port}`, "window.__was !== 1", 3000), 30000);
        await until("its list", () => drawn(port), 30000);
        await opensAt("#/s/maps-71");
      } finally {
        await left();
      }
    },

    /** A file whose name is not ASCII keeps it in the phone's Downloads. */
    async download() {
      const name = `${String.fromCharCode(963, 967, 941, 948, 953, 959)} ${Date.now()}.txt`;
      const saved = () => adb("shell", "content", "query", "--uri", "content://media/external/downloads", "--projection", "_display_name");
      try {
        const port = await atPier();
        const root = py("import os\nfrom core import langdata\nd = os.path.join(sys.argv[2], 'state', 'proof'); os.makedirs(d, exist_ok=True)\n"
          + "open(os.path.join(d, sys.argv[3]), 'w').write('a file to download')\nprint(langdata.legacy('proof_root'))", stand().tmp, name);
        const at = `/raw?root=${encodeURIComponent(root)}&path=${encodeURIComponent(name)}&download=1`;
        await cdp(`127.0.0.1:${port}`, `(setTimeout(() => { location.href = window.__hubFilesOrigin + ${JSON.stringify(at)}; }, 0), 1)`, 15000, true);
        await until("the file among the downloads by its name", () => saved().includes(`_display_name=${name}`), 20000)
          .catch((e) => { throw new Error(`${e.message}: ${saved().slice(-200)}`); });
      } finally {
        await left();
      }
    },
  };

  const add = (name, step, run = (s) => s()) => test(name, { skip, timeout: 180000 }, () => run(step));
  add("the page's process ends with Files over it: the app lives on, the hub opens at its chat", steps.filesOpen);
  add("the page's process ends after Files were open: the same", steps.filesClosed);
  add("the process of the list of hubs ends: the app lives on, the hub opens at its chat", steps.shell);
  add("the same in the background, the app started by a link: made anew on the return, at the chat it was left at", steps.shellAway);
  add("the list's process ends before it has read a pairing link: back by the icon, it asks", () => steps.linkUnread(pairLink));
  add("a push tapped before the reloaded page's document came: its chat opens", steps.askedBeforeTheDocument, nothingKept);
  add("a file whose name is not ASCII is downloaded by its name", steps.download);
}
