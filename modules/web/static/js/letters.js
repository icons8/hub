// The words a session gave for another hub (`bus` rows) and that hub's words (`in` rows with hubbus), put together; no page here,
// so tests/js runs it as it is. letters — the snapshot's `letters` (core/busletters.py): {row id: {state, at}} of the words
// that have not gone, did not arrive or went later than written; no entry — they went when the row says
export const letterOf = (it, letters) => letters?.[it.id] || { state: "sent" };

// the answer takes the nearest earlier request of this feed to the same contact that has no answer yet; a request with no
// answer stays a row of its own. Only words that had gone before that
// hub wrote (hubbus.at; the row may come later, passed on by the liaison) can be answered. Rows are copied, not changed: the same
// list is drawn again on every snapshot
export function joinLetters(list, letters) {
  if (!list.some((it) => it.kind === "bus")) return list;
  const out = [];
  const answers = (it, req) => {
    const { state, at } = letterOf(req, letters);
    return req.contact === it.hubbus.contact && state === "sent" && (at ?? req.ts) <= (it.hubbus.at ?? it.ts);
  };
  for (const it of list) {
    if (it.kind === "in" && it.hubbus) {
      let i = out.length - 1;
      while (i >= 0 && !(out[i].kind === "bus" && answers(it, out[i]))) i--;
      if (i >= 0) { out.push({ ...it, _req: out[i], _of: it }); out.splice(i, 1); continue; }
    }
    out.push(it);
  }
  return out;
}
