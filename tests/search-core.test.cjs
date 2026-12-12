"use strict";

const assert = require("node:assert/strict");
const test = require("node:test");
const search = require("../assets/js/search-core.js");

const signals = [
  { title: "Micropenem", vial: 6, order: 1, lyrics_status: "archived",
    url: "/AIphaD0ctrine/signals/micropenem/",
    lyrics: "One into two! Never quite the ones before! Just happened." },
  { title: "HE@T", vial: 6, order: 6, lyrics_status: "archived",
    url: "/AIphaD0ctrine/signals/heat/",
    lyrics: "He ate enough. He wasn't fed. Nothing left to want?" },
  { title: "Muscle & Fatness", vial: 6, order: 8, lyrics_status: "archived",
    url: "/AIphaD0ctrine/signals/muscle-fatness/",
    lyrics: "Little Billie lost its willie. No mind behind the move. Dead." },
  { title: "t=0", vial: 3, order: 2, lyrics_status: "archived",
    url: "/AIphaD0ctrine/signals/t-0/",
    lyrics: "From Planck time, t = 0." },
  { title: "Artefact", vial: 5, order: 1, lyrics_status: "instrumental",
    url: "/AIphaD0ctrine/signals/artefact/", lyrics: "" },
];

test("normalizes accent, punctuation, and AIphaD0ctrine title stylization", () => {
  assert.equal(search.normalize("HE@T"), "heat");
  assert.equal(search.normalize("héAt"), "heat");
  assert.equal(search.normalize("Muscle & Fatness"), "muscle and fatness");
  assert.equal(search.normalize("t=0"), "t 0");
});

test("exact title outranks a lyric containing the same word", () => {
  assert.equal(search.search(signals, "HE@T")[0].title, "HE@T");
  assert.equal(search.search(signals, "heat")[0].title, "HE@T");
  assert.equal(search.search(signals, "Muscle & Fatness")[0].title, "Muscle & Fatness");
  assert.equal(search.search(signals, "t=0")[0].title, "t=0");
});

test("searches whole lyrics, not only titles or summaries", () => {
  assert.deepEqual(search.search(signals, "No mind behind the move").map(x => x.title),
                   ["Muscle & Fatness"]);
  assert.deepEqual(search.search(signals, "Never quite the ones before").map(x => x.title),
                   ["Micropenem"]);
});

test("finds signal by VIAL and applies filter without mutation", () => {
  const vial = search.search(signals, "VIAL.6");
  assert.equal(vial.length, 3);
  assert.equal(search.search(signals, "", "6").length, 3);
  assert.equal(search.search(signals, "", "3").length, 1);
  assert.deepEqual(search.search(signals, "Dead", "5"), []);
  assert.equal(signals[0].title, "Micropenem");
});

test("empty query returns all records, newest VIAL first", () => {
  const ranked = search.search(signals, "");
  assert.equal(ranked.length, signals.length);
  assert.equal(ranked[0].title, "Micropenem");
  assert.equal(ranked[3].title, "Artefact");
  assert.equal(search.search(signals, "", "all", 2).length, 2);
});

test("does not invent missing lyrics", () => {
  assert.equal(search.excerpt(signals[4], "Artefact"), "Instrumental — no lyrics.");
  assert.equal(search.search(signals, "Artefact").length, 1);
  assert.equal(search.search(signals, "Not present in the lyrics").length, 0);
});

test("returns contextual snippets of matched lyric text", () => {
  const snippet = search.excerpt(signals[2], "No mind behind the move", 90);
  assert.ok(snippet.includes("No mind behind the move"));
  assert.deepEqual(search.tokens("  HE@T   HE@T "), ["heat"]);
});
