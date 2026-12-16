#!/usr/bin/env python3
"""The app's shell as it is on an Apple Silicon Mac (an iPhone app there: no camera), in headless Chrome at the sizes of
a Mac's window — the screens a person sees before a hub is paired, and the three ways the hub's code gets in (a picture
dropped, a picture pasted, the Paste button), each ending in the same words the scanner's string gets.

    python3 mobile/e2e/mac_shell.py [--shots DIR]     # from the core's root; PASS/FAIL per step, exit 0 when all pass

HubPair is a stub of the plugin (what the app's own `environment`, `decode` and `paste` return is the stub's to say: the
reading of the picture itself is HubKit's QRImageTests); the page is the shell's real files. Nothing of the machine
changes: its own Chrome profile and ports, gone with the run."""
import functools
import http.server
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
MOBILE = os.path.dirname(HERE)
CORE = os.path.dirname(MOBILE)
CDP = os.path.join(CORE, "tests", "e2e", "cdp.mjs")
sys.path.insert(0, CORE)
from modules.testchrome import chrome as testchrome  # noqa: E402


def node():
    """A Node 22+ for cdp.mjs (global WebSocket): PATH or the usual places; none: the reason and out."""
    path, why = testchrome.node()
    if not path:
        raise SystemExit(why)
    return path
LINK = ("https://connect.example.test/pair#v=1&s=s1.example.test&r=abcdefghijklmnopqrstuvwxyz&k=" + "A" * 43
        + "&t=" + "b" * 22 + "&n=Maps%20hub")
LEGACY = ("icons8-hub://pair?v=1&s=s1.example.test&r=abcdefghijklmnopqrstuvwxyz&k=" + "A" * 43 + "&t=" + "b" * 22)
STUB = ("window.Capacitor={Plugins:{HubPair:{environment:async()=>({mac:true}),forget:async()=>{},openSettings:async()=>{},"
        "decode:async(o)=>{window.__decoded=(o.image||'').length;return{codes:window.__codes||[]}},"
        "paste:async()=>{window.__pasted=(window.__pasted||0)+1;if(window.__nopic)throw{code:'no_picture'};"
        "return{codes:window.__codes||[]}}}}};")
ANDROID = "Object.defineProperty(navigator,'userAgent',{get:()=>'Mozilla/5.0 (Linux; Android 15) AppleWebKit/537.36 Chrome/130 Mobile Safari/537.36'});"
# hubs of a phone with many (made-up names); each id's colour is shell/hubcolor.mjs's (test/hubcolor.test.mjs holds the values)
MANY = [("abcdefghijklmnopqrstuvwxyz", "Maps hub", "rgb(208, 72, 156)"), ("bcdefghijklmnopqrstuvwxyz2", "Docs hub", "rgb(208, 58, 58)"),
        ("cdefghijklmnopqrstuvwxyz23", "Design team", "rgb(107, 118, 134)"), ("defghijklmnopqrstuvwxyz234", "Home lab", "rgb(138, 79, 214)"),
        ("efghijklmnopqrstuvwxyz2345", "Support desk", "rgb(26, 133, 196)")]   # its first choice is Maps hub's magenta: it takes the next free one, sky
SIZES = [(1000, 800), (1440, 900), (600, 800)]   # a default window, a big one, a narrow one
HUBS = [{"id": "abcdefghijklmnopqrstuvwxyz", "name": "Maps hub", "channel": {"s": "s1.example.test", "k": "A" * 43}},
        {"id": "bcdefghijklmnopqrstuvwxyz2", "name": "Docs hub", "channel": {"s": "s1.example.test", "k": "A" * 43}}]


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


