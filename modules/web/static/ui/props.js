// What every component does with its props. A wrong value never breaks the plugin that passed it (it may be written for a newer
// hub): the component takes its default and says so in the console.
import { icon } from "../js/dom.js";

const warn = (component, text) => console.warn(`hub.ui.${component}: ${text}`);

/** The value if the component has it, else the default. `values` is a list of strings. */
export function oneOf(component, prop, value, values, fallback) {
  if (value === undefined) return fallback;
  if (values.includes(value)) return value;
  warn(component, `no ${prop} "${String(value)}" (there is: ${values.join(", ")}); drawn as "${fallback}"`);
  return fallback;
}

/** The words of a control: a string. An empty one is drawn, but a screen reader has nothing to say. */
export function words(component, prop, value) {
  const text = value == null ? "" : String(value);
  if (!text.trim()) warn(component, `${prop} is empty: the control has no name`);
  return text;
}

/** An icon by its name in the hub's set ("plus"), or a node of the caller's own; nothing for an empty value. */
export const glyph = (value) => (value ? (typeof value === "string" ? icon(value) : value) : null);
