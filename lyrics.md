---
title: "Lyrics in carbon | AIphaD0ctrine"
description: "Complete AIphaD0c signal archive, indexed by VIAL, with individual lyrics pages."
permalink: /lyrics/
layout: default
---

# Lyrics

This page gathers the lyrical texts associated with **AIphaD0c**.

These works are presented as manifestations within **AIphaD0ctrine**.

---

[Search titles and full lyrics]({{ '/search/' | relative_url }})

## Annual Iterations {#annual-iterations}

<section class="annual-iterations" aria-labelledby="annual-iterations">
  <img src="{{ '/assets/images/annual-iterations.webp' | relative_url }}" width="360" height="360"
       alt="A folded paper hexagram encircled by a beer stein and grain, mustard flowers and a piglet, and a carousel beneath fireworks.">
  <ul class="signal-index">
    <li><a href="https://soundcloud.com/aipha-d0c/cxc-auf-die-wiesn">CxC (Auf die Wiesn)</a></li>
    <li><a href="{{ '/signals/bustard/' | relative_url }}">Bustard</a></li>
    <li><a href="{{ '/annual-iterations/merry-me-world/' | relative_url }}">Merry Me, World?</a></li>
  </ul>
</section>

## VIAL structure

{% assign vials = site.data.vials | sort: "number" %}
{% for vial in vials %}
{% assign signals = site.signals | where: "vial", vial.number | sort: "order" %}
<section class="vial-index">
  <h3><a href="{{ '/vial' | append: vial.number | append: '.html' | relative_url }}">VIAL.{{ vial.number }}</a></h3>
  <ul class="signal-index">
  {% for signal in signals %}
    <li><a href="{{ signal.url | relative_url }}">{{ signal.title | escape }}</a></li>
  {% endfor %}
  </ul>
</section>
{% endfor %}

Each VIAL contains its own internal theme, tone, and signal pattern.

---

[Return to AIphaD0c]({{ '/' | relative_url }})
