// The stories of every component of hub.ui, for the catalog (bundled/components). Each is a function (hub) => one entry of the
// catalog: { group, name, about, wide?, props: [{ prop, note?, values: [{ value, make }] }] }.
import button from "./common/button/button.stories.js";
import iconButton from "./common/icon-button/icon-button.stories.js";

export const stories = [button, iconButton];
