// Words that went to a session, shown by the hub's pointer as any other deed: at the field of the session on the screen, else
// at its row in the list; neither is seen - nothing is drawn (pointer.js).
import { S } from "/static/js/state.js";

const row = (name) => [...document.querySelectorAll("#list li > .srow")].find((n) => [n.parentElement.dataset.s, n.parentElement.dataset.m].includes(name));
export function attachPoints(dive) {
  return { passed(to) { dive.cloud.aim((S.cur?.name === to && document.querySelector("#main form.composer")) || row(to)); } };
}
