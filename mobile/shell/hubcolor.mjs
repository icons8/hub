// A hub's colour: the same hub is the same colour on every screen that names it (the list of hubs, the strip and the
// menu of hubs over a hub's page, the page's own switcher) of this phone, on iOS as on Android (the shell hands the colour over). Nothing to set. The phone
// gives the colours out: a hub's own first choice comes from its id (hubColor: the same id, the same colour, so with one
// hub it is always the same), and a hub whose colour another hub holds takes the next free one of the palette round
// from there, so no two hubs of a phone look alike while there are colours left (ten; more hubs — the least used
// colour again). What was given is kept (COLORS, a key of its own: an older build that rewrites the list of hubs does not
// touch it); a hub removed gives its colour back, the others keep theirs. Ten mid-tones that hold 3:1 against the
// light and the dark surfaces of the app and with the white mark on them (mobile/tools/hubcolors.mjs checks it, node
// --test runs that check). Two phones of one person may colour a hub differently; each is the same everywhere on itself.

export const PALETTE = [
  "#3b6fe0",   // blue
  "#0a8a78",   // teal
  "#2f9e44",   // green
  "#8a8f0a",   // olive
  "#c76a00",   // amber
  "#d03a3a",   // red
  "#d0489c",   // magenta
  "#8a4fd6",   // violet
  "#6b7686",   // slate
  "#1a85c4",   // sky
];

// FNV-1a over the id's UTF-8 bytes: the same number in every JavaScript engine, no library
function start(id) {
  let h = 0x811c9dc5;
  for (const b of new TextEncoder().encode(String(id ?? ""))) h = Math.imul(h ^ b, 0x01000193) >>> 0;
  return h % PALETTE.length;
}

// a hub's own first choice, with no other hub considered
export const hubColor = (id) => PALETTE[start(id)];

export const COLORS = "hubs.colors.v1";

// The colours of these hubs (ids, in the list's order), given what was kept ({id: colour}): a kept colour of the palette
// stays; the rest, in order, take the first colour nobody holds, round from their own first choice, else the least used one.
// Entries of hubs not in the list are dropped (their colours are free again).
export function assign(kept, ids) {
  const out = Object.create(null), used = PALETTE.map(() => 0);   // no inherited names: an id "constructor" is an id
  const list = [...new Set(ids)];
  for (const id of list) {
    const i = kept && typeof kept === "object" && Object.hasOwn(kept, id) ? PALETTE.indexOf(kept[id]) : -1;
    // a kept colour stays, unless an earlier hub holds it already and another colour is free (a store edited by hand)
    if (i >= 0 && (used[i] === 0 || !used.includes(0))) { out[id] = PALETTE[i]; used[i]++; }
  }
  for (const id of list) {
    if (id in out) continue;
    let best = -1;
    for (let k = 0; k < PALETTE.length; k++) {
      const i = (start(id) + k) % PALETTE.length;
      if (best < 0 || used[i] < used[best]) best = i;   // the first of the least used, going round from the first choice
    }
    out[id] = PALETTE[best];
    used[best]++;
  }
  return { ...out };
}

// the colours of the phone's hubs, kept when they changed (a hub added or removed, a list from before the colours); a
// storage that fails still gives colours — they are only not kept
export function hubColors(storage, ids) {
  let kept = null;
  try {
    const v = JSON.parse(storage.getItem(COLORS) || "{}");
    kept = v && typeof v === "object" && !Array.isArray(v) ? v : null;
  } catch { /* none kept */ }
  const now = assign(kept, ids);
  const a = Object.entries(now).sort(), b = Object.entries(kept || {}).sort();
  // no hubs read (a list that failed to read gives none as a list with none does): nothing is dropped from the kept ones
  if (ids.length && JSON.stringify(a) !== JSON.stringify(b)) {
    try {
      storage.setItem(COLORS, JSON.stringify(now));
    } catch { /* not kept: given again next time */ }
  }
  return now;
}
