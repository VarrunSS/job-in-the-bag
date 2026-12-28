// Runs the script of the setup page with a stand-in document. Started by test_setuppage.py, which sends the page.
import assert from "node:assert/strict";
import { openPage, runTests } from "./page_dom.mjs";

const DRAFT = {
  name: "Alex Sample", headline: "Developer", summary: "Builds things.", email: "", phone: "", city: "", link: "", authorization: "", unsure: [],
  work: [{ id: "j1", renamed: false, company: "Examplecorp", position: "Developer", start: "2020-02", end: "", location: "", tech: [], unsure: [],
    bullets: [{ text: "Built 3 things in Go.", sure: true, skills: ["Go"] }, { text: "Led 12 people.", sure: true, skills: [] }] }],
  skills: [{ name: "Go", group: "Backend", roles: ["j1"], sure: true }], projects: [], education: [], sections: [],
  numbers: [{ number: "3", text: "Built 3 things in Go." }, { number: "12", text: "Led 12 people." }],
};
// The script checks that a message comes from its parent window, which openPage passes in.
function start(change) {
  const p = openPage("", change);
  const named = b => b.attrs["aria-label"] ?? b.textContent;
  p.button = (text, n = 0) => p.list.all().filter(x => x.tag === "button" && (x.textContent === text || named(x) === text))[n];
  p.click = (text, n) => { assert.ok(p.button(text, n), `no button ${text}`); p.button(text, n).onclick(); };
  p.type = (id, v) => { assert.ok(p.id(id), `no field ${id}`); p.id(id).value = v; p.id(id).on.input(); };
  p.box = (label, n = 0) => { const b = p.list.all().filter(x => x.tag === "label" && x.textContent === label)[n].kids[0]; b.checked = !b.checked; b.on.change(); };
  p.tell = m => p.on.message({ source: p.parent, data: { jitb: 1, ...m } });
  p.last = () => p.sent.at(-1);
  p.h2 = () => p.id("now").textContent;
  p.next = () => p.id("next").onclick();
  p.kept = () => p.sent.filter(m => m.type === "keep").at(-1).page;
  p.text = () => p.list.textContent;
  p.to = name => { for (let i = 0; i < 12 && p.h2() !== name; i++) { const was = p.h2(); p.next(); assert.notEqual(p.h2(), was, `stuck at ${was}: ${p.id("savemsg").textContent}`); } assert.equal(p.h2(), name); };
  p.save = () => { p.to("The rest of your resume"); p.click("Save my resume"); assert.equal(p.last().type, "save", p.id("savemsg").textContent); return p.last().data.changes.resume; };
  return p;
}
const RESUME = "A resume. ".repeat(20);
function review(change = () => {}) {
  const p = start();
  p.type("f-text", RESUME); p.click("Read my resume");
  assert.equal(p.last().type, "ask");
  const draft = structuredClone(DRAFT); change(draft);
  p.tell({ type: "draft", draft });
  return p;
}
const EVERY = "Which of these did you use in every job?";
const SKILLS = "Which skills do you know well?", NUMBERS = "Can you explain these numbers?", REST = "The rest of your resume";

