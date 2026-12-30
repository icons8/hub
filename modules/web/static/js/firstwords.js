// The words a new hub says shorter (core/firstrun.py: the snapshot's first_run): an answer of the person's in the feed and one
// on its way. Everything the longer line says stays in its hint. An earlier hub: the line as it was.
import { S } from "./state.js";
import { t } from "./i18n.js";

const born = () => !!S.snap?.first_run;

// the answer's row: {what, channel, time, rest}
export function answerLine(node, x) {
  const full = t(x.rest ? "web.feed.answer_rest" : "web.feed.answer", x);
  node.textContent = born() ? t("web.cardref.answered_as", { answer: x.what }) : full;
  if (born()) node.title = full;
  return node;
}
// the card's line while its answer goes: "queued" is no news to the person, the core takes it a moment later
export const sentLine = (key, said) => (born() && ["web.cards.sending", "web.cards.queued"].includes(key) ? t("web.first.sending") : t(key, { answer: said }));
