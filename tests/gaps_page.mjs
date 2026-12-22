// Runs the script of the Gaps page with a small stand-in document. test_gapspage.py sends the page on stdin.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const html = readFileSync(0, "utf-8");
const state = html.match(/id="state">([\s\S]*?)<\/script>/)[1];
const script = html.match(/<script>\s*([\s\S]*?)<\/script>/)[1];

class Node {
  constructor(tag) { Object.assign(this, { tag, kids: [], attrs: {}, on: {}, text: "", val: undefined, hidden: false, disabled: false, checked: false }); }
  setAttribute(k, v) { this.attrs[k] = String(v); if (k === "value") this.val = String(v); }
  getAttribute(k) { return this.attrs[k]; }
  appendChild(c) { this.kids.push(c); return c; }
  set textContent(t) { this.kids = []; this.text = String(t); if (this.tag === "select") this.val = undefined; }
  get textContent() { return this.text + this.kids.map(k => k.textContent).join(""); }
  get value() {
    if (this.tag !== "select") return this.val ?? "";
    const has = this.kids.map(k => k.val);
    return has.includes(this.val) ? this.val : has[0] ?? "";
  }
  set value(v) { this.val = String(v); }
  addEventListener(k, f) { this.on[k] = f; }
  focus() {} scrollIntoView() {} closest() { return this; }
  all() { return [this, ...this.kids.flatMap(k => k.all())]; }
}

function open() {
  const list = new Node("div"), sent = [], fixed = { state: { textContent: state }, list };
  const id = i => fixed[i] ?? list.all().find(n => n.attrs.id === i) ?? null;
  const document = { getElementById: id, documentElement: new Node("html"), body: {}, createElement: t => new Node(t), querySelector: () => new Node("b") };
  new Function("document", "parent", "window", "CSS", script)(document, { postMessage: m => sent.push(m) },
    { addEventListener() {}, scrollTo() {}, scrollY: 0 }, { escape: x => x });
  const page = {
    id, press: t => list.all().find(n => n.tag === "button" && n.textContent === t).onclick(),
    tick: (i, v) => { id(i).checked = v; id(i).onchange(); },
    set: (i, v) => { const n = id(i); n.value = v; (n.on.input ?? n.onchange)(); },
    save: () => { page.press("Save answer"); return sent.filter(m => m.type === "save").at(-1)?.data.changes; },
    said: () => id("savemsg").textContent,
  };
  page.press("Yes");
  return page;
}
function twoRoles() {
  const p = open();
  p.tick("f-r0", true); p.tick("f-r1", true); p.set("f-text", "Built live search with RxJS.");
  return p;
}

const tests = {
  "with one role the bullet is for it"() {
    const p = open(); p.tick("f-r1", true); p.set("f-text", "Built it.");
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
};

let failed = 0;
for (const [name, test] of Object.entries(tests)) {
  try { test(); } catch (e) { failed++; console.log(`FAIL ${name}: ${e.stack.split("\n").slice(0, 5).join("\n")}`); }
}
console.log(`${Object.keys(tests).length - failed} passed, ${failed} failed`);
process.exit(failed ? 1 : 0);
