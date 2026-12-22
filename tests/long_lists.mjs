// Long lists scroll in a box of their own. test_long_lists.py sends each page on stdin, with 14 rows in its first list.
import assert from "node:assert/strict";
import { openPage, runTests } from "./page_dom.mjs";

const boxes = p => p.list.querySelectorAll(".rows"), long = b => (b.attrs.class ?? "").includes("long");
const kept = p => p.sent.filter(m => m.type === "state").at(-1)?.hash;
const redraw = p => { p.list.all().find(n => n.attrs["data-delete"] || (n.tag === "button" && n.textContent === "Answer")).onclick(); };

runTests({
  "a list of more than ten rows is as high as ten, with a glimpse of the next"() {
    const box = boxes(openPage())[0];
    assert.equal(box.children.length, 14); assert.ok(long(box));
    const high = parseInt(box.style.maxHeight, 10); assert.ok(high > 500 && high < 550, box.style.maxHeight);
  },
  "a short list does not scroll"() {
    const short = boxes(openPage()).filter(b => b.children.length <= 10);
    assert.ok(short.length); for (const b of short) { assert.ok(!long(b)); assert.ok(!b.style.maxHeight); }
  },
  "a redraw keeps the place in the list"() {
    const p = openPage(); boxes(p)[0].scrollTop = 120; redraw(p);
    assert.equal(boxes(p)[0].scrollTop, 120);
  },
  async "the place survives a reload, with the search"() {
    const p = openPage("q=o"); boxes(p)[0].scrollTop = 120; p.on.scroll();
    await new Promise(done => setTimeout(done, 200));
    assert.match(kept(p), /^q=o&at=120(\.0)*$/);
  },
  "the app gets the place back"() {
    assert.equal(boxes(openPage("at=120.0"))[0].scrollTop, 120);
    assert.equal(boxes(openPage("at=x"))[0].scrollTop, 0);
  },
  "a search starts at the top"() {
    const p = openPage(); if (!p.id("search").on.input) return;   // Gaps has no search
    boxes(p)[0].scrollTop = 120; p.id("search").on.input();
    assert.equal(boxes(p)[0].scrollTop, 0);
  },
});
