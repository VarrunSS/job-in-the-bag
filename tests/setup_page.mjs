// Runs the script of the setup page with a stand-in document. Started by test_setuppage.py, which sends the page.
import assert from "node:assert/strict";
import { openPage, runTests } from "./page_dom.mjs";

const DRAFT = {
  name: "Alex Sample", headline: "Developer", summary: "Builds things.", email: "", phone: "", city: "", link: "", unsure: [],
  left_out: ["Certifications"],
  work: [{ id: "j1", renamed: false, company: "Examplecorp", position: "Developer", start: "2020", end: "", location: "", tech: [], unsure: [],
    bullets: [{ text: "Built 3 things in Go.", sure: true }, { text: "Led 12 people.", sure: false }] }],
  skills: [{ name: "Go", group: "Backend", roles: ["j1"], sure: true }], projects: [], education: [],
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
function review(change = () => {}) {
  const p = start();
  p.type("f-text", "A resume. ".repeat(20)); p.click("Read my resume");
  assert.equal(p.last().type, "ask");
  const draft = structuredClone(DRAFT); change(draft);
  p.tell({ type: "draft", draft });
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
    const twelve = p.list.all().filter(n => n.attrs.type === "checkbox").at(-1);   // the numbers come last
    twelve.checked = false; twelve.on.change();
    p.click("Save to my profile");
    const r = saved(p);
    assert.equal(r.skills[0].depth, "strong"); assert.equal(r.work[0].bullets.length, 1);
    assert.deepEqual([r.numbers, r.refused], [["3"], ["12"]]);
  },
  "a marked bullet is not confirmed until ticked or rewritten"() {
    const p = review(); p.click("Save to my profile");
    assert.equal(saved(p).work[0].bullets[1].ok, undefined);
    const area = p.list.all().filter(n => n.tag === "textarea").at(-1);   // the marked one
    area.value = "Led 2 people."; area.on.input(); p.click("Save to my profile");
    assert.deepEqual([saved(p).work[0].bullets[1].text, saved(p).work[0].bullets[1].ok], ["Led 2 people.", true]);
  },
  "renaming a company keeps its skills with it"() {
    const p = review(); p.type("w0-company", "Testco"); p.click("Save to my profile");
    assert.deepEqual([saved(p).work[0].company, saved(p).skills[0].roles], ["Testco", ["j1"]]);
  },
  "a marked field is confirmed by ticking or typing, and only then"() {
    const p = review(d => { d.unsure = ["headline", "city"]; d.city = "Mars"; d.work[0].unsure = ["end"]; });
    p.click("Save to my profile");
    assert.deepEqual([saved(p).ok, saved(p).work[0].ok], [{}, {}]);
    assert.match(p.list.textContent, /No end date found\. I work here now/);
    p.type("d-headline", "Lead"); p.type("w0-end", "2022"); p.click("Save to my profile");
    assert.deepEqual([saved(p).ok, saved(p).work[0].ok], [{ headline: true }, { end: true }]);
  },
  "skills can be added and removed, also when Claude found none"() {
    const p = review(d => { d.skills = []; });
    p.id("f-skill").value = "Rust"; p.click("+ Add");
    p.click("Save to my profile");
    assert.deepEqual(saved(p).skills.map(s => [s.name, s.roles]), [["Rust", []]]);
    const any = p.list.all().find(n => n.tag === "label" && n.textContent === "Not tied to one job").kids[0];
    any.checked = true; any.on.change(); p.click("Save to my profile");
    assert.deepEqual(saved(p).skills[0].roles, ["*"]);
    p.list.all().find(n => n.attrs["aria-label"] === "Remove Rust").onclick(); p.click("Save to my profile");
    assert.deepEqual(saved(p).skills, []);
  },
  "sections that are left out are named, and Back keeps the review"() {
    const p = review(); assert.match(p.list.textContent, /also has Certifications/);
    p.type("d-city", "York"); p.click("Back"); p.click("Back to the review"); assert.equal(p.id("d-city").value, "York");
  },
  "the review keeps the text it was made from"() {
    const p = review(); p.click("Back"); p.click("Choose another file"); p.type("f-text", "Someone else. ".repeat(20));
    p.click("Back to the review"); p.click("Save to my profile");
    assert.equal(saved(p).text, "A resume. ".repeat(20));
  },
  "a new start date does not bring back a question about the end"() {
    let p = review(); p.type("w0-start", "2019"); p.click("Save to my profile");
    assert.deepEqual(saved(p).work[0].ok, { end: true, start: true });
    p = review(d => { d.work[0].unsure = ["end"]; }); p.type("w0-start", "2019"); p.click("Save to my profile");
    assert.deepEqual(saved(p).work[0].ok, { start: true });   // that one was asked, and is still open
  },
  "a backup is offered only when there is one"() {
    const p = start(); assert.doesNotMatch(p.list.textContent, /You have a backup/);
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
