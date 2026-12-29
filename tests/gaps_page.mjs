// Runs the script of the Gaps page with a small stand-in document. test_gapspage.py sends the page on stdin.
import assert from "node:assert/strict";
import { hands, openPage, runTests } from "./page_dom.mjs";

const APP = { "data-sorts": "1" }, LIST = "view=list";   // most tests start from the full list
function open() {
  const { id, list, sent, on, parent } = openPage(LIST, null, APP);
  const page = {
    id, press: t => list.all().find(n => n.tag === "button" && n.textContent === t).onclick(),
    tick: (i, v) => { id(i).checked = v; id(i).onchange(); },
    set: (i, v) => { const n = id(i); n.value = v; (n.on.input ?? n.onchange)(); },
    save: () => { page.press("Save answer"); return sent.filter(m => m.type === "save").at(-1)?.data.changes; },
    reply: m => on.message({ source: parent, data: { jitb: 1, ...m } }), changes: () => sent.filter(m => m.type === "save").at(-1)?.data.changes,
    said: () => id("savemsg").textContent,
  };
  page.press("Yes"); page.press("Add details to 1");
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
  const p = openPage(LIST, null, { ...APP, "data-claude": "1" }), h = hands(p); h.press("Yes"); h.press("Add details to 1");
  return { p, h };
}
function sorting(change = null, attrs = APP, hash = LIST) {
  const p = openPage(hash, change, attrs), h = hands(p);
  const row = name => p.list.all().find(n => (n.attrs.class ?? "").split(" ").includes("topic") && n.textContent.includes(name));
  const say = (name, what) => row(name).all().find(n => n.tag === "button" && n.textContent === what).onclick();
  return { p, h, row, say, said: () => p.id("said").textContent, bar: () => p.id("prog").style.width };
}
const many = d => { d.topics = [["a", 3], ["b", 2], ["c", 1], ["d", 1]].map(([key, jobs]) => ({ key, name: "Topic " + key, status: "open", jobs, companies: [], texts: ["about " + key] })); };
const used = d => { many(d); d.topics[0].status = d.topics[1].status = "used"; };

/* One topic at a time: `now` is the topic asked about, `chip` one of the topics to tap. */
function cards(change = many, attrs = APP, hash = "") {
  const p = openPage(hash, change, attrs), h = hands(p);
  const click = label => p.list.all().find(n => n.tag === "button" && (n.attrs["aria-label"] ?? n.textContent).startsWith(label)).onclick();
  return { p, h, now: () => p.id("now")?.textContent, yes: () => click("Yes to"), no: () => click("No to"), later: () => click("Ask about"), key: (key, more = {}) => p.on.keydown({ key, preventDefault() {}, ...more }),
    chip: name => p.list.all().find(n => n.attrs["data-tap"] && n.textContent.includes(name)), sorts: () => p.sent.filter(m => m.type === "sort").map(m => m.topic + ":" + m.answer),
    seg: () => p.list.all().find(n => n.attrs.class === "seg")?.kids.map(k => k.attrs.class ?? "").join() };
}
const three = d => { many(d); d.topics[2].jobs = 2; };

