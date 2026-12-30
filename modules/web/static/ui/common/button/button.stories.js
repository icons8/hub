import { LOOKS, SIZES } from "./button.js";

const LONG = "A label of two hundred characters, longer than any control is drawn for: it must wrap or be cut, not push the page apart. ".repeat(2).slice(0, 200);

export default (hub) => {
  const story = (value, props) => ({ value, make: () => hub.ui.button({ label: "Button", ...props }) });
  const tones = (variant) => Object.keys(LOOKS[variant]).map((tone) => story(tone, { label: tone, variant, tone }));
  return { group: "common", name: "hub.ui.button", about: "A button of the Plugin API: `hub.ui.button({ label, variant, tone, onClick })`. The page's own rules draw it.", props: [
    { prop: "variant", values: Object.keys(LOOKS).map((variant) => story(variant, { label: variant, variant })) },
    { prop: "tone, filled", values: tones("filled") },
    { prop: "tone, text", values: tones("text") },
    { prop: "size", values: SIZES.map((size) => story(size, { label: size, size })) },
    { prop: "icon", values: [story("iconLeft", { iconLeft: "plus" }), story("iconRight", { iconRight: "copy" })] },
    { prop: "state", values: [
      story("disabled", { disabled: true }), story("disabled, primary", { tone: "primary", disabled: true }),
      story("disabled, text", { variant: "text", disabled: true }),
      story("loading", { loading: true }), story("loading, text", { variant: "text", loading: true }),
      story("label of 200 characters", { label: LONG }),
    ] },
  ] };
};
