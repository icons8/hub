import { LOOKS, SIZES } from "../button/button.js";
import { TONES } from "./icon-button.js";

export default (hub) => {
  const story = (value, props) => ({ value, make: () => hub.ui.iconButton({ icon: "search", label: "Search", ...props }) });
  return { group: "common", name: "hub.ui.iconButton", about: "A button with an icon alone: `hub.ui.iconButton({ icon, label, onClick })`. `label` is its name for a screen reader and the hint under the pointer.", props: [
    { prop: "variant", values: Object.keys(LOOKS).map((variant) => story(variant, { variant })) },
    { prop: "tone", values: TONES.map((tone) => story(tone, { tone })) },
    { prop: "size", values: SIZES.map((size) => story(size, { size })) },
    { prop: "icon", values: ["search", "plus", "copy"].map((icon) => story(icon, { icon, label: icon })) },
    { prop: "state", values: [
      story("disabled", { disabled: true }), story("disabled, filled", { variant: "filled", disabled: true }),
      story("loading", { loading: true }), story("loading, filled", { variant: "filled", loading: true }),
    ] },
  ] };
};
