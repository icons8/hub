// What stands in the ☰ menu besides "Settings" (sidebar.js navMenu puts it there): voice control, "Away", "Schedule", the
// plugins' views and their slot, "How to work with Hub". The items are the same nodes between snapshots, each made by its own module.
import { awayNav } from "./away.js";
import { extNavs, slotNodes } from "./ext.js";
import { howNav } from "./how.js";
import { liveNav } from "./livekey.js";
import { scheduleNav } from "./schedule.js";

// the sections' order: "Away", "Schedule", the plugins' views; the app's sheet (html.hub-row) has the layout's order instead —
// "Flow", "Schedule", "Away", "Spending", then the other views
function navOrder(away, schedule, views) {
  if (!document.documentElement.classList.contains("hub-row")) return [away, schedule, ...views];
  const of = (id) => views.filter((b) => b.dataset.view === id);
  return [...of("flow"), schedule, away, ...of("usage"), ...views.filter((b) => b.dataset.view !== "flow" && b.dataset.view !== "usage")];
}
export const navList = () => [...liveNav(), ...navOrder(awayNav(), scheduleNav(), extNavs()), ...slotNodes("sidebar.nav"), howNav()];
