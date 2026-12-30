// A section that asks the server again every few seconds and draws itself from the answer (forms of Settings with drafts in them):
// an answer that says the same is not drawn. words(key, value) — a value as it is shown, for the times that read "5 minutes ago"
const last = new Map();
export function saysNew(of, answer, words) {
  const now = JSON.stringify(answer, words) ?? "";
  if (last.get(of) === now) return false;
  last.set(of, now);
  return true;
}
