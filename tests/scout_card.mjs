// The script the scout card needs in a page, with a stand-in page. Started by test_runpage.py.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const script = readFileSync(0, "utf-8");

/** One card: which buttons it has, and what is announced for it. */
function section(acts, said = "", more = "") {
  const el = { said, focused: 0, outerHTML: JSON.stringify([acts, said, more]), getAttribute: k => (k === "data-said" ? said : null), focus() { page.document.activeElement = el; } };
  el.buttons = acts.map(act => {
    const b = { act, disabled: false, getAttribute: k => (k === "data-scout" ? act : null), closest: s => (assert.equal(s, "button[data-scout]"), b), focus() { page.document.activeElement = b; } };
    return b;
  });
  el.contains = n => el.buttons.includes(n) || n === el;
  el.querySelector = s => el.buttons.find(b => s === `button[data-scout="${b.act}"]`) ?? null;
  el.replaceWith = n => { page.card = n; };
  return el;
}
let page;
function open(card, chip = null) {
  const on = {}, sent = [], attrs = { "data-scout": "1" };
  const parent = { postMessage: m => sent.push(m) }, line = { textContent: "" };
  page = { sent, attrs, line, card, chip, search: { value: "azure" } };
  const root = { setAttribute: (k, v) => { attrs[k] = v; }, getAttribute: k => attrs[k] ?? null };
  page.document = {
    documentElement: root, activeElement: null, addEventListener: (k, f) => { on[k] = f; }, importNode: n => n,
    getElementById: id => (id === "scout" ? page.card : id === "scoutsaid" ? line : id === "q" ? page.search : null),
    querySelector: s => { page.asked = s; return chip; },
  };
  let next = null;
  class DOMParser { parseFromString() { return { getElementById: () => next }; } }
  new Function("document", "parent", "window", "DOMParser", script)(page.document, parent, { addEventListener: (k, f) => { on[k] = f; } }, DOMParser);
  page.click = b => on.click({ target: b, preventDefault() {} });
  page.swap = (n, source = parent) => { next = n; on.message({ source, data: { jitb: 1, type: "card", html: "x" } }); };
  return page;
}

const tests = {
  "a button only asks"() {
    const c = section(["stop"]), p = open(c);
    p.click(c.buttons[0]);
    assert.deepEqual(p.sent, [{ jitb: 1, type: "scout", act: "stop" }]);
  },
  "not now folds the card and open brings it back"() {
    const c = section(["allow", "later", "open"]), p = open(c);
    p.click(c.buttons[1]);
    assert.equal(p.attrs["data-scout"], "later"); assert.equal(p.document.activeElement.act, "open");
    p.click(c.buttons[2]);
    assert.equal(p.attrs["data-scout"], "1"); assert.equal(p.document.activeElement.act, "allow");
    assert.deepEqual(p.sent.map(m => m.act), ["later", "open"]);
  },
  "see this run clears the search and picks the filter, or asks for the Jobs tab"() {
    let picked = 0;
    const c = section(["see"]);
    open(c, { click() { assert.equal(page.search.value, ""); picked++; }, focus() {}, scrollIntoView() {} }).click(c.buttons[0]);
    assert.equal(picked, 1); assert.equal(page.sent.length, 0);
    open(c).click(c.buttons[0]);
    assert.equal(page.sent[0].act, "see"); assert.equal(page.asked, "[data-filter-chip=run]");
    const d = section(["describe"]);
    open(d, { click() { picked++; }, focus() {}, scrollIntoView() {} }).click(d.buttons[0]);
    assert.equal(picked, 2); assert.equal(page.asked, "[data-filter-chip=jd]"); assert.equal(page.sent.length, 0);
  },
  "run scout passes the chosen day on, and waits for a missing date"() {
    const c = section(["start"]), p = open(c), find = c.querySelector, date = { value: "", asked: 0, checkValidity: () => true, focus() {}, reportValidity() { this.asked++; } };
    let radio = { value: "" };
    c.querySelector = s => (s === ".back input[type=radio]:checked" ? radio : s === ".back input[type=date]" ? date : find(s));
    const click = () => p.click(c.buttons[0]);
    click(); assert.deepEqual(p.sent.pop(), { jitb: 1, type: "scout", act: "start" });
    radio = { value: "2026-12-22" }; click(); assert.equal(p.sent.pop().since, "2026-12-22");
    radio = { value: "date" }; click(); assert.equal(p.sent.length, 0); assert.equal(date.asked, 1);
    date.value = "2026-12-19"; click(); assert.equal(p.sent.pop().since, "2026-12-19");
  },
  "a card that comes while a day is chosen waits"() {
    const back = s => { const c = section(["start"], "", s), find = c.querySelector; c.querySelector = q => (q.startsWith(".back") ? {} : find(q)); return c; };
    const c = back("a"), p = open(c);
    p.swap(back("b")); assert.equal(p.card, c);
    p.swap(section(["stop"])); assert.notEqual(p.card, c);
  },
  "swapping the card keeps the focus on a button that is still there"() {
    const p = open(section(["stop"]));
    p.document.activeElement = p.card.buttons[0];
    p.swap(section(["stop"], "", "2 of 3"));
    assert.equal(p.document.activeElement, p.card.buttons[0]);
    p.swap(section(["continue"]));
    assert.equal(p.document.activeElement, p.card);   // that button is gone: the card itself
  },
  "the focus elsewhere is left alone"() {
    const p = open(section(["stop"])), other = {};
    p.document.activeElement = other; p.swap(section(["see"]));
    assert.equal(p.document.activeElement, other);
  },
  "the same card is not drawn again"() {
    const c = section(["stop"], "Score them, step 3 of 5"), p = open(c);
    p.swap(section(["stop"], "Score them, step 3 of 5"));
    assert.equal(p.card, c);
  },
  "only a change of step is announced"() {
    const p = open(section([]));
    p.swap(section(["stop"], "one")); assert.equal(p.line.textContent, "one");
    p.line.textContent = "";
    p.swap(section(["stop"], "one", "3 more")); assert.equal(p.line.textContent, "");
    p.swap(section(["stop"], "two")); assert.equal(p.line.textContent, "two");
  },
  "a card from anywhere else is ignored"() {
    const c = section(["stop"]), p = open(c);
    p.swap(section(["see"]), {});
    assert.equal(p.card, c);
  },
};

let failed = 0;
for (const [name, test] of Object.entries(tests)) {
  try { test(); } catch (e) { failed++; console.log(`FAIL ${name}: ${e.stack.split("\n").slice(0, 5).join("\n")}`); }
}
console.log(`${Object.keys(tests).length - failed} passed, ${failed} failed`);
process.exit(failed ? 1 : 0);