class Stand:
    def __init__(self, shots):
        self.shots, self.failed, self.procs = shots, 0, []
        self.tmp = tempfile.mkdtemp(prefix="hub-mac-shell-")
        self.port, self.cdp = free_port(), free_port()

    def up(self):
        subprocess.run([node(), os.path.join(MOBILE, "tools", "i18n.mjs")], check=True, capture_output=True)
        class Quiet(http.server.SimpleHTTPRequestHandler):
            def log_message(self, *a):
                pass

        # HUB_SHELL_DIR: another copy of the shell's files (a snapshot "before" of a change)
        handler = functools.partial(Quiet, directory=os.environ.get("HUB_SHELL_DIR") or os.path.join(MOBILE, "shell"))
        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", self.port), handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        chrome = os.environ.get("HUB_TEST_CHROME") or shutil.which("google-chrome") or shutil.which("chromium")
        if not chrome:
            sys.exit("no Chrome (HUB_TEST_CHROME)")
        self.procs.append(subprocess.Popen(
            [chrome, "--headless=new", "--no-sandbox", "--disable-gpu", f"--remote-debugging-port={self.cdp}",
             f"--user-data-dir={os.path.join(self.tmp, 'profile')}", "--window-size=1000,800", "about:blank"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        for _ in range(100):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{self.cdp}/json/version", timeout=1)
                return
            except OSError:
                time.sleep(0.2)
        sys.exit("Chrome did not open its port")

    def down(self):
        self.httpd.shutdown()
        for p in self.procs:
            p.terminate()
        for p in self.procs:
            p.wait(timeout=10)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def steps(self, steps):
        r = subprocess.run([node(), CDP, str(self.cdp), json.dumps(steps)], capture_output=True, text=True, timeout=120)
        if r.returncode:
            raise RuntimeError(r.stdout[-600:] + r.stderr[-300:])
        return json.loads(r.stdout)

    def open(self, hubs=(), size=(1000, 800), scheme="light", codes=None):
        url = f"http://127.0.0.1:{self.port}/index.html"
        out = self.steps([{"go": "about:blank"}, {"local": {"hubs.v1": json.dumps(list(hubs))}},
                          {"size": list(size), "scheme": scheme}, {"go": url, "init": STUB}, {"sleep": 600},
                          *([{"eval": "window.__codes=%s;1" % json.dumps(codes)}] if codes is not None else [])])
        return out

    def text(self):
        return self.steps([{"eval": "document.body.innerText"}])[0]["eval"]   # a dialog is the body's, not the list's

    def check(self, name, ok, detail=""):
        print(("PASS " if ok else "FAIL ") + name + ("" if ok else f" — {detail}"), flush=True)
        self.failed += 0 if ok else 1

    def shot(self, name):
        if self.shots:
            self.steps([{"shot": os.path.join(self.shots, name + ".png")}])


def main():
    shots = sys.argv[sys.argv.index("--shots") + 1] if "--shots" in sys.argv else ""
    if shots:
        os.makedirs(shots, exist_ok=True)
    s = Stand(shots)
    s.up()
    try:
        import pathlib
        icon = str(pathlib.Path(MOBILE, "shell", "icon.png"))   # any picture: the stub says what is in it
        for size in SIZES:
            for scheme in ("light", "dark"):
                for hubs, what in (([], "empty"), (HUBS, "list")):
                    s.open(hubs, size, scheme)
                    t = s.text()
                    s.check(f"{what} {size[0]}x{size[1]} {scheme}: the zone, no scan button",
                            "Paste or drop" in t and "Scan the hub's code" not in t, t[:120])
                    over = s.steps([{"eval": "document.documentElement.scrollWidth > document.documentElement.clientWidth"}])
                    s.check(f"{what} {size[0]}x{size[1]} {scheme}: nothing sideways", over[0]["eval"] is False)
                    s.shot(f"{what}-{scheme}-{size[0]}x{size[1]}")
        # a phone with many hubs: each its own colour in the list, the same every time, in both themes and both looks
        hubs = [{"id": i, "name": n, "channel": {"s": "s1.example.test", "k": "A" * 43}} for i, n, _ in MANY]
        tile = ("JSON.stringify([...document.querySelectorAll('.hubrow')].map((r) => { const t = r.querySelector('.hubicon');"
                " return [r.querySelector('.hub').textContent, t && t.tagName, t && getComputedStyle(t).backgroundColor,"
                " t && Math.round(t.getBoundingClientRect().width), !!r.querySelector('img')]; }))")
        for look, init in (("ios", ""), ("android", ANDROID)):
            for scheme in ("light", "dark"):
                for count in (3, 5):
                    # one call: a shot of its own keeps the window and the theme of the steps before it only inside it
                    s.steps([{"go": "about:blank"}, {"local": {"hubs.v1": json.dumps(hubs[:count])}},
                             {"size": [390, 844], "scheme": scheme},
                             {"go": f"http://127.0.0.1:{s.port}/index.html", "init": STUB + init}, {"sleep": 600},
                             *([{"shot": os.path.join(s.shots, f"hubs{count}-{look}-{scheme}-390.png"), "clip": [0, 0, 390, 100 + (80 if look == "android" else 52) * count + 12]}]
                               if s.shots else [])])
                    got = json.loads(s.steps([{"eval": tile}])[0]["eval"])
                    want = [[n, "SPAN", c, 40 if look == "android" else 32, False] for _, n, c in MANY[:count]]
                    s.check(f"{count} hubs {look} {scheme}: each its own colour, a tile with no picture", got == want, got)
                    s.check(f"{count} hubs {look} {scheme}: nothing sideways",
                            s.steps([{"eval": "document.documentElement.scrollWidth <= document.documentElement.clientWidth"}])[0]["eval"] is True)
        # the colours are kept; a hub removed (here: the list rewritten without it, as an older build would) changes none
        # of the others', and the key of its own holds only the hubs that are left
        def tiles(shown):
            s.steps([{"go": "about:blank"}, {"local": {"hubs.v1": json.dumps(shown)}}, {"size": [390, 844], "scheme": "light"},
                     {"go": f"http://127.0.0.1:{s.port}/index.html", "init": STUB}, {"sleep": 600}])
            return json.loads(s.steps([{"eval": tile}])[0]["eval"])
        tiles(hubs)
        kept = json.loads(s.steps([{"eval": "localStorage.getItem('hubs.colors.v1')"}])[0]["eval"])
        s.check("the colours are kept, one per hub", len(kept) == 5 and len(set(kept.values())) == 5, kept)
        left = [h for h in hubs if h["name"] != "Docs hub"]
        got = tiles(left)
        s.check("a hub removed: the others keep their colours", [r[2] for r in got] == [c for _, n, c in MANY if n != "Docs hub"], got)
        kept = json.loads(s.steps([{"eval": "localStorage.getItem('hubs.colors.v1')"}])[0]["eval"])
        s.check("a hub removed: its colour is dropped from the kept ones", len(kept) == 4, kept)
        got = tiles(hubs)
        s.check("the hub paired again takes its old colour", [r[2] for r in got] == [c for _, _, c in MANY], got)
        s.open()
        s.check("no hub yet: the zone says ⌘V, no camera", "⌘V" in s.text() and "phone's camera" not in s.text())
        for name, codes, want in (
            ("a hub's code dropped", [LINK], "Pair this phone with the hub “Maps hub”?"),
            ("another code dropped", ["https://example.test/menu"], "This is not a hub's pairing code"),
            ("a picture without a code dropped", [], "No QR code found"),
            # the old scheme pairs only off the camera's live view, not off a picture from anywhere
            ("an old-scheme code dropped", [LEGACY], "This is not a hub's pairing code"),
        ):
            s.open(codes=codes)
            s.steps([{"dropfiles": [icon], "on": "#drop"}, {"sleep": 600}])
            t = s.text()
            s.check(name, want in t, t[:160])
            s.check(name + ": the picture reached the app", s.steps([{"eval": "window.__decoded > 0"}])[0]["eval"] is True)
            s.shot("drop-" + name.replace(" ", "-"))
        paste = ("(()=>{const d=new DataTransfer();d.items.add(new File([new Uint8Array([137,80,78,71])],'s.png',"
                 "{type:'image/png'}));const e=new ClipboardEvent('paste',{clipboardData:d,bubbles:true,cancelable:true});"
                 "document.dispatchEvent(e);return e.defaultPrevented})()")
        s.open(codes=[LINK])
        s.steps([{"eval": paste}, {"sleep": 600}])
        s.check("a pasted picture", "Pair this phone with the hub" in s.text())
        # no picture in the paste event (the system keeps it): the app asks the clipboard itself
        s.open(codes=[LINK])
        s.steps([{"eval": "(()=>{const e=new ClipboardEvent('paste',{clipboardData:new DataTransfer(),bubbles:true,"
                          "cancelable:true});document.dispatchEvent(e);return 1})()"}, {"sleep": 600}])
        s.check("⌘V with a picture the page cannot see: the clipboard is asked natively",
                s.steps([{"eval": "window.__pasted"}])[0]["eval"] == 1)
        s.open(codes=[LINK])
        s.steps([{"eval": "document.getElementById('drop-paste').click();1"}, {"sleep": 600}])
        s.check("the Paste button", "Pair this phone with the hub" in s.text())
        s.open(codes=[LINK])   # the button pressed with no picture on the clipboard says so (a click is never quiet)
        s.steps([{"eval": "window.__nopic=1;document.getElementById('drop-paste').click();1"}, {"sleep": 600}])
        s.check("the Paste button with nothing to read: refused in words", "No QR code found" in s.text())
        # ⌘V on the zone with no paste event after it (an iPhone's web view pastes only into the editable): asked natively
        key = ("document.getElementById('drop').focus();document.getElementById('drop').dispatchEvent(new KeyboardEvent("
               "'keydown',{key:'v',metaKey:true,bubbles:true}));")
        s.open(codes=[LINK])
        s.steps([{"eval": key + "1"}, {"sleep": 600}])
        s.check("⌘V with no paste event: the clipboard is asked natively",
                s.steps([{"eval": "window.__pasted||0"}])[0]["eval"] == 1 and "Pair this phone with the hub" in s.text())
        s.open(codes=[LINK])   # ... and once only when the paste event does come
        s.steps([{"eval": key + "document.dispatchEvent(new ClipboardEvent('paste',{clipboardData:new DataTransfer(),"
                          "bubbles:true,cancelable:true}));1"}, {"sleep": 600}])
        s.check("⌘V followed by its paste event: the clipboard is asked once", s.steps([{"eval": "window.__pasted||0"}])[0]["eval"] == 1)
        s.open(codes=[LINK])   # ... once too when the paste event comes after the keys were answered (nothing read: the zone stays)
        s.steps([{"eval": "window.__nopic=1;" + key + "1"}, {"sleep": 400}, {"eval": "document.dispatchEvent(new ClipboardEvent('paste',{"
                 "clipboardData:new DataTransfer(),bubbles:true,cancelable:true}));1"}, {"sleep": 600}])
        s.check("⌘V with a late paste event: the clipboard is asked once", s.steps([{"eval": "window.__pasted||0"}])[0]["eval"] == 1)
        s.open(codes=[LINK])   # a layout of other letters: the key by its place
        s.steps([{"eval": key.replace("key:'v'", "key:'" + chr(0x3c9) + "',code:'KeyV'") + "1"}, {"sleep": 600}])
        s.check("⌘V on a layout of other letters", s.steps([{"eval": "window.__pasted||0"}])[0]["eval"] == 1)
        # a clipboard of text only: the system's clipboard is asked all the same (a copied image brings a text flavour
        # too), and finding no picture there is no refusal — the text stays the page's
        s.open(codes=[LINK])
        s.steps([{"eval": "window.__nopic=1;1"}])
        r = s.steps([{"eval": "(()=>{const d=new DataTransfer();d.setData('text/plain','hello');const e=new ClipboardEvent("
                              "'paste',{clipboardData:d,bubbles:true,cancelable:true});document.dispatchEvent(e);"
                              "return [e.defaultPrevented, window.__pasted||0]})()"}, {"sleep": 300}])
        s.check("a text paste with no picture on the clipboard: no refusal", r[0]["eval"] == [False, 1] and "No QR" not in s.text(), r)
        s.open(codes=[LINK])
        s.steps([{"eval": "(()=>{const d=new DataTransfer();d.setData('text/plain','https://x.example.test/a.png');"
                          "d.setData('text/uri-list','https://x.example.test/a.png');document.dispatchEvent(new ClipboardEvent("
                          "'paste',{clipboardData:d,bubbles:true,cancelable:true}));return 1})()"}, {"sleep": 600}])
        s.check("a copied image that shows the page only its text: the clipboard's picture is read",
                "Pair this phone with the hub" in s.text())
        s.open(codes=[])   # ... and a picture that holds no code is refused in words, text flavour or not
        s.steps([{"eval": "(()=>{const d=new DataTransfer();d.setData('text/plain','a.png');document.dispatchEvent("
                          "new ClipboardEvent('paste',{clipboardData:d,bubbles:true,cancelable:true}));return 1})()"}, {"sleep": 600}])
        s.check("a picture without a code that came with a text flavour: refused", "No QR code found" in s.text())
        # a drag the page does not take must not take the window away; the address field keeps its text drags
        s.open()
        drag = ("(()=>{const d=new DataTransfer();%s;const e=new DragEvent('drop',{dataTransfer:d,bubbles:true,cancelable:true});"
                "%s.dispatchEvent(e);return e.defaultPrevented})()")
        link_drag = drag % ("d.setData('text/uri-list','https://x.example.test/a.png')", "document.body")
        file_drag = drag % ("d.items.add(new File([new Uint8Array([1])],'a.png',{type:'image/png'}))", "document.getElementById('app')")
        field_file = drag % ("d.items.add(new File([new Uint8Array([1])],'a.png',{type:'image/png'}))",
                             "(document.querySelector('.group.add .rows .face').click(),document.getElementById('addr'))")
        field_text = drag % ("d.setData('text/plain','https://h.example.test')", "document.getElementById('addr')")
        r = s.steps([{"eval": x} for x in (link_drag, field_file, field_text)])
        s.check("a link dropped on the window is taken, a file dropped on the address field too, its own text drag is not",
                [x["eval"] for x in r] == [True, True, False], r)
        s.open()   # back on the list: the zone is on the screen again
        r = s.steps([{"eval": file_drag}, {"sleep": 600}])
        s.check("a file dropped beside the zone is read, not followed", r[0]["eval"] is True and "No QR" in s.text(), r)
        # the address field takes its own paste
        s.open()
        r = s.steps([{"eval": "(()=>{document.querySelector('.group.add .rows .face').click();const i=document.getElementById('addr');"
                              "i.focus();const d=new DataTransfer();d.setData('text/plain','https://h.example.test');"
                              "const e=new ClipboardEvent('paste',{clipboardData:d,bubbles:true,cancelable:true});"
                              "i.dispatchEvent(e);return [e.defaultPrevented, window.__pasted||0]})()"}])
        s.check("text pasted into the address field is left alone", r[0]["eval"] == [False, 0], r)
    finally:
        s.down()
    print("failed:", s.failed)
    return 1 if s.failed else 0


if __name__ == "__main__":
    sys.exit(main())
