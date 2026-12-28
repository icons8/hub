// The server appends this script to every html report it serves under /render (server.py RENDER_LINKS).
// A link of a report opens in a new tab, not inside the "Files" window; anchors #... and javascript: stay in place.
(() => {
  // the browser does not open file: from an http page: a file or folder of the hub's machine goes to /open of this same
  // server. Only file:///<path>; a network address is left as it is
  const local = (h) => {
    const m = /^file:\/\/\/([^\/\\?#][^?#]*)/i.exec(h);
    if (!m) return null;
    // a broken %-sequence stays as written ("100% done.html")
    let p = m[1].replace(/(%[0-9a-f]{2})+/gi, (s) => { try { return decodeURIComponent(s); } catch { return s; } });
    if (!/^[a-z]:/i.test(p)) p = "/" + p;   // a POSIX path; a drive letter goes as it is
    return /^[\/\\]{2}|^\/\?\?|[\x00-\x1f]/.test(p) ? null : p;
  };
  const link = (e) => {
    const a = e.target.closest && e.target.closest("a[href]");
    const h = a && a.getAttribute("href").trim();
    if (!h || /^(#|javascript:)/i.test(h)) return;
    a.setAttribute("target", "_blank");   // not a.target: a link of an inline svg has it read-only
    a.setAttribute("rel", "noopener");
    const path = local(h);   // from the page's own address, not from a <base> of the report
    if (path) a.setAttribute("href", new URL("/open?path=" + encodeURIComponent(path), location.href).href);
  };
  addEventListener("click", link, true);
  addEventListener("auxclick", link, true);   // the middle button
})();
