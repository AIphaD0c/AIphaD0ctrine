---
title: "PETA_FAB | AIphaD0ctrine"
description: "PETA_FAB is a rock and power metal concert film and live transmission by AIphaD0c. Every receiver can become a stage, amplify the signal, and pass it on."
permalink: /peta-fab/
layout: default
semantic_album: peta_fab
transmission_tracks:
  - key: "t-before-zero"
    title: "t<0"
    original_slug: null
  - key: "t-0"
    title: "t=0"
    original_slug: "t-0"
  - key: "sugar-cane"
    title: "Sugar Cane"
    original_slug: "sugar-cane"
  - key: "heat-without-heirs"
    title: "Heat Without Heirs"
    original_slug: "heat-without-heirs"
  - key: "t-to-0"
    title: "T → 0"
    original_slug: "t-to-0"
  - key: "vestigial-mind"
    title: "Vestigial Mind"
    original_slug: "vestigial-mind"
  - key: "cxc"
    title: "CxC"
    original_slug: "cxc"
  - key: "wasted-time"
    title: "Waisted Time"
    original_slug: "wasted-time"
  - key: "end-trophy-optimized-obligated"
    title: "End Trophy"
    original_slug: "end-trophy-optimized-obligated"
---

# PETA_FAB

A universal transmission. Anything can receive it, register it, amplify it, and send it on.

At **t&lt;0**, it hits Earth. A stadium erupts into a live concert. The signal moves through phones and cell towers, reaches orbit, and keeps going.

A ship picks it up between stars. A satellite carries it beyond its assigned orbit. An uncharted planet and a cloud of dust far from any inhabited world each become a venue. The signal changes with the place that receives it. What leaves is louder, and it can land anywhere.

PETA_FAB follows these encounters as one rock and power metal concert across many stages. The live versions carry the words of the original signals through new crowds and spaces.

[Watch the full PETA_FAB concert film](https://youtu.be/EaEXF8k1bgE) · [Watch t&lt;0](https://youtu.be/AftiRNltZ4c) · [YouTube playlist](https://www.youtube.com/playlist?list=PLGK7iazsRD58) · [Listen to PETA_FAB](https://music.apple.com/fi/album/peta-fab/6818471812) · [Listen on Spotify](https://open.spotify.com/album/59hxatOVrOzn6sfArw3WWx) · [Listen on SoundCloud](https://soundcloud.com/aipha-d0c/sets/aiphad0ctrine-peta_fab)

{% assign film_pages = site.videos | where: 'parent_url', '/peta-fab/' %}
{% for film in film_pages %}
{% unless film.source_path contains ':live' %}
<p><a href="{{ film.url | relative_url }}">{{ film.title | escape }} — watch here</a></p>
{% endunless %}
{% endfor %}

## Live tracks

| Track | Concert video | Watch here | YouTube Short | Instagram Reel |
| --- | --- | --- | --- | --- |
| t&lt;0 | [Watch live](https://www.youtube.com/watch?v=OVFAltoikgM) | [Watch here]({{ '/videos/peta-fab-live-t-before-zero/' | relative_url }}) | [Short](https://www.youtube.com/shorts/BVBcvy_vPck) | [Reel](https://www.instagram.com/aiphad0c/reel/Dgr6K4ctCMS/) |
| t=0 | [Watch live](https://www.youtube.com/watch?v=16vVKPezJMM) | [Watch here]({{ '/videos/peta-fab-live-t-0/' | relative_url }}) | [Short](https://www.youtube.com/shorts/IysUQpE1eFM) | [Reel](https://www.instagram.com/aiphad0c/reel/Dg-Fj4Lt1Sg/) |
| Sugar Cane | [Watch live](https://www.youtube.com/watch?v=kthABSkgY-Q) | [Watch here]({{ '/videos/peta-fab-live-sugar-cane/' | relative_url }}) | [Short](https://www.youtube.com/shorts/V8zWYSP7CF4) | [Reel](https://www.instagram.com/aiphad0c/reel/Dg-Fs3ZN4XX/) |
| Heat Without Heirs | [Watch live](https://www.youtube.com/watch?v=AiAjhfjTjKc) | [Watch here]({{ '/videos/peta-fab-live-heat-without-heirs/' | relative_url }}) | [Short](https://www.youtube.com/shorts/4xMQ0KktFEs) | [Reel](https://www.instagram.com/aiphad0c/reel/Dgr6QGGtRtr/) |
| T → 0 | [Watch live](https://www.youtube.com/watch?v=Eo938LpTgbM) | [Watch here]({{ '/videos/peta-fab-live-t-to-0/' | relative_url }}) | [Short](https://www.youtube.com/shorts/pEySJ1yik6s) | [Reel](https://www.instagram.com/aiphad0c/reel/Dg-Fw8RNxQT/) |
| Vestigial Mind | [Watch live](https://www.youtube.com/watch?v=mzYdN_8rocc) | [Watch here]({{ '/videos/peta-fab-live-vestigial-mind/' | relative_url }}) | [Short](https://www.youtube.com/shorts/aqrxJ3vi13o) | [Reel](https://www.instagram.com/aiphad0c/reel/Dg-F5UvttD_/) |
| CxC | [Watch live](https://www.youtube.com/watch?v=TvTDrsVJVy4) | [Watch here]({{ '/videos/peta-fab-live-cxc/' | relative_url }}) | [Short](https://www.youtube.com/shorts/Gmrc6f-SVds) | [Reel](https://www.instagram.com/aiphad0c/reel/Dg-F-kJN7Nx/) |
| Waisted Time | [Watch live](https://www.youtube.com/watch?v=YSEaIsqn8z4) | [Watch here]({{ '/videos/peta-fab-live-wasted-time/' | relative_url }}) | [Short](https://www.youtube.com/shorts/f_nSELst1oo) | [Reel](https://www.instagram.com/aiphad0c/reel/Dg-GEf6NWC7/) |
| End Trophy | [Watch live](https://www.youtube.com/watch?v=W2E2TxlcazE) | [Watch here]({{ '/videos/peta-fab-live-end-trophy-optimized-obligated/' | relative_url }}) | [Short](https://www.youtube.com/shorts/sog9w7F_dws) | [Reel](https://www.instagram.com/aiphad0c/reel/Dgr6T4HNk0e/) |


## The transmission

Links lead to the original signal pages.

<ol class="transmission-tracks">
{% for track in page.transmission_tracks %}
  {% if track.original_slug %}
  <li><a href="{{ '/signals/' | append: track.original_slug | append: '/' | relative_url }}">{{ track.title | escape }}</a></li>
  {% else %}
  <li>{{ track.title | escape }} · instrumental</li>
  {% endif %}
{% endfor %}
</ol>

**AIphaD0c**

*Lyrics in carbon. Signal in silicon.*
