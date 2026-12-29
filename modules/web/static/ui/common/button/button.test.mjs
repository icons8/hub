// hub.ui.button: the markup of every variant and tone, the states, the press, a wrong value.
import test from "node:test";
import assert from "node:assert/strict";
import { html, warnings } from "../../../../../../tests/fakes/uidom.mjs";
const { button, LOOKS } = await import("./button.js");

test("every variant and tone is the page's own button by its classes", () => {
  const seen = Object.entries(LOOKS).flatMap(([variant, tones]) => Object.keys(tones).map((tone) => html(button({ label: "Save", variant, tone }))));
  assert.deepEqual(seen, [
    '<button class="btn small" type="button"><span>Save</span></button>',
    '<button class="btn small primary" type="button"><span>Save</span></button>',
    '<button class="btn small danger" type="button"><span>Save</span></button>',
    '<button class="btn small quiet" type="button"><span>Save</span></button>',
    '<button class="btn small quiet danger" type="button"><span>Save</span></button>',
  ]);
  assert.equal(html(button({ label: "Save" })), seen[0], "filled and neutral when nothing is said");
});

test("the icons stand around the label, by name or as a node", () => {
  const own = document.createElement("i");
  assert.equal(html(button({ label: "New", iconLeft: "plus", iconRight: own })),
    '<button class="btn small" type="button"><svg class="icon" aria-hidden="true"><use href="/static/icons.svg#i-plus"></use></svg><span>New</span><i></i></button>');
});

test("disabled and loading take no press; loading keeps the label as the name", () => {
  assert.equal(html(button({ label: "Save", disabled: true })), '<button class="btn small" type="button" disabled><span>Save</span></button>');
  assert.equal(html(button({ label: "Save", loading: true })),
    '<button class="btn small ui-loading" type="button" aria-busy="true" disabled><span class="spin-dot"></span><span>Save</span></button>');
});

test("a press calls onClick; the button is disabled while its promise is pending, also when it fails", async () => {
  const got = [];
  button({ label: "Save", onClick: (e) => { got.push(e.type); } }).click();
  assert.deepEqual(got, ["click"]);
  for (const end of ["resolve", "reject"]) {
    let settle;
    const b = button({ label: "Save", onClick: () => new Promise((resolve, reject) => { settle = { resolve, reject }[end]; }) });
    const [done] = b.click();
    assert.equal(b.disabled, true);
    settle(new Error("no"));
    await done.catch(() => {});
    assert.equal(b.disabled, false, end);
  }
});

test("a wrong value draws the default and names the values there are", () => {
  const plain = html(button({ label: "Save" }));
  for (const props of [{ variant: "outline" }, { tone: "warning" }, { size: "large" }, { tone: "constructor" }, { tone: null }]) {
    let b;
    const said = warnings(() => { b = button({ label: "Save", ...props }); });
    assert.equal(html(b), plain, JSON.stringify(props));
    assert.equal(said.length, 1);
    assert.match(said[0], /^hub\.ui\.button: no (variant|tone|size)/);
  }
  assert.match(warnings(() => button({ label: "Save", variant: "text", tone: "primary" }))[0], /there is: neutral, danger/);
  assert.match(warnings(() => button())[0], /label is empty/);
});
