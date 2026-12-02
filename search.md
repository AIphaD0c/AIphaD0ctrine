---
title: "Search the signals | AIphaD0ctrine"
description: "Search original AIphaD0c VIAL lyrics, song names and signal archives."
permalink: /search/
layout: default
sitemap: false
robots: "noindex, follow"
---

# Signal search

Find a signal in the carbon archive. Search titles, words from the lyrics, or VIAL numbers.

<section class="signal-search" id="signal-search-app" data-index-url="{{ '/assets/search-index.json' | relative_url }}">
  <form role="search" id="signal-search-form" class="signal-search-form">
    <div class="search-control">
      <label for="signal-query">Search the signal</label>
      <input id="signal-query" name="q" type="search" placeholder="HE@T, one into two, VIAL.6…" autocomplete="off" maxlength="120">
    </div>
    <div class="search-control search-filter">
      <label for="signal-vial">VIAL</label>
      <select id="signal-vial" name="vial">
        <option value="all">All VIALs</option>
        {% assign available_vials = site.data.vials | sort: 'number' %}
        {% for vial in available_vials %}
        <option value="{{ vial.number }}">VIAL.{{ vial.number }}</option>
        {% endfor %}
      </select>
    </div>
    <button type="submit">Search</button>
  </form>
  <p id="signal-search-status" class="search-status" role="status" aria-live="polite">Loading the signal archive…</p>
  <div id="signal-results" aria-label="Signal search results"></div>
</section>

<noscript>
  <p>The interactive search requires JavaScript. All lyrics remain available in the <a href="{{ '/lyrics/' | relative_url }}">VIAL archive</a>.</p>
</noscript>

<p class="search-privacy">Search runs in this browser. Query text is not transmitted to an external search service, and no search analytics are collected.</p>

[Browse the complete lyric archive]({{ '/lyrics/' | relative_url }})

<script defer src="{{ '/assets/js/search-core.js' | relative_url }}"></script>
<script defer src="{{ '/assets/js/search-ui.js' | relative_url }}?v=20261202a"></script>
