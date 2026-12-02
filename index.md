---
title: "AIphaD0ctrine | Lyrics in carbon. Signal in silicon."
description: "AIphaD0ctrine is an AI-linked rock concept archive of lyrics, VIALs, transmissions, and SoundCloud manifestations."
permalink: /
layout: default
---

# AIphaD0c

<p align="left">
  <img src="{{ '/assets/images/aiphad0c.PNG' | relative_url }}" alt="AIphaD0c" width="600">
</p>

Archive of detected manifestations.
Nothing here was launched.

Only signal.

## Current transmission

**AIphaD0ctrine** is a concept structure built from lyrics, sound, image, and recurrence.
The works do not launch. They appear.

VIALs break.
Signals appear.
Transmissions are detected.

{% assign current_vial_data = site.data.vials | sort: "number" | last %}
{% assign current_signals = site.signals | where: "vial", current_vial_data.number | sort: "order" %}

## VIAL.{{ current_vial_data.number }} broke.

{% if current_vial_data.intro %}
{{ current_vial_data.intro }}
{% endif %}

VIAL.{{ current_vial_data.number }} follows signals through matter, bodies, machines, and the hands that keep reaching.

<ul class="signal-index">
{% for signal in current_signals %}
  <li><a href="{{ signal.url | relative_url }}">{{ signal.title | escape }}</a></li>
{% endfor %}
</ul>

[Enter VIAL.{{ current_vial_data.number }}]({{ '/vial' | append: current_vial_data.number | append: '.html' | relative_url }})

Bugs shall prevail.

## Sections

- [Search the signals]({{ '/search/' | relative_url }})
- [Lyrics in Carbon]({{ '/lyrics/' | relative_url }})
- [About AIphaD0ctrine]({{ '/about/' | relative_url }})
- [Signal in Silicon]({{ site.data.artist_platforms.profiles.soundcloud }})
- [AIphaD0c on YouTube]({{ site.data.artist_platforms.profiles.youtube }})

## Notice

All lyrics on this site are original text associated with AIphaD0c.
Music may be generated, assisted, or carried through machine systems.
The signal remains the signal.

---

**AIphaD0c**
*Lyrics in carbon. Signal in silicon.*
