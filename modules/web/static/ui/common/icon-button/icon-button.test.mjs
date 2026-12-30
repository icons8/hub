// hub.ui.iconButton: the markup of both variants, the name, the states, a wrong value.
import test from "node:test";
import assert from "node:assert/strict";
import { html, warnings } from "../../../../../../tests/fakes/uidom.mjs";
const { iconButton } = await import("./icon-button.js");

const ICON = '<svg class="icon" aria-hidden="true"><use href="/static/icons.svg#i-search"></use></svg>';
const make = (props) => html(iconButton({ icon: "search", label: "Search", ...props }));

test("both variants are the page's own button by its classes, named by the label", () => {
  assert.equal(make(), `<button class="btn small ui-button quiet ui-icon-button" type="button" title="Search" aria-label="Search">${ICON}</button>`);
  assert.equal(make({ variant: "filled" }), `<button class="btn small ui-button ui-icon-button" type="button" title="Search" aria-label="Search">${ICON}</button>`);
});

test("disabled and loading take no press", () => {
  assert.match(make({ disabled: true }), / disabled>/);
  assert.equal(make({ loading: true }), '<button class="btn small ui-button quiet ui-icon-button ui-loading" type="button" aria-busy="true" title="Search"'
    + ` aria-label="Search" disabled><span class="spin-dot"></span>${ICON}</button>`);
});

test("a press calls onClick", () => {
  let n = 0;
  iconButton({ icon: "search", label: "Search", onClick: () => { n++; } }).click();
  assert.equal(n, 1);
});

test("a wrong value draws the default; no label is said aloud", () => {
  assert.match(warnings(() => assert.equal(make({ tone: "danger" }), make()))[0], /^hub\.ui\.iconButton: no tone "danger" \(there is: neutral\)/);
  assert.match(warnings(() => iconButton({ icon: "search" }))[0], /label is empty/);
});