const tests = {
  "the topics several jobs ask for come one at a time"() {
    const c = cards(); assert.equal(c.now(), "Topic a"); assert.match(c.h.text(), /1 of 2 that matter most/); assert.match(c.h.text(), /Asked by 3 jobs/); assert.match(c.h.text(), /interview\?/);
    assert.doesNotMatch(c.h.text(), /Topic [bcd]/); assert.equal(c.seg(), "now,");
    c.yes(); assert.equal(c.now(), "Topic b"); assert.equal(c.p.id("now").focused, true); assert.equal(c.seg(), "y,now"); assert.match(c.h.text(), /Your yeses/); assert.equal(c.h.has("Topic a"), true);
    assert.deepEqual(c.sorts(), ["a:used"]); assert.equal(c.h.count("save"), 0);
  },
  "then the rest are taps, and what is not tapped is not a no"() {
    const c = cards(); c.no(); c.no(); assert.equal(c.now(), "Tap anything else you have used"); assert.match(c.h.text(), /stays here for another time/);
    c.chip("Topic c").onclick(); assert.equal(c.chip("Topic c").attrs["aria-pressed"], "true"); assert.equal(c.chip("Topic c").focused, true); assert.equal(c.h.has("Add details to 1"), true);
    c.chip("Topic c").onclick(); assert.equal(c.chip("Topic c").attrs["aria-pressed"], "false"); assert.deepEqual(c.sorts(), ["a:no", "b:no", "c:used", "c:open"]);
  },
  "with nothing asked twice it starts with the taps, and with no taps it says so"() {
    const c = cards(d => { many(d); d.topics.splice(0, 2); }); assert.equal(c.now(), "Tap what you have used"); assert.equal(c.h.has("Back"), false);
    const e = cards(d => { many(d); d.topics.splice(1); }); e.yes(); assert.equal(e.now(), "That is all of them"); assert.equal(e.h.has("Add details to 1"), true);
    assert.match(cards(d => { d.topics = []; }).h.text(), /Nothing new to answer/);
  },
  "Y, N and L answer too, but not with Ctrl, held down, or in the list"() {
    const c = cards(); c.key("y", { ctrlKey: true }); c.key("y", { repeat: true }); c.key("x"); assert.equal(c.now(), "Topic a");
    c.key("Y"); c.key("n"); assert.deepEqual(c.sorts(), ["a:used", "b:no"]); c.key("y"); assert.equal(c.sorts().length, 2);
    const l = cards(many, APP, LIST); l.key("y"); assert.equal(l.sorts().length, 0);
    const d = cards(used, APP, LIST); d.h.press("Add details to 2"); d.key("n"); assert.equal(d.sorts().length, 0);
  },
  "Later asks once more at the end, then puts it off"() {
    const c = cards(three); c.later(); assert.equal(c.now(), "Topic b"); c.yes(); c.no(); assert.equal(c.now(), "Topic a"); assert.match(c.h.text(), /3 of 3/);
    c.later(); assert.equal(c.now(), "Tap anything else you have used"); assert.match(c.h.text(), /Put off/); assert.deepEqual(c.sorts(), ["a:skip", "b:used", "c:no"]);
    c.chip("Topic a").onclick(); c.chip("Topic a").onclick(); assert.deepEqual(c.sorts().slice(-2), ["a:used", "a:skip"]);   // off again is put off, not new
  },
  "Later on the last one does not ask it again at once"() {
    const c = cards(); c.no(); c.later(); assert.equal(c.now(), "Tap anything else you have used"); assert.ok(c.chip("Topic b"));
  },
  "a topic put off before waits with the taps"() {
    const c = cards(d => { many(d); d.topics[0].status = "skipped"; }); assert.equal(c.now(), "Topic b"); c.no(); assert.ok(c.chip("Topic a"));
  },
  "Back takes the last answer back, from the taps too"() {
    const c = cards(three); assert.equal(c.h.has("Back"), false); c.later(); c.yes(); c.h.press("Back"); assert.equal(c.now(), "Topic b"); assert.equal(c.h.has("Topic b"), false);
    c.h.press("Back"); assert.equal(c.now(), "Topic a"); assert.equal(c.seg(), "now,,"); assert.deepEqual(c.sorts(), ["a:skip", "b:used", "b:open", "a:open"]);
    c.no(); c.no(); c.no(); c.h.press("Back"); assert.equal(c.now(), "Topic c");
  },
  "an answer that was not saved is asked again, after the one on screen"() {
    const c = cards(three); c.no(); c.h.reply({ type: "sorted", ok: false, topics: ["a"], error: "The database is busy" });
    assert.equal(c.now(), "Topic b"); assert.match(c.h.text(), /Topic a was not saved: The database is busy/);
    c.no(); assert.equal(c.now(), "Topic a"); c.no(); assert.equal(c.now(), "Topic c"); assert.doesNotMatch(c.h.text(), /not saved/);
    c.no(); c.chip("Topic d").onclick(); c.h.reply({ type: "sorted", ok: false, topics: ["d"], error: "The database is busy" });
    assert.equal(c.chip("Topic d").attrs["aria-pressed"], "false"); assert.match(c.h.text(), /Topic d was not saved/);
  },
  "all topics can be shown as a list, and the app remembers it"() {
    const c = cards(); c.yes(); c.h.press("Show all as a list"); assert.match(c.h.last("state").hash, /view=list/); assert.match(c.h.text(), /Topic a: yes/); assert.match(c.h.text(), /Asked by one job/);
    c.h.press("One at a time"); assert.doesNotMatch(c.h.last("state").hash, /view/); assert.equal(c.now(), "Topic b");
    const l = cards(many, APP, LIST); assert.equal(l.now(), undefined); assert.equal(l.h.has("One at a time"), true);
  },
  "after the details it goes back to where it came from"() {
    const c = cards(used); c.h.press("Add details to 2"); c.h.press("Back to the topics"); assert.equal(c.now(), "Tap anything else you have used");
    const l = cards(used, APP, LIST); l.h.press("Add details to 2"); l.h.tick("f-r1"); l.h.press("Save answer"); assert.match(l.h.last("state").hash, /view=list/);
    l.h.press("Back to the list"); assert.equal(l.h.has("One at a time"), true);
  },
  "it says what your facts have already"() {
    const named = (name, more) => cards(d => { many(d); d.topics[0].name = name; d.skills.splice(1); Object.assign(d.skills[0], { name: "NUnit", aliases: ["N Unit"], placement: [] }, more); }).h.text();
    assert.match(named("n-unit"), /NUnit is in your Facts already\. A yes can add a bullet/); assert.match(named("NUnit or xUnit testing"), /Your Facts have NUnit\./);
    assert.doesNotMatch(named("NUnit", { placement: ["skills"] }), /add a bullet/); assert.doesNotMatch(named("NUnits"), /Facts have|in your Facts/);
  },
  "an older app reloads after each answer"() {
    const c = cards(many, {}); c.no(); assert.deepEqual(c.h.saved(), { sort: { a: "no" } }); c.key("n"); assert.equal(c.h.count("save"), 1);
  },
  "topics are sorted in the list, with no reload"() {
    const { p, h, row, say, said, bar } = sorting(many);
    assert.match(said(), /^4 to sort/); say("Topic a", "No"); say("Topic c", "Later");
    assert.deepEqual(p.sent.filter(m => m.type === "sort").map(m => [m.topic, m.answer, m.waiting]), [["a", "no", 3], ["c", "skip", 2]]);
    assert.equal(h.count("save"), 0); assert.match(row("Topic a").textContent, /no, not asked again/); assert.match(said(), /2 sorted, 2 to go/); assert.equal(bar(), "50%");
  },
  "topics several jobs ask for come first, and it says when they are done"() {
    const { h, say, said } = sorting(many);
    assert.ok(h.text().indexOf("Asked by more than one job") < h.text().indexOf("Asked by one job"));
    say("Topic a", "No"); assert.doesNotMatch(said(), /most useful/); say("Topic b", "Later"); assert.match(said(), /most useful ones are done/);
    say("Topic c", "No"); say("Topic d", "No"); assert.match(said(), /All sorted/);
  },
  "a no moves the bar as far as a yes"() {
    const a = sorting(many), b = sorting(many); a.say("Topic a", "Yes"); b.say("Topic a", "No"); assert.equal(a.bar(), b.bar());
  },
  "answers from before count, so the bar never goes back"() {
    const { said, bar } = sorting(d => { many(d); d.sorted = 4; }); assert.match(said(), /4 sorted, 4 to go/); assert.equal(bar(), "50%");
  },
  "an answer can be changed"() {
    const { p, h, say, said } = sorting(many); say("Topic a", "Yes"); assert.equal(h.has("Add details to 1"), true);
    say("Topic a", "Change"); assert.equal(h.last("sort").answer, "open"); assert.equal(h.has("Add details to 1"), false); assert.match(said(), /^4 to sort/);
    assert.equal(p.id("undo").hidden, true);   // it would take back an older answer than the user expects
  },
  "an answer that could not be saved goes back, and says why"() {
    const { h, row, say, said } = sorting(many); say("Topic a", "No"); say("Topic b", "No");
    h.reply({ type: "sorted", ok: false, topics: ["a"], error: "The database is busy" });
    assert.match(row("Topic a").textContent, /Not saved: The database is busy/); assert.match(row("Topic b").textContent, /not asked again/); assert.match(said(), /1 sorted/);
    say("Topic b", "Change"); h.reply({ type: "sorted", ok: true, topics: ["b"] }); assert.match(row("Topic b").textContent, /about b/);
  },
  "an older app saves the usual way"() {
    const { h, say } = sorting(many, {}); say("Topic a", "No"); assert.deepEqual(h.saved(), { sort: { a: "no" } }); assert.equal(h.count("sort"), 0);
  },
  "topics put off before are at the end"() {
    const { h, row, said } = sorting(d => { many(d); d.topics[0].status = "skipped"; });
    assert.ok(h.text().indexOf("Put off") > h.text().indexOf("Topic d")); assert.match(row("Topic a").textContent, /YesNo/); assert.match(said(), /1 sorted, 3 to go/);
  },
  "a yes from before still waits for its details"() {
    const { p, h } = sorting(used); h.press("Add details to 2");
    assert.match(h.text(), /Topic a/); assert.ok(p.id("f-name")); h.press("Back to the list"); assert.equal(h.has("Add details to 2"), true);
    h.press("Topic b"); assert.equal(p.id("f-name").value, "Topic b");
  },
  "a saved one gets its tick after the reload, and the next one opens"() {
    const { p, h } = sorting(used); h.press("Add details to 2"); h.tick("f-r1"); h.press("Save answer");
    const hash = h.last("state").hash;
    const again = sorting(d => { used(d); d.topics.shift(); d.answered = [{ key: "a", name: "Topic a" }]; }, APP, hash);
    assert.match(again.said(), /Topic a saved\. Last one/); assert.equal(again.p.id("f-name").value, "Topic b"); assert.equal(again.bar(), "50%");
    assert.equal(again.p.list.all().filter(n => (n.attrs.class ?? "").includes("ticked")).length, 1);
    again.h.tick("f-r1"); again.h.press("Save answer");
    const end = sorting(d => { many(d); d.topics.splice(0, 2); d.answered = [{ key: "a", name: "Topic a" }, { key: "b", name: "Topic b" }]; }, APP, again.h.last("state").hash);
    assert.match(end.h.text(), /2 gaps closed/); assert.equal(end.bar(), "100%"); assert.match(end.said(), /Topic b saved\. All done/);
    assert.doesNotMatch(end.h.last("state").hash, /details/);   // the next visit starts with the list
    end.h.press("Sort the other 2"); assert.match(end.said(), /2 to sort/);
  },
  "no tick for one that was not saved, or was undone"() {
    const { h } = sorting(used); h.press("Add details to 2"); h.tick("f-r1"); h.press("Save answer");
    const again = sorting(used, APP, h.last("state").hash);
    assert.equal(again.p.list.all().filter(n => (n.attrs.class ?? "").includes("ticked")).length, 0); assert.match(again.said(), /^2 to go/);
  },
  "nothing to sort"() {
    const { h, said } = sorting(d => { d.topics = []; }); assert.match(h.text(), /Nothing new to answer/); assert.equal(said(), "");
  },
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
