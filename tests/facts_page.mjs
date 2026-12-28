// Runs the script of the Facts page with a small stand-in document. test_factspage.py sends the page on stdin.
import assert from "node:assert/strict";
import { hands, openPage, runTests } from "./page_dom.mjs";

function open(words) {
  const p = openPage("", d => { d.words = words; });
  return { p, h: hands(p) };
}

runTests({
  "words that are not skills are listed, and one click removes one"() {
    const { h } = open(["London", "Canary Wharf"]);
    assert.match(h.text(), /Not skills 2/); assert.match(h.text(), /London/);
    h.press("Remove"); assert.deepEqual(h.saved(), { delete_word: "London" });
    h.reply({ type: "saved", ok: false, error: "the file changed" }); assert.match(h.text(), /Not removed: the file changed/); assert.match(h.text(), /London/);
  },
  "without any there is no such list"() {
    const { h } = open([]); assert.doesNotMatch(h.text(), /Not skills/);
  },
  "the search finds them"() {
    const { p, h } = open(["London", "Canary Wharf"]); p.id("search").value = "wharf"; p.id("search").on.input();
    assert.match(h.text(), /Not skills 1 of 2/); assert.doesNotMatch(h.text(), /London/);
  },
});
