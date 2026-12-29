// What "Auto" under the groups got: a line right under the buttons for 10 s, on any width: the answer grows from where it was
// pressed (the banner was far from it on a desktop and hidden on a phone's session list). The line is always there, empty when
// there is nothing to say: its text is set on the live node, so the built markup of the buttons does not change (reconcile.js
// keeps the row and the focus on "Auto") and a screen reader hears the change of an existing status line; kept here, as the list
// is drawn anew on every snapshot
let autoNote = null;
export const autoLine = () => {
  const n = document.querySelector("#list .g-tools .g-auto-note");
  if (n && n.textContent !== (autoNote?.text || "")) n.textContent = autoNote?.text || "";
};
export function autoSaid(text) {
  const until = Date.now() + 10000;
  autoNote = { text, until };
  autoLine();
  setTimeout(() => { if (autoNote?.until === until) { autoNote = null; autoLine(); } }, 10000);
}
