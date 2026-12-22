// Runs the script of app/dashboard-app.html with a stand-in page and engine. Started by test_app_page.py.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const html = readFileSync(new URL("../app/dashboard-app.html", import.meta.url), "utf-8");
const script = html.match(/<script type="module">([\s\S]*?)<\/script>/)[1];
const tick = () => new Promise(r => setImmediate(r));

function element(id) {
  const attrs = {};
  return {
    id, hidden: true, textContent: "", value: "", className: "", inert: false, dataset: {}, handlers: {},
    classList: { contains(c) { return this.of().split(" ").includes(c); }, of: () => "" },
    setAttribute(k, v) { attrs[k] = v; }, removeAttribute(k) { delete attrs[k]; }, getAttribute: k => attrs[k],
    addEventListener(k, f) { this.handlers[k] = f; }, focus() {}, append() {}, before() {}, remove() {},
    getContext: () => new Proxy({}, { get: () => () => ({ addColorStop() {} }), set: () => true }), toDataURL: () => "",
  };
}

// Opens the app. `hold` keeps engine calls waiting until `finish()`.
async function open({ hold = false, replies = {} } = {}) {
  const els = {}, calls = [], waiting = [], sent = [], opened = [];
  const $ = id => {
    if (!els[id]) { const e = els[id] = element(id); e.classList.of = () => e.className; }
    return els[id];
  };
  const tabs = ["jobs", "preferences", "bullets", "facts", "gaps"].map(v => { const b = element("tab-" + v); b.dataset.view = v; b.closest = () => b; return b; });
  $("frame").contentWindow = { postMessage: m => sent.push(m) };
  const listeners = [];
  const spawn = (cmd, args) => {
    const engineArgs = args.slice(args.findIndex(a => a.endsWith("jobinthebag.py")) + 1);
    calls.push(engineArgs);
    const on = { out: [], err: [], close: [] };
    const view = engineArgs.includes("--view") ? engineArgs.at(-1) : "jobs";
    const reply = replies[engineArgs.slice(0, 2).join(" ")]?.shift()
      ?? (engineArgs[0] === "dashboard"
        ? { out: JSON.stringify({ version: 1, view, html: `<html lang="en">${view}`, out_dir: "D:\\out" }) } : { out: "done" });
    const go = () => {
      on.out.forEach(f => f(reply.out ?? "")); on.err.forEach(f => f(reply.err ?? "")); on.close.forEach(f => f(reply.code ?? 0));
    };
    if (state.hold) waiting.push(go); else setImmediate(go);
    return { stdout: { on: (_, f) => on.out.push(f) }, stderr: { on: (_, f) => on.err.push(f) }, on: (k, f) => on[k]?.push(f) };
  };
  const state = { hold };
  const desktop = {
    install: { state: async () => "installed" }, app: { dock: { setIcon: async () => {} } }, os: { platform: async () => "win32" },
    permissions: { state: async () => "granted" }, fs: { exists: async () => true },
    shell: { openPath: async p => { opened.push(p); } }, childProcess: { spawn },
  };
  const document = {
    getElementById: $, createElement: () => element("new"), documentElement: element("root"),
    querySelectorAll: s => (assert.equal(s, "#tabs button"), tabs),
  };
  const storage = { getItem: () => JSON.stringify({ py: "py -3", dir: "D:\\app" }), setItem() {} };
  new Function("document", "localStorage", "window", "claude", "navigator", script)(
    document, storage, { addEventListener: (_, f) => listeners.push(f) }, { use: async () => desktop }, {});
  const app = {
    $, calls, sent, opened, state,
    settle: async () => { for (let i = 0; i < 12; i++) await tick(); },
    finish: async () => { while (waiting.length) { waiting.shift()(); await app.settle(); } },
    say: (data, source = $("frame").contentWindow) => listeners.forEach(f => f({ source, data: { jitb: 1, ...data } })),
    tab: v => $("tabs").onclick({ target: tabs.find(t => t.dataset.view === v) }),
    current: () => tabs.find(t => t.getAttribute("aria-current"))?.dataset.view,
    shown: () => $("frame").srcdoc?.replace(/<[^>]*>/, ""),
    asking: () => !$("confirm").hidden,
    edited: () => app.say({ type: "dirty", value: true }),
    save: (changes = { tailor: 80 }) => app.say({ type: "save", what: "preferences", data: { base: "b", changes } }),
  };
  $("frame").hidden = true;
  await app.settle();
  return app;
}
async function preferences(options) {
  const app = await open(options);
  app.tab("preferences"); await app.settle();
  assert.equal(app.shown(), "preferences");
  app.calls.length = 0;
  return app;
}

