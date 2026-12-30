// What a build reads of the snapshot (parts.js live): while it runs, S.snap (state.js) is seen through a reader that writes down
// each part of the snapshot taken. A patch keeps the parts it does not bring as the very same objects (stream-delta.js), so "nothing
// it read has changed" is a comparison of a few names, and a part of the snapshot nobody thought of cannot be missed.
let open = null;   // the reading in progress
export const seenThrough = (snap) => (open && snap ? open.through(snap) : snap);

// value — what fn returned; same(snap) — another run over this snapshot would read the same
export function reading(fn, now) {
  const outer = open, took = new Map(), facts = [];
  let of = null, eyes = null, all = false;
  const take = (snap, k) => { if (!took.has(k)) took.set(k, snap[k]); return snap[k]; };
  open = { facts, through: (snap) => (snap === of ? eyes : (of = snap, eyes = new Proxy(snap, {
    get: take,
    has: (o, k) => { take(o, k); return k in o; },
    ownKeys: (o) => { all = true; return Reflect.ownKeys(o); },
  }))) };
  let value;
  try { value = fn(); } finally { open = outer; }
  if (outer) { for (const k of took.keys()) outer.through(now())[k]; outer.facts.push(...facts); }   // a part inside a part: the outer one reads it too
  return { value, same: (snap) => !all && !!snap && [...took].every(([k, v]) => snap[k] === v) && facts.every((f) => says(f.fn) === f.was) };
}
const says = (fn) => JSON.stringify(unseen(fn)) ?? "";
// inside a build: what fn reads is not the build's (a plugin's own drawing: it is given the snapshot itself)
export function unseen(fn) {
  const outer = open;
  open = null;
  try { return fn(); } finally { open = outer; }
}
// inside a build: of what fn reads only its answer counts. For a part of the snapshot that changes with every event (the
// sessions) and is asked for one thing
export function fact(fn) {
  const v = unseen(fn);
  open?.facts.push({ fn, was: JSON.stringify(v) ?? "" });
  return v;
}
