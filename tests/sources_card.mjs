/* The script of the "Job sources" card, on stand-ins for the page's elements. */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const code = readFileSync(0, "utf8");
function open({ key = false, boards = "", names = {}, last = {}, on = true, searches = [] } = {}) {
  const els = {}, sent = [], heard = {}, inputs = [];
  const make = id => ({
    id, said: "", get textContent() { return this.said; }, set textContent(t) { this.said = t; this.kids = []; }, className: "", hidden: false, disabled: false, checked: false, kids: [], on: {}, attrs: {}, value: "", appendChild(c) { this.kids.push(c); }, focus() { els.focus = id; },
    addEventListener(k, f) { this.on[k] = f; }, dispatchEvent() { inputs.push(id); }, setAttribute(k, v) { this.attrs[k] = v; },
  });
  const el = id => (els[id] ??= make(id));
  el("state").textContent = JSON.stringify({ sources: { key, names, last } });
  el("f-boards").value = boards; el("f-reed_on").checked = el("f-email_on").checked = on; el("f-reed_agencies").checked = true;
  const parent = { postMessage: m => sent.push(m) }, window = { addEventListener: (k, f) => { heard[k] = f; } };
  const document = { getElementById: el, createElement: t => make(t), querySelectorAll: () => searches.map(s => ({ firstChild: { textContent: s } })) };
  new Function("document", "window", "parent", "Event", "setTimeout", "clearTimeout", code)(document, window, parent, class {}, f => { el("timer").run = f; }, () => {});
  window.places();
  return { el, sent, inputs, draw: window.places, chips: () => el("c-boards").kids.slice(), answer(m, source = parent) { heard.message({ source, data: { jitb: 1, ...m } }); window.places(); } };
}
const tests = {
  "opening the page asks nothing and changes nothing"() {
    const p = open(); assert.deepEqual([p.sent, p.inputs], [[], []]);
    assert.equal(p.el("src-keyform").hidden, false); assert.equal(p.el("src-havekey").hidden, true);
    assert.match(p.el("src-reedlast").textContent, /Add your key/);
  },
  "what the last run said, only while a source is on"() {
    const last = { mail: { text: "30 Dec: 3 jobs.", bad: false }, reed: { text: "30 Dec: no.", bad: true } }, p = open({ key: true, last, searches: ["x"] });
    assert.deepEqual([p.el("src-maillast").textContent, p.el("src-reedlast").textContent, p.el("src-reedlast").className], ["30 Dec: 3 jobs.", "30 Dec: no.", "last1 bad"]);
    const off = open({ key: true, last, on: false }); assert.equal(off.el("src-reedmore").hidden, true); assert.equal(off.el("src-reedlast").textContent, "");
    assert.match(off.el("src-none").textContent, /no source is on/i); assert.equal(open({ on: false, boards: "lever:a" }).el("src-none").textContent, "");
  },
  "a company is looked at, then added, once"() {
    const p = open({ boards: "lever:testco", names: { "lever:testco": ["Testco", "Lever"] } });
    assert.equal(p.chips()[0].textContent, "Testco (Lever)");
    p.el("src-link").value = " https://jobs.lever.co/x "; p.el("src-add").onclick(); p.el("src-link").on.change();
    assert.deepEqual(p.sent, [{ jitb: 1, type: "source", id: 1, data: { board: "https://jobs.lever.co/x" } }]);
    const got = { id: "workable:abc", name: "Abc", kind: "Workable", jobs: 12 };
    p.answer({ type: "source", id: 1, got }, {}); assert.equal(p.el("f-boards").value, "lever:testco");
    p.answer({ type: "source", id: 1, got });
    assert.equal(p.el("f-boards").value, "lever:testco,workable:abc"); assert.deepEqual(p.inputs, ["f-boards"]); assert.equal(p.el("src-link").value, "");
    assert.match(p.el("src-boardmsg").textContent, /Abc.*12 open jobs/);
    p.el("src-link").value = "again"; p.el("src-add").onclick(); p.answer({ type: "source", id: 2, got });
    assert.equal(p.el("f-boards").value, "lever:testco,workable:abc"); assert.match(p.el("src-boardmsg").textContent, /already/);
    p.el("src-link").value = "none"; p.el("src-add").onclick(); p.answer({ type: "source", id: 3, got: { ...got, id: "smartrecruiters:Nn", name: "Nn", jobs: 0 } });
    assert.match(p.el("src-boardmsg").textContent, /no open jobs.*check/i);
  },
  "a company goes with its button"() {
    const p = open({ boards: "lever:a,ashby:b" }); p.chips()[0].kids[0].onclick();
    assert.equal(p.el("f-boards").value, "ashby:b"); assert.deepEqual(p.inputs, ["f-boards"]);
  },
  "a refused link stays to be corrected"() {
    const p = open(); p.el("src-link").value = "bad"; p.el("src-add").onclick(); p.answer({ type: "failed", id: 1, error: "Not a board." });
    assert.deepEqual([p.el("src-boardmsg").textContent, p.el("src-boardmsg").className, p.el("src-link").value, p.el("src-add").disabled], ["Not a board.", "msg1 bad", "bad", false]);
  },
  "the key goes once and is not kept on the page"() {
    const p = open(); p.el("src-key").value = " abc "; p.el("src-savekey").onclick();
    assert.deepEqual(p.sent[0].data, { key: "abc" }); assert.equal(p.el("src-key").value, "");
    p.answer({ type: "source", id: 1, got: { key: true, checked: true } });
    assert.equal(p.el("src-havekey").hidden, false); assert.equal(p.el("src-keyform").hidden, true); assert.deepEqual(p.inputs, []);
    p.el("src-changekey").onclick(); assert.equal(p.el("src-keyform").hidden, false);
    p.el("src-dropkey").onclick(); assert.deepEqual(p.sent[1].data, { key: "" }); p.answer({ type: "source", id: 2, got: { key: false, checked: true } });
    assert.equal(p.el("src-havekey").hidden, true);
    p.el("src-savekey").onclick(); assert.equal(p.sent.length, 2); assert.match(p.el("src-keymsg").textContent, /Paste/);
  },
  "enter in a field of the card never saves the page"() {
    const p = open(); let stopped = 0; const e = { key: "Enter", preventDefault() { stopped++; } };
    p.el("src-key").value = "k"; p.el("src-key").on.keydown(e); p.answer({ type: "failed", id: 1, error: "x" });
    p.el("src-link").value = "l"; p.el("src-link").on.keydown(e); assert.equal(stopped, 2); assert.equal(p.sent.length, 2);
  },
  "a trial shows the jobs of each search"() {
    const p = open({ key: true, searches: ["developer", "tester"] }); p.el("src-try").onclick();
    assert.deepEqual(p.sent[0].data, { try: { searches: ["developer", "tester"], agencies: true } });
    p.answer({ type: "source", id: 1, got: { found: [{ search: "developer", jobs: 1200 }, { search: "tester", jobs: 1 }] } });
    assert.deepEqual(p.el("src-found").kids.map(k => k.textContent), ["developer: 1,200 jobs", "tester: 1 job"]);
    const none = open({ key: true }); none.el("src-try").onclick(); assert.equal(none.sent.length, 0); assert.match(none.el("src-trymsg").textContent, /Add a search/);
  },
  "an app that never answers is said"() {
    const p = open(); p.el("src-link").value = "x"; p.el("src-add").onclick(); p.el("timer").run();
    assert.match(p.el("src-boardmsg").textContent, /did not answer/); assert.equal(p.el("src-add").disabled, false);
  },
};
let failed = 0;
for (const [name, test] of Object.entries(tests)) try { await test(); } catch (e) { failed++; console.log("FAIL", name, e.message); }
process.exit(failed ? 1 : 0);
