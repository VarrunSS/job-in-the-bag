// Runs the script of the setup page when there is a backup. Started by test_setuppage.py, which sends the page.
import assert from "node:assert/strict";
import { openPage, runTests } from "./page_dom.mjs";

await runTests({
  "the backup is offered above the first step"() {
    const p = openPage(), text = p.list.textContent;
    assert.match(text, /You have a backup.*Profile only: .*Your preferences/);
    p.list.all().find(n => n.tag === "button" && n.textContent === "Restore it").onclick();
    const m = p.sent.at(-1);
    assert.deepEqual([m.type, m.act, /^\d{8}-\d{6}$/.test(m.id), /2026/.test(m.label)], ["data", "restore", true, true]);
  },
});
