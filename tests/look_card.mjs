/* The script of the "Resume look" card, on stand-ins for the page's elements. */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const code = readFileSync(0, "utf8");
const shown = (file, more = {}) => ({ own: JSON.stringify({ file }), file, rows: [{ label: "Colour", text: "Green", color: "1F5A41" }], css: "--font: " + file, beside: false, says: [], ...more });
function open(values = {}, look = {}) {
  const els = {}, sent = [], heard = {}, inputs = [];
  const make = (id, more = {}) => ({
    id, style: {}, dataset: {}, textContent: "", className: "", hidden: false, kids: [], on: {}, value: "", appendChild(c) { this.kids.push(c); }, focus() {},
    addEventListener(k, f) { this.on[k] = f; }, dispatchEvent() { inputs.push(id); }, click() { this.clicked = true; }, ...more,
  });
  const el = id => (els[id] ??= make(id));
  el("state").textContent = JSON.stringify({ look: { word: false, file: null, edits: true, ...look } });
  for (const [k, v] of Object.entries({ color: "blue", font: "calibri", spacing: "normal", look: "builtin", own: "", ...values })) el("f-" + k).value = v;
  const radios = { color: ["blue", "navy"], font: ["calibri", "arial"], spacing: ["normal"], look: ["builtin", "file", "word"] };
  for (const k in radios) radios[k] = radios[k].map(v => make(k + v, { value: v, dataset: { hex: "#" + v } }));
  const paper = make("inner"), parent = { postMessage: m => sent.push(m) }, window = { addEventListener: (k, f) => { heard[k] = f; } };
  const document = { getElementById: el, createElement: t => make(t), querySelector: () => paper, querySelectorAll: s => radios[s.match(/look-(\w+)/)[1]] };
  new Function("document", "window", "parent", "Event", "setTimeout", "clearTimeout", code)(document, window, parent, class {}, f => { el("timer").run = f; }, () => {});
  window.look();
  const flush = () => new Promise(r => setTimeout(r));
  return {
    el, sent, paper, inputs, draw: window.look, kind: () => el("f-look").value, open: () => ["builtin", "file", "word"].filter(k => !el("p-" + k).hidden).join(),
    pick(k, v) { const r = radios[k].find(x => x.value === v); r.on.change(); window.look(); },
    async file(name, size = 5) { el("lookfile").files = [{ name, size, arrayBuffer: async () => "bytes" }]; el("lookfile").on.change(); await flush(); },
    answer(m, source = parent) { heard.message({ source, data: { jitb: 1, ...m } }); window.look(); },
  };
}
const tests = {
  "opening the page changes nothing"() {
    const p = open(); assert.deepEqual([p.inputs, p.open(), p.sent], [[], "builtin", []]);
    assert.match(p.paper.style.cssText, /--accent:#blue;--name-color:#blue/);
  },
  async "a file is read, shown and ready to save"() {
    const p = open(); p.pick("look", "file");
    assert.equal(p.open(), "file"); assert.equal(p.kind(), "builtin"); assert.deepEqual(p.inputs, []);       // nothing to save yet
    await p.file("CV.docx");
    assert.deepEqual(p.sent, [{ jitb: 1, type: "look", id: 1, name: "CV.docx", data: "bytes" }]);
    p.answer({ type: "look", id: 1, look: shown("CV.docx", { says: ["Pictures are left out."] }) });
    assert.equal(p.kind(), "file"); assert.equal(p.el("f-own").value, shown("CV.docx").own); assert.ok(p.inputs.includes("f-own"));
    assert.equal(p.el("filename").textContent, "CV.docx"); assert.equal(p.el("says1").hidden, false); assert.equal(p.el("nofile").hidden, true);
    assert.equal(p.paper.style.cssText, "--font: CV.docx"); assert.equal(p.paper.className, "below"); assert.equal(p.el("lookmsg").textContent, "");
  },
  async "files that cannot be used are said at once"() {
    const p = open(); for (const [name, size, why] of [["a.pdf", 5, /PDF/], ["a.doc", 5, /old Word/], ["a.png", 5, /Choose a Word file/], ["a.docx", 2e7, /larger/]]) {
      await p.file(name, size); assert.match(p.el("lookmsg").textContent, why); assert.equal(p.el("lookmsg").className, "bad");
    } assert.deepEqual(p.sent, []);
  },
  async "a failure keeps the look there was, and late or foreign answers do not count"() {
    const one = shown("One.docx"), p = open({ look: "file", own: one.own }, { file: one });
    await p.file("a.docx"); await p.file("b.docx");
    p.answer({ type: "look", id: 1, look: shown("a.docx") }); assert.equal(p.el("f-own").value, one.own);
    p.answer({ type: "look", id: 2, look: shown("b.docx") }, {}); assert.equal(p.el("f-own").value, one.own);
    p.answer({ type: "failed", id: 2, error: "There is no text." });
    assert.equal(p.el("lookmsg").textContent, "There is no text."); assert.equal(p.el("filename").textContent, "One.docx"); assert.deepEqual(p.inputs, []);
  },
  async "an app that never answers is said"() {
    const p = open(); await p.file("a.docx"); p.el("timer").run(); assert.match(p.el("lookmsg").textContent, /did not answer/);
    p.answer({ type: "look", id: 1, look: shown("a.docx") }); assert.equal(p.kind(), "builtin");
  },
  "remove goes back to the built-in look, and discard brings the file back"() {
    const one = shown("One.docx"), p = open({ look: "file", own: one.own }, { file: one });
    p.el("unpick").onclick(); assert.deepEqual([p.kind(), p.el("f-own").value, p.open()], ["builtin", "", "file"]);
    p.el("f-look").value = "file"; p.el("f-own").value = one.own; p.draw();
    assert.equal(p.open(), "file"); assert.equal(p.el("afile").hidden, false);
  },
  "switching keeps the file for later"() {
    const one = shown("One.docx"), p = open({ look: "file", own: one.own }, { file: one });
    p.pick("look", "builtin"); assert.deepEqual([p.kind(), p.open(), p.el("f-own").value], ["builtin", "builtin", one.own]);
    p.pick("look", "file"); assert.equal(p.kind(), "file");
  },
  "the imported layout has no sample"() {
    const p = open({ look: "word" }, { word: true }); assert.equal(p.open(), "word"); assert.equal(p.el("paper").hidden, true);
  },
};
let bad = 0;
for (const [name, run] of Object.entries(tests)) try { await run(); } catch (e) { bad++; console.log("FAIL", name, "\n", e.message); }
process.exit(bad ? 1 : 0);
