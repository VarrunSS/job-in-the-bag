// Runs the script of the setup page with a stand-in document. Started by test_setuppage.py, which sends the page.
import assert from "node:assert/strict";
import { openPage, runTests } from "./page_dom.mjs";

const DRAFT = {
  name: "Alex Sample", headline: "Developer", summary: "Builds things.", email: "", phone: "", city: "", link: "", unsure: [],
  work: [{ company: "Examplecorp", position: "Developer", start: "2020", end: "", location: "", tech: [], unsure: [],
    bullets: [{ text: "Built 3 things in Go.", sure: true }, { text: "Led 12 people.", sure: false }] }],
  skills: [{ name: "Go", group: "Backend", roles: ["Examplecorp"], sure: true }], projects: [], education: [],
  numbers: [{ number: "3", text: "Built 3 things in Go." }, { number: "12", text: "Led 12 people." }],
};
// The script checks that a message comes from its parent window, which openPage passes in.
function start() {
  const p = openPage();
  p.button = (text, n = 0) => p.list.all().filter(x => x.tag === "button" && x.textContent === text)[n];
  p.click = (text, n) => { assert.ok(p.button(text, n), `no button ${text}`); p.button(text, n).onclick(); };
  p.type = (id, v) => { p.id(id).value = v; p.id(id).on.input(); };
  p.tell = m => p.on.message({ source: p.parent, data: { jitb: 1, ...m } });
  p.last = () => p.sent.at(-1);
  return p;
}
function review() {
  const p = start();
  p.type("f-text", "A resume. ".repeat(20)); p.click("Read my resume");
  assert.equal(p.last().type, "ask");
  p.tell({ type: "draft", draft: structuredClone(DRAFT) });
  return p;
}
const saved = p => p.last().data.changes.resume;

await runTests({
  "a short text is not sent"() {
    const p = start(); p.type("f-text", "hello"); p.click("Read my resume");
    assert.equal(p.sent.some(m => m.type === "ask"), false); assert.match(p.list.textContent, /too short/);
  },
  "what the user confirmed is what is saved"() {
    const p = review();
    const depth = p.list.all().find(n => n.attrs["aria-label"] === "How well you know Go");
    depth.value = "strong"; depth.on.change();
    p.click("Remove", 1);
    const twelve = p.list.all().filter(n => n.attrs.type === "checkbox").at(-1);
    twelve.checked = false; twelve.on.change();
    p.click("Save to my profile");
    const r = saved(p);
    assert.equal(r.skills[0].depth, "strong"); assert.equal(r.work[0].bullets.length, 1);
    assert.deepEqual([r.numbers, r.refused], [["3"], ["12"]]);
  },
  "a marked bullet is not confirmed until ticked or rewritten"() {
    const p = review(); p.click("Save to my profile");
    assert.equal(saved(p).work[0].bullets[1].ok, undefined);
    const area = p.list.all().filter(n => n.tag === "textarea").at(-1);
    area.value = "Led 2 people."; area.on.input(); p.click("Save to my profile");
    assert.deepEqual([saved(p).work[0].bullets[1].text, saved(p).work[0].bullets[1].ok], ["Led 2 people.", true]);
  },
  "renaming a company keeps its skills with it"() {
    const p = review(); p.type("w0-company", "Testco"); p.click("Save to my profile");
    assert.deepEqual([saved(p).work[0].company, saved(p).skills[0].roles], ["Testco", ["Testco"]]);
  },
  "a late message does not take the review away"() {
    const p = review(); p.tell({ type: "failed", error: "late" });   // not waiting any more
    assert.match(p.list.textContent, /Check what Claude found/);
  },
  "when Claude cannot be asked the command is offered"() {
    const p = start(); p.type("f-text", "A resume. ".repeat(20)); p.click("Read my resume");
    p.tell({ type: "failed", error: "Not here.", stuck: true });
    p.click("Copy the command"); assert.deepEqual([p.last().type, p.last().text], ["copy", "/jobinthebag:setup"]);
  },
  "a failure keeps the text"() {
    const p = start(), text = "A resume. ".repeat(20); p.type("f-text", text); p.click("Read my resume");
    p.tell({ type: "failed", error: "Try again later." });
    assert.equal(p.id("f-text").value, text); assert.match(p.list.textContent, /Try again later/);
  },
});
