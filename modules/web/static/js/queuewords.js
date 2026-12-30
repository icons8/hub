// Who a row of the queue above the field is from and what it says, as the feed draws the same message (feed.js,
// busthread.js): the words of its author, not the frame the core puts around them for the model. Both come from the
// fields of the row (core/views.py), by the feed's own functions; here they only become one line of plain text.
import { briefOf, shownText } from "./feed.js";
import { hubAuthor } from "./busthread.js";
import { plainText } from "./markdown.js";
import { agentName, memberOf, whoOf, whoOfMember } from "./who.js";
import { t } from "./i18n.js";

const HEAD = 2000;   // a row shows the first words: a long letter is not parsed whole for them

// the author's name, null — the owner's own words (no sender; ":owner" is the core retelling his word)
export function authorOf(it) {
  if (it.hubbus) return hubAuthor(it.hubbus);
  const member = memberOf(it);
  if (member !== null) return whoOfMember(member).label;
  if (!it.sender || it.sender === ":owner") return null;
  return it.agent ? agentName(it) : whoOf(it.sender).label;
}

// the whole words: another hub's alone, a task's without the rules for the executor, any other row as the feed shows it
export function wordsOf(it) {
  if (it.hubbus) return it.hubbus.body;
  return (it.task && (briefOf(it) ?? (it.context || it.words))) || shownText(it);
}

// the first words on one line. "handed": the core's note that an executor handed in is a job for the session (its lessons,
// where to record them), the owner reads who did. The owner's and a group member's words are no markdown, in the feed too
export function lineOf(it) {
  if (it.handed?.length) return it.handed.map((name) => t("web.strip.handed", { name })).join(", ");
  const words = String(wordsOf(it) || "");
  return authorOf(it) === null || memberOf(it) !== null ? words : plainText(words.slice(0, HEAD));
}
