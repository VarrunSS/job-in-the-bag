// Runs the script of the My resume page with a small stand-in document. test_resumepage.py sends the page on stdin.
// Its resume has a line of Testco that is not in Bullets, two projects, and education hidden. The bank has two wordings of ex-6, which it does not show.
import assert from "node:assert/strict";
import { hands, openPage, runTests } from "./page_dom.mjs";

function start(change = null, attrs = {}) {
  const p = openPage("", change, attrs), h = hands(p);
  const by = (k, v) => p.list.all().find(n => n.attrs[k] === v);
  return { p, h, by, yes: () => p.id("sure").onclick(), edit: k => by("data-edit", k).onclick(), remove: k => by("data-remove", k).onclick(), label: t => by("aria-label", t),
    labels: re => p.list.all().filter(n => n.tag === "button" && re.test(n.attrs["aria-label"] ?? "")) };
}
const before = (text, a, b) => assert.ok(text.indexOf(a) >= 0 && text.indexOf(a) < text.indexOf(b), `${a} before ${b}`);
const saves = p => p.sent.filter(m => m.type === "save").length;

const tests = {
  "the resume is there in its order, and a hidden section is one line"() {
    const { h } = start(), t = h.text();
    before(t, "Sam Example", "Summary"); before(t, "Summary", "Skills"); before(t, "Skills", "Experience"); before(t, "Experience", "Projects");
    assert.match(t, /Testco/); assert.match(t, /Jun 2019 to Feb 2022/); assert.match(t, /Mar 2022 to Present/); before(t, "Mentored three", "Tech stack: C#");
    assert.match(t, /Education is hidden/); assert.doesNotMatch(t, /Example University/);
  },
  "a line that is not in Bullets says so and can be added there"() {
    const { h, p, edit } = start(); assert.match(h.text(), /Ran the help desk\.Not in your Bullets/);
    edit("bullets:Testco"); h.press("Add to Bullets");
    assert.deepEqual(h.last("tab"), { type: "tab", view: "bullets", fresh: { role: "Testco", text: "Ran the help desk." }, jitb: 1 });
    assert.equal(saves(p), 0);
  },
  "more tracks and a Word file that is out of step are said"() {
    assert.doesNotMatch(start().h.text(), /Word file|more than one/);
    const { h } = start(s => { s.more_tracks = true; s.word = ["contact", "jobs"]; });
    assert.match(h.text(), /more than one resume track.*A/); assert.match(h.text(), /Word file.*contact details and jobs/); assert.match(h.text(), /Export resumes that are ready first/);
  },
  "showing a hidden section saves the arrangement"() {
    const { h } = start(); h.press("Show");
    assert.deepEqual(h.saved().arrange.hidden, []); assert.equal(h.saved().arrange.order.length, 6);
    h.reply({ type: "saved", ok: false, error: "busy" }); assert.match(h.text(), /Not saved: busy/);
  },
  "one part is open at a time"() {
    const { h, edit, by, p } = start(); edit("headline");
    assert.equal(by("data-edit", "summary").disabled, true); assert.equal(p.id("arrange").disabled, true);
    h.press("Cancel"); assert.equal(by("data-edit", "summary").disabled, false);
  },
  "contact details"() {
    const { h, edit, p } = start(); edit("contact"); assert.match(h.text(), /every new resume/);
    h.type("f-phone", "123"); h.type("f-links", "https://example.com/a\n\n https://example.com/b "); h.press("Save");
    assert.deepEqual(h.saved().contact, { name: "Sam Example", email: "sam@example.com", phone: "123", place: "London, GB",
      links: ["https://example.com/a", "https://example.com/b"], authorization: "Authorised to work in the UK, no sponsorship needed." });
    h.reply({ type: "saved", ok: false, error: "no" }); assert.equal(p.id("f-phone").value, "123"); assert.match(h.text(), /Not saved: no/);
  },
  "a word of the summary is asked about, and a company has to be ticked"() {
    const { h, edit, p } = start(); edit("summary"); h.type("f-summary", "Runs kibana."); h.press("Save");
    h.reply({ type: "saved", ok: false, error: "x", ask: [{ word: "kibana", name: "Kibana", kind: "new", role: "", at: [], can_skip: true, roles: ["Examplecorp", "Testco"] }] });
    assert.match(h.text(), /Have you used Kibana\?/); assert.doesNotMatch(h.text(), /bullet can only|Used it anywhere else|the bullet keeps/);
    h.press("Yes, add Kibana and save"); assert.equal(saves(p), 1); assert.match(h.text(), /Tick where you used it/);
    h.tick("a-r1"); h.press("Yes, add Kibana and save");
    assert.deepEqual(h.saved(), { summary: "Runs kibana.", learn: [{ word: "kibana", name: "Kibana", roles: ["Testco"] }] });
  },
  "working knowledge in the headline ticks the companies it is known from"() {
    const { h, edit } = start(); edit("headline"); h.type("f-headline", "Go"); h.press("Save");
    h.reply({ type: "saved", ok: false, error: "x", ask: [{ word: "Go", name: "Go", kind: "depth", role: "", at: ["Testco"], can_skip: false, roles: ["Examplecorp", "Testco"] }] });
    assert.match(h.text(), /Do you know Go well\?/); h.press("Yes, make it strong and save"); assert.deepEqual(h.saved().learn[0].roles, ["Testco"]);
  },
  "a skills group is sent with the others, in its new place"() {
    const { h, edit, p } = start(), n = p.list; edit("skills:1"); h.type("f-name", "Front");
    p.id("f-at").value = "0"; p.id("f-at").on.change(); h.press("Save");
    const sent = h.saved().skills; assert.deepEqual(sent.map(s => s.was), [1, 0, 2]); assert.equal(sent[0].name, "Front"); assert.ok(sent[1].keywords.length);
    assert.ok(n);
  },
  "only skills the facts allow there are suggested"() {
    const { edit, p } = start(s => { s.known.push({ name: "Hidden one", roles: ["Testco"], skills: false }); });
    const offered = () => p.list.all().filter(n => n.tag === "option").map(n => n.val);
    edit("skills:1"); assert.ok(offered().includes("RabbitMQ")); assert.ok(!offered().includes("Hidden one"));
    const q = start(); q.edit("stack:Examplecorp"); const o = q.p.list.all().filter(n => n.tag === "option").map(n => n.val);
    assert.ok(!o.includes("RabbitMQ")); assert.ok(o.includes("REST APIs"));
  },
  "a project is added, changed and removed"() {
    const { h, edit, remove, yes } = start(); h.press("+ Project"); h.type("f-name", "Third"); h.type("f-lines", "Did it.\nAgain."); h.press("Save");
    assert.deepEqual(h.saved().projects.map(x => x.was), [0, 1, null]); assert.deepEqual(h.saved().projects[2].lines, ["Did it.", "Again."]);
    h.reply({ type: "saved", ok: false, error: "no" }); h.press("Cancel"); edit("projects:0"); assert.equal(h.has("Save"), true); h.press("Cancel");
    remove("projects:0"); assert.match(h.text(), /Remove Planner\?/); yes(); assert.deepEqual(h.saved().projects.map(x => x.name), ["Second"]);
  },
  "education and other sections"() {
    const { h, edit, remove, yes } = start(s => { s.hidden = []; }); edit("education:0"); h.type("f-end", "2014"); h.press("Save");
    assert.deepEqual(h.saved().education, [{ was: 0, institution: "Example University", subject: "Computing", degree: "BSc", start: "2010", end: "2014" }]);
    h.reply({ type: "saved", ok: false, error: "no" }); h.press("Cancel");
    edit("section:0"); h.type("f-lines", "French\nDutch"); h.press("Save"); assert.deepEqual(h.saved().section, { was: 0, name: "Languages", lines: ["French", "Dutch"] });
    h.reply({ type: "saved", ok: false, error: "no" }); h.press("Cancel");
    h.press("+ Other section"); h.type("f-name", "Talks"); h.type("f-lines", "One"); h.press("Save"); assert.deepEqual(h.saved().section, { was: null, name: "Talks", lines: ["One"] });
    h.reply({ type: "saved", ok: false, error: "no" }); h.press("Cancel");
    remove("section:0"); yes(); assert.deepEqual(h.saved(), { remove_section: 0 });
  },
  "a job, whose company stays"() {
    const { h, edit, p, remove, yes } = start(); edit("job:Testco"); assert.equal(p.id("f-company"), null);
    h.type("f-position", "Lead"); h.type("f-context", "One.\nTwo."); h.press("Save");
    const j = h.saved().job; assert.deepEqual([j.company, j.position, j.start, j.context], ["Testco", "Lead", "2019-06", ["One.", "Two."]]); assert.equal("stack" in j, false);
    assert.equal("bullets" in j, false);
    h.reply({ type: "saved", ok: false, error: "no" }); h.press("Cancel");
    h.press("+ Job"); h.type("f-company", "Newco"); h.type("f-position", "Dev"); h.type("f-start", "2025"); h.press("Save"); assert.equal(h.saved().add_job.company, "Newco");
    h.reply({ type: "saved", ok: false, error: "no" }); h.press("Cancel");
    remove("job:Testco"); assert.match(h.text(), /5 bullets are removed from Bullets too/); yes(); assert.deepEqual(h.saved(), { remove_job: "Testco" });
  },
  "the tech stack line has its own Edit"() {
    const { h, p, edit } = start(); edit("stack:Testco"); assert.match(h.text(), /tech stack line of Testco|chosen for each job/i);
    assert.equal(p.id("f-stack").focused, true);
    h.type("f-stack", "Bun"); h.press("Save"); assert.equal(h.saved().stack.company, "Testco"); assert.ok(h.saved().stack.list.includes("C#")); assert.equal(h.saved().stack.list.at(-1), "Bun");
    const ask = { word: "Bun", name: "Bun", kind: "new", role: "Testco", at: [], can_skip: false, roles: ["Examplecorp", "Testco"] };
    h.reply({ type: "saved", ok: false, error: "x", ask: [ask] });
    assert.match(h.text(), /Have you used Bun at Testco\?/); assert.match(h.text(), /tech stack line can only name skills/); assert.match(h.text(), /anywhere else\?Examplecorp(?!Testco)/); assert.doesNotMatch(h.text(), /bullet can/);
    h.press("Yes, add Bun and save"); assert.deepEqual(h.saved().learn, [{ word: "Bun", name: "Bun", roles: [] }]);
    h.reply({ type: "saved", ok: false, error: "x", ask: [ask] }); h.press("No, leave it out");
    assert.doesNotMatch(h.text(), /Bun/); assert.equal(h.buttons("Save")[0].disabled, true); assert.equal(p.id("f-stack").focused, true);
  },
  "a job without a tech stack line can get one"() {
    const { h } = start(s => { s.jobs[1].stack = []; }); h.press("Add a tech stack line");
    h.type("f-stack", "C#"); h.press("Save"); assert.deepEqual(h.saved(), { stack: { company: "Testco", list: ["C#"] } });
  },
  "the last job and the last skills group cannot be removed"() {
    const { by } = start(s => { s.jobs.length = 1; s.skills.length = 1; });
    assert.equal(by("data-remove", "job:Examplecorp"), undefined); assert.equal(by("data-remove", "skills:0"), undefined);
  },
  "switching keeps the place, and nothing is saved until Save"() {
    const { h, edit, p, label } = start(); edit("bullets:Examplecorp");
    const ids = p.list.all().filter(n => n.attrs["data-id"]).map(n => n.attrs["data-id"]);
    h.buttons("Switch")[1].onclick();
    assert.match(h.text(), /2 wordings/); assert.equal(h.buttons("Use this").length, 0);   // only the group is left, and it is closed
    h.press("Show wordings"); assert.equal(h.buttons("Use this").length, 2);
    h.buttons("Use this")[0].onclick(); assert.equal(saves(p), 0); h.press("Save bullets");
    assert.deepEqual(h.saved().bullets, { company: "Examplecorp", list: [ids[0], "ex-6", ...ids.slice(2)] }); assert.ok(label);
  },
  "the list is searched, and one like a bullet already there says so"() {
    const { h, edit, p } = start(s => { s.bank.push({ id: "zz", role: "Examplecorp", text: "Unlike the rest.", group: 99 }); s.jobs[0].bullets.push({ id: "ex-6", text: "x" }); });
    edit("bullets:Examplecorp"); h.press("Add from Bullets");
    assert.match(h.text(), /Like one already on your resume/); assert.equal(h.buttons("Use this").length, 2);
    h.type("p-search", "unlike"); assert.equal(h.buttons("Use this").length, 1); h.press("Use this"); h.press("Save bullets");
    assert.equal(h.saved().bullets.list.at(-1), "zz"); assert.ok(p);
  },
  "bullets move with buttons and by dragging, and are taken off"() {
    const { h, edit, p } = start(); edit("bullets:Testco");
    const rows = () => p.list.all().filter(n => n.attrs.draggable), ids = () => rows().map(n => n.attrs["data-id"]), was = ids(), e = { preventDefault() {}, dataTransfer: { setData() {} } };
    assert.equal(was[0], ""); p.id("b-down-0").onclick(); assert.deepEqual(ids().slice(0, 2), [was[1], was[0]]); assert.equal(p.id("b-down-1").focused, true);
    rows()[3].on.dragstart(e); rows()[0].on.dragover(e); rows()[0].on.drop(e); assert.equal(ids()[0], was[3]);
    h.buttons("Take off")[0].onclick(); assert.equal(ids().length, was.length - 1); h.press("Save bullets");
    assert.deepEqual(h.saved().bullets.list.slice(0, 2), [was[1], { text: "Ran the help desk." }]);
  },
  "a job without bullets leads to Bullets"() {
    const { h, edit } = start(s => { s.jobs[0].bullets = []; s.bank = []; }); h.press("New bullet");
    assert.deepEqual(h.last("tab").fresh, { role: "Examplecorp", text: "" }); edit("bullets:Testco"); assert.equal(h.has("Add from Bullets"), false);
  },
  "edit in Bullets goes to that bullet"() {
    const { h, edit } = start(); edit("bullets:Examplecorp"); h.buttons("Edit in Bullets")[0].onclick(); assert.equal(h.last("tab").at, "ex-1");
  },
  "arranging: the sheet follows at once, and one save keeps it"() {
    const { h, p, label } = start(); p.id("arrange").onclick();
    assert.equal(p.id("s-hide-summary"), null); assert.equal(p.id("s-hide-skills"), null); assert.equal(p.id("s-hide-experience"), null);
    p.id("s-down-skills").onclick(); assert.equal(p.id("s-down-skills").focused, true);
    const sheet = () => p.list.all().find(n => n.attrs.class === "sheet").textContent; before(sheet(), "Experience", "Skills");
    p.id("s-hide-projects").onclick(); assert.match(sheet(), /Projects is hidden/); p.id("s-hide-education").onclick(); assert.match(sheet(), /Example University/);
    assert.equal(saves(p), 0); h.press("Save order");
    assert.deepEqual(h.saved().arrange, { order: ["summary", "experience", "skills", "projects", "education", "section:Languages"], hidden: ["projects"] }); assert.ok(label);
  },
  "the focus stays on what reached the top or the bottom"() {
    const { h, p, edit } = start(); p.id("arrange").onclick();
    p.id("s-up-skills").onclick(); assert.equal(p.id("s-up-skills").disabled, true); assert.equal(p.id("s-down-skills").focused, true);
    h.press("Cancel"); edit("bullets:Examplecorp");
    p.id("b-up-1").onclick(); assert.equal(p.id("b-down-0").focused, true);
  },
  "cancelling an arrangement puts the sheet back"() {
    const { h, p } = start(); p.id("arrange").onclick(); p.id("s-down-summary").onclick(); h.press("Cancel");
    before(p.list.all().find(n => n.attrs.class === "sheet").textContent, "Summary", "Skills"); assert.equal(h.last("dirty").value, false);
  },
  "starting over lists what goes, warns about ready resumes, and needs the word"() {
    const { h, p, edit } = start(s => { s.start_over = { holds: ["Resume", "15 bullets"], ready: 2, why: "" }; });
    h.press("Start over..."); assert.match(h.text(), /15 bullets/); assert.match(h.text(), /2 tailored resumes are ready but not exported/); assert.match(h.text(), /jobs.*stay/);
    h.press("Back up and start over"); assert.equal(h.last("data"), undefined); assert.match(h.text(), /Type CLEAR first/);
    h.type("o-word", "clear"); h.press("Back up and start over"); assert.deepEqual(h.last("data"), { type: "data", act: "clear", what: "resume", jitb: 1 });
    h.reply({ type: "data", error: "A scout run is not finished" }); assert.match(h.text(), /A scout run is not finished/);
    h.press("Cancel"); assert.equal(h.has("Back up and start over"), false); assert.equal(p.id("o-start").focused, true);
    edit("headline"); assert.equal(p.id("o-start").disabled, true);
  },
  "when it cannot start over it says why"() {
    const { h, p } = start(s => { s.start_over = { holds: [], ready: 0, why: "You have more than one resume track." }; });
    assert.match(h.text(), /more than one resume track/); assert.equal(p.id("o-start"), null);
  },
};

runTests(tests);