const tests = {
  async "only the framed page is listened to"() {
    const app = await open(); app.calls.length = 0;
    app.say({ type: "run", args: ["export", "li:1"] }, {}); await app.settle();
    assert.deepEqual(app.calls, []);
  },
  async "only known commands with safe keys run"() {
    const app = await open(); app.calls.length = 0;
    for (const args of [["forget", "li:1"], ["export", "--force"], ["export", "li:1", "x"], ["mark", "li:1", "nope"], ["export", "a b"], "export"]) {
      app.say({ type: "run", args }); await app.settle();
    }
    assert.deepEqual(app.calls, []);
    app.say({ type: "run", args: ["export", "li:1"] }); await app.settle();
    assert.deepEqual(app.calls[0], ["export", "li:1"]);
  },
  async "a save runs profile set and reloads the tab"() {
    const app = await preferences();
    app.edited(); app.save(); await app.settle();
    assert.deepEqual(app.calls, [["profile", "set", "--json", '{"base":"b","changes":{"tailor":80}}'],
      ["dashboard", "--app", "--view", "preferences"]]);
    app.$("refresh").onclick(); assert.equal(app.asking(), false);
  },
  async "a refused save goes back to the page and keeps the edits"() {
    const app = await preferences({ replies: { "profile set": [{ code: 1, err: "error: too large\n" }] } });
    app.edited(); app.save(); await app.settle();
    assert.deepEqual(app.sent, [{ jitb: 1, type: "saved", ok: false, error: "Too large" }]);
    assert.equal(app.calls.length, 1);
    assert.equal(app.$("frame").inert, false);
    app.tab("jobs"); assert.equal(app.asking(), true);
  },
  async "saves that are not allowed are refused"() {
    const app = await preferences();
    app.say({ type: "save", what: "forget", data: { base: "b", changes: {} } });
    app.save([]); app.say({ type: "save", what: "preferences" }); app.save({ locations: ["x".repeat(21000)] });
    await app.settle();
    assert.equal(app.sent.length, 4); assert.deepEqual(app.calls, []);
    const jobs = await open(); jobs.calls.length = 0;
    jobs.save(); jobs.say({ type: "undo", what: "preferences" }); await jobs.settle();
    assert.deepEqual(jobs.calls, []);
  },
  async "each tab saves and undoes with its own command"() {
    const app = await open();
    app.tab("bullets"); await app.settle(); app.calls.length = 0;
    app.save(); await app.settle(); assert.deepEqual(app.calls, []);   // Preferences is not the open tab
    app.say({ type: "save", what: "bullets", data: { base: "b", changes: { delete: "x" } } }); await app.settle();
    app.say({ type: "undo", what: "bullets" }); app.$("confirmyes").onclick(); await app.settle();
    const page = ["dashboard", "--app", "--view", "bullets"];
    assert.deepEqual(app.calls, [["bullets", "set", "--json", '{"base":"b","changes":{"delete":"x"}}'], page,
      ["bullets", "undo"], page]);
    app.calls.length = 0;
    for (const what of ["constructor", "toString", "__proto__"]) {
      app.say({ type: "save", what, data: { base: "b", changes: {} } }); app.say({ type: "undo", what });
    }
    await app.settle(); assert.deepEqual(app.calls, []);
  },
  async "undo asks first and says what is lost"() {
    const app = await open(); app.tab("bullets"); await app.settle(); app.calls.length = 0;
    app.say({ type: "undo", what: "bullets", label: "This takes away X." });
    assert.equal(app.$("confirmtext").textContent, "Undo the last save? This takes away X.");
    app.edited(); app.say({ type: "undo", what: "bullets", label: "This takes away X." });
    assert.match(app.$("confirmtext").textContent, /X\. .*unsaved changes/);
    await app.settle(); assert.deepEqual(app.calls, []);
    app.$("confirmyes").onclick(); await app.settle();
    assert.deepEqual(app.calls[0], ["bullets", "undo"]);
  },
  async "a late message from the old tab does not move the new one"() {
    const app = await open({ hold: true }); await app.finish();
    app.tab("bullets"); app.say({ type: "scroll", y: 640 }); app.say({ type: "state", hash: "f=ready" });
    await app.finish();
    assert.equal(app.shown(), "bullets"); assert.doesNotMatch(app.$("frame").srcdoc, /data-(scroll|hash)/);
  },
  async "each tab comes back to its own place"() {
    const app = await open();
    app.say({ type: "scroll", y: 50 }); app.say({ type: "state", theme: "dark", hash: "f=ready" });
    app.tab("bullets"); await app.settle();
    assert.doesNotMatch(app.$("frame").srcdoc, /data-(scroll|hash)/);
    app.say({ type: "scroll", y: 700 }); app.say({ type: "state", hash: "q=redis" }); app.say({ type: "state", hash: '"><b>' });
    app.$("refresh").onclick(); await app.settle();
    assert.match(app.$("frame").srcdoc, /data-theme="dark" data-hash="q=redis" data-scroll="700"/);
    app.tab("jobs"); await app.settle();
    assert.match(app.$("frame").srcdoc, /data-hash="f=ready" data-scroll="50"/);
  },
  async "leaving with unsaved edits asks first"() {
    for (const leave of [a => a.tab("jobs"), a => a.$("refresh").onclick(), a => a.$("setbtn").onclick(),
      a => a.say({ type: "undo", what: "preferences" }), a => a.$("settings").handlers.submit({ preventDefault() {} })]) {
      const app = await preferences();
      app.$("py").value = "py -3"; app.$("dir").value = "D:\\app";
      app.edited(); leave(app); await app.settle();
      assert.equal(app.asking(), true); assert.deepEqual(app.calls, []); assert.equal(app.current(), "preferences");
      app.$("confirmno").onclick(); assert.equal(app.asking(), false);
    }
  },
  async "the first load finishes before a tab can open"() {
    const app = await open({ hold: true });
    app.tab("preferences"); await app.settle();
    assert.equal(app.current(), undefined);   // the markup marks Jobs; nothing changed it
    await app.finish(); assert.equal(app.shown(), "jobs");
    app.state.hold = false; app.tab("preferences"); await app.settle();
    assert.equal(app.shown(), "preferences");
  },
  async "nothing can be typed while a step runs"() {
    const app = await preferences();
    for (const act of [() => app.$("refresh").onclick(), () => { app.say({ type: "undo", what: "preferences" }); app.$("confirmyes").onclick(); }, () => app.save()]) {
      app.state.hold = true; act(); await app.settle();
      assert.equal(app.$("frame").inert, true);
      await app.finish(); app.state.hold = false; await app.settle();
      assert.equal(app.$("frame").inert, false);
    }
  },
  async "an old question is dropped when things move on"() {
    let app = await open();
    app.say({ type: "run", args: ["remove", "li:1"] }); assert.equal(app.asking(), true);
    app.tab("preferences"); await app.settle(); assert.equal(app.asking(), false);
    app = await preferences();
    app.edited(); app.say({ type: "undo", what: "preferences" }); assert.equal(app.asking(), true);
    app.save(); await app.settle(); assert.equal(app.asking(), false);
    app.$("confirmyes").onclick(); await app.settle();
    assert.equal(app.calls.some(c => c[1] === "undo"), false);
  },
  async "remove still asks, then runs"() {
    const app = await open(); app.calls.length = 0;
    app.say({ type: "run", args: ["remove", "li:1"], label: "Examplecorp" });
    assert.match(app.$("confirmtext").textContent, /Remove Examplecorp/); assert.deepEqual(app.calls, []);
    app.$("confirmyes").onclick(); await app.settle();
    assert.deepEqual(app.calls[0], ["remove", "li:1"]);
  },
  async "a save whose reload fails says it was saved and can be refreshed"() {
    const bad = { code: 1, err: "error: database is locked\n" };
    const again = await preferences({ replies: {
      "profile set": [{ out: "saved: Tailor at\n" }], "dashboard --app": [undefined, undefined, bad] } });
    again.edited(); again.save(); await again.settle();
    assert.match(again.$("msg").textContent, /^Saved.*[Dd]atabase is locked/);
    assert.equal(again.$("frame").hidden, true);
    again.$("refresh").onclick(); assert.equal(again.asking(), false); await again.settle();
    assert.equal(again.$("frame").hidden, false);
  },
  async "a tab that fails to load does not show the old page and can be clicked again"() {
    const app = await open({ replies: { "dashboard --app": [undefined, { code: 1, err: "error: no\n" }] } });
    app.tab("preferences"); await app.settle();
    assert.equal(app.$("frame").hidden, true);
    app.tab("preferences"); await app.settle();
    assert.equal(app.shown(), "preferences"); assert.equal(app.$("frame").hidden, false);
  },
  async "a page for another tab is not shown"() {
    const wrong = { out: JSON.stringify({ version: 1, view: "jobs", html: "<html>jobs", out_dir: "" }) };
    const app = await open({ replies: { "dashboard --app": [undefined, wrong] } });
    app.tab("preferences"); await app.settle();
    assert.equal(app.$("frame").hidden, true);
  },
  async "only resumes and folders inside the output folder open"() {
    const app = await open();
    for (const path of ["../x.pdf", "C:/x.pdf", "/x.pdf", "a/b.exe", ""]) app.say({ type: "open", path });
    await app.settle(); assert.deepEqual(app.opened, []);
    app.say({ type: "open", path: "2026-12/A/R.pdf" }); await app.settle();
    assert.deepEqual(app.opened, ["D:\\out\\2026-12\\A\\R.pdf"]);
  },
};

let failed = 0;
for (const [name, test] of Object.entries(tests)) {
  try { await test(); } catch (e) { failed++; console.log(`FAIL ${name}: ${e.stack.split("\n").slice(0, 6).join("\n")}`); }
}
console.log(`${Object.keys(tests).length - failed} passed, ${failed} failed`);
process.exit(failed ? 1 : 0);
