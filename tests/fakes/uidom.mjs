// A small DOM for the tests of hub.ui in Node (modules/web/static/ui/**/*.test.mjs): elements with classes, attributes,
// children and listeners, and `html(node)`, their markup as a string to compare with. Import it before the component: the
// page's modules read the strings (/i18n.json) and `document` as they load.
class Node {
  constructor(tag) { this.tag = tag; this.kids = []; this.attrs = {}; this.on = {}; this.dataset = {}; this.disabled = false; }
  get className() { return this.attrs.class || ""; }
  set className(v) { this.attrs.class = v; }
  get classList() { return { add: (c) => { this.className = `${this.className} ${c}`.trim(); }, contains: (c) => this.className.split(" ").includes(c) }; }
  set textContent(v) { this.kids = [String(v)]; }
  set title(v) { this.attrs.title = v; }
  set type(v) { this.attrs.type = v; }
  setAttribute(k, v) { this.attrs[k] = String(v); }
  append(...kids) { this.kids.push(...kids); }
  addEventListener(type, fn) { (this.on[type] ||= []).push(fn); }
  click() { return this.disabled ? [] : (this.on.click || []).map((fn) => fn({ type: "click" })); }
}

export const html = (n) => (typeof n === "string" ? n : `<${n.tag}${Object.entries(n.attrs).map(([k, v]) => ` ${k}="${v}"`).join("")}`
  + `${n.disabled ? " disabled" : ""}>${n.kids.map(html).join("")}</${n.tag}>`);

/** What the code said in the console while `run` was working. */
export function warnings(run) {
  const said = [], was = console.warn;
  console.warn = (...a) => said.push(a.join(" "));
  try { run(); } finally { console.warn = was; }
  return said;
}

globalThis.document = { createElement: (tag) => new Node(tag), createElementNS: (_, tag) => new Node(tag), getElementById: () => null };
globalThis.addEventListener ||= () => {};
globalThis.fetch = async () => ({ ok: true, json: async () => ({ lang: "en", dir: "ltr", messages: {}, fallback: {} }) });
