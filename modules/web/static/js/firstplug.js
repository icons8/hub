// What other parts of the page add to the first run (js/first.js, js/firstsign.js). Each module fills its own in when it loads;
// one that is not there adds nothing.
export const firstPlug = {
  resumeTask: () => null,       // the ready row "Continue where you left off" of the first screen
  resumeRows: () => [],         // (bare: the core's feed is empty) its rows in the hub's feed, nodes with a data-key, after everything else
  workLine: () => "",           // (session of the snapshot) -> its line of work until it says its own
  // js/trouble.js: {kind, text, why?, saved?, acts: [{id, label}]} or null
  signTrouble: () => null,      // (the band of appBand, the items of GET /api/setup): a sign-in or an install that failed
  sessionTrouble: () => null,   // (session of the snapshot): a limit, an account that was not let in
};
