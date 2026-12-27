// The setup page once the resume is saved: how many bullets each company can have. Started by test_setuppage.py.
import assert from "node:assert/strict";
import { openPage, runTests } from "./page_dom.mjs";

function start() {
  const p = openPage();
  p.menu = name => p.list.all().find(n => n.attrs["aria-label"] === `Most bullets of ${name} on a resume`);
  p.next = () => p.list.all().find(n => n.tag === "button" && n.textContent === "Continue").onclick();
  p.saved = () => p.sent.at(-1).data.changes;
  return p;
}

await runTests({
  "the recommended numbers are filled in"() {
    const p = start();
    assert.match(p.list.textContent, /keep a resume within 2 pages/);
    assert.match(p.list.textContent, /You have 12 bullets/); assert.match(p.list.textContent, /You have 1 bullet(?!s)/);
    assert.equal(p.menu("Examplecorp").value, "5");
    p.next(); assert.deepEqual(p.saved(), { limits: { Examplecorp: 5, Testco: 1 } });
  },
  "they can be changed or taken off"() {
    const p = start(), a = p.menu("Examplecorp"), b = p.menu("Testco");
    a.value = "7"; a.on.change(); b.value = ""; b.on.change();
    p.next(); assert.deepEqual(p.saved(), { limits: { Examplecorp: 7, Testco: null } });
  },
  "it is part of the resume step"() {
    const at = start().list.all().filter(n => n.attrs["aria-current"]).map(n => n.textContent);
    assert.deepEqual(at, ["\u2713 Your resume", "Length"]);
  },
});
