// What other parts of the page add to the first run (js/first.js, js/firstsign.js). Each module fills its own in when it loads;
// one that is not there adds nothing.
export const firstPlug = {
  resumeTask: () => null,       // the ready row "Continue where you left off" of the first screen
  resumeRows: () => [],         // its rows in the hub's feed, nodes with a data-key, after everything else
  workLine: () => "",           // (session of the snapshot) -> its line of work until it says what it does
  signTrouble: () => null,      // (GET /api/setup) -> {text, why?, acts: ["retry" | "new_code" | "claude_other" | …]}: a sign-in that failed
  sessionTrouble: () => null,   // (session of the snapshot) -> {text, acts?}: a limit, an account that was not let in
};
