/* AIphaD0ctrine C2 — accessible static-site search (no telemetry, no third-party calls). */
(function () {
  "use strict";
  var form = document.getElementById("signal-search-form");
  var queryInput = document.getElementById("signal-query");
  var vialInput = document.getElementById("signal-vial");
  var resultArea = document.getElementById("signal-results");
  var statusArea = document.getElementById("signal-search-status");
  var shell = document.getElementById("signal-search-app");
  var search = window.AIphaD0ctrineSearch;
  if (!form || !queryInput || !vialInput || !resultArea || !statusArea || !shell || !search) return;

  var items = [];
  var ready = false;
  var debounceHandle = null;
  var parameters = new URLSearchParams(window.location.search);
  queryInput.value = String(parameters.get("q") || "").slice(0, 120);
  var startingVial = parameters.get("vial") || "all";
  if (Array.from(vialInput.options).some(function (option) { return option.value === startingVial; })) {
    vialInput.value = startingVial;
  }

  function textNode(tag, text, className) {
    var element = document.createElement(tag);
    element.textContent = text;
    if (className) element.className = className;
    return element;
  }

  function buildItem(item, query) {
    var li = document.createElement("li");
    li.className = "search-result";
    var a = document.createElement("a");
    var href = String(item.url || "");
    if (!/^\/AIphaD0ctrine\/signals\/[a-z0-9-]+\/$/.test(href)) return null;
    a.href = href;
    a.textContent = item.title;
    li.appendChild(a);
    li.appendChild(textNode("span", "VIAL." + item.vial, "search-result-vial"));
    li.appendChild(textNode("p", search.excerpt(item, query, 180), "search-excerpt"));
    return li;
  }

  function syncAddress() {
    var params = new URLSearchParams();
    var q = queryInput.value.trim().slice(0, 120);
    if (q) params.set("q", q);
    if (vialInput.value !== "all") params.set("vial", vialInput.value);
    var next = window.location.pathname + (params.toString() ? "?" + params.toString() : "");
    window.history.replaceState(null, "", next);
  }

  function render() {
    if (!ready) return;
    var q = queryInput.value.trim().slice(0, 120);
    var results = search.search(items, q, vialInput.value, 100);
    var list = document.createElement("ol");
    list.className = "search-result-list";
    results.forEach(function (item) {
      var element = buildItem(item, q);
      if (element) list.appendChild(element);
    });
    if (list.children.length) {
      resultArea.replaceChildren(list);
    } else {
      resultArea.replaceChildren(textNode("p", "No matching signal. Try another word or VIAL.", "search-empty"));
    }
    var number = list.children.length;
    statusArea.textContent = number + " of " + items.length + " signals"
      + (q ? " matching “" + q + "”" : "")
      + (vialInput.value !== "all" ? " in VIAL." + vialInput.value : "")
      + ".";
    syncAddress();
  }

  function delayedRender() {
    if (debounceHandle !== null) window.clearTimeout(debounceHandle);
    debounceHandle = window.setTimeout(render, 110);
  }

  form.addEventListener("submit", function (event) {
    event.preventDefault();
    if (debounceHandle !== null) window.clearTimeout(debounceHandle);
    render();
  });
  queryInput.addEventListener("input", delayedRender);
  vialInput.addEventListener("change", render);

  var indexUrl = shell.getAttribute("data-index-url");
  if (!indexUrl || !indexUrl.startsWith("/AIphaD0ctrine/")) {
    statusArea.textContent = "The search index is not configured.";
    return;
  }
  window.fetch(indexUrl, { credentials: "same-origin", cache: "no-cache" })
    .then(function (response) {
      if (!response.ok) throw new Error("Index response " + response.status);
      return response.json();
    })
    .then(function (data) {
      if (!data || data.schema_version !== 1 || !Array.isArray(data.signals)) {
        throw new Error("Invalid search index");
      }
      items = data.signals;
      ready = true;
      render();
    })
    .catch(function () {
      statusArea.textContent = "Search index unavailable. The complete VIAL catalog remains accessible via Lyrics.";
      resultArea.replaceChildren(textNode("p", "The search cannot load right now.", "search-empty"));
    });
})();
