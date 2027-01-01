// The phone app's page on a narrow screen (html.in-app, up to 760 px): the list of sessions is one screen, a chat is the next,
// and the chat comes in over the list (swipeback.js comeIn). What is done only there asks here.
export const onPhone = () => document.documentElement.classList.contains("in-app") && matchMedia("(max-width: 760px)").matches;

// a chat is on its way in (chatopen.js): heavy work that is not the chat itself waits for it
let moving = false, waiting = [];
export function arriving(on) {
  moving = on;
  if (on) return;
  const go = waiting;
  waiting = [];
  for (const fn of go) fn();
}
// resolves once what is being drawn now is on the screen and no chat is on its way in; a page with no frames (in the
// background) and a motion whose end never came do not hold it for more than MOST ms
const MOST = 1500;
export const afterShown = () => new Promise((ok) => {
  const cap = setTimeout(ok, MOST), go = () => { clearTimeout(cap); ok(); };
  requestAnimationFrame(() => requestAnimationFrame(() => (moving ? waiting.push(go) : go())));
});
