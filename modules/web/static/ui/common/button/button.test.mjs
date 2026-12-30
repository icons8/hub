// hub.ui.button: the markup of every variant and tone, the states, the press, a wrong value.
import test from "node:test";
import assert from "node:assert/strict";
import { html, warnings } from "../../../../../../tests/fakes/uidom.mjs";
const { button, LOOKS } = await import("./button.js");

test("every variant and tone is the page's own button by its classes", () => {
  const seen = Object.entries(LOOKS).flatMap(([variant, tones]) => Object.keys(tones).map((tone) => html(button({ label: "Save", variant, tone }))));
  assert.deepEqual(seen, [
    '<button class="btn small ui-button" type="button"><span class="ui-label">Save</span></button>',
    '<button class="btn small ui-button primary" type="button"><span class="ui-label">Save</span></button>',
    '<button class="btn small ui-button danger" type="button"><span class="ui-label">Save</span></button>',
    '<button class="btn small ui-button quiet" type="button"><span class="ui-label">Save</span></button>',
    '<button class="btn small ui-button quiet danger" type="button"><span class="ui-label">Save</span></button>',
  ]);
  assert.equal(html(button({ label: "Save" })), seen[0], "filled and neutral when nothing is said");
});

test("the icons stand around the label, by name or as a node", () => {
  const own = document.createElement("i");
  assert.equal(html(button({ label: "New", iconLeft: "plus", iconRight: own })),
    '<button class="btn small ui-button" type="button"><svg class="icon" aria-hidden="true"><use href="/static/icons.svg#i-plus"></use></svg><span class="ui-label">New</span><i></i></button>');
});

test("disabled and loading take no press; loading keeps the label as the name", () => {
  assert.equal(html(button({ label: "Save", disabled: true })), '<button class="btn small ui-button" type="button" disabled><span class="ui-label">Save</span></button>');
  assert.equal(html(button({ label: "Save", loading: true })),
    '<button class="btn small ui-button ui-loading" type="button" aria-busy="true" disabled><span class="spin-dot"></span><span class="ui-label">Save</span></button>');
});

const pending = (props) => {
  const ends = [], b = button({ label: "Save", onClick: () => new Promise((resolve, reject) => ends.push({ resolve, reject })), ...props });
  return { b, ends };
};

test("a press calls onClick; until its promise settles, also when it fails, the next press does nothing", async () => {
  const got = [];
  const plain = button({ label: "Save", onClick: (e) => { got.push(e.type); } });
  plain.click(); plain.click();
  assert.deepEqual(got, ["click", "click"], "an onClick with no promise takes every press");
  for (const end of ["resolve", "reject"]) {
    const { b, ends } = pending(), rest = html(b), after = [], second = {};
    b.addEventListener("click", () => after.push(1));   // a listener of the plugin's own
    const [done] = b.click();
    assert.equal(b.disabled, false, "a disabled button would lose the focus");
    assert.deepEqual([b.getAttribute("aria-disabled"), b.getAttribute("aria-busy")], ["true", "true"]);
    b.click(second);
    assert.deepEqual([ends.length, after.length], [1, 1], "the second press reaches nobody");
    assert.equal(second.prevented, true, "nor does it send the form the button stands in");
    ends[0][end](new Error("no"));
    if (end === "reject") await assert.rejects(done, /no/, "the failure is the plugin's to show"); else await done;
    assert.equal(html(b), rest, end);
    b.click()[0].catch(() => {});
    assert.equal(ends.length, 2, "and takes a press again");
  }
});

test("disabled is the plugin's: what it set during the press stays after the promise", async () => {
  for (const [was, set] of [[false, true], [true, false]]) {
    const { b, ends } = pending();
    const [done] = b.click();
    b.disabled = was; b.disabled = set;
    b.click();
    assert.equal(ends.length, 1, "enabled by the plugin, it still waits for the promise");
    ends[0].resolve();
    await done;
    assert.equal(b.disabled, set);
  }
  const inside = button({ label: "Send", onClick: async () => { inside.disabled = true; } });
  await inside.click()[0];
  assert.equal(inside.disabled, true);
});

test("aria-busy of loading and the plugin's own aria-disabled outlive the promise", async () => {
  const { b, ends } = pending({ loading: true });
  b.disabled = false;
  b.setAttribute("aria-disabled", "false");
  const rest = html(b), [done] = b.click();
  ends[0].resolve();
  await done;
  assert.equal(html(b), rest);
  assert.match(rest, /aria-busy="true"/);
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
