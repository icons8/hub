// hub.ui: the page's components for plugins (EXTENDING.md, "Components"). A component is a function in <group>/<name>/<name>.js
// that takes its props and returns a plain DOM node with the classes the page already styles, so a plugin carries no CSS of its
// own. The names of the props (variant, tone, size) are the Icons8 design system's, the values are Clean's. Beside the function:
// <name>.css (only what the page's own rules lack, only under html.th-clean; linked in index.html), <name>.test.mjs and
// <name>.stories.js (listed in stories.js, shown by the bundled plugin "Components").
import { button } from "./common/button/button.js";
import { iconButton } from "./common/icon-button/icon-button.js";

export const ui = Object.freeze({ button, iconButton });
