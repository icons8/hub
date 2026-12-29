// A card of a new hub that has just come into the feed (js/main.js): its top goes under the header, so that on a phone the
// question, the options and "Answer" are seen at once. Once per card, and not under a person who has scrolled away.
import { S } from "./state.js";

const met = new WeakSet();
export function cardCame(s, f, away) {
  const c = S.snap.first_run && s.kind === "hub" && f?.querySelector(":scope > .feed-inner > .ask-card.by-number:not(.frozen, .sent)");
  if (!c || met.has(c)) return false;
  met.add(c);
  if (away) return false;
  f.__row = null;   // the row the feed was held by: it would take the place back at the next change of the height
  return true;
}
