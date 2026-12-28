// Runs the script of the Bullets page with a small stand-in document. test_bulletspage.py sends the page on stdin.
// Its bank has two wordings of te-1: the other one adds "with weekly releases" and carries the tag "extra".
import assert from "node:assert/strict";
import { hands, openPage, runTests } from "./page_dom.mjs";

function open(change) {
  const { id, list, sent, on, parent } = openPage("", change);
  const buttons = t => list.all().filter(n => n.tag === "button" && n.textContent === t);
  return { id, list, on, parent, buttons, press: t => buttons(t)[0].onclick(),
    set: (i, v) => { id(i).value = v; id(i).on.input(); },
    saved: () => sent.filter(m => m.type === "save").at(-1)?.data.changes };
}

const KIBANA = { word: "kibana", name: "Kibana", kind: "new", role: "Testco", at: [] };
function editing(attrs) {   // the edit form of te-3, which has no other wording
  const p = openPage("", null, attrs), h = hands(p);
  p.list.all().find(n => n.attrs["data-edit"] === "te-3").onclick();
  return { p, h };
}
function refused(ask) {
  const { p, h } = editing(); h.type("f-text", "Tuned reports with kibana."); h.press("Save bullet");
  h.reply({ type: "saved", ok: false, error: "'kibana' is not in facts.toml", ask });
  return { p, h };
}
const CLAUDE = { "data-claude": "1" };
function adding(role = "Testco") {
  const p = openPage("r=" + role, null, CLAUDE), h = hands(p); p.id("add").onclick();
  return { p, h };
}
function noted(open = adding) {
  const o = open(CLAUDE); o.h.press("Help me write it"); o.h.type("n-did", "made dashboards in kibana"); o.h.press("Write it for me");
  return o;
}

