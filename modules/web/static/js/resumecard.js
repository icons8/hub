// The card "What should we continue?" (core/resume.py; drawn by cards.js askCard): an option has the face of the one who will
// take the matter, and what is known about it. The answer goes by the options' numbers, also with words typed beside them;
// with nothing picked and nothing written "Answer" is off.
import { el } from "./dom.js";
import { t, locale } from "./i18n.js";
import { face } from "./firstface.js";
import "./resume.js";   // the row and the reading: it fills its places of the first run (firstplug.js) in

export function dealOption(lab, txt, deal) {
  const day = new Intl.DateTimeFormat(locale, { day: "numeric", month: "long" }).format(new Date(deal.at * 1000));
  lab.classList.add("deal");
  txt.querySelector("small")?.remove();
  txt.append(el("small", null, t("web.resume.was", { folder: deal.label, date: day, was: deal.was })));
  const f = el("span", "first-faces");
  f.append(face(deal.icon));
  lab.prepend(f);
}

export function byNumber(form, ok, q, files) {
  const said = form.querySelector("legend");
  if (q.lead && q.question.startsWith(q.lead)) said.replaceChildren(el("b", null, q.lead), document.createTextNode(q.question.slice(q.lead.length)));
  form.classList.add("by-number");
  form.querySelector(".card-head h3").textContent = t("web.resume.card_head");
  const see = () => { ok.disabled = !form.querySelector(".opt input:checked") && ![...form.querySelectorAll("textarea.other")].some((x) => x.value.trim()) && !files(); };
  form.__see = see;   // a file came or went (cards.js)
  see();
  for (const kind of ["change", "input"]) form.addEventListener(kind, see);
}
