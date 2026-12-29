import { el } from "../../../js/dom.js";
import { glyph, oneOf, words } from "../../props.js";

// variant -> tone -> the page's classes. Only the pairs Clean has a look for: a new pair comes with its mock-up
export const LOOKS = Object.freeze({
  filled: Object.freeze({ neutral: "", primary: "primary", danger: "danger" }),
  text: Object.freeze({ neutral: "quiet", danger: "quiet danger" }),
});
export const SIZES = Object.freeze(["small"]);   // 24 px, the one height of Clean's buttons

/**
 * The button node itself, for the components that are buttons (button, iconButton).
 * @param {string} cls the classes after "btn small"
 * @param {Node[]} kids what is inside
 * @param {{ loading?: boolean, disabled?: boolean, onClick?: (event: MouseEvent) => unknown }} props
 * @returns {HTMLButtonElement}
 */
export function buttonNode(cls, kids, { loading, disabled, onClick }) {
  const b = el("button", `btn small ${cls}`.trim());
  b.type = "button";
  b.disabled = !!(disabled || loading);
  if (loading) {
    b.classList.add("ui-loading");
    b.setAttribute("aria-busy", "true");
    b.append(el("span", "spin-dot"));
  }
  b.append(...kids);
  if (typeof onClick === "function") b.addEventListener("click", async (event) => {
    const done = onClick(event);
    if (typeof done?.then !== "function") return;
    b.disabled = true;   // no second press while the first one is handled, as the core's own buttons
    try { await done; } finally { b.disabled = false; }
  });
  return b;
}

/**
 * A button with a label.
 *
 * @typedef {object} ButtonProps
 * @property {string} label The words on the button.
 * @property {"filled" | "text"} [variant] "filled" (the default) has a plate, "text" has none until it is pointed at.
 * @property {"neutral" | "primary" | "danger"} [tone] "neutral" is the default; "primary" is the one main action of a screen (filled only); "danger" is for what cannot be undone.
 * @property {"small"} [size] The one size there is, 24 px high.
 * @property {string | Node} [iconLeft] An icon before the label: a name of the hub's icons, or a node of your own.
 * @property {string | Node} [iconRight] An icon after the label.
 * @property {boolean} [loading] A spinner in place of the label, which stays the button's name; the button takes no press.
 * @property {boolean} [disabled] The button takes no press.
 * @property {(event: MouseEvent) => unknown} [onClick] The press. While a promise it returned is pending, the button is disabled.
 *
 * @param {ButtonProps} props
 * @returns {HTMLButtonElement}
 */
export function button(props = {}) {
  const variant = oneOf("button", "variant", props.variant, Object.keys(LOOKS), "filled");
  const tone = oneOf("button", `tone for variant "${variant}"`, props.tone, Object.keys(LOOKS[variant]), "neutral");
  oneOf("button", "size", props.size, SIZES, "small");
  const kids = [glyph(props.iconLeft), el("span", null, words("button", "label", props.label)), glyph(props.iconRight)];
  return buttonNode(LOOKS[variant][tone], kids.filter(Boolean), props);
}
