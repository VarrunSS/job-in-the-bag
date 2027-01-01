// Runs the script of app/dashboard-app.html with a stand-in page and engine. Started by test_app_page.py.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const html = readFileSync(new URL("../app/dashboard-app.html", import.meta.url), "utf-8");
const script = html.match(/<script type="module">([\s\S]*?)<\/script>/)[1];
const FRAMES = ["frame", "frame2", "frame3"];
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
async function open({ hold = false, replies = {}, saved = { py: "py -3", dir: "D:\\app" }, sample = null, plugins = null, exists = async () => true, access = "granted", python = true, install = null } = {}) {
  const els = {}, runs = [], polls = [], calls = [], waiting = [], sent = [], opened = [], input = [], kept = [];
  const $ = id => {
    if (!els[id]) { const e = els[id] = element(id); e.classList.of = () => e.className; }
    return els[id];
  };
  const tabs = ["jobs", "resume", "gaps", "preferences"].map(v => { const b = element("tab-" + v); b.dataset.view = v; b.closest = () => b; return b; });
  for (const f of FRAMES) $(f).contentWindow = { postMessage: m => sent.push(m) };
  for (const f of FRAMES.slice(1)) $(f).className = "back";
  const front = () => $(FRAMES.find(f => $(f).className !== "back"));
  const listeners = [];
  const launched = [];
  const spawn = (cmd, args) => {
    if (!args.some(a => a.endsWith("jobinthebag.py") || a === "-c")) {   // a link
      launched.push([cmd, ...args]); calls.push(args);
      const on = {}; setImmediate(() => state.nolink ? on.error?.(new Error("no program for it")) : on.close?.(0));
      return { on: (k, f) => { on[k] = f; } };
    }
    const engineArgs = args.slice(args.findIndex(a => a.endsWith("jobinthebag.py")) + 1);
    (engineArgs[0] === "run" ? runs : calls).push(engineArgs[0] === "run" ? engineArgs.slice(1).join(" ") : engineArgs);   // a run has a list of its own
    const on = { out: [], err: [], close: [], error: [] };
    const view = engineArgs.includes("--view") ? engineArgs.at(-1) : "jobs";
    const reply = replies[engineArgs.slice(0, 2).join(" ")]?.shift()
      ?? (engineArgs[0] === "run" ? { code: 2, err: "error: no such command" }   // an engine from before the card
        : args.includes("-c") ? { code: python ? 0 : 1 } : engineArgs[0] === "dashboard"
        ? { out: JSON.stringify({ version: 1, view, html: `<html lang="en">${view}`, out_dir: "D:\\out", gaps: 3 }) } : { out: "done" });
    const go = () => {
      on.out.forEach(f => f(reply.out ?? "")); on.err.forEach(f => f(reply.err ?? "")); on.close.forEach(f => f(reply.code ?? 0));
    };
    if (reply.held) reply.held.push(go); else if (state.hold) waiting.push(go); else setImmediate(go);
    return { stdin: { write: async t => { input.push(t); }, end: async () => {} }, stdout: { on: (_, f) => on.out.push(f) }, stderr: { on: (_, f) => on.err.push(f) }, on: (k, f) => on[k]?.push(f) };
  };
  const state = { hold };
  const desktop = {
    install: { state: async () => "installed" }, app: { dock: { setIcon: async () => {} } }, os: { platform: async () => "win32" },
    permissions: { state: async () => access, request: async () => ({ "full-access": access }), manage: async () => {} },
    fs: { exists, readFile: async () => JSON.stringify({ plugins }) },
    shell: { openPath: async p => { opened.push(p); } }, childProcess: { spawn },
  };
  if (install) { desktop.install = install; delete desktop.fs; }   // the page in a browser tab, not the app
  const document = {
    getElementById: $, createElement: () => element("new"), documentElement: element("root"),
    querySelectorAll: s => (assert.equal(s, "#tabs button"), tabs), hidden: false, addEventListener: (_, f) => { state.visible = f; },
  };
  const storage = { getItem: () => saved && JSON.stringify(saved), setItem: (_, v) => kept.push(JSON.parse(v)) };
  const later = (f, ms) => { if (ms !== 3000) return setTimeout(f, ms); polls.push(f); return f; };   // the look at a run
  const never = f => { const i = polls.indexOf(f); if (i >= 0) polls.splice(i, 1); else clearTimeout(f); };
  new Function("document", "localStorage", "window", "claude", "navigator", "setTimeout", "clearTimeout", script)(
    document, storage, { addEventListener: (_, f) => listeners.push(f) }, { use: async n => n === "desktop" ? desktop : sample }, {}, later, never);
  const app = {
    runs, polls, launched, document,
    poll: async () => { const f = polls.shift(); f?.(); await app.settle(); },
    scout: async act => { app.say({ type: "scout", act }); await app.settle(); },
    cards: () => sent.filter(m => m.type === "card").map(m => m.html.replace(/<[^>]*>/g, "")),
    $, tabs, calls, sent, opened, state, input, kept,
    settle: async () => { for (let i = 0; i < 12; i++) await tick(); },
    finish: async () => { while (waiting.length) { waiting.shift()(); await app.settle(); } },
    say: (data, source = front().contentWindow) => listeners.forEach(f => f({ source, data: { jitb: 1, ...data } })),
    tab: v => { const target = tabs.find(t => t.dataset.view === v); if (target) $("tabs").onclick({ target }); else app.go(v); },   // Bullets and Facts have no tab of their own
    laid: () => FRAMES.map($).filter(f => f.className === "back" && f.srcdoc).forEach(f => f.onload()),   // the hidden pages are laid out
    go: view => app.say({ type: "tab", view }),
    current: () => tabs.find(t => t.getAttribute("aria-current"))?.dataset.view,
    front, shown: () => front().srcdoc?.replace(/<[^>]*>/, ""),
    head: () => $("hero").hidden ? "" : $("herohead").textContent, grant: v => { access = v; },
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

const PLUGINS = { "other@x": [{ installPath: "D:\\other" }], "jobinthebag@jobinthebag": [{ installPath: "D:\\new" }] };
const setupPage = (profile, html = "setup") => ({ out: JSON.stringify({ version: 1, view: "setup", html: `<html lang="en">${html}`, out_dir: "D:\\out", profile, prompt: "SORT:" }) });
const card = (state, more = {}) => ({ out: JSON.stringify({ version: 1, allow: 1, state, run: 4, started: "2026-12-29T01:00:00Z", moved: "", ready: 0, watcher_lost: false, html: `<section id="scout">${state}</section>`, ...more }) });
const jobsPage = () => ({ out: JSON.stringify({ version: 1, view: "jobs", html: '<html lang="en"><section id="scout"></section>jobs', out_dir: "D:\\out", gaps: 3 }) });
function asks(answer, opts = {}) {   // a stand-in for asking Claude
  const s = async () => {}; s.asked = [];
  s.limits = async () => ({ images: opts.images === undefined ? { maxCount: 5 } : opts.images });
  s.json = async (text, o) => { s.asked.push({ text, o }); if (opts.wait) await opts.wait; if (o.signal.aborted) throw { code: "cancelled" }; if (opts.error) throw { code: opts.error }; return answer; };
  return s;
}
async function setup(options = {}) {
  const app = await open({ ...options, replies: { "dashboard --app": [setupPage(true)], ...options.replies } });
  assert.equal(app.shown(), "setup"); app.calls.length = app.input.length = 0;
  return app;
}

const tests = {
  async "clearing runs one fixed command and opens the setup"() {
    const app = await preferences({ replies: { "data clear": [{ out: "cleared your profile" }] } });
    app.edited(); app.say({ type: "data", act: "clear", what: "profile" }); await app.settle();
    assert.deepEqual(app.calls[0], ["data", "clear", "profile", "--yes"]);
    assert.equal(app.$("msg").textContent, "Cleared your profile.");
  },
  async "starting over is asked for on the resume only, and opens the setup"() {
    const app = await open({ replies: { "data clear": [{ out: "cleared your resume" }] } });
    app.tab("resume"); await app.settle(); app.calls.length = 0;
    for (const what of ["profile", "all"]) app.say({ type: "data", act: "clear", what }); await app.settle(); assert.deepEqual(app.calls, []);
    app.say({ type: "data", act: "clear", what: "resume" }); await app.settle();
    assert.deepEqual(app.calls.slice(0, 2), [["data", "clear", "resume", "--yes"], ["dashboard", "--app", "--view", "setup"]]);
    assert.equal(app.$("msg").textContent, "Cleared your resume.");
    const other = await preferences(); other.say({ type: "data", act: "clear", what: "resume" }); await other.settle(); assert.deepEqual(other.calls, []);
  },
  async "a clear that is refused says why in the page and in the bar"() {
    const app = await preferences({ replies: { "data clear": [{ code: 1, err: "error: a scout run is not finished" }] } });
    app.say({ type: "data", act: "clear", what: "all" }); await app.settle();
    assert.deepEqual(app.sent.at(-1), { jitb: 1, type: "data", error: "A scout run is not finished" });
    assert.match(app.$("msg").textContent, /Could not clear it/); assert.equal(app.calls.length, 1);
  },
  async "restore and delete are asked in the app, and Keep it does nothing"() {
    const app = await preferences();
    app.edited(); app.say({ type: "data", act: "delete", id: "20261226-205000", label: "an empty test backup" });
    assert.match(app.$("confirmtext").textContent, /from 2\d Dec 2026, \d\d:50 for good\? This cannot be undone\. You also have unsaved/);
    assert.deepEqual(app.calls, []); app.$("confirmno").onclick(); await app.settle(); assert.deepEqual(app.calls, []);
    app.say({ type: "data", act: "delete", id: "20261226-205000" }); app.$("confirmyes").onclick(); await app.settle();
    assert.deepEqual(app.calls[0], ["data", "delete", "20261226-205000", "--yes"]);
    app.say({ type: "data", act: "restore", id: "20261226-205000-2" }); app.$("confirmyes").onclick(); await app.settle();
    assert.ok(app.calls.some(c => c.join(" ") === "data restore 20261226-205000-2"));
    assert.equal(app.shown(), "preferences");
  },
  async "data requests that are not on the list are refused"() {
    const app = await preferences();
    for (const m of [{ act: "clear", what: "x" }, { act: "delete", id: "../x" }, { act: "delete", id: "--yes" }, { act: "show" }, { act: "restore" }]) app.say({ type: "data", ...m });
    await app.settle(); assert.deepEqual(app.calls, []); assert.equal(app.asking(), false);
    app.tab("bullets"); await app.settle(); app.calls.length = 0;
    app.say({ type: "data", act: "clear", what: "all" }); await app.settle(); assert.deepEqual(app.calls, []);   // only from its own page
  },
  async "the setup can restore, then shows the jobs, but not clear"() {
    const app = await setup();
    app.say({ type: "data", act: "clear", what: "all" }); app.say({ type: "data", act: "delete", id: "20261226-205000" });
    await app.settle(); assert.deepEqual(app.calls, []); assert.equal(app.asking(), false);
    app.say({ type: "data", act: "restore", id: "20261226-205000" }); app.$("confirmyes").onclick(); await app.settle();
    assert.deepEqual(app.calls, [["data", "restore", "20261226-205000"], ["dashboard", "--app"]]); assert.equal(app.shown(), "jobs");
  },
  async "a new user is told what the setup needs and nothing runs yet"() {
    const app = await open({ saved: null, access: "prompt" });
    assert.equal(app.head(), "Get your resume in the bag"); assert.deepEqual(app.calls, []);
    assert.equal(app.$("plan").hidden, false); assert.equal(app.$("uses").hidden, true); assert.match(app.$("heronote").textContent, /full access/);
    assert.equal(app.$("herogo").textContent, "Start setup"); assert.equal(app.$("heroalt").textContent, "I already have a profile");
  },
  async "start setup finds python and the plugin, then opens the setup"() {
    const app = await open({ saved: null, plugins: PLUGINS, replies: { "dashboard --app": [setupPage(false)] } });
    app.$("herogo").onclick(); await app.settle(); await app.settle();
    assert.deepEqual(app.kept.at(-1).dir, "D:\\new"); assert.equal(app.kept.at(-1).py, "py -3");
    assert.equal(app.shown(), "setup"); assert.equal(app.head(), "");
    assert.equal(app.tabs.every(t => t.disabled), true);   // no profile, so the tabs have nothing to show
    assert.equal(app.$("msg").textContent, "");
  },
  async "someone who has no profile after all is told why the setup opens"() {
    const app = await open({ saved: null, plugins: PLUGINS, replies: { "dashboard --app": [setupPage(false)] } });
    app.$("heroalt").onclick(); await app.settle(); await app.settle();
    assert.match(app.$("msg").textContent, /no profile on this computer yet/); assert.equal(app.head(), "");
  },
  async "when the plugin is not found the page says what to do"() {
    const app = await open({ saved: null, plugins: {} });
    app.$("herogo").onclick(); await app.settle();
    assert.equal(app.head(), "JobInTheBag was not found"); assert.equal(app.$("fixfolder").hidden, false); assert.equal(app.$("fixpython").hidden, true);
    assert.equal(app.$("settings").hidden, true);
    app.$("heroalt").onclick();
    assert.equal(app.head(), ""); assert.equal(app.$("settings").hidden, false); assert.equal(app.$("py").value, "py -3");
    app.$("setcancel").onclick(); assert.equal(app.head(), "JobInTheBag was not found");
  },
  async "when python is missing the page says so"() {
    const app = await open({ saved: null, plugins: PLUGINS, python: false });
    app.$("herogo").onclick(); await app.settle();
    assert.equal(app.head(), "Python was not found"); assert.equal(app.$("fixpython").hidden, false);
  },
  async "look again finds a plugin that was added meanwhile"() {
    const plugins = {}, app = await open({ saved: null, plugins });
    app.$("herogo").onclick(); await app.settle();
    Object.assign(plugins, PLUGINS); assert.equal(app.$("herogo").textContent, "Look again");
    app.$("herogo").onclick(); await app.settle(); await app.settle();
    assert.equal(app.shown(), "jobs"); assert.equal(app.head(), "");
  },
  async "nothing is looked for without access"() {
    const app = await open({ saved: null, plugins: PLUGINS, access: "denied" });
    app.$("herogo").onclick(); await app.settle();
    assert.deepEqual(app.calls, []); assert.match(app.$("heromsg").textContent, /Access was not allowed/); assert.equal(app.head(), "Get your resume in the bag");
  },
  async "coming back after an update says why it asks, and the resume goes in the bag"() {
    const app = await open({ access: "prompt", hold: true });
    assert.equal(app.head(), "Open your job search"); assert.deepEqual(app.calls, []); assert.equal(app.$("uses").hidden, false);
    assert.match(app.$("herolead").textContent, /has been updated/); assert.match(app.$("heronote").textContent, /all your files/);
    app.grant("granted"); app.$("herogo").onclick(); app.$("herogo").onclick(); await app.settle();
    assert.equal(app.$("hero").className, "in"); assert.equal(app.head(), "Open your job search");   // until the jobs are there
    assert.equal(app.calls.length, 1); await app.finish();
    assert.equal(app.shown(), "jobs"); assert.equal(app.head(), "");
  },
  async "access that is off can be turned on"() {
    const app = await open({ access: "denied" });
    assert.equal(app.head(), "Access is turned off"); assert.equal(app.$("herogo").textContent, "Turn on access");
    app.$("herogo").onclick(); await app.settle();
    assert.deepEqual(app.calls, []); assert.match(app.$("heromsg").textContent, /Access was not allowed/); assert.equal(app.$("hero").className, "");
    app.grant("granted"); app.$("herogo").onclick(); await app.settle(); assert.equal(app.shown(), "jobs");
  },
  async "with access the jobs open at once"() {
    const app = await open({ hold: true }); assert.equal(app.head(), "");   // at once, not after the page is there
    await app.finish(); assert.equal(app.shown(), "jobs");
  },
  async "a page that cannot load does not stay behind the opening screen"() {
    const app = await open({ access: "prompt", replies: { "dashboard --app": [{ code: 1, err: "error: profile.toml is broken" }] } });
    app.grant("granted"); app.$("herogo").onclick(); await app.settle();
    assert.equal(app.head(), ""); assert.match(app.$("msg").textContent, /Profile.toml is broken/);
  },
  async "a plugin that is gone is said on the opening screen"() {
    const app = await open({ plugins: {}, exists: async () => false, replies: { "dashboard --app": [{ code: 2, err: "can't open file" }] } });
    assert.equal(app.head(), "JobInTheBag was not found"); assert.equal(app.$("msg").textContent, ""); assert.equal(app.$("output").hidden, true);
    app.$("heroalt").onclick(); app.$("setcancel").onclick(); assert.equal(app.head(), "JobInTheBag was not found");
  },
  async "outside the app the page offers to install or open it"() {
    const asked = [];
    let app = await open({ install: { state: async () => "available", request: async () => { asked.push("request"); return "declined"; } } });
    assert.equal(app.$("herogo").textContent, "Install as app"); assert.equal(app.$("heroalt").hidden, true); assert.equal(app.$("uses").hidden, true);
    app.$("herogo").onclick(); await app.settle(); assert.deepEqual(asked, ["request"]); assert.match(app.$("heromsg").textContent, /not installed/);
    app = await open({ install: { state: async () => "installed", open: async () => { asked.push("open"); return "opened"; } } });
    assert.equal(app.$("herogo").textContent, "Open app"); app.$("herogo").onclick(); await app.settle(); assert.equal(asked.at(-1), "open");
    app = await open({ install: { state: async () => "unsupported" } });
    assert.equal(app.$("herogo").hidden, true); assert.match(app.$("herolead").textContent, /Claude desktop app/);
  },
  async "a plugin that moved after an update is found again"() {
    const app = await open({ plugins: PLUGINS, exists: async p => p.startsWith("D:\\new"), replies: { "dashboard --app": [{ code: 2, err: "can't open file" }] } });
    await app.settle();
    assert.equal(app.kept.at(-1).dir, "D:\\new"); assert.equal(app.shown(), "jobs");
  },
  async "asking Claude sends the prompt and the engine checks the answer"() {
    const sample = asks({ name: "A" });
    const app = await setup({ sample, replies: { "setup draft": [{ out: '{"checked":true}' }] } });
    app.say({ type: "ask", text: "my resume" }); await app.settle();
    assert.equal(sample.asked[0].text, "SORT:my resume"); assert.equal(sample.asked[0].o.images, undefined);
    assert.deepEqual(app.calls, [["setup", "draft", "--file", "-"]]);
    assert.deepEqual(JSON.parse(app.input[0]), { text: "my resume", answer: { name: "A" } });
    assert.deepEqual(app.sent, [{ jitb: 1, type: "draft", draft: { checked: true } }]);
  },
  async "notes for a bullet go to Claude with the engine's question, and the engine checks the answer"() {
    const sample = asks({ place: "new" }), about = { role: "Testco", did: "x" };
    const app = await open({ sample, replies: { "bullets prompt": [{ out: '{"prompt":"WRITE"}' }], "bullets drafts": [{ out: '{"place":"new","options":[]}' }] } });
    app.tab("bullets"); await app.settle(); app.calls.length = app.input.length = app.sent.length = 0;
    app.say({ type: "help", id: 4, about }); await app.settle();
    assert.equal(sample.asked[0].text, "WRITE");
    assert.deepEqual(app.calls, [["bullets", "prompt", "--file", "-"], ["bullets", "drafts", "--file", "-"]]);
    assert.deepEqual(app.input.map(t => JSON.parse(t)), [about, { about, answer: { place: "new" } }]);
    assert.deepEqual(app.sent, [{ jitb: 1, type: "drafts", id: 4, drafts: { place: "new", options: [] } }]);
  },
  async "help that fails says so in the form, and only Bullets and Gaps may ask"() {
    const sample = asks({}, { error: "rate_limited" }), app = await open({ sample, replies: { "bullets prompt": [{ code: 1, err: "error: write a few words" }, { out: '{"prompt":"P"}' }] } });
    app.say({ type: "help", id: 1, about: {} }); await app.settle(); assert.deepEqual(sample.asked, []);
    app.tab("gaps"); await app.settle(); app.sent.length = 0;
    app.say({ type: "help", id: 2, about: {} }); await app.settle();
    assert.deepEqual([app.sent[0].type, app.sent[0].id, app.sent[0].error], ["failed", 2, "Write a few words"]);
    app.say({ type: "help", id: 3, about: {} }); await app.settle(); assert.match(app.sent[1].error, /busy/); assert.equal(app.sent[1].id, 3);
    app.say({ type: "help", id: "x", about: "y" }); await app.settle(); assert.equal(app.sent.length, 2);
  },
  async "help can be stopped, and leaving the tab stops it"() {
    let go; const app = await open({ sample: asks({}, { wait: new Promise(r => { go = r; }) }), replies: { "bullets prompt": [{ out: '{"prompt":"P"}' }] } });
    app.tab("gaps"); await app.settle(); app.sent.length = 0;
    app.say({ type: "help", id: 1, about: {} }); await app.settle(); app.say({ type: "stop" }); go(); await app.settle();
    assert.equal(app.sent.some(m => m.type === "drafts"), false); app.tab("jobs"); await app.settle(); assert.equal(app.shown(), "jobs");
  },
  async "pages are told that Claude can be asked"() {
    const app = await open(); app.tab("bullets"); await app.settle(); assert.match(app.front().srcdoc, /data-claude="1"/);
  },
  async "a refused save hands the page the skills to ask about"() {
    const app = await preferences({ replies: { "profile set": [{ code: 1, err: "error: 'kibana' is not in facts.toml\nask: [{\"name\":\"Kibana\"}]" }, { code: 1, err: "error: no\nask: nonsense" }] } });
    app.save(); await app.settle();
    assert.deepEqual(app.sent.at(-1), { jitb: 1, type: "saved", ok: false, error: "'kibana' is not in facts.toml", ask: [{ name: "Kibana" }] });
    app.save(); await app.settle(); assert.equal(app.sent.at(-1).ask, undefined); assert.equal(app.sent.at(-1).error, "No");
  },
  async "a link to a bullet opens Bullets at it"() {
    const app = await open(); app.tab("gaps"); await app.settle();
    app.say({ type: "tab", view: "bullets", at: "te-3" }); await app.settle();
    assert.equal(app.shown(), "bullets"); assert.match(app.front().srcdoc, /data-hash="b=te-3"/);
    app.tab("gaps"); await app.settle(); app.say({ type: "tab", view: "bullets", at: '"><x' }); await app.settle();
    assert.doesNotMatch(app.front().srcdoc, /<x/);
  },
  async "sorting gaps saves without a reload, several at a time, in order"() {
    const app = await open({ hold: false, replies: { "gaps set": [{ out: "sorted 1 topic" }, { code: 1, err: "error: the database is busy" }] } });
    app.tab("gaps"); await app.settle(); app.calls.length = app.input.length = app.sent.length = 0;
    app.say({ type: "sort", topic: "go", answer: "no", waiting: 4 }); for (let i = 0; i < 5; i++) await null;   // it is on its way
    app.say({ type: "sort", topic: "rxjs", answer: "used", waiting: 4 }); app.say({ type: "sort", topic: "rxjs", answer: "open", waiting: 5 });
    await app.settle();
    assert.deepEqual(app.input.map(t => JSON.parse(t).changes.sort), [{ go: "no" }, { rxjs: "open" }]);
    assert.ok(app.calls.every(c => c.join(" ") === "gaps set --file -"));
    assert.deepEqual(app.sent, [{ jitb: 1, type: "sorted", ok: true, topics: ["go"] }, { jitb: 1, type: "sorted", ok: false, topics: ["rxjs"], error: "The database is busy" }]);
    assert.equal(app.$("gapcount").textContent, 5);
  },
  async "a long run of finished gaps is remembered"() {
    const app = await open(), hash = "step=details&done=" + "sometopicname%7C".repeat(40); app.tab("gaps"); await app.settle();
    app.say({ type: "state", hash }); app.$("refresh").onclick(); await app.settle(); assert.ok(app.front().srcdoc.includes(hash));
  },
  async "only Gaps may sort, and the page is told that it can"() {
    const app = await open(); app.calls.length = 0; app.say({ type: "sort", topic: "go", answer: "no", waiting: 1 }); await app.settle(); assert.deepEqual(app.calls, []);
    app.tab("gaps"); await app.settle(); assert.match(app.front().srcdoc, /data-sorts="1"/); app.calls.length = 0;
    app.say({ type: "sort", topic: 5, answer: "no" }); app.say({ type: "sort", topic: "go", answer: "yes" }); await app.settle(); assert.deepEqual(app.calls, []);
  },
  async "when Claude is not there or not allowed the page can say what to do"() {
    for (const [sample, error] of [[null, /does not work/], [asks({}, { error: "not_granted" }), /not allowed/]]) {
      const app = await setup({ sample }); app.say({ type: "ask", text: "x" }); await app.settle();
      assert.equal(app.sent[0].stuck, true); assert.match(app.sent[0].error, error); assert.deepEqual(app.calls, []);
    }
    const app = await setup({ sample: asks({}, { error: "rate_limited" }) }); app.say({ type: "ask", text: "x" }); await app.settle();
    assert.equal(app.sent[0].stuck, false); assert.equal(app.sent[0].type, "failed");
  },
  async "stop drops the answer and the app can go on"() {
    let go; const app = await setup({ sample: asks({}, { wait: new Promise(r => { go = r; }) }) });
    app.say({ type: "ask", text: "x" }); await app.settle(); app.say({ type: "stop" }); go(); await app.settle();
    assert.deepEqual(app.sent.map(m => m.error), ["Stopped."]); assert.deepEqual(app.calls, []);
    app.$("refresh").onclick(); await app.settle(); assert.equal(app.calls.length, 1);
  },
  async "leaving the setup while Claude reads drops the answer"() {
    let go; const app = await setup({ sample: asks({}, { wait: new Promise(r => { go = r; }) }) });
    app.say({ type: "ask", text: "x" }); await app.settle();
    app.say({ type: "tab", view: "jobs" }); await app.settle(); go(); await app.settle();
    assert.equal(app.shown(), "jobs"); assert.equal(app.sent.some(m => m.type === "draft"), false);
  },
  async "opening Settings while Claude reads ends the wait on the page"() {
    const app = await setup({ sample: asks({}, { wait: new Promise(() => {}) }) });
    app.say({ type: "ask", text: "x" }); await app.settle(); app.$("setbtn").onclick(); await app.settle();
    assert.deepEqual(app.sent.map(m => m.type), ["failed"]);
  },
  async "a word file goes to the engine and a text file does not"() {
    const app = await setup({ replies: { "setup docx": [{ out: '{"text":"from word"}' }] } });
    app.say({ type: "read", name: "CV.docx", data: new TextEncoder().encode("PK").buffer }); await app.settle();
    assert.deepEqual(JSON.parse(app.input[0]), { docx: "UEs=" });
    app.say({ type: "read", name: "cv.txt", data: new TextEncoder().encode("plain").buffer }); await app.settle();
    assert.deepEqual(app.sent.map(m => [m.text, m.pictures]), [["from word", 0], ["plain", 0]]); assert.equal(app.calls.length, 1);
  },
  async "the look of a word file is read by the engine, for the preferences page alone"() {
    const look = { own: "{}", file: "CV.docx" }, file = { type: "look", id: 3, name: "CV.docx", data: new TextEncoder().encode("PK").buffer };
    const app = await preferences({ replies: { "profile look": [{ out: JSON.stringify(look) }, { code: 1, err: "error: there is no text in that Word file" }] } });
    app.say(file); await app.settle();
    assert.deepEqual(app.calls.at(-1), ["profile", "look", "--file", "-"]); assert.deepEqual(JSON.parse(app.input[0]), { docx: "UEs=", name: "CV.docx" });
    assert.deepEqual(app.sent.at(-1), { jitb: 1, type: "look", id: 3, look });
    app.say({ ...file, id: 4 }); await app.settle();
    assert.equal(app.sent.at(-1).type, "failed"); assert.equal(app.sent.at(-1).id, 4); assert.match(app.sent.at(-1).error, /no text/);
    app.say({ ...file, id: 5, data: "x" }); await app.settle(); assert.match(app.sent.at(-1).error, /could not be read/);
    const other = await open(); other.calls.length = 0; other.say(file); await other.settle(); assert.deepEqual([other.calls, other.sent], [[], []]);
  },
  async "a job source is asked about through standard input, for the preferences page alone"() {
    const ask = { type: "source", id: 3, data: { key: "made-up" } };
    const app = await preferences({ replies: { "profile source": [{ out: '{"key": true, "checked": true}' }, { code: 1, err: "error: Reed did not accept the key" }] } });
    app.say(ask); await app.settle();
    assert.deepEqual(app.calls.at(-1), ["profile", "source", "--file", "-"]); assert.deepEqual(JSON.parse(app.input[0]), { key: "made-up" });
    assert.deepEqual(app.sent.at(-1), { jitb: 1, type: "source", id: 3, got: { key: true, checked: true } });
    app.say({ ...ask, id: 4 }); await app.settle(); assert.equal(app.sent.at(-1).type, "failed"); assert.match(app.sent.at(-1).error, /did not accept/);
    const other = await open(); other.calls.length = 0; other.say(ask); await other.settle(); assert.deepEqual([other.calls, other.sent], [[], []]);
  },
  async "a setup step is saved through standard input"() {
    const app = await setup(), big = "x".repeat(50000);
    app.say({ type: "save", what: "setup", data: { base: "", changes: { resume: { text: big } } } }); await app.settle();
    assert.deepEqual(app.calls[0], ["setup", "set", "--file", "-"]); assert.equal(JSON.parse(app.input[0]).changes.resume.text, big);
  },
  async "progress is kept quietly, in order, and before the save"() {
    const app = await setup(); app.state.hold = true;
    for (const at of ["about", "job:0", "skills"]) app.say({ type: "keep", page: { at } });
    app.say({ type: "save", what: "setup", data: { base: "", changes: { resume: {} } } }); await app.settle();
    assert.deepEqual(app.calls, [["setup", "keep", "--file", "-"]]); await app.finish();
    assert.deepEqual(app.input.slice(0, -1).map(t => JSON.parse(t).at), ["skills"]);
    assert.deepEqual(app.calls.map(c => c.slice(0, 2).join(" ")), ["setup keep", "setup set", "dashboard --app"]);
  },
  async "progress that could not be kept is said, and asked about on leaving"() {
    const app = await setup({ replies: { "setup keep": [{ code: 1, err: "error: disk full" }] } });
    app.say({ type: "keep", page: { at: "about" } }); await app.settle();
    assert.match(app.$("msg").textContent, /Could not keep your progress\. .*disk full/i);
    app.tab("jobs"); await app.settle(); assert.equal(app.asking(), true);
  },
  async "only the setup page can read files or ask Claude"() {
    const sample = asks({}); const app = await open({ sample }); app.calls.length = 0;
    app.say({ type: "ask", text: "x" }); app.say({ type: "read", name: "a.docx", data: new ArrayBuffer(2) }); app.say({ type: "tab", view: "nope" }); await app.settle();
    assert.deepEqual([sample.asked, app.calls, app.sent], [[], [], []]);
  },
  async "only the framed page is listened to"() {
    const app = await open(); app.calls.length = 0;
    app.say({ type: "run", args: ["export", "li:1"] }, {}); await app.settle();
    assert.deepEqual(app.calls, []);
  },
  async "only known commands with safe keys run"() {
    const app = await open(); app.calls.length = 0;
    for (const args of [["forget", "li:1"], ["export", "--force"], ["export", "li:1", "x"], ["mark", "li:1", "nope"], ["export", "a b"], ["unmark", "li:1"], ["mark-stale", "--days", "1"], ["mark-stale --days 14"], ["gaps later"], ["gaps", "undo"], "export"]) {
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
    const [page, one, two] = ["bullets", "resume", "facts"].map(v => ["dashboard", "--app", "--view", v]);
    assert.deepEqual(app.calls, [["bullets", "set", "--json", '{"base":"b","changes":{"delete":"x"}}'], page, one, two,
      ["bullets", "undo"], page, one, two]);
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
    app.say({ type: "run", args: ["mark-stale", "--days", "14"] }); assert.equal(app.asking(), true);
    app.tab("preferences"); await app.settle(); assert.equal(app.asking(), false);
    app = await preferences();
    app.edited(); app.say({ type: "undo", what: "preferences" }); assert.equal(app.asking(), true);
    app.save(); await app.settle(); assert.equal(app.asking(), false);
    app.$("confirmyes").onclick(); await app.settle();
    assert.equal(app.calls.some(c => c[1] === "undo"), false);
  },
  async "every change can be undone from its message"() {
    for (const [args, text, back] of [[["remove", "li:1"], "Removed Examplecorp.", ["unremove", "li:1"]],
      [["mark", "li:1", "no-reply"], "Marked Examplecorp as no reply.", ["unmark", "li:1"]]]) {
      const app = await open(); app.calls.length = 0;
      app.say({ type: "run", args, label: "Examplecorp" }); await app.settle();
      assert.deepEqual(app.calls, [args, ["dashboard", "--app"]]);
      assert.equal(app.$("msg").textContent, text); assert.equal(app.$("msgundo").hidden, false);
      app.calls.length = 0; app.$("msgundo").onclick(); await app.settle();
      assert.deepEqual(app.calls, [back, ["dashboard", "--app"]]);
      assert.equal(app.$("msg").textContent, "Undone."); assert.equal(app.$("msgundo").hidden, true);
    }
  },
  async "a change updates the page that is there, and Refresh loads it afresh"() {
    const app = await open(); const was = app.$("frame").srcdoc = "kept"; app.sent.length = 0;
    app.say({ type: "run", args: ["mark", "li:1", "applied"] }); await app.settle();
    app.$("msgundo").onclick(); await app.settle();
    app.say({ type: "apply", key: "li:1", url: "https://example.com/", path: "" }); await app.settle();
    assert.equal(app.$("frame").srcdoc, was);
    assert.deepEqual(app.sent.map(m => [m.type, m.html]), Array(3).fill(["page", '<html lang="en">jobs']));
    app.$("refresh").onclick(); await app.settle();
    assert.equal(app.shown(), "jobs"); assert.equal(app.sent.length, 3);
  },
  async "an undo that is refused says why, and a step with nothing to take back has no undo"() {
    const app = await open({ replies: { "unmark li:1": [{ code: 1, err: "error: li:1 has changed since\n" }] } });
    app.say({ type: "run", args: ["mark", "li:1", "applied"] }); await app.settle();
    app.$("msgundo").onclick(); await app.settle();
    assert.equal(app.$("msg").textContent, "Could not undo. Li:1 has changed since"); assert.equal(app.$("toast").className, "bad");
    app.say({ type: "run", args: ["export", "li:1"] }); await app.settle();
    assert.equal(app.$("msgundo").hidden, true);
  },
  async "an old undo does not outlive the page it was about"() {
    const app = await open();
    app.say({ type: "run", args: ["mark", "li:1", "applied"] }); await app.settle();
    app.tab("bullets"); await app.settle();
    assert.equal(app.$("msgundo").hidden, true); assert.equal(app.$("toast").hidden, true);
  },
  async "mark all as no reply asks, and its undo names the jobs"() {
    const app = await open({ replies: { "mark-stale --days": [{ out: "marked 2 job(s)\nli:1 | A | Dev | applied\nli:2 | B | Dev | applied\n" }] } });
    app.calls.length = 0;
    app.say({ type: "run", args: ["mark-stale", "--days", "14"] }); await app.settle();
    assert.equal(app.asking(), true); assert.deepEqual(app.calls, []);
    app.$("confirmyes").onclick(); await app.settle();
    assert.equal(app.$("msg").textContent, "Marked 2 applications as no reply.");
    app.$("msgundo").onclick(); await app.settle();
    assert.ok(app.calls.some(c => c.join(" ") === "unmark li:1 li:2"));
  },
  async "a mark that is saved can be undone even when the page does not reload"() {
    const app = await open({ replies: { "dashboard --app": [undefined, { code: 1, err: "error: busy\n" }] } });
    app.say({ type: "run", args: ["mark", "li:1", "applied"], label: "Examplecorp" }); await app.settle();
    assert.match(app.$("msg").textContent, /Marked Examplecorp as applied, but the page could not reload/);
    assert.equal(app.$("msgundo").hidden, false);
    app.$("msgundo").onclick(); await app.settle();
    assert.ok(app.calls.some(c => c.join(" ") === "unmark li:1"));
  },
  async "an undo that would leave some jobs out is not offered"() {
    const app = await open({ replies: { "mark-stale --days": [{ out: "marked 2 job(s)\nli:1 | A | Dev | applied\n--odd key | B | Dev | applied\n" }] } });
    app.say({ type: "run", args: ["mark-stale", "--days", "14"] }); app.$("confirmyes").onclick(); await app.settle();
    assert.equal(app.$("msg").textContent, "Marked 2 applications as no reply."); assert.equal(app.$("msgundo").hidden, true);
  },
  async "open to apply opens the folder and the posting, then remembers it"() {
    const app = await open(); app.calls.length = 0;
    app.say({ type: "apply", key: "li:1", url: "https://example.com/j/1?a=1&b=2", path: "2026-12/A/" }); await app.settle();
    assert.deepEqual(app.opened, ["D:\\out\\2026-12\\A"]);
    assert.deepEqual(app.calls, [["url.dll,FileProtocolHandler", "https://example.com/j/1?a=1&b=2"], ["opened", "li:1"], ["dashboard", "--app"]]);
    assert.match(app.$("msg").textContent, /Choose Mark applied/);
  },
  async "open to apply refuses what is not a web address or a job"() {
    const app = await open(); app.calls.length = 0;
    app.say({ type: "apply", key: "li:1", url: "file:///c:/x", path: "" }); await app.settle();
    app.say({ type: "apply", key: "--force", url: "https://example.com/", path: "" }); await app.settle();
    assert.deepEqual(app.calls, []); assert.equal(app.$("toast").className, "bad");
  },
  async "the resume tab opens on the resume and keeps the view that was open"() {
    const app = await open();
    app.tab("resume"); await app.settle(); assert.equal(app.shown(), "resume"); app.laid();
    app.go("facts"); assert.equal(app.shown(), "facts"); assert.equal(app.current(), "resume");
    app.calls.length = 0; app.tab("resume"); await app.settle(); assert.deepEqual(app.calls, []);   // already there
    app.tab("jobs"); await app.settle(); app.tab("resume"); await app.settle();
    assert.equal(app.shown(), "facts");
  },
  async "each of the three views is made ready once, and switching runs nothing"() {
    const app = await open();
    app.tab("resume"); await app.settle();
    assert.deepEqual(app.calls.slice(-3).map(c => c.at(-1)), ["resume", "bullets", "facts"]);
    app.front().onload(); await new Promise(r => setTimeout(r, 200)); app.laid(); app.calls.length = 0;
    for (const v of ["bullets", "facts", "resume", "facts", "bullets", "resume"]) {
      app.go(v); assert.equal(app.shown(), v); assert.equal(app.$("loading").hidden, true);
      assert.equal(FRAMES.filter(f => app.$(f).className === "").length, 1);
    }
    await app.settle(); assert.deepEqual(app.calls, []);
    const hidden = app.$(FRAMES.find(f => app.$(f).className === "back"));
    app.say({ type: "tab", view: "facts" }, hidden.contentWindow); assert.equal(app.shown(), "resume");   // a hidden view is not heard
  },
  async "a save makes the other views afresh, and the old ones are not shown"() {
    const app = await open();
    app.tab("resume"); await app.settle(); app.laid(); app.calls.length = 0;
    app.say({ type: "save", what: "resume", data: { base: "b", changes: { headline: "x" } } }); await app.settle();
    assert.deepEqual(app.calls.map(c => c.join(" ")), ['resume set --json {"base":"b","changes":{"headline":"x"}}',
      "dashboard --app --view resume", "dashboard --app --view bullets", "dashboard --app --view facts"]);
    app.go("facts"); assert.equal(app.shown(), "resume");
    app.laid(); assert.equal(app.shown(), "facts");
    app.go("resume"); app.calls.length = 0;
    app.say({ type: "undo", what: "resume" }); app.$("confirmyes").onclick(); await app.settle();
    assert.deepEqual(app.calls[0], ["resume", "undo"]);
  },
  async "edits discarded at the switch are gone on the way back"() {
    const app = await open();
    app.tab("resume"); await app.settle(); app.laid();
    app.edited(); app.go("facts"); assert.equal(app.asking(), true); assert.equal(app.shown(), "resume");
    app.calls.length = 0; app.$("confirmyes").onclick(); assert.equal(app.shown(), "facts"); await app.settle();
    assert.deepEqual(app.calls, [["dashboard", "--app", "--view", "resume"]]);
    app.go("bullets"); assert.equal(app.shown(), "bullets");   // the third one was not touched
  },
  async "discarding is asked once, also when the view is not ready yet"() {
    const app = await open({ hold: true }); await app.finish();
    app.tab("resume"); await app.settle(); app.state.hold = false; await app.finish();
    app.edited(); app.go("facts"); app.$("confirmyes").onclick(); assert.equal(app.shown(), "resume");
    app.laid(); assert.equal(app.asking(), false); assert.equal(app.shown(), "facts");
    app.tab("jobs"); await app.settle(); app.tab("resume"); await app.settle();
    app.go("bullets"); app.edited(); app.laid(); assert.equal(app.asking(), true); assert.equal(app.shown(), "facts");   // typed while waiting
  },
  async "a view that cannot be made ready is loaded in the ordinary way"() {
    const app = await open({ replies: { "dashboard --app": [undefined, undefined, { code: 1, err: "error: busy\n" }] } });
    app.tab("resume"); await app.settle();
    app.go("bullets"); await app.settle();
    assert.equal(app.shown(), "bullets"); assert.equal(app.$("frame").className, "");
  },
  async "a link to one bullet opens it there without asking the engine, once"() {
    const app = await open();
    app.tab("resume"); await app.settle(); app.laid(); app.calls.length = 0;
    app.say({ type: "tab", view: "bullets", at: "ex-1" }); assert.equal(app.shown(), "resume");
    app.laid(); assert.equal(app.shown(), "bullets"); assert.match(app.front().srcdoc, / data-hash="b=ex-1"/);
    assert.deepEqual(app.calls, []);
    app.tab("jobs"); await app.settle(); app.tab("resume"); await app.settle();
    assert.equal(app.shown(), "bullets"); assert.doesNotMatch(app.front().srcdoc, /data-hash/);
    app.say({ type: "tab", view: "bullets", at: "ex-1\"><b>" }); assert.doesNotMatch(app.front().srcdoc, /<b>/);
  },
  async "a new bullet opens the form with its company and text, which a long one leaves out"() {
    const app = await open();
    const fresh = async (role, text) => {
      app.go("resume"); await app.settle(); app.laid(); app.laid();
      app.say({ type: "tab", view: "bullets", fresh: { role, text } }); app.laid(); assert.equal(app.shown(), "bullets");
      return app.front().srcdoc.match(/data-hash="([^"]*)"/)?.[1];
    };
    app.tab("resume"); await app.settle(); app.laid();
    assert.equal(await fresh("R&D (Ltd)", "Cut \"x\" by 5%."), "n=R%26D%20%28Ltd%29&t=Cut%20%22x%22%20by%205%25.");
    assert.equal(app.sent.at(-1).type, "shown");   // so that the page says that it holds unsaved text
    assert.equal(await fresh("Testco", "\u20ac".repeat(900)), "n=Testco");
    for (const bad of [{ role: 3, text: "x" }, "x", null]) {
      const other = await open(); other.tab("resume"); await other.settle(); other.laid(); other.say({ type: "tab", view: "bullets", fresh: bad });
      assert.equal(other.shown(), "bullets"); assert.doesNotMatch(other.front().srcdoc, /data-hash/);
    }
  },
  async "the gaps tab shows how many are open"() {
    const app = await open();
    assert.equal(String(app.$("gapcount").textContent), "3"); assert.equal(app.$("gapcount").hidden, false);
  },
  async "another tab shows that it is loading, a refresh keeps the page"() {
    const app = await open({ hold: true });
    assert.equal(app.$("loading").hidden, false);
    await app.finish(); app.$("frame").onload(); await new Promise(r => setTimeout(r, 200)); assert.equal(app.$("loading").hidden, true);
    app.$("refresh").onclick(); await app.settle(); assert.equal(app.$("loading").hidden, true);
    await app.finish(); app.tab("gaps"); await app.settle(); assert.equal(app.$("loading").hidden, false);
  },
  async "a save whose reload fails says it was saved and can be refreshed"() {
    const bad = { code: 1, err: "error: database is locked\n" };
    const again = await preferences({ replies: {
      "profile set": [{ out: "saved: Write a resume at\n" }], "dashboard --app": [undefined, undefined, bad] } });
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
  // ---- the scout
  async "the jobs open with the card in them"() {
    const app = await open({ replies: { "run show": [card("running")], "dashboard --app": [jobsPage()] } });
    assert.match(app.front().srcdoc, /data-scout="1"/); assert.match(app.front().srcdoc, /<section id="scout">running<\/section>/);
    assert.deepEqual(app.runs, ["show --app"]);
  },
  async "an engine without the card keeps the copy button and says nothing"() {
    const app = await open({ replies: { "dashboard --app": [jobsPage()] } });
    assert.doesNotMatch(app.front().srcdoc, /data-scout/); assert.equal(app.$("toast").hidden, true); assert.equal(app.polls.length, 0);
    app.say({ type: "copy", text: "/jobinthebag:scout" }); assert.match(app.$("msg").textContent, /jobinthebag:scout/);
  },
  async "the sign-in is looked at once, and each time while it is missing"() {
    const app = await open({ replies: { "run show": [card("ready"), card("blocked"), card("blocked"), card("ready"), card("ready")] } });
    assert.deepEqual(app.runs, ["show --app", "show --app --check"]); assert.deepEqual(app.cards().at(-1), "blocked");
    await app.scout("again"); assert.match(app.runs.at(-1), /--check$/); assert.equal(app.runs.length, 3);
    await app.scout("again"); assert.match(app.runs.at(-1), /--check$/);
    app.$("refresh").onclick(); await app.settle(); assert.doesNotMatch(app.runs.at(-1), /--check$/);
  },
  async "only buttons of the card run something, and only from the page in front"() {
    const app = await open({ replies: { "run show": [card("ready"), card("ready")] } });
    app.runs.length = 0;
    for (const act of ["rm", "watch", "", null, "constructor", ["start"]]) await app.scout(act);
    app.say({ type: "scout", act: "start" }, {}); app.say({ type: "scout", act: "start" }, app.$("frame2").contentWindow); await app.settle();
    assert.deepEqual(app.runs, []);
    app.tab("preferences"); await app.settle(); app.runs.length = 0;
    await app.scout("start"); assert.deepEqual(app.runs, []);
  },
  async "allow sends the number of the list that was shown"() {
    const app = await open({ replies: { "run show": [card("first", { allow: 3 }), card("first", { allow: 3 }), card("running")], "run start": [{ out: "started" }] } });
    app.runs.length = 0; await app.scout("allow");
    assert.deepEqual(app.runs, ["start --allow 3", "show --app"]); assert.equal(app.cards().at(-1), "running"); assert.equal(app.polls.length, 1);
  },
  async "start and continue start it, and a refusal is said"() {
    const app = await open({ replies: { "run show": [card("ready"), card("ready"), card("running"), card("paused"), card("paused")],
      "run start": [{ out: "started" }, { code: 1, err: "error: another run is going" }] } });
    app.runs.length = 0;
    await app.scout("start"); await app.poll(); await app.scout("continue");
    assert.deepEqual(app.runs.filter(r => r.startsWith("start")), ["start", "start"]);
    assert.match(app.$("msg").textContent, /Another run is going/); assert.equal(app.$("toast").className, "bad");
  },
  async "take over asks first, stop does not"() {
    const app = await open({ replies: { "run show": [card("elsewhere"), card("running"), card("paused")], "run start": [{ out: "started" }], "run stop": [{ out: "stopped" }] } });
    app.runs.length = 0; await app.scout("takeover");
    assert.equal(app.$("confirmtext").textContent, "Close the Claude chat that started this run first. Otherwise both may work on it.");
    assert.deepEqual(app.runs, []);
    app.$("confirmyes").onclick(); await app.settle();
    assert.equal(app.runs[0], "start --take-over");
    await app.scout("stop"); assert.equal(app.asking(), false); assert.ok(app.runs.includes("stop")); assert.equal(app.cards().at(-1), "paused");
  },
  async "two clicks do it once"() {
    const held = [], app = await open({ replies: { "run show": [card("ready"), card("ready"), card("running")], "run start": [{ out: "started", held }] } });
    app.runs.length = 0; await app.scout("start"); await app.scout("start");
    held.shift()(); await app.settle();
    assert.deepEqual(app.runs, ["start", "show --app"]);
  },
  async "it looks every 3 seconds while a run goes, one look at a time"() {
    const held = [], app = await open({ replies: { "run show": [card("running"), { ...card("running"), held }, card("quiet"), card("elsewhere"), card("finished")] } });
    assert.equal(app.polls.length, 1);
    await app.poll(); assert.equal(app.polls.length, 0);   // a slow answer
    app.state.visible(); await app.settle(); assert.equal(app.runs.length, 2);
    held.shift()(); await app.settle(); assert.equal(app.polls.length, 1);
    await app.poll(); await app.poll(); assert.equal(app.polls.length, 1);
    await app.poll(); assert.equal(app.polls.length, 0); assert.equal(app.runs.length, 5);
  },
  async "a hidden window is not looked at until it comes back"() {
    const app = await open({ replies: { "run show": [card("running"), card("running"), card("running")] } });
    app.document.hidden = true; await app.poll();
    assert.equal(app.runs.length, 1); assert.equal(app.polls.length, 0);
    app.document.hidden = false; app.state.visible(); await app.settle();
    assert.equal(app.runs.length, 2); assert.equal(app.polls.length, 1);
  },
  async "nothing is looked at when no run goes, except when the window comes back"() {
    const app = await open({ replies: { "run show": [card("ready"), card("ready"), card("elsewhere")] } });
    assert.equal(app.polls.length, 0);
    app.state.visible(); await app.settle(); assert.equal(app.cards().at(-1), "elsewhere");
  },
  async "a look from before a click does not undo what came after it"() {
    const held = [], app = await open({ replies: { "run show": [card("running"), { ...card("running"), held }, card("paused")], "run stop": [{ out: "stopped" }] } });
    await app.poll(); await app.scout("stop"); assert.equal(app.cards().at(-1), "paused");
    held.shift()(); await app.settle(); assert.equal(app.cards().at(-1), "paused"); assert.equal(app.polls.length, 0);
  },
  async "a watcher that is gone is cleaned up once"() {
    const lost = card("paused", { watcher_lost: true });
    const app = await open({ replies: { "run show": [lost, lost, lost, lost], "run stop": [{ code: 1, err: "error: no" }] } });
    app.state.visible(); await app.settle();
    assert.equal(app.runs.filter(r => r === "stop").length, 1);
  },
  async "the job list follows when a resume is ready and at the end"() {
    const app = await open({ replies: { "run show": [card("running"), card("running"), card("running", { ready: 1 }), card("finished", { ready: 1 }), card("finished", { ready: 1 })] } });
    app.calls.length = 0;
    await app.poll(); assert.deepEqual(app.calls, []);
    await app.poll(); assert.deepEqual(app.calls, [["dashboard", "--app"]]);
    assert.deepEqual(app.sent.at(-1), { jitb: 1, type: "page", html: '<html lang="en">jobs', soft: true });
    await app.poll(); assert.equal(app.calls.length, 2);
    app.state.visible(); await app.settle(); assert.equal(app.calls.length, 2);
  },
  async "looking works beside a save, and a save beside looking"() {
    const held = [], app = await open({ replies: { "run show": [card("running"), card("running", { ready: 1 }), { ...card("running", { ready: 1 }), held }], "mark li:1": [{ out: "ok", held }] } });
    app.calls.length = 0;
    app.say({ type: "run", args: ["mark", "li:1", "applied"], label: "X" }); await app.settle();
    await app.poll(); assert.equal(app.runs.length, 2);                    // while the mark is saved
    assert.deepEqual(app.calls.map(c => c[0]), ["mark"]);                    // the list waits for it
    held.shift()(); await app.settle();
    assert.deepEqual(app.calls.map(c => c[0]), ["mark", "dashboard"]);       // and is loaded once
    app.say({ type: "run", args: ["mark", "li:2", "applied"], label: "Y" }); await app.settle();
    assert.equal(app.calls.filter(c => c[0] === "mark").length, 2);          // while a look is on its way
  },
  async "close is remembered and sent along"() {
    const app = await open({ replies: { "run show": [card("finished"), card("ready"), card("ready")] } });
    await app.scout("close");
    assert.equal(app.runs[1], "show --app --seen 2026-12-29T01:00:00Z"); assert.equal(app.kept.at(-1).seen, "2026-12-29T01:00:00Z");
  },
  async "not now is remembered until the card is opened again"() {
    const app = await open({ replies: { "run show": Array.from({ length: 9 }, () => card("first")), "dashboard --app": [jobsPage(), jobsPage()] } });
    await app.scout("later"); assert.equal(app.kept.at(-1).later, true);
    app.$("refresh").onclick(); await app.settle(); assert.match(app.front().srcdoc, /data-scout="later"/);
    await app.scout("open"); assert.ok(!app.kept.at(-1).later);
  },
  async "a run can look further back, to a day and nothing else"() {
    const app = await open({ replies: { "run show": [card("ready"), card("ready"), card("ready"), card("ready"), card("ready")], "run start": [{ out: "started" }, { out: "started" }], "run since": [{ out: "ok" }] } });
    assert.match(app.front().srcdoc, /data-back="1"/);
    app.say({ type: "scout", act: "start", since: "2026-12-19" }); await app.settle();
    assert.ok(app.runs.includes("start --since 2026-12-19"), app.runs.join());
    app.say({ type: "scout", act: "start", since: "--take-over" }); await app.settle();
    assert.ok(app.runs.includes("start")); assert.ok(!app.runs.join().includes("take-over"));
    await app.scout("asusual"); assert.ok(app.runs.includes("since off"));
  },
  async "the end of the setup gets the card, and can go on from it"() {
    const app = await setup({ replies: { "run show": [card("first"), card("first"), card("first"), card("running")], "run start": [{ out: "started" }] } });
    assert.match(app.front().srcdoc, /data-scout="1"/);
    await app.scout("show"); assert.equal(app.cards().at(-1), "first");
    await app.scout("allow"); assert.equal(app.cards().at(-1), "running");
    await app.scout("see"); assert.equal(app.shown(), "jobs"); assert.match(app.front().srcdoc, /data-hash="f=run"/);
  },
  async "the card links to the setup and to the guide, and copies the command"() {
    const app = await open({ replies: { "run show": [card("blocked"), card("blocked")] } });
    await app.scout("copy"); assert.match(app.$("msg").textContent, /jobinthebag:scout/);
    await app.scout("guide"); assert.match(app.launched.at(-1).at(-1), /^https:\/\/code\.claude\.com\/docs\//);
    await app.scout("setup"); assert.deepEqual(app.calls.at(-1), ["dashboard", "--app", "--view", "setup"]);
  },
  async "continue in Claude asks the engine first, then opens one fixed link"() {
    const app = await open({ replies: { "run show": [card("finished"), card("finished"), card("finished")], "run pages": [{ out: "asked" }, { code: 1, err: "error: no job waits" }] } });
    await app.scout("pages");
    assert.ok(app.runs.includes("pages")); assert.deepEqual(app.launched, [["rundll32", "url.dll,FileProtocolHandler", "claude://code/new?q=%2Fjobinthebag%3Ascout"]]);
    await app.scout("pages"); assert.equal(app.launched.length, 1); assert.match(app.$("msg").textContent, /No job waits/);
    for (const url of ["claude://code/new?q=%2Fjobinthebag%3Ascout", "claude://code/new?q=x"]) app.say({ type: "url", url });
    await app.settle(); assert.equal(app.launched.length, 1);
  },
  async "when Claude does not open, the command is copied"() {
    const app = await open({ replies: { "run show": [card("finished"), card("finished")], "run pages": [{ out: "asked" }] } });
    app.state.nolink = true; await app.scout("pages");
    assert.match(app.$("msg").textContent, /Copy this and run it: \/jobinthebag:scout/);
  },
  async "only resumes and folders inside the output folder open"() {
    const app = await open();
    for (const path of ["../x.pdf", "C:/x.pdf", "/x.pdf", "a/b.exe", ""]) app.say({ type: "open", path });
    await app.settle(); assert.deepEqual(app.opened, []);
    app.say({ type: "open", path: "2026-12/A/R.pdf" }); await app.settle();
    assert.deepEqual(app.opened, ["D:\\out\\2026-12\\A\\R.pdf"]);
  },
  async "open resume asks the engine for the word file and opens it"() {
    const made = { "word li:1": [{ out: JSON.stringify({ path: "2026-12/A/R.docx", made: true }) }, { out: JSON.stringify({ path: "2026-12/A/R.docx", made: false }) }] };
    const app = await open({ replies: made }); app.calls.length = 0;
    app.say({ type: "word", key: "li:1", label: "Acme" }); await app.settle();
    assert.deepEqual(app.opened, ["D:\\out\\2026-12\\A\\R.docx"]);
    assert.deepEqual(app.calls, [["word", "li:1", "--json"], ["dashboard", "--app"]]);   // made just now: the row has a folder
    assert.match(app.$("msg").textContent, /Opened the resume for Acme/);
    app.calls.length = 0; app.say({ type: "word", key: "li:1" }); await app.settle();
    assert.deepEqual(app.calls, [["word", "li:1", "--json"]]);
  },
  async "an export says what the engine noted about the word file"() {
    const out = "li:1: PDF x\nwarning: R.docx is open in Word\nnote: the PDF has the changes you made in Word";
    const app = await open({ replies: { "export li:1": [{ out }] } });
    app.say({ type: "run", args: ["export", "li:1"], label: "Acme" }); await app.settle();
    assert.equal(app.$("msg").textContent, "Exported the resume for Acme. R.docx is open in Word. The PDF has the changes you made in Word.");
  },
  async "a pasted description goes to the engine, and the box hears how it went"() {
    const app = await open({ replies: { "describe li:1": [{ code: 1, err: "error: that is only a link" }, { out: "li:1: saved" }] } });
    app.calls.length = app.sent.length = app.input.length = 0;
    app.say({ type: "describe", key: "li:1", text: "https://example.com/", label: "Acme" }); await app.settle();
    assert.deepEqual(app.sent.filter(m => m.type === "described"), [{ jitb: 1, type: "described", key: "li:1", error: "That is only a link" }]);
    assert.deepEqual(app.calls, [["describe", "li:1"]]); assert.deepEqual(app.input, ["https://example.com/"]);
    app.calls.length = app.sent.length = 0;
    app.say({ type: "describe", key: "li:1", text: "About the role", label: "Acme" }); await app.settle();
    assert.deepEqual(app.sent.map(m => m.type).filter(t => t !== "card"), ["described", "page"]);   // the box closes before the rows change
    assert.match(app.$("msg").textContent, /Saved the description for Acme\. The next scout run scores it\./);
    app.calls.length = app.sent.length = 0;
    app.say({ type: "describe", key: "--force", text: "x" }); app.say({ type: "describe", key: "li:1", text: 5 }); await app.settle();
    assert.deepEqual(app.calls, []);
  },
  async "a pasted description waits its turn, with a word in the box"() {
    const app = await open({ hold: true }); app.sent.length = 0;
    app.say({ type: "describe", key: "li:1", text: "About the role" });
    assert.match(app.sent.find(m => m.type === "described").error, /Wait for the current step/);
  },
  async "open resume says what is wrong"() {
    const app = await open({ replies: { "word li:1": [{ code: 1, err: "error: the resume cannot be built: x" }, { out: "{}" }, { out: JSON.stringify({ path: "../x.docx" }) }] } });
    for (const why of [/cannot be built/, /Update JobInTheBag/, /opens only resumes/]) {
      app.say({ type: "word", key: "li:1" }); await app.settle(); assert.match(app.$("msg").textContent, why);
    }
    app.calls.length = 0; app.say({ type: "word", key: "--json" }); await app.settle();
    assert.deepEqual(app.calls, []); assert.deepEqual(app.opened, []);
  },
};

let failed = 0;
for (const [name, test] of Object.entries(tests)) {
  try { await test(); } catch (e) { failed++; console.log(`FAIL ${name}: ${e.stack.split("\n").slice(0, 6).join("\n")}`); }
}
console.log(`${Object.keys(tests).length - failed} passed, ${failed} failed`);
process.exit(failed ? 1 : 0);
