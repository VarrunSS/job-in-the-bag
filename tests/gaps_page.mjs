// Runs the script of the Gaps page with a small stand-in document. test_gapspage.py sends the page on stdin.
import assert from "node:assert/strict";
import { hands, openPage, runTests } from "./page_dom.mjs";

function open() {
  const { id, list, sent, on, parent } = openPage();
  const page = {
    id, press: t => list.all().find(n => n.tag === "button" && n.textContent === t).onclick(),
    tick: (i, v) => { id(i).checked = v; id(i).onchange(); },
    set: (i, v) => { const n = id(i); n.value = v; (n.on.input ?? n.onchange)(); },
    save: () => { page.press("Save answer"); return sent.filter(m => m.type === "save").at(-1)?.data.changes; },
    reply: m => on.message({ source: parent, data: { jitb: 1, ...m } }), changes: () => sent.filter(m => m.type === "save").at(-1)?.data.changes,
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

function helped() {
  const p = openPage("", null, { "data-claude": "1" }), h = hands(p); h.press("Yes");
  return { p, h };
}

const tests = {
  "with Claude the notes come before the place"() {
    const { p, h } = helped(); h.tick("f-r1");
    assert.equal(h.has("Write it for me"), true); assert.match(h.text(), /What did you use it for\?/);
    assert.equal(p.id("f-which").parent.parent.hidden, true);
    h.type("n-did", "streamed search results"); h.press("Write it for me");
    assert.deepEqual([h.last("help").about.role, h.last("help").about.skill, h.last("help").about.bullet], ["Testco", "RxJS", ""]);
    h.answer({ place: "te-3", was: "Old.", options: [{ text: "Old, with RxJS.", note: "" }] }); h.press("Use this");
    assert.equal(p.id("f-text").value, "Old, with RxJS."); h.press("Save answer");
    assert.deepEqual(h.saved().bullet, { id: "te-3", text: "Old, with RxJS." });
  },
  "a new bullet suggested here is for the company it was asked about"() {
    const { p, h } = helped(); h.tick("f-r0"); h.tick("f-r1"); h.type("n-did", "search"); h.press("Write it for me");
    assert.equal(h.count("help"), 0); assert.match(h.text(), /choose the company/i);
    p.id("f-where").value = "Testco"; p.id("f-where").onchange(); h.press("Write it for me"); assert.equal(h.last("help").about.role, "Testco");
    h.answer({ place: "new", options: [{ text: "Built search with RxJS.", note: "" }] }); h.press("Use this"); h.press("Save answer");
    assert.deepEqual(h.saved().bullet, { role: "Testco", text: "Built search with RxJS." });
  },
  "the skill alone can still be saved, but not over unused notes"() {
    const { h } = helped(); h.tick("f-r1"); h.press("Save answer"); assert.equal(h.saved().bullet, null);
    const b = helped().h; b.tick("f-r1"); b.type("n-did", "search"); b.press("Save answer"); assert.equal(b.count("save"), 0); assert.match(b.text(), /notes/);
  },
  "a missing skill is asked here too"() {
    const p = openNew(); p.tick("f-r1", true); p.set("f-text", "Built it in kibana."); p.save();
    p.reply({ type: "saved", ok: false, error: "x", ask: [{ word: "kibana", name: "Kibana", kind: "new", role: "Testco", at: [] }] });
    p.press("Yes, add Kibana and save"); assert.deepEqual(p.changes().learn, [{ word: "kibana", name: "Kibana", roles: [] }]); assert.equal(p.changes().topic, "rxjs");
  },
  "what the last answer wrote is one click away"() {
    const p = openPage("", d => { d.saw = "te-3"; d.saw_role = "Testco"; }), h = hands(p);
    h.press("See it in Bullets"); assert.deepEqual([h.last("tab").view, h.last("tab").at], ["bullets", "te-3"]);
    assert.equal(hands(openPage()).has("See it in Bullets"), false);
  },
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
