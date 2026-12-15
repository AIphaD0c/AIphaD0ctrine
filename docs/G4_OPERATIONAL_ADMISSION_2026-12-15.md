# G4 operational admission — 2026-12-15

Carbon review required. Base: 0165d6676248458f22008619266e0436b0181b62.

## Scope and evidence

All 21 currently registered unscheduled signal videos and the two registered PETA_FAB film destinations (23/23) were checked individually in the existing authenticated artist session. The source IDs were matched to the exact YouTube watch destinations, public-facing player UI and provider metadata (datePublished, duration, video title and thumbnail URL). YouTube Studio explicitly displayed Public and Allow embedding checked for each ID. The stable maxresdefault.jpg for each ID loaded as an image, including a separate check of the parameter-free path where the provider supplied a transformed URL. Record timestamps are provider datePublished converted to UTC; observation timestamps are UTC, at second precision. The descriptions are concise excerpts of owner-authored public descriptions; the intro watch page title adds the artist and transmission to the provider title t_before_0. No video or platform settings were changed.

Evidence type: provider_public_verified (provider visibility and embedding permission, watch-page player UI, and public thumbnail image verified in the artist session). This is not a logged-out or region-independent playback test; a direct no-cookie embed URL for the film showed Error 153 with the provider's HTTP Referer guidance. The actual published GitHub watch-page iframe, indexing, and anonymous playback must be rechecked after the Carbon-approved deployment. No claim is made that Google has indexed the pages or that embedded playback has already been tested on the deployed site. No deliberate repeat plays, likes, or other engagement actions were performed.

The existing G4 validator and release gate are unchanged. The eight VIAL.6 videos remain scheduled and unadmitted; their public visibility must be verified only after the actual release (2026-12-18T10:00:00Z). The nine PETA_FAB live-cut videos and Shorts are not current G4 source candidates; they require a separate reviewed source-catalog extension (J3), not a bypass of the validator.

## Reviewed admission records

| Watch slug | Provider published UTC | Verified UTC | Duration | Video ID |
| --- | --- | --- | --- | --- |
| peta-fab-film | 2026-12-08T07:21:44Z | 2026-12-15T18:07:00Z | PT2825S | EaEXF8k1bgE |
| peta-fab-t-before-zero | 2026-09-30T21:05:06Z | 2026-12-15T18:07:19Z | PT183S | AftiRNltZ4c |
| vestigial-mind | 2026-12-08T13:45:08Z | 2026-12-15T18:07:29Z | PT299S | uQvqLIznN5U |
| qbit | 2026-12-08T17:54:25Z | 2026-12-15T18:07:36Z | PT351S | mSGvcUKulP4 |
| aiphad0c | 2026-12-15T06:30:10Z | 2026-12-15T18:07:58Z | PT248S | aWSzCWxKLgo |
| anicracy | 2026-12-14T15:53:27Z | 2026-12-15T18:08:04Z | PT313S | MAqJdGacqfA |
| artefact | 2026-12-13T16:57:15Z | 2026-12-15T18:08:12Z | PT278S | pQ6IXT8wJiI |
| ctrl-alt-man | 2026-12-15T15:49:56Z | 2026-12-15T18:08:17Z | PT274S | CD0uQofq_HY |
| d0p-a-mine | 2026-12-13T13:54:42Z | 2026-12-15T18:08:27Z | PT339S | piDWYjsryQQ |
| dr-schmidt | 2026-12-14T09:18:40Z | 2026-12-15T18:08:33Z | PT206S | OrJYCrAzDIc |
| fatal-split | 2026-12-14T15:51:34Z | 2026-12-15T18:08:39Z | PT258S | qJpWga95tRo |
| free-zed-horizon | 2026-12-15T11:19:14Z | 2026-12-15T18:08:52Z | PT317S | pa1z5tgWaUE |
| heat-without-heirs | 2026-12-14T15:53:25Z | 2026-12-15T18:08:58Z | PT315S | MheIG4Qj8ew |
| ice-man | 2026-12-14T11:01:32Z | 2026-12-15T18:09:05Z | PT214S | LOrt_bG5P34 |
| mammal-revolution | 2026-12-14T15:53:15Z | 2026-12-15T18:09:14Z | PT264S | tMN7dvvKo7o |
| meatseeker | 2026-12-14T08:24:40Z | 2026-12-15T18:09:20Z | PT261S | o-n3Hae3ids |
| no-r053-black | 2026-12-15T10:21:33Z | 2026-12-15T18:09:28Z | PT262S | xtmGrxBV45A |
| sugar-cane | 2026-12-14T12:08:14Z | 2026-12-15T18:09:41Z | PT297S | 6o2L2fEgCBs |
| system-aware | 2026-12-10T18:36:15Z | 2026-12-15T18:09:51Z | PT304S | ZewPP_gYWE0 |
| t-0 | 2026-12-15T07:38:17Z | 2026-12-15T18:09:58Z | PT274S | CNSKGQBVoRU |
| t-r-t | 2026-12-14T06:16:06Z | 2026-12-15T18:10:08Z | PT202S | toRyDe3AiwA |
| t-to-0 | 2026-12-15T12:38:16Z | 2026-12-15T18:10:15Z | PT275S | mPJfIAmhkMM |
| wasted-time | 2026-12-14T14:01:35Z | 2026-12-15T18:10:22Z | PT260S | Hh090oEEsJI |

## Acceptance

- CI must pass source validation, G4/G5 rendered audits, existing tests, D1 and CodeQL.
- Expected: 23 admitted watch pages, 23 video-sitemap entries, 67 indexable content pages and 109 canonical entity definitions. Main sitemap should contain 69 entries (including two existing verification files).
- Carbon reviews and merges under the normal branch protections; then verify the deployed player from an actual watch-page referrer, thumbnails, sitemap, and Search Console. No publication-time change or external platform write.
