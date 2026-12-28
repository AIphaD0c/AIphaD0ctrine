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

<script src="{{ '/assets/js/annual-iterations-redirect.js' | relative_url }}" defer></script>
