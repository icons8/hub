// Under whom a session stands in the list (sidebar.js).
import { isRunner, sessionOf } from "./state.js";
import { rolesOn } from "./roles.js";
import { nestedBy } from "./nested.js";

// where to show it: an executor without a backlog goes under whoever started it (not under the hub)
// an executor's executor goes under the nearest ancestor that is itself in the list (otherwise an executor started by
// an auto-executor vanished — the list nests one level only); if the chain reaches the hub or breaks, it goes under
// the topmost executor of the chain (otherwise executors of an executor started by the hub were separate rows).
// The list by roles (roles.js): the hub is an agent like the others — its tasks stand under its row, one level deep
export const parentOf = (s) => {
  // a critic (core/critic.py) stands under the session that asked for it, as an executor under its raiser
  let up = isRunner(s) || s.critic ? s.raised_by : null, top = null;
  for (let i = 0; up && i < 5; i++) {
    const p = sessionOf(up);
    if (p?.kind === "hub" && rolesOn()) return p.name;
    if (!p || p.kind === "hub") return top;
    if (!isRunner(p)) return up;
    top = up;
    up = p.raised_by;
  }
  return up ? null : top;   // a cycle or a chain longer than five — to the top level, as before
};

export const { kidsOf, kidsOfAll } = nestedBy(parentOf);
