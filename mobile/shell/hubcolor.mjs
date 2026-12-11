// A hub's colour: the same hub is the same colour on every screen that names it (the list of hubs, the strip and the
// menu of hubs over a hub's page, the page's own switcher) and on iOS as on Android. It comes from the hub's id (its
// route, or the address of a hub added by address), with nothing to set: the same id, the same colour, always.
// Ten mid-tones that hold 3:1 against the light and the dark surfaces of the app and with the white mark on them
// (mobile/tools/hubcolors.mjs checks it, node --test runs that check); two hubs in ten share a colour — the name
// stays beside it, the colour is a second way to tell them apart, not the only one.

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
export function hubColor(id) {
  let h = 0x811c9dc5;
  for (const b of new TextEncoder().encode(String(id ?? ""))) h = Math.imul(h ^ b, 0x01000193) >>> 0;
  return PALETTE[h % PALETTE.length];
}
