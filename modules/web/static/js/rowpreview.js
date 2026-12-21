// the second line in "Now" is what is needed from you: the question itself; what is new — the start of the result
// (core: out_head) without markup. null — the row caption as in "All" (what it is working on, "waiting: …", the
// terminal window, the watchdog's guess)
// (a link cut by the core in the middle of the address is shown as text too; heading and quote only at the start, "3 > 2" is left alone)
export const plain = (t) => t.replace(/\[([^\]]*)\]\([^)]*(\)|…$)/g, (_, x, end) => (end === "…" ? x + "…" : x)).replace(/\*\*(\S(?:.*?\S)?)\*\*/g, "$1")
  .replace(/`/g, "").replace(/^\s*(#{1,6}|>)\s+/, "").replace(/\s+/g, " ").trim();
// the gist is a line the session writes about itself (state the essence itself, within 160 characters): the first line
// of its long reply to you, or `hub gist`. The core serves it only while it concerns the latest reply to you; for a
// question it is the question itself; for a running turn — the gist stated in it (ts). With no fresh one, a fallback:
// the first sentence of the text, or, if it is longer, cut at a word
const GIST = 160;
// trimmed — a beginning cut by the core (out_head at the limit length, "…" at the end): then the first sentence, even if the text is shorter than the limit
export const headCut = (s) => s.out_head.length >= GIST && s.out_head.endsWith("…");
export function brief(t, trimmed = false) {
  const first = t.match(/^.{20,}?[.!?…](?=\s|$)/)?.[0];
  if (t.length <= GIST) return trimmed && first && first !== t ? first : t;
  if (first && first.length <= GIST) return first;
  const cut = t.slice(0, GIST - 1), sp = cut.lastIndexOf(" ");
  return (sp > GIST / 2 ? cut.slice(0, sp) : cut).replace(/[\s,;:—–…-]+$/, "") + "…";
}
// null keeps the ordinary caption and preview rules, including a server without pair fields.
// An empty line protects the live caption. Only a verified continuation replaces an unread reply.
export function pairLine(s, unread, now = Date.now() / 1000) {
  const g = s.gist;
  const follows = Number.isSafeInteger(g?.follows) && g.follows > 0;
  if (!g?.pair && !follows) return null;
  if (!["idle", "asleep"].includes(s.state) || s.stopped || s.waiting || s.pending?.length
      || s.background?.length || s.status === "waiting" || s.compacting || s.mcp_wait?.until > now
      || s.terminal || s.attention || s.refused?.state === "again"
      || s.requests?.some((r) => r.state === "needs-owner")) return "";
  if (unread && s.reply_head && s.owner_reply !== s.owner_out && !(follows && g.follows === s.owner_reply)) {
    return brief(plain(s.reply_head));
  }
  return g.text || "";
}
