// Runs the script of the Gaps page with a small stand-in document. test_gapspage.py sends the page on stdin.
import assert from "node:assert/strict";
import { openPage, runTests } from "./page_dom.mjs";

function open() {
  const { id, list, sent } = openPage();
  const page = {
    id, press: t => list.all().find(n => n.tag === "button" && n.textContent === t).onclick(),
    tick: (i, v) => { id(i).checked = v; id(i).onchange(); },
    set: (i, v) => { const n = id(i); n.value = v; (n.on.input ?? n.onchange)(); },
    save: () => { page.press("Save answer"); return sent.filter(m => m.type === "save").at(-1)?.data.changes; },
    said: () => id("savemsg").textContent,
  };
  page.press("Yes");
  return page;
}
function openNew() {
  const p = open(); p.tick("f-to-new", true);
  return p;
}
function twoRoles() {
  const p = openNew();
  p.tick("f-r0", true); p.tick("f-r1", true); p.set("f-text", "Built live search with RxJS.");
  return p;
}

const tests = {
  "with one role the bullet is for it"() {
    const p = openNew(); p.tick("f-r1", true); p.set("f-text", "Built it.");
    assert.deepEqual(p.save().bullet, { role: "Testco", text: "Built it." });
  },
  "with several roles the user says which"() {
    const p = twoRoles();
    assert.equal(p.save(), undefined); assert.match(p.said(), /choose the role/);
    p.set("f-where", "Testco"); assert.equal(p.save().bullet.role, "Testco");
  },
  "the role picked outlives other changes"() {
    for (const change of [p => { p.set("f-depth", "working"); p.set("f-depth", "strong"); }, p => { p.tick("f-r1", false); p.tick("f-r1", true); },
      p => { p.set("f-name", "Redis"); p.set("f-name", "RxJS"); }]) {
      const p = twoRoles(); p.set("f-where", "Testco"); change(p);
      assert.equal(p.save().bullet.role, "Testco");
    }
  },
  "a picked role that is gone is not swapped for another"() {
    const p = twoRoles(); p.set("f-where", "Testco"); p.tick("f-r1", false);
    assert.equal(p.save(), undefined); assert.match(p.said(), /choose the role/);
  },
  "names match as the engine matches them"() {
    const p = open();
    for (const name of ["ci-cd", "CI CD", "CI/CD"]) { p.set("f-name", name); assert.equal(p.id("f-r0").disabled, true, name); }
    p.set("f-name", "C"); assert.equal(p.id("f-r0").disabled, false);
  },
  "a typed bullet stays in sight with working knowledge"() {
    const p = twoRoles(); p.set("f-depth", "working");
    assert.equal(p.save(), undefined); assert.match(p.said(), /know it well/); assert.equal(p.id("f-text").value, "Built live search with RxJS.");
  },
  "an existing bullet is updated in place"() {
    const p = open(); p.tick("f-r1", true);
    const ids = p.id("f-which").kids.map(o => o.val);
    assert.ok(ids.includes("te-1")); assert.ok(!ids.includes("ex-1"), "only roles ticked as strong");
    p.set("f-which", "te-1");
    assert.match(p.id("f-text").value, /messaging layer/);
    assert.equal(p.save(), undefined); assert.match(p.said(), /add the detail/);
    p.set("f-text", "Built a messaging layer with RxJS.");
    assert.deepEqual(p.save().bullet, { id: "te-1", text: "Built a messaging layer with RxJS." });
  },
  "no bullet saves the skill alone"() {
    const p = open(); p.tick("f-r1", true);
    assert.equal(p.save().bullet, null);
  },
  "what was typed for each choice is kept"() {
    const p = open(); p.tick("f-r1", true); p.set("f-which", "te-1"); p.set("f-text", "Changed.");
    p.tick("f-to-new", true); assert.equal(p.id("f-text").value, ""); p.set("f-text", "New one.");
    p.tick("f-to-up", true); assert.equal(p.id("f-text").value, "Changed.");
    p.tick("f-to-new", true); assert.equal(p.id("f-text").value, "New one.");
  },
  "a bullet whose role is not ticked is not saved"() {
    const p = open(); p.tick("f-r1", true); p.set("f-which", "te-1"); p.set("f-text", "Changed."); p.tick("f-r1", false); p.tick("f-r0", true);
    assert.equal(p.save(), undefined); assert.match(p.said(), /tick Testco/);
  },
};

runTests(tests);
