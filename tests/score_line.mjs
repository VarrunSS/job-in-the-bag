/* The score line's script, on stand-ins for the page's elements. */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const code = readFileSync(0, "utf8");
function open(values, scores = []) {
  const els = {}, sent = [];
  const make = id => ({
    id, style: {}, textContent: "", hidden: false, children: [], heard: [], appendChild(c) { this.children.push(c); },
    addEventListener(kind, f) { this.heard.push(f); }, dispatchEvent() { sent.push(id); this.heard.forEach(f => f({ target: this })); },
  });
  const el = id => (els[id] ??= make(id));
  for (const [k, v] of Object.entries(values)) typeof v === "boolean" ? (el("f-" + k).checked = v) : (el("f-" + k).value = String(v));
  el("f-shortlist").min = "40";
  const document = { getElementById: el, createElement: () => make("mark") }, window = {};
  new Function("document", "window", "Event", "state", code)(document, window, class {}, { scores });
  window.scoreline();
  return { el, sent, draw: window.scoreline, set(k, v) { el("f-" + k).value = String(v); el("f-" + k).dispatchEvent(); }, all: () => ["shortlist", "tailor", "auto_score"].map(k => Number(el("f-" + k).value)) };
}
const usual = { shortlist: 55, tailor: 70, auto_score: 75, auto_export: true, fetch_per_run: 15, tailor_per_run: 3 };
const tests = {
  "a handle pushes the others and tells the page"() {
    const p = open(usual);
    p.set("tailor", 80); assert.deepEqual(p.all(), [55, 80, 80]); assert.ok(p.sent.includes("f-auto_score"));
    p.set("shortlist", 90); assert.deepEqual(p.all(), [90, 94, 94]);
    p.set("auto_score", 60); assert.deepEqual(p.all(), [56, 60, 60]);
    p.set("shortlist", 100); assert.deepEqual(p.all(), [96, 100, 100]);
    p.set("auto_score", 40); assert.deepEqual(p.all(), [40, 44, 44]);
  },
  "opening the page changes nothing, even when the saved scores are out of order"() {
    const p = open({ ...usual, tailor: 80 });
    assert.deepEqual(p.sent, []); assert.equal(p.el("p-auto_score").textContent, "80");
  },
  "counts of recent jobs follow the handles"() {
    const p = open(usual, [30, 54, 55, 69, 70, 74, 75, 90]), counts = () => [0, 1, 2, 3].map(i => p.el("n" + i).textContent);
    assert.deepEqual(counts(), ["2", "2", "2", "2"]); assert.equal(p.el("line").children.length, 8);
    p.set("auto_score", 80); assert.deepEqual(counts(), ["2", "2", "3", "1"]);
    assert.equal(p.el("r2").textContent, "70 to 79. You export these.");
  },
  "without automatic export the handle goes and the user exports everything"() {
    const p = open({ ...usual, auto_export: false }, [72, 80]);
    assert.equal(p.el("exportrow").hidden, true); assert.equal(p.el("o3").hidden, true);
    assert.equal(p.el("n2").textContent, "2"); assert.equal(p.el("r2").textContent, "70 or more. You export these.");
  },
  "without scored jobs there are no counts"() {
    const p = open(usual); assert.equal(p.el("n1").textContent, ""); assert.equal(p.el("n1").hidden, true);
  },
  "the sliders say their number"() {
    const p = open(usual); p.el("f-fetch_per_run").value = "40"; p.draw();
    assert.equal(p.el("v-fetch_per_run").textContent, "40"); assert.equal(p.el("v-tailor_per_run").textContent, "3");
  },
};
let bad = 0;
for (const [name, run] of Object.entries(tests)) try { run(); } catch (e) { bad++; console.log("FAIL", name, "\n", e.message); }
process.exit(bad ? 1 : 0);
