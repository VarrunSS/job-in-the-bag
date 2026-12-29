// A small stand-in document that runs the script of a Bullets, Facts or Gaps page.
import { readFileSync } from "node:fs";

const html = readFileSync(0, "utf-8");
const state = html.match(/id="state">([\s\S]*?)<\/script>/)[1];
const script = html.match(/<script>\s*([\s\S]*?)<\/script>/)[1];
export const title = html.match(/<title>(.*?)<\/title>/)[1];

export class Node {
  constructor(tag) { Object.assign(this, { tag, kids: [], attrs: {}, on: {}, text: "", val: undefined, hidden: false, style: {}, scrollTop: 0, disabled: false, checked: false }); }
  setAttribute(k, v) { this.attrs[k] = String(v); if (k === "value") this.val = String(v); }
  getAttribute(k) { return this.attrs[k]; }
  get id() { return this.attrs.id ?? ""; }
  set id(v) { this.attrs.id = String(v); }
  appendChild(c) { c.parent = this; this.kids.push(c); return c; }
  set textContent(t) { this.kids = []; this.text = String(t); if (this.tag === "select") this.val = undefined; }
  get textContent() { return this.text + this.kids.map(k => k.textContent).join(""); }
  get value() {
    if (this.tag !== "select") return this.val ?? "";
    const has = this.all().filter(n => n.tag === "option").map(k => k.val);
    return has.includes(this.val) ? this.val : has[0] ?? "";
  }
  set value(v) { this.val = String(v); }
  addEventListener(k, f) { this.on[k] = f; }
  /* layout: each row is 50 high, below the rows before it */
  getBoundingClientRect() { const p = this.parent; return { top: p && !Node.unseen ? p.kids.indexOf(this) * 50 : 0 }; }
  get clientWidth() { return Node.unseen ? 0 : Node.wide; }
  querySelector(s) { return this.all().slice(1).find(n => n.tag === s) ?? null; }
  querySelectorAll(s) { return this.all().filter(n => (n.attrs.class ?? "").split(" ").includes(s.slice(1))); }
  get children() { return this.kids; }
  focus() { if (!this.disabled) this.focused = true; } scrollIntoView() { this.inView = (this.inView ?? 0) + 1; } closest() { return this; }
  all() { return [this, ...this.kids.flatMap(k => k.all())]; }
}

Node.wide = 800; Node.unseen = false;   // unseen: a frame that is not laid out yet, where everything measures 0

const changed = f => { const d = JSON.parse(state); f(d); return JSON.stringify(d); };
/** Opens the page; `hash` is what the app kept from the last time, and `change` edits its state first. */
export function openPage(hash = "", change = null, attrs = {}) {
  const list = new Node("div"), root = new Node("html"), sent = [], on = {}, observers = [];
  class ResizeObserver { constructor(f) { observers.push(f); } observe() {} }
  Object.assign(root.attrs, { "data-hash": hash }, attrs);
  const fixed = { state: { textContent: change ? changed(change) : state }, list, search: new Node("input"), role: new Node("select"), add: new Node("button"), said: new Node("p"), prog: new Node("i"), undo: new Node("button"), arrange: new Node("button") };
  const tabs = [...html.matchAll(/<button type="button" data-view="(\w+)">/g)].map(m => { const b = new Node("button"); b.attrs["data-view"] = m[1]; return b; });   // the switch of the Resume tab
  const parent = { postMessage: m => sent.push(m) };
  const id = i => fixed[i] ?? list.all().find(n => n.attrs.id === i) ?? null;
  const document = { getElementById: id, documentElement: root, body: {}, createElement: t => new Node(t), querySelector: () => new Node("b"), querySelectorAll: () => tabs };
  new Function("document", "parent", "window", "CSS", "ResizeObserver", script)(document, parent,
    { addEventListener(k, f) { const was = on[k]; on[k] = was ? e => { was(e); f(e); } : f; }, scrollTo() {}, scrollY: 0 }, { escape: x => x }, ResizeObserver);
  return { id, list, tabs, sent, on, parent, resized: () => observers.forEach(f => f()) };
}

/** What the tests of the skill question and the writing help do on either page. `p` is what openPage gave. */
export function hands(p) {
  const shown = n => { for (; n; n = n.parent) if (n.hidden) return false; return true; };
  const find = t => p.list.all().filter(n => n.tag === "button" && n.textContent === t && shown(n));
  const h = {
    buttons: find, press: t => { const [b] = find(t); if (!b) throw new Error("no button: " + t); b.onclick(); },
    has: t => find(t).length > 0, text: () => p.list.textContent,
    type: (i, v) => { const n = p.id(i); n.value = v; (n.on.input ?? n.onchange)(); },
    tick: (i, v = true) => { p.id(i).checked = v; p.id(i).onchange?.(); },
    reply: m => p.on.message({ source: p.parent, data: { jitb: 1, ...m } }),
    last: type => p.sent.filter(m => m.type === type).at(-1),
    saved: () => h.last("save")?.data.changes, count: type => p.sent.filter(m => m.type === type).length,
    answer: d => h.reply({ type: "drafts", id: h.last("help").id, drafts: { why: "Same work.", already: false, was: "", ...d } }),
  };
  return h;
}

export async function runTests(tests) {
  let failed = 0;
  for (const [name, test] of Object.entries(tests)) {
    try { await test(); } catch (e) { failed++; console.log(`FAIL ${name}: ${e.stack.split("\n").slice(0, 5).join("\n")}`); }
  }
  console.log(`${Object.keys(tests).length - failed} passed, ${failed} failed`);
  process.exit(failed ? 1 : 0);
}
