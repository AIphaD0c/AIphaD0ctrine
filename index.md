---
title: "AIphaD0c | AIphaD0ctrine – Lyrics in carbon. Signal in silicon."
description: "AIphaD0c is an AI-linked rock music project. Explore AIphaD0ctrine: original lyrics, VIALs, music and the PETA_FAB transmission."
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

**AIphaD0c** is an AI-linked rock music project. **AIphaD0ctrine** connects original lyrics, sound and moving images through VIALs and transmissions.

AIphaD0ctrine is a concept structure built from lyrics, sound, image, and recurrence.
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
## Signal in silicon

{% assign carriers = site.data.artist_platforms.profiles %}
<ul id="artist-platform-links" aria-label="AIphaD0c official platforms">
  {% if carriers.soundcloud %}<li><a data-platform="soundcloud" href="{{ carriers.soundcloud | escape }}">AIphaD0c on SoundCloud</a></li>{% endif %}
  {% if carriers.youtube %}<li><a data-platform="youtube" href="{{ carriers.youtube | escape }}">AIphaD0c on YouTube</a></li>{% endif %}
  {% if carriers.instagram %}<li><a data-platform="instagram" href="{{ carriers.instagram | escape }}">AIphaD0c on Instagram</a></li>{% endif %}
  {% if carriers.spotify %}<li><a data-platform="spotify" href="{{ carriers.spotify | escape }}">AIphaD0c on Spotify</a></li>{% endif %}
  {% if carriers.apple_music %}<li><a data-platform="apple_music" href="{{ carriers.apple_music | escape }}">AIphaD0c on Apple Music</a></li>{% endif %}
  <li><a data-platform="github" href="{{ site.data.artist_platforms.repository | escape }}">AIphaD0ctrine repository on GitHub</a></li>
</ul>

## Notice

All lyrics on this site are original text associated with AIphaD0c.
Music may be generated, assisted, or carried through machine systems.
The signal remains the signal.

---

**AIphaD0c**
*Lyrics in carbon. Signal in silicon.*