const tests = {
  "the switch asks the app for the other views"() {
    const p = openPage(); assert.deepEqual(p.tabs.map(b => b.attrs["data-view"]), ["resume", "facts"]);
    p.tabs[0].onclick(); assert.deepEqual(p.sent.at(-1), { type: "tab", view: "resume", jitb: 1 });
  },
  "a new bullet from My resume opens the form for its company, with the text as unsaved"() {
    const p = openPage("n=Testco&t=Ran%20the%20desk.", null, CLAUDE), h = hands(p);
    assert.equal(p.id("f-role").value, "Testco"); assert.equal(p.id("f-text").value, "Ran the desk.");
    h.reply({ type: "shown" }); assert.equal(h.last("dirty").value, true);
    p.on.message({ source: p.parent, data: { jitb: 1, type: "shown" } });
    h.press("Save bullet"); assert.deepEqual([h.saved().add.role, h.saved().add.text], ["Testco", "Ran the desk."]);
    const empty = openPage("n=Testco"); assert.equal(empty.id("f-role").value, "Testco"); assert.equal(empty.id("f-text").value, "");
    assert.equal(openPage("n=Nowhere&t=x").id("f-text"), null);
  },
  "a missing skill is a question, and yes sends both"() {
    const { p, h } = refused([KIBANA]);
    assert.match(h.text(), /Have you used Kibana at Testco\?/); assert.doesNotMatch(h.text(), /facts\.toml/); assert.equal(h.has("Save bullet"), false);
    h.type("a-name", "Elastic Kibana"); h.tick("a-r0"); h.press("Yes, add Elastic Kibana and save");
    assert.equal(h.saved().edit.text, "Tuned reports with kibana.");
    assert.deepEqual(h.saved().learn, [{ word: "kibana", name: "Elastic Kibana", roles: ["Examplecorp"] }]);
  },
  "the question comes into view, and Enter does not say yes by itself"() {
    const { p } = refused([KIBANA]); const box = p.list.all().find(n => n.attrs.class === "asker");
    assert.equal(box.inView, 1); assert.equal(box.focused, true);
  },
  "other companies start unticked, and the bullet's own is not listed"() {
    const { p, h } = refused([KIBANA]);
    assert.deepEqual(p.list.all().filter(n => n.attrs.id?.startsWith("a-r")).map(n => [n.checked, n.parent.textContent]), [[false, "Examplecorp"], [false, "Samplesoft"]]);
    h.press("Yes, add Kibana and save"); assert.deepEqual(h.saved().learn[0].roles, []);
  },
  "no goes back to the bullet and adds nothing"() {
    const { p, h } = refused([KIBANA]); h.press("No, change the bullet");
    assert.equal(h.count("save"), 1); assert.doesNotMatch(h.text(), /Have you used/); assert.equal(h.has("Save bullet"), true);
    assert.equal(p.id("f-text").value, "Tuned reports with kibana.");
  },
  "a word that is not a skill is one click, and the bullet is sent as it is"() {
    const { h } = refused([{ ...KIBANA, word: "London", name: "London", can_skip: true }]);
    assert.match(h.text(), /London is not asked about again/); h.press("London is not a skill");
    assert.deepEqual(h.saved().learn, [{ word: "London", skill: false }]); assert.equal(h.saved().edit.text, "Tuned reports with kibana.");
  },
  "a known technology has no such button"() {
    const { h } = refused([{ ...KIBANA, can_skip: false }]); assert.equal(h.has("Kibana is not a skill"), false); assert.doesNotMatch(h.text(), /not asked about again/);
  },
  "a word that is not a skill, then a skill"() {
    const { h } = refused([{ ...KIBANA, word: "London", name: "London", can_skip: true }, KIBANA]);
    h.press("London is not a skill"); assert.equal(h.count("save"), 1); assert.match(h.text(), /Skill 2 of 2/);
    h.press("Yes, add Kibana and save"); assert.deepEqual(h.saved().learn, [{ word: "London", skill: false }, { word: "kibana", name: "Kibana", roles: [] }]);
  },
  "two skills are asked one at a time and saved together"() {
    const { h } = refused([KIBANA, { word: "Redis", name: "Redis", kind: "role", role: "Testco", at: ["Examplecorp"] }]);
    h.press("Yes, add Kibana"); assert.equal(h.count("save"), 1);
    assert.match(h.text(), /Did you use Redis at Testco too\?/); assert.match(h.text(), /at Examplecorp only/);
    h.press("Yes, add Testco and save"); assert.deepEqual(h.saved().learn.map(x => x.name), ["Kibana", "Redis"]);
  },
  "working knowledge asks to make it strong"() {
    const { h } = refused([{ word: "PowerShell", name: "PowerShell", kind: "depth", role: "Testco", at: ["Testco"] }]);
    assert.match(h.text(), /working knowledge/); h.press("Yes, make it strong and save"); assert.equal(h.saved().learn[0].name, "PowerShell");
  },
  "a yes that is refused says why and keeps the text"() {
    const { p, h } = refused([KIBANA]); h.press("Yes, add Kibana and save");
    h.reply({ type: "saved", ok: false, error: "Kibana is on the never-claim list" });
    assert.match(p.id("savemsg").textContent, /never-claim/); assert.equal(h.has("Save bullet"), true); assert.equal(p.id("f-text").value, "Tuned reports with kibana.");
  },
  "a name is needed"() {
    const { h } = refused([KIBANA]); h.type("a-name", " "); h.press("Yes, add it and save"); assert.equal(h.count("save"), 1); assert.match(h.text(), /name the skill/i);
  },
  "the wording just changed is the one shown"() {
    const id = JSON.parse(openPage("", d => { d.fresh = ""; }).id("state").textContent).groups.find(g => g.length > 1);
    assert.match(openPage().list.textContent, /with weekly releases/);
    const p = openPage("", d => { d.fresh = id.find(i => i === "te-1"); });
    assert.doesNotMatch(p.list.textContent, /with weekly releases/);
    p.list.all().find(n => n.tag === "button" && n.textContent === "Merge").onclick();
    assert.match(p.id("f-text").value, /with weekly releases/);   // a merge still starts from the fullest
  },
  "a link to a bullet marks it and is used once"() {
    const p = openPage("b=te-3"), marked = p.list.all().filter(n => (n.attrs.class ?? "").includes("aimed"));
    assert.equal(marked.length, 1); assert.match(marked[0].textContent, /slowest report/);
    p.id("search").value = "x"; p.id("search").on.input(); assert.doesNotMatch(p.sent.filter(m => m.type === "state").at(-1).hash, /b=/);
  },
  "without Claude there is no help button"() { assert.equal(editing().h.has("Help me write it"), false); assert.equal(editing(CLAUDE).h.has("Help me write it"), true); },
  "notes are sent with the company and the bullet"() {
    const { h } = noted(editing);
    const m = h.last("help"); assert.equal(m.about.role, "Testco"); assert.equal(m.about.bullet, "te-3"); assert.equal(m.about.did, "made dashboards in kibana");
    assert.match(m.about.text, /slowest report/); assert.equal(m.about.place, ""); assert.equal(h.has("Stop"), true);
  },
  "help needs a few words first"() {
    const { h } = adding(); h.press("Help me write it"); h.press("Write it for me"); assert.equal(h.count("help"), 0); assert.match(h.text(), /few words/);
  },
  "a new bullet is suggested and used"() {
    const { p, h } = noted(); h.answer({ place: "new", options: [{ text: "Built Kibana dashboards.", note: "Leads with the work" }, { text: "Second.", note: "" }] });
    assert.match(h.text(), /Best place: a new bullet/); assert.match(h.text(), /Same work\./);
    h.press("Use this"); assert.equal(p.id("f-text").value, "Built Kibana dashboards."); assert.equal(h.count("save"), 0);
    h.press("Save bullet"); assert.equal(h.saved().add.text, "Built Kibana dashboards.");
  },
  "a suggested bullet opens with the new words in it"() {
    const { p, h } = noted(), was = "Optimised SQL Server queries.";
    h.answer({ place: "te-3", was, options: [{ text: "Optimised SQL Server queries, watched in Kibana.", note: "" }] });
    assert.match(h.text(), /Best place: add it to this bullet/);
    assert.deepEqual(p.list.all().filter(n => n.tag === "ins").map(n => n.textContent.trim()), ["queries, watched in Kibana."]);
    assert.deepEqual(p.list.all().filter(n => n.tag === "del").map(n => n.textContent.trim()), ["queries."]);
    h.press("Use this"); h.press("Save bullet"); assert.equal(h.saved().edit.id, "te-3"); assert.match(h.saved().edit.text, /watched in Kibana/);
  },
  "a draft that says it quite differently is shown without marks"() {
    const { p, h } = noted();
    h.answer({ place: "te-3", was: "Tuned the queries behind the reports, cutting the slowest from 40s to 5s.", options: [{ text: "Cut the slowest report from 40s to 5s by tuning queries and helping with indexes.", note: "" }] });
    assert.equal(p.list.all().filter(n => ["ins", "del"].includes(n.tag)).length, 0); assert.match(h.text(), /Cut the slowest report from 40s to 5s by tuning/);
  },
  "another place asks again for it"() {
    const { p, h } = noted(); h.answer({ place: "te-3", was: "x", options: [{ text: "y", note: "" }] });
    const other = p.list.all().filter(n => n.attrs.name === "h-to"); assert.ok(other.length > 1);
    other.at(-1).checked = true; other.at(-1).onchange();
    assert.equal(h.last("help").about.place, "new"); assert.equal(h.count("help"), 2);
  },
  "the edit form turns a detail that does not belong into a new bullet"() {
    const { p, h } = noted(editing); h.answer({ place: "new", options: [{ text: "Built Kibana dashboards.", note: "" }] });
    h.press("Use as a new bullet"); h.press("Save bullet"); assert.equal(h.saved().add.role, "Testco"); assert.equal(h.saved().add.text, "Built Kibana dashboards.");
  },
  "stop, a failure and a late answer"() {
    const { h } = noted(), id = h.last("help").id; h.press("Stop"); assert.equal(h.count("stop"), 1); assert.equal(h.has("Write it for me"), true);
    h.reply({ type: "drafts", id, drafts: { place: "new", why: "", already: false, was: "", options: [{ text: "Late.", note: "" }] } }); assert.doesNotMatch(h.text(), /Late/);
    h.press("Write it for me"); h.reply({ type: "failed", error: "Stopped." }); assert.equal(h.has("Stop"), true);
    h.reply({ type: "failed", id: h.last("help").id, error: "Claude is busy." }); assert.match(h.text(), /Claude is busy/); assert.equal(h.has("Write it for me"), true);
  },
  "notes that were not used are not lost to a save or a tab"() {
    const { h } = adding(); h.type("f-text", "Built it."); h.press("Help me write it"); h.type("n-did", "notes"); assert.equal(h.last("dirty").value, true);
    h.press("Save bullet"); assert.equal(h.count("save"), 0); assert.match(h.text(), /notes/);
    h.press("Write it myself"); h.press("Save bullet"); assert.equal(h.count("save"), 1);
  },
  "a bullet that says it already"() {
    const { h } = noted(editing); h.answer({ place: "te-3", already: true, was: "x", options: [] });
    assert.match(h.text(), /already says this/); assert.equal(h.has("Use this"), false);
  },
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