await runTests({
  "a short text is not sent"() {
    const p = start(); p.type("f-text", "hello"); p.click("Read my resume");
    assert.equal(p.sent.some(m => m.type === "ask"), false); assert.match(p.text(), /too short/);
  },
  "waiting shows what is going on and for how long"() {
    const p = start(); p.type("f-text", RESUME); p.click("Read my resume");
    assert.match(p.text(), /Your text is ready.*Claude is sorting your jobs.*0 seconds so far.*Check every line/); assert.doesNotMatch(p.text(), /%/);
  },
  "the review goes one step at a time and is kept after each"() {
    const p = review(), seen = [];
    assert.equal(p.kept().at, "about");   // at once: reading it again would cost the user
    for (let i = 0; i < 5; i++) { seen.push([p.h2(), p.kept().at]); if (i < 4) p.next(); }
    assert.deepEqual(seen, [["About you", "about"], ["Examplecorp", "job:0"], [SKILLS, "skills"], [NUMBERS, "numbers"], [REST, "rest"]]);
    assert.match(p.text(), /Numbers are done/); p.click("Back"); assert.equal(p.h2(), NUMBERS);
  },
  "what is already right is saved as it was read"() {
    const p = review(); p.to(SKILLS); p.click("Go");
    const r = p.save();
    assert.deepEqual([r.text, r.skills[0].depth, r.numbers, r.refused], [RESUME, "strong", ["3", "12"], []]);
  },
  "a review that was not finished goes on where it stopped"() {
    const p = review(); p.to(SKILLS); p.click("Go"); p.next();
    const page = JSON.parse(JSON.stringify(p.kept()));
    const q = start(s => { s.kept = page; });
    assert.equal(q.h2(), NUMBERS); assert.match(q.text(), /Welcome back/);
    const r = q.save(); assert.deepEqual([r.text, r.skills[0].depth], [RESUME, "strong"]);
  },
  "finish later keeps what was typed first"() {
    const p = review(); p.click("Add city"); p.type("d-city", "York"); p.click("Finish later");
    assert.equal(p.last().type, "tab"); assert.equal(p.kept().draft.city, "York");
  },
  "a skill that is not picked is working knowledge, and says what that costs"() {
    const p = review(d => { d.skills.push({ name: "Rust", group: "Backend", roles: ["j1"], sure: true }); });
    p.to(SKILLS); assert.match(p.id("sum").textContent, /0 known well, 2 working knowledge\. 1 bullet names a skill you have not picked, so it will not be used: Go\./);
    p.click("Go"); assert.equal(p.id("sum").textContent, "1 known well, 1 working knowledge.");
    assert.deepEqual(p.save().skills.map(s => s.depth), ["strong", "working"]);
  },
  "a skill that is not in the resume is left out unless picked"() {
    for (const pick of [false, true]) {
      const p = review(d => { d.skills.push({ name: "Rust", group: "Backend", roles: ["j1"], sure: false }); });
      p.to(SKILLS); if (pick) p.click("Rust");
      assert.deepEqual(p.save().skills.map(s => [s.name, s.depth]), pick ? [["Go", "working"], ["Rust", "working"]] : [["Go", "working"]]);
    }
  },
  "a skill can be marked not true, given years, or removed"() {
    const p = review(d => { d.skills.push({ name: "Rust", group: "Backend", roles: ["j1"], sure: true }, { name: "Perl", group: "Backend", roles: ["j1"], sure: true }); });
    p.to(SKILLS); p.click("Edit skills"); p.click("Edit Rust");
    p.id("s1").value = "no"; p.id("s1").on.change(); p.click("Done"); p.click("Edit Perl"); p.click("Remove Perl");
    p.click("Edit Go"); const y = p.list.all().find(n => n.attrs["aria-label"] === "Years of Go, optional"); y.value = "0"; y.on.input();
    p.next(); assert.match(p.id("savemsg").textContent, /whole number/); y.value = "4"; y.on.input(); p.next();
    assert.equal(p.h2(), SKILLS); assert.equal(p.button("Rust"), undefined);
    assert.deepEqual(p.save().skills.map(s => [s.name, s.depth, s.years]), [["Go", "working", 4], ["Rust", "no", undefined]]);
  },
  "a skill used in every job takes one tap, and only the others ask for jobs"() {
    const p = review(d => { d.work.push({ ...structuredClone(d.work[0]), id: "j2", company: "Testco" }); d.skills.push(...["OOP", "SOLID", "Rust"].map(name => ({ name, group: "Tools", roles: [], sure: true }))); });
    const on = (text, n) => p.button(text, n).attrs["aria-pressed"];
    p.to(EVERY); assert.match(p.text(), /true for all 2 jobs/); assert.equal(p.button("Go"), undefined);   // its job is known
    assert.deepEqual(["OOP", "SOLID", "Rust"].map(x => on(x)), ["false", "false", "false"]);   // nothing is claimed for the user
    p.click("All of these"); p.click("Rust"); assert.deepEqual([on("OOP"), on("Rust")], ["true", "false"]);
    assert.doesNotMatch(p.text(), /Skills are done/); p.next();
    assert.equal(p.h2(), "Where did you use Rust?"); assert.equal(p.button("OOP"), undefined);
    p.next(); assert.match(p.id("savemsg").textContent, /Choose a job for Rust, or leave it out/);
    p.click("Rust: Testco"); p.click("Rust: Examplecorp"); p.click("Rust: Examplecorp"); assert.equal(on("Rust: Testco"), "true"); assert.equal(on("Rust: Examplecorp"), "false");
    p.click("Back"); assert.equal(p.h2(), EVERY); assert.equal(on("SOLID"), "true");
    assert.deepEqual(p.save().skills.map(s => [s.name, s.roles]), [["Go", ["j1"]], ["OOP", ["*"]], ["SOLID", ["*"]], ["Rust", ["j2"]]]);
  },
  "a review kept on the old list of jobs goes on with the new question"() {
    const p = review(d => { d.work.push({ ...structuredClone(d.work[0]), id: "j2", company: "Testco" }); d.skills[0].roles = []; }); p.to(EVERY);
    const page = JSON.parse(JSON.stringify(p.kept())); page.at = "places"; page.draft.skills[0].asked = true;
    assert.equal(start(s => { s.kept = page; }).h2(), EVERY);
  },
  "when all were used in every job nothing more is asked"() {
    const p = review(d => { d.work.push({ ...structuredClone(d.work[0]), id: "j2", company: "Testco" }); d.skills[0].roles = []; });
    p.to(EVERY); p.click("Go"); p.next(); assert.equal(p.h2(), NUMBERS);
  },
  "a skill can be from outside a job, or left out"() {
    const p = review(d => { d.work.push({ ...structuredClone(d.work[0]), id: "j2", company: "Testco" }); d.skills.push({ name: "Rust", group: "Tools", roles: [], sure: true }, { name: "Perl", group: "Tools", roles: [], sure: true }); });
    p.to("Where did you use the other 2?"); p.click("Rust: Testco"); p.click("Rust: Not at a job"); assert.equal(p.button("Rust: Testco").attrs["aria-pressed"], "false");
    p.click("Leave out Perl");
    assert.deepEqual(p.save().skills.map(s => [s.name, s.roles]), [["Go", ["j1"]], ["Rust", ["-"]]]);
    p.to(REST); while (p.h2() !== SKILLS) p.click("Back");
    p.to("Where did you use Perl?");   // asked again, as nothing is left out for good by going back
  },
  "at least one skill stays"() {
    const p = review(d => { d.skills[0].roles = []; });
    p.to("Did you use these at Examplecorp?"); p.next(); p.click("Leave out Go"); p.next(); assert.match(p.id("savemsg").textContent, /Keep at least one skill/);
  },
  "with one job it is asked by name"() {
    const p = review(d => { d.skills = []; });
    p.to(SKILLS); p.next(); assert.match(p.id("savemsg").textContent, /at least one skill/);
    p.id("f-skill").value = "Rust"; p.click("+ Add"); p.next();
    assert.equal(p.h2(), "Did you use these at Examplecorp?"); p.click("Rust");
    assert.deepEqual(p.save().skills.map(s => [s.name, s.roles]), [["Rust", ["j1"]]]);
  },
  "where a skill was used can be changed later"() {
    const p = review(d => { d.work.push({ ...structuredClone(d.work[0]), id: "j2", company: "Testco" }); });
    p.to(SKILLS); p.click("Edit skills"); p.click("Edit Go"); p.click("Go: Every job");
    assert.equal(p.button("Go: Examplecorp").attrs["aria-pressed"], "false"); p.click("Done"); assert.match(p.text(), /Working knowledge\. every job/);
    p.next(); assert.deepEqual(p.save().skills[0].roles, ["*"]);
  },
  "a marked bullet stops the step until it is confirmed or rewritten"() {
    for (const typed of [false, true]) {
      const p = review(d => { d.work[0].bullets[1].sure = false; });
      p.to("Examplecorp"); p.next(); assert.equal(p.h2(), "Examplecorp"); assert.match(p.id("savemsg").textContent, /marked questions/);
      if (typed) { p.click("Edit bullet 2 of Examplecorp"); p.type("b0-1", "Led 2 people."); } else p.click("Yes, right");
      const b = p.save().work[0].bullets[1]; assert.deepEqual([b.text, b.ok], [typed ? "Led 2 people." : "Led 12 people.", true]);
    }
  },
  "bullets can be added and removed"() {
    const p = review(); p.to("Examplecorp");
    p.click("Edit bullet 1 of Examplecorp"); p.click("Remove bullet 1 of Examplecorp");
    p.click("+ Add a bullet"); p.type("b0-1", "Ran a guild."); p.click("+ Add a bullet");   // the last one stays empty
    assert.deepEqual(p.save().work[0].bullets.map(b => b.text), ["Led 12 people.", "Ran a guild."]);
  },
  "a job without what a resume needs is not passed"() {
    const p = review(d => { d.work[0].start = "soon"; }); p.to("Examplecorp"); p.next();
    assert.match(p.id("savemsg").textContent, /2022-03 or 2022/); p.type("w0-start", "2019");
    assert.equal(p.save().work[0].start, "2019");
  },
  "renaming a company keeps its skills with it"() {
    const p = review(); p.to("Examplecorp"); p.click("Edit job"); p.type("w0-company", "Testco");
    const r = p.save(); assert.deepEqual([r.work[0].company, r.skills[0].roles], ["Testco", ["j1"]]);
  },
  "a removed job takes its skills' ticks along"() {
    const p = review(d => { d.work.push({ ...structuredClone(d.work[0]), id: "j2", company: "Testco" }); d.skills[0].roles = ["j1", "j2"]; });
    p.to("Testco"); p.click("Edit job"); p.click("Remove this job"); assert.equal(p.h2(), "Examplecorp");
    const r = p.save(); assert.deepEqual([r.work.length, r.skills[0].roles], [1, ["j1"]]);
  },
  "a marked field is confirmed by the button or by typing, and only then"() {
    const p = review(d => { d.unsure = ["headline", "city"]; d.city = "Mars"; d.work[0].unsure = ["end"]; });
    p.next(); assert.equal(p.h2(), "About you");
    p.click("Yes, right"); p.click("Edit city"); p.type("d-city", "York"); p.next();
    assert.match(p.text(), /No end date found\./); p.next(); assert.equal(p.h2(), "Examplecorp");
    p.click("I work here now"); const r = p.save();
    assert.deepEqual([r.ok, r.work[0].ok], [{ headline: true, city: true }, { end: true }]);
  },
  "a missing summary is asked for at once"() {
    const p = review(d => { d.summary = ""; }); p.next(); assert.match(p.id("savemsg").textContent, /Add a summary/);
    p.type("d-summary", "Builds."); assert.equal(p.save().summary, "Builds.");
  },
  "a number that is taken out needs a new sentence"() {
    const p = review(); p.to(NUMBERS); assert.match(p.text(), /Built 3 things in Go\..*3 things/);
    p.click("I can explain 12 people"); p.next(); assert.equal(p.h2(), NUMBERS); assert.match(p.id("savemsg").textContent, /Reword/);
    p.type("n1", "Led the team."); const r = p.save();
    assert.deepEqual([r.work[0].bullets[1].text, r.numbers, r.refused], ["Led the team.", ["3"], ["12"]]);
  },
  "a number is found with its thousands comma"() {
    const p = review(d => { d.work[0].bullets[1].text = "Served 1,200 people."; d.numbers[1] = { number: "1200", text: "Served 1,200 people." }; });
    p.to(NUMBERS); p.click("I can explain 1,200 people"); p.type("n1", "Helped 1,200 people."); p.next();
    assert.equal(p.h2(), NUMBERS); p.type("n1", "Helped 11,200 people."); p.next(); assert.equal(p.h2(), REST);
  },
  "a number is named in the words of its sentence, in the order they are read"() {
    const TEXT = "Lead engineer with 12+ years in Go, the last five delivering to clients. Led 7 engineers building a platform for 1,000+ ACME accountants, and a cross-functional team of 9 taking it to three healthcare customers' own clouds on Go 7 and S3.";
    const p = review(d => { d.work[0].bullets[1].text = TEXT; d.numbers = ["1000+", "5", "3", "12+", "7", "9"].map(number => ({ number, text: TEXT })); });
    p.to(NUMBERS);
    const said = p.list.all().filter(n => (n.attrs["aria-label"] ?? "").startsWith("I can explain ")).map(n => n.textContent);
    assert.deepEqual(said, ["12+ years", "last five", "7 engineers", "1,000+ ACME accountants", "team of 9", "three healthcare customers"]);
    const marks = p.list.all().filter(n => n.tag === "mark");
    assert.deepEqual(marks.map(n => n.textContent), ["12+", "five", "7", "1,000+", "9", "three"]);   // not the 7 of Go 7, nor the 3 of S3
    assert.ok(p.text().includes(TEXT));   // the sentence itself is as it was
  },
  "labels of other shapes"() {
    const cases = [["40%", "Cut costs by 40%.", "40%"], ["12", "Ran a 12-person team.", "12-person team"], ["2x", "Doubled the output.", "Doubled"], ["6", "From 18s to 6 seconds.", "6 seconds"], ["2", "Cut it from 9 seconds to 2 by caching.", "seconds to 2"],
      ["99.9%", "Kept 99.9% uptime across regions.", "99.9% uptime"], ["15", "Fifteen people joined.", "Fifteen people"], ["100", "Served hundreds of users.", "hundreds"]];
    for (const [number, text, label] of cases) {
      const p = review(d => { d.work[0].bullets[1].text = text; d.numbers = [{ number, text }]; });
      p.to(NUMBERS); assert.ok(p.button("I can explain " + label), text);
    }
  },
  "a number written as a word has to go too"() {
    const p = review(d => { d.work[0].bullets[1].text = "Ran five teams."; d.numbers = [{ number: "5", text: "Ran five teams." }]; });
    p.to(NUMBERS); p.click("I can explain five teams"); assert.match(p.text(), /Say it without five/);
    p.type("n0", "Led five teams."); p.next(); assert.equal(p.h2(), NUMBERS); assert.match(p.id("savemsg").textContent, /Reword/);
    p.type("n0", "Led several teams."); p.next(); assert.equal(p.h2(), REST);
  },
  "a sentence that is gone is not asked about"() {
    const p = review(); p.to("Examplecorp"); p.click("Edit bullet 2 of Examplecorp"); p.click("Remove bullet 2 of Examplecorp");
    p.to(NUMBERS); assert.doesNotMatch(p.text(), /Led 12/);
  },
  "projects can be added, also when the resume has none"() {
    const p = review(); p.to(REST); p.click("+ Add a project"); p.type("projects0-1", "A planner"); p.next();
    assert.match(p.id("savemsg").textContent, /project a name/);
    p.type("projects0-0", "Tool"); p.type("projects0-2", "Used by 30 people.\n\n Free. "); p.click("+ Add a project");   // the second stays empty
    const r = p.save(); assert.equal(r.projects.length, 1); const x = r.projects[0];
    assert.deepEqual([x.name, x.description, x.bullets, x.ok], ["Tool", "A planner", ["Used by 30 people.", "Free."], true]);
  },
  "other sections are printed unless turned off"() {
    const change = d => {
      Object.assign(d, { authorization: "Citizen", sections: [{ name: "Languages", lines: ["English"], sure: true }, { name: "Awards", lines: ["Best"], sure: false }],
        projects: [{ name: "Tool", description: "", bullets: [], sure: true }] }); };
    let p = review(change); p.to(REST); p.next(); assert.match(p.id("savemsg").textContent, /marked questions/);
    p.click("Print Awards on your resumes"); let r = p.save();
    assert.deepEqual([r.authorization, r.sections.map(s => s.name), r.projects.length], ["Citizen", ["Languages"], 1]);
    p = review(change); p.to(REST); p.click("Yes, right"); p.click("Print work authorization on your resumes"); p.click("Print Tool on your resumes"); r = p.save();
    assert.deepEqual([r.authorization, r.sections.map(s => s.name), r.projects.length], ["", ["Languages", "Awards"], 0]);
  },
  "the review keeps the text it was made from"() {
    const p = review(); p.click("Back"); p.click("Choose another file"); p.type("f-text", "Someone else. ".repeat(20));
    p.click("Back to the review"); assert.equal(p.save().text, RESUME);
  },
  "a new start date does not bring back a question about the end"() {
    let p = review(); p.to("Examplecorp"); p.click("Edit job"); p.type("w0-start", "2019");
    assert.deepEqual(p.save().work[0].ok, { end: true, start: true });
    p = review(d => { d.work[0].unsure = ["end"]; }); p.to("Examplecorp"); p.type("w0-start", "2019"); p.next();
    assert.equal(p.h2(), "Examplecorp");   // that one was asked, and is still open
  },
  "a refused save says why and keeps the step"() {
    const p = review(); p.save(); p.tell({ type: "saved", ok: false, error: "a run is open" });
    assert.match(p.id("savemsg").textContent, /Not saved: a run is open/); assert.equal(p.h2(), REST);
  },
  "a backup is offered only when there is one"() {
    const p = start(); assert.doesNotMatch(p.text(), /You have a backup/);
  },
  "a late message does not take the review away"() {
    const p = review(); p.tell({ type: "failed", error: "late" });   // not waiting any more
    assert.equal(p.h2(), "About you");
  },
  "when Claude cannot be asked the command is offered"() {
    const p = start(); p.type("f-text", RESUME); p.click("Read my resume");
    p.tell({ type: "failed", error: "Not here.", stuck: true });
    p.click("Copy the command"); assert.deepEqual([p.last().type, p.last().text], ["copy", "/jobinthebag:setup"]);
  },
  "a failure keeps the text"() {
    const p = start(); p.type("f-text", RESUME); p.click("Read my resume");
    p.tell({ type: "failed", error: "Try again later." });
    assert.equal(p.id("f-text").value, RESUME); assert.match(p.text(), /Try again later/);
  },
});
