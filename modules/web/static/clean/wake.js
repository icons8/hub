// When the theme goes over the page. The feed changes often — no more than once a frame. The core's stopwatch rewrites its text
// every second (main.js): a batch of only such text gets only what reads that text (light: the " · " mark and the row tooltip),
// not the whole pass (sweep: it read the scroll of the list and laid the page out every second while nothing happened). The
// pass's own edits do not wake it again. A part of the core's that changed in place says so itself (js/parts.js): a change of
// attributes alone puts no node into the page.
const TICKS = ".elapsed, .step-run, [data-next], .ago";
const tick = (m) => !!(m.target.nodeType === 1 ? m.target : m.target.parentElement)?.closest(TICKS);

export function mountWake(sweep, light) {
  let queued = false, whole = false;
  const wake = (all) => {
    whole ||= all;
    if (queued) return;
    queued = true;
    requestAnimationFrame(() => {
      queued = false;
      if (whole) { whole = false; sweep(); } else light();
      watch.takeRecords();
    });
  };
  const watch = new MutationObserver((list) => wake(!list.every(tick)));
  watch.observe(document.body, { childList: true, subtree: true, characterData: true });
  addEventListener("hub-drawn", () => wake(true));
  return watch;
}
