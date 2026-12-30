import { buttonNode, LOOKS, SIZES } from "../button/button.js";
import { glyph, oneOf, words } from "../../props.js";

export const TONES = Object.freeze(["neutral"]);   // the page has no icon-only button of another tone

/**
 * A square button with an icon and no words on it, as the magnifier in a chat's header.
 *
 * @typedef {object} IconButtonProps
 * @property {string | Node} icon A name of the hub's icons, or a node of your own.
 * @property {string} label What the button does: its name for a screen reader and the hint under the pointer.
 * @property {"text" | "filled"} [variant] "text" (the default) has no plate until it is pointed at, "filled" has one.
 * @property {"neutral"} [tone] The one tone there is.
 * @property {"small"} [size] The one size there is, 24 by 24 px.
 * @property {boolean} [loading] A spinner in place of the icon; the button takes no press.
 * @property {boolean} [disabled] The button takes no press.
 * @property {(event: MouseEvent) => unknown} [onClick] The press. While a promise it returned is pending, the button takes no other and keeps the focus; a failure is yours to show.
 *
 * @param {IconButtonProps} props
 * @returns {HTMLButtonElement}
 */
export function iconButton(props = {}) {
  const variant = oneOf("iconButton", "variant", props.variant, Object.keys(LOOKS), "text");
  const tone = oneOf("iconButton", "tone", props.tone, TONES, "neutral");
  oneOf("iconButton", "size", props.size, SIZES, "small");
  const label = words("iconButton", "label", props.label);
  const b = buttonNode(`${LOOKS[variant][tone]} ui-icon-button`.trim(), [glyph(props.icon)].filter(Boolean), props);
  b.title = label;
  b.setAttribute("aria-label", label);
  return b;
}
