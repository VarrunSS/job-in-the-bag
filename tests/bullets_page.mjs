// Runs the script of the Bullets page with a small stand-in document. test_bulletspage.py sends the page on stdin.
// Its bank has two wordings of te-1: the other one adds "with weekly releases" and carries the tag "extra".
import assert from "node:assert/strict";
import { openPage, runTests } from "./page_dom.mjs";

function open(change) {
  const { id, list, sent, on, parent } = openPage("", change);
  const buttons = t => list.all().filter(n => n.tag === "button" && n.textContent === t);
  return { id, list, on, parent, buttons, press: t => buttons(t)[0].onclick(),
    set: (i, v) => { id(i).value = v; id(i).on.input(); },
    saved: () => sent.filter(m => m.type === "save").at(-1)?.data.changes };
}

const tests = {
  "wordings of one achievement are one entry"() {
    const p = open();
    assert.equal(p.buttons("Merge").length, 1);
    assert.match(p.list.textContent, /2 wordings/);
    assert.equal(p.list.textContent.match(/messaging layer/g).length, 1);
  },
  "show all lists each wording to edit or delete"() {
    const p = open(), edits = p.buttons("Edit").length;
    p.press("Show all");
    assert.equal(p.buttons("Edit").length, edits + 2);
    p.press("Hide");
    assert.equal(p.buttons("Edit").length, edits);
  },
  "merging starts from the fullest wording and keeps all skills and tags"() {
    const p = open(); p.press("Merge");
    assert.match(p.id("f-text").value, /with weekly releases/);
    assert.match(p.list.textContent, /Nothing extra/);
    p.press("Save as one bullet");
    const m = p.saved().merge;
    assert.equal(m.ids.length, 2); assert.ok(m.ids.includes("te-1"));
    assert.ok(m.tags.includes("extra")); assert.match(m.text, /with weekly releases/);
  },
  "a detail left out is offered back"() {
    const p = open(); p.press("Merge");
    const full = p.id("f-text").value;
    p.set("f-text", full.replace(" (with weekly releases)", ""));
    const add = p.list.all().find(n => n.tag === "button" && n.attrs["aria-label"]?.startsWith("Add: "));
    assert.match(add.attrs["aria-label"], /with weekly releases$/);
    add.onclick();
    assert.match(p.id("f-text").value, /weekly releases\.$/);
    assert.deepEqual(p.list.all().filter(n => n.tag === "button" && n.attrs["aria-label"]?.startsWith("Add: ")).map(n => n.textContent), []);
  },
  "a detail that is its own sentence is added whole, as one"() {
    const p = open(); p.press("Merge");
    p.set("f-text", "Did it.");
    const last = p.list.all().filter(n => n.tag === "button" && n.attrs["aria-label"]?.startsWith("Add: "))[0];
    last.onclick();
    assert.match(p.id("f-text").value, /^Did it\. Built a RabbitMQ/);
  },
  "a detail in brackets keeps them balanced"() {
    const p = open(); p.press("Merge");
    const words = p.list.all().filter(n => n.tag === "button" && n.attrs["aria-label"]?.startsWith("Add: ")).map(n => n.attrs["aria-label"]);
    p.set("f-text", "Did it.");
    for (const n of p.list.all().filter(n => n.attrs["aria-label"]?.startsWith("Add: "))) words.push(n.attrs["aria-label"]);
    for (const w of words) assert.equal(w.split("(").length, w.split(")").length, w);
  },
  "wordings stay in sight while a delete question is open"() {
    const p = open(); p.press("Show all"); p.buttons("Delete").find(n => /RabbitMQ/.test(n.attrs["aria-label"])).onclick();
    assert.equal(p.buttons("Hide")[0].disabled, true);
  },
  "each company has a menu that saves at once"() {
    const p = open(), menu = p.list.all().find(n => n.tag === "select" && /^Most bullets of Examplecorp/.test(n.attrs["aria-label"]));
    assert.equal(menu.value, ""); assert.match(menu.textContent, /No limit.*\(recommended\)/);
    menu.value = "3"; menu.on.change();
    assert.deepEqual(p.saved(), { most: { A: { Examplecorp: 3 } } });
  },
  "nothing is said when everything fits"() {
    assert.doesNotMatch(open(d => { d.limits.A.pages = 2; }).list.textContent, /recommended this|run past 2 pages/);
  },
  "what fits 2 pages is set with one click"() {
    const p = open(); assert.match(p.list.textContent, /can run past 2 pages\. To stay within them, keep at most this many bullets: Examplecorp \d/);
    p.press("Use recommended");
    assert.deepEqual(Object.keys(p.saved().most.A).sort(), ["Examplecorp", "Samplesoft", "Testco"]);
  },
  "a refused limit says so and shows the old one"() {
    const p = open(); p.press("Use recommended");
    p.on.message({ source: p.parent, data: { jitb: 1, type: "saved", ok: false, error: "a run is going on" } });
    assert.match(p.list.textContent, /Not saved: a run is going on/);
  },
  "limits wait while a bullet is being edited"() {
    const p = open(); p.press("Edit");
    assert.ok(p.list.all().filter(n => n.tag === "select" && /^Most bullets/.test(n.attrs["aria-label"])).every(n => n.disabled));
  },
  "an empty bullet is not saved"() {
    const p = open(); p.press("Merge"); p.set("f-text", " "); p.press("Save as one bullet");
    assert.equal(p.saved(), undefined);
  },
  "a bullet without tracks has no empty label"() {
    assert.doesNotMatch(open().list.textContent, /Tracks: (?![A-Z])/);
  },
};

runTests(tests);
