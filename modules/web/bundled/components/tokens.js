// The custom properties of the page's own theme for one scheme, read from its stylesheets: every rule that sets variables on
// the root counts, in document order, and a rule of the dark variant only for the dark frame. A frame that carries them is a
// small page of its own, so the derived colours (a mix of the background and the text) are worked out inside it, not inherited.

// the selectors of a list: split at the commas that stand outside brackets, parentheses and strings, so
// `.a:where(:not(.b, .c)), .d` is two selectors and `:is(.b, .c)` stays whole
export function selectors(text) {
  const out = [];
  let depth = 0, quote = "", from = 0;
  for (let i = 0; i < text.length; i++) {
    const ch = text[i];
    if (quote) { if (ch === "\\") i++; else if (ch === quote) quote = ""; continue; }
    if (ch === "\\") i++;
    else if (ch === '"' || ch === "'") quote = ch;
    else if (ch === "(" || ch === "[") depth++;
    else if (ch === ")" || ch === "]") depth--;
    else if (ch === "," && depth === 0) { out.push(text.slice(from, i)); from = i + 1; }
  }
  out.push(text.slice(from));
  return out.map((s) => s.trim()).filter(Boolean);
}

// the rules whose condition holds on this page now: a media query that matches, a feature the browser supports
const holds = (rule) => {
  if (rule.media && !matchMedia(rule.media.mediaText).matches) return false;
  if (rule instanceof CSSSupportsRule) return CSS.supports(rule.conditionText);
  return true;
};

export function tokens(dark, root = document.documentElement, sheets = document.styleSheets) {
  const out = [];
  // a selector this browser does not parse matches nothing: one bad selector must not drop the rest of the sheet
  const hit = (sel) => {
    const plain = sel.replace(/\.th-clean-dark/g, "");
    try { return (dark || plain === sel) && root.matches(plain); } catch { return false; }
  };
  const walk = (rules) => {
    for (const r of rules) {
      if (!holds(r)) continue;
      if (r.selectorText) {
        if (!selectors(r.selectorText).some(hit)) continue;
        for (const name of r.style) if (name.startsWith("--")) out.push([name, r.style.getPropertyValue(name)]);
      } else if (r.cssRules) walk(r.cssRules);
    }
  };
  for (const sheet of sheets) { try { walk(sheet.cssRules); } catch { /* a sheet from another address */ } }
  return out;
}
