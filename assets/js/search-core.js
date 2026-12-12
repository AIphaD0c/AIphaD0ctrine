/* AIphaD0ctrine C2 — zero-dependency, deterministic search engine.
   This file can run in browsers or Node tests; it never sends query data anywhere. */
(function (root, factory) {
  "use strict";
  var api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  if (root) root.AIphaD0ctrineSearch = api;
})(typeof window !== "undefined" ? window : null, function () {
  "use strict";

  function normalize(value) {
    return String(value == null ? "" : value)
      .normalize("NFKD")
      .replace(/[\u0300-\u036f]/g, "")
      .toLowerCase()
      .replace(/@/g, "a")
      .replace(/&/g, " and ")
      .replace(/[^a-z0-9]+/g, " ")
      .trim()
      .replace(/\s+/g, " ");
  }

  function tokens(query) {
    var normalized = normalize(query).slice(0, 120);
    if (!normalized) return [];
    return Array.from(new Set(normalized.split(" ").filter(Boolean)));
  }

  function evaluate(item, phrase, words, vialFilter) {
    if (vialFilter !== "all" && String(item.vial) !== String(vialFilter)) return null;
    var title = normalize(item.title);
    var lyrics = normalize(item.lyrics);
    var vial = "vial " + String(item.vial);
    if (!words.every(function (part) {
      return title.includes(part) || lyrics.includes(part) || vial.includes(part);
    })) return null;

    var score = 0;
    words.forEach(function (part) {
      if (title.includes(part)) score += 60;
      if (lyrics.includes(part)) score += 4;
      if (vial.includes(part)) score += 12;
    });
    if (phrase) {
      if (title === phrase) score += 1200;
      else if (title.replace(/ /g, "") === phrase.replace(/ /g, "")) score += 900;
      else if (title.includes(phrase)) score += 250;
      if (lyrics.includes(phrase)) score += 50;
      if (vial === phrase) score += 80;
    }
    return { item: item, score: score };
  }

  function search(records, query, vialFilter, maxResults) {
    var phrase = normalize(query).slice(0, 120);
    var words = tokens(query);
    var filter = vialFilter == null || vialFilter === "" ? "all" : String(vialFilter);
    var ranked = (Array.isArray(records) ? records : [])
      .map(function (item) { return evaluate(item, phrase, words, filter); })
      .filter(Boolean);
    ranked.sort(function (a, b) {
      return b.score - a.score
        || Number(b.item.vial) - Number(a.item.vial)
        || Number(a.item.order) - Number(b.item.order)
        || String(a.item.title).localeCompare(String(b.item.title));
    });
    var limit = maxResults === undefined ? 100 : Math.max(0, Number(maxResults) || 0);
    return ranked.slice(0, limit).map(function (row) { return row.item; });
  }

  function excerpt(item, query, width) {
    if (item.lyrics_status === "instrumental") return "Instrumental — no lyrics.";
    if (item.lyrics_status === "not_archived") return "Lyrics not archived.";
    var full = String(item.lyrics || "").replace(/\s+/g, " ").trim();
    if (!full) return "Lyrics not archived.";
    var n = Math.max(60, Math.min(280, Number(width) || 176));
    var phrase = normalize(query);
    var first = tokens(query)[0] || "";
    var low = full.toLowerCase();
    var position = -1;
    if (phrase) position = low.indexOf(phrase);
    if (position === -1 && first) position = low.indexOf(first);
    var start = position > 60 ? position - 55 : 0;
    var piece = full.slice(start, start + n).trim();
    return (start > 0 ? "…" : "") + piece + (start + n < full.length ? "…" : "");
  }

  return { normalize: normalize, tokens: tokens, search: search, excerpt: excerpt };
});
