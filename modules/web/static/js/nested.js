// Whose rows stand under whom in the session list, read once per list of executors. It was asked again for every row of
// the list and every group: on a hub with hundreds of sessions each redraw went over all the executors hundreds of times.

// parentOf(session) → the name of the row it stands under, or null. kidsOf(session, executors) — those under one row,
// kidsOfAll(rows, executors) — those under any of the rows; both in the order the executors are given in
export function nestedBy(parentOf) {
  const kept = new WeakMap();   // a list of executors → { up: executor → the name it stands under, by: that name → executors }
  const read = (forks) => {
    let one = kept.get(forks);
    if (!one) {
      kept.set(forks, one = { up: new Map(), by: new Map() });
      for (const f of forks) {
        const name = parentOf(f);
        one.up.set(f, name);
        if (one.by.has(name)) one.by.get(name).push(f); else one.by.set(name, [f]);
      }
    }
    return one;
  };
  return {
    kidsOf: (s, forks) => read(forks).by.get(s.name) || [],
    kidsOfAll: (rows, forks) => {
      const names = new Set(rows.map((r) => r.name)), { up } = read(forks);
      return forks.filter((f) => names.has(up.get(f)));
    },
  };
}
