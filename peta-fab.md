---
title: "PETA_FAB | AIphaD0ctrine"
description: "PETA_FAB is a live transmission by AIphaD0c. Every receiver can become a stage, amplify the signal, and pass it on."
permalink: /peta-fab/
layout: default
semantic_album: peta_fab
transmission_tracks:
  - key: "t-before-zero"
    title: "t<0"
    original_slug: null
    live_youtube_id: "OVFAltoikgM"
    short_youtube_id: "BVBcvy_vPck"
    instagram_reel_id: "Dgr6K4ctCMS"
  - key: "t-0"
    title: "t=0"
    original_slug: "t-0"
    live_youtube_id: "16vVKPezJMM"
    short_youtube_id: "IysUQpE1eFM"
    instagram_reel_id: "Dg-Fj4Lt1Sg"
  - key: "sugar-cane"
    title: "Sugar Cane"
    original_slug: "sugar-cane"
    live_youtube_id: "kthABSkgY-Q"
    short_youtube_id: "V8zWYSP7CF4"
    instagram_reel_id: "Dg-Fs3ZN4XX"
  - key: "heat-without-heirs"
    title: "Heat Without Heirs"
    original_slug: "heat-without-heirs"
    live_youtube_id: "AiAjhfjTjKc"
    short_youtube_id: "4xMQ0KktFEs"
    instagram_reel_id: "Dgr6QGGtRtr"
  - key: "t-to-0"
    title: "T → 0"
    original_slug: "t-to-0"
    live_youtube_id: "Eo938LpTgbM"
    short_youtube_id: "pEySJ1yik6s"
    instagram_reel_id: "Dg-Fw8RNxQT"
  - key: "vestigial-mind"
    title: "Vestigial Mind"
    original_slug: "vestigial-mind"
    live_youtube_id: "mzYdN_8rocc"
    short_youtube_id: "aqrxJ3vi13o"
    instagram_reel_id: "Dg-F5UvttD_"
  - key: "cxc"
    title: "CxC"
    original_slug: "cxc"
    live_youtube_id: "TvTDrsVJVy4"
    short_youtube_id: "Gmrc6f-SVds"
    instagram_reel_id: "Dg-F-kJN7Nx"
  - key: "wasted-time"
    title: "Waisted Time"
    original_slug: "wasted-time"
    live_youtube_id: "YSEaIsqn8z4"
    short_youtube_id: "f_nSELst1oo"
    instagram_reel_id: "Dg-GEf6NWC7"
  - key: "end-trophy-optimized-obligated"
    title: "End Trophy"
    original_slug: "end-trophy-optimized-obligated"
    live_youtube_id: "W2E2TxlcazE"
    short_youtube_id: "sog9w7F_dws"
    instagram_reel_id: "Dgr6T4HNk0e"
---

# PETA_FAB

A universal transmission. Anything can receive it, register it, amplify it, and send it on.

At **t&lt;0**, it hits Earth. A stadium erupts into a live concert. The signal moves through phones and cell towers, reaches orbit, and keeps going.

A ship picks it up between stars. A satellite carries it beyond its assigned orbit. An uncharted planet and a cloud of dust far from any inhabited world each become a venue. The signal changes with the place that receives it. What leaves is louder, and it can land anywhere.

PETA_FAB follows these encounters as one concert across many stages. The live versions carry the words of the original signals through new crowds and spaces.

[Watch the full PETA_FAB concert film](https://youtu.be/EaEXF8k1bgE) · [Watch the original t&lt;0 opener](https://youtu.be/AftiRNltZ4c) · [YouTube playlist](https://www.youtube.com/playlist?list=PLGK7iazsRD58) · [Listen to PETA_FAB](https://music.apple.com/fi/album/peta-fab/6818471812) · [Listen on Spotify](https://open.spotify.com/album/59hxatOVrOzn6sfArw3WWx) · [Listen on SoundCloud](https://soundcloud.com/aipha-d0c/sets/aiphad0ctrine-peta_fab)

{% assign film_pages = site.videos | where: 'parent_url', '/peta-fab/' %}
{% for film in film_pages %}
<p><a href="{{ film.url | relative_url }}">{{ film.title | escape }} — watch here</a></p>
{% endfor %}

## The transmission

Watch each live track in album order, or open its Short and Reel. Original signal pages carry the lyrics.

<ol class="transmission-tracks">
{% for track in page.transmission_tracks %}
  <li>
    <strong>{{ track.title | escape }}</strong>{% unless track.original_slug %} · instrumental{% endunless %}
    · <a href="https://www.youtube.com/watch?v={{ track.live_youtube_id | url_encode }}" aria-label="Watch live — {{ track.title | escape }}">Watch live</a>
    · <a href="https://www.youtube.com/shorts/{{ track.short_youtube_id | url_encode }}" aria-label="Short — {{ track.title | escape }}">Short</a>
    · <a href="https://www.instagram.com/aiphad0c/reel/{{ track.instagram_reel_id | url_encode }}/" aria-label="Reel — {{ track.title | escape }}">Reel</a>
    {% if track.original_slug %}
    · <a href="{{ '/signals/' | append: track.original_slug | append: '/' | relative_url }}" aria-label="Original signal — {{ track.title | escape }}">Original signal</a>
    {% endif %}
  </li>
{% endfor %}
</ol>

**AIphaD0c**

*Lyrics in carbon. Signal in silicon.*
