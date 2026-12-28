---
title: "Annual Iterations | AIphaD0ctrine"
description: "Three recurring rituals in sound and film by AIphaD0c. CxC (Auf die Wiesn), Bustard and Merry Me, World?"
layout: default
permalink: /annual-iterations/
cover: /assets/images/annual-iterations.webp
---

# Annual Iterations

<img src="{{ page.cover | relative_url }}" width="520" height="520"
     alt="A folded paper hexagram encircled by a beer stein and grain, mustard flowers and a piglet, and a carousel beneath fireworks.">

The year turns. The hands change. The gesture survives.

On the Wiesn, a glass is raised. In the field, a mustard seed goes back into the earth.
At midnight, one city counts down to the flash. Another counts the seconds until the blast.

[Listen to Annual Iterations on SoundCloud](https://soundcloud.com/aipha-d0c/sets/annual-iterations)

{% assign bustard = site.signals | where: "url", "/signals/bustard/" | first %}
{% assign merry = site.pages | where: "permalink", "/annual-iterations/merry-me-world/" | first %}
<table class="annual-iterations" aria-label="Annual Iterations signals">
  <thead>
    <tr>
      <th scope="col">Signal</th>
      <th scope="col">Listen and watch</th>
    </tr>
  </thead>
  <tbody>
    <tr>
      <th scope="row">CxC (Auf die Wiesn)</th>
      <td>
        <a href="https://soundcloud.com/aipha-d0c/cxc-auf-die-wiesn">SoundCloud</a>
        <a href="https://open.spotify.com/track/084b82c2WaHrosjFROGWye">Spotify</a>
        <a href="https://music.apple.com/fi/song/cxc-auf-die-wiesn/6809757266">Apple Music</a>
      </td>
    </tr>
    <tr>
      <th scope="row"><a href="{{ bustard.url | relative_url }}">{{ bustard.title | escape }}</a></th>
      <td>
        <a href="{{ bustard.soundcloud_url }}">SoundCloud</a>
        <a href="{{ '/videos/bustard/' | relative_url }}">Film</a>
        <a href="https://www.youtube.com/shorts/2a6suqsPhko">Short</a>
        <a href="https://www.instagram.com/aiphad0c/reel/DhFz9OhRdPk/">Reel</a>
      </td>
    </tr>
    <tr>
      <th scope="row"><a href="{{ merry.url | relative_url }}">Merry Me, World?</a></th>
      <td>
        <a href="{{ merry.soundcloud_url }}">SoundCloud</a>
        <a href="{{ merry.film_url }}">Film</a>
        <a href="{{ merry.short_url }}">Short</a>
        <a href="{{ merry.reel_url }}">Reel</a>
      </td>
    </tr>
  </tbody>
</table>

**AIphaD0c**  
*Lyrics in carbon. Signal in silicon.*
