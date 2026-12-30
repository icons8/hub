// Rows between the core and a session that are no words for the owner (core/asiderows.py, the field `aside`): the core's
// order to greet a new owner, a handover of work before sleep. No view of the feed draws them. In "Brief" a message of
// that kind leaves its place, {kind: "cut"}: what comes after it is another turn, or its "—" would take away the reply
// above. A message that did not arrive is shown as any other.
import { msgState } from "./state.js";

export const isAside = (it) => !!it.aside && msgState(it) !== "failed";
export function withoutAsides(list, compact) {
  if (!list.some(isAside)) return list;
  const cut = (x) => (compact && x.kind === "in" ? [{ kind: "cut", seq: x.seq, ts: x.ts }] : []);
  return list.flatMap((x) => (isAside(x) ? cut(x) : [x]));
}
