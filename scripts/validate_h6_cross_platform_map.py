#!/usr/bin/env python3
"""Offline H6 catalogue and approved change validation. Does not apply changes or contact providers."""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

HOME = 'https://aiphad0c.github.io/AIphaD0ctrine/'
PLATFORMS = {'soundcloud', 'spotify', 'apple_music'}
EXPECTED = {'soundcloud': 44, 'spotify': 28, 'apple_music': 28}
FIELDS = {'soundcloud_url': 'soundcloud', 'spotify_url': 'spotify', 'apple_music_url': 'apple_music'}


def blob_sha(text: bytes) -> str:
    return hashlib.sha1(b'blob ' + str(len(text)).encode() + b'\0' + text).hexdigest()


def valid_url(platform: str, value: str, release: bool = False) -> bool:
    if not isinstance(value, str) or any(ord(c) < 33 or ord(c) > 126 for c in value):
        return False
    u = urlsplit(value)
    if u.scheme != 'https' or u.query or u.fragment or u.username or u.password:
        return False
    if platform == 'soundcloud':
        return u.netloc == 'soundcloud.com' and bool(re.fullmatch(r'/aipha-d0c/[a-zA-Z0-9_-]+', u.path))
    if platform == 'spotify':
        return u.netloc == 'open.spotify.com' and bool(re.fullmatch(r'/' + ('album' if release else 'track') + r'/[A-Za-z0-9]{22}', u.path))
    if platform == 'apple_music':
        return u.netloc == 'music.apple.com' and bool(re.fullmatch(r'/fi/' + ('album' if release else 'song') + r'/[A-Za-z0-9_-]+/[0-9]+', u.path))
    return False


def validate(data: dict, patches: dict, source: Path) -> list[str]:
    errors = []

    def need(condition, message):
        if not condition:
            errors.append(message)

    need(data['schema_version'] == patches['schema_version'] == 1, 'schema version')
    need(data['phase'] == patches['phase'] == 'H6', 'phase')
    need(bool(re.fullmatch(r'[0-9a-f]{40}', data['base_revision'])), 'base revision')
    need(data['base_revision'] == patches['base_revision'], 'base revision mismatch')
    need(data['observed_on'] == '2026-12-12', 'observation date')
    need(data['state'] == 'approved_applied_review_branch', 'map state')
    need(patches['state'] == 'approved_applied_review_branch', 'patch state')
    need(data['approval']['actor'] == patches['approval']['actor'] == 'Carbon', 'Carbon acceptance required')
    need(patches['automatic_apply'] is False, 'automatic apply is forbidden')
    need(data['contracts']['automated_apply'] is False, 'automatic map consumption forbidden')
    need(data['contracts']['scheduled_video_ids_included'] is False, 'scheduled identifiers forbidden')
    need(data['contracts']['private_recordings_included'] is False, 'private recordings forbidden')
    records = data['records']
    bykey = {r['key']: r for r in records}
    need(len(records) == len(bykey) == 44, '44 unique recording/variant entries required')
    counts = Counter()
    urls = {p: set() for p in PLATFORMS}
    for r in records:
        key = r['key']
        need(r['cross_provider_master_equivalence'] == 'not_verified', key + ': master claim')
        need(r['current_lyrics_audio_equivalence'] == 'not_verified', key + ': lyric/audio claim')
        need(set(r['platforms']) <= PLATFORMS, key + ': unknown platform')
        for p, item in r['platforms'].items():
            counts[p] += 1
            need(valid_url(p, item['url']), key + ': invalid ' + p + ' track URL')
            need(item['url'] not in urls[p], key + ': conflated ' + p + ' track ID')
            urls[p].add(item['url'])
            need(item['source'] in data['sources'], key + ': unknown evidence')
            need(item['scope'] == 'published_track_url', key + ': scope')
    need(dict(counts) == EXPECTED, 'platform coverage mismatch')
    canonical = [r for r in records if r['kind'] == 'canonical_signal']
    need(len(canonical) == 34, '34 canonical signals required')
    need(sum({'spotify', 'apple_music'} <= set(r['platforms']) for r in canonical) == 18, '18 commercial original associations required')
    need(sum(r['lyrics_status'] == 'instrumental' for r in canonical) == 1, 'instrumental signal status')
    need(bykey['signal:artefact']['lyrics_status'] == 'instrumental', 'Artefact must be instrumental')
    need(bykey['peta_fab:t-before-zero']['lyrics_status'] == 'instrumental', 't<0 must be instrumental')
    need(all(bykey[k]['lyrical_content'] == 'instrumental_no_lyrics' for k in ['signal:artefact','peta_fab:t-before-zero']), 'confirmed instrumentals have no lyrics')
    need(bykey['signal:artefact']['lyric_link_label'] == 'Signal archive', 'Artefact must use truthful link label')
    scheduled_ids = set()
    scheduled_count = 0
    for r in canonical:
        need(r['source_path'] == '_signals/' + r['slug'] + '.md', r['key'] + ': source path')
        path = source / r['source_path']
        need(path.is_file(), r['key'] + ': source missing')
        if not path.is_file():
            continue
        content = path.read_bytes()
        text = content.decode()
        fm = text.split('---', 2)[1]
        need(blob_sha(content) == r['source_blob_sha'], r['key'] + ': source drift; review map before reuse')
        for field in ['vial', 'order', 'lyrics_status']:
            need(bool(re.search(r'^' + field + r': ' + re.escape(str(r[field])) + r'$', fm, re.M)), r['key'] + ': source ' + field)
        need('title: ' + json.dumps(r['title'], ensure_ascii=False) in fm, r['key'] + ': source title')
        page = HOME + 'signals/' + r['slug'] + '/'
        need(r['page_url'] == page and r['work_id'] == page+'#work' and r['recording_id'] == page+'#recording', r['key'] + ': stable canonical IDs')
        if 'youtube_publish_at:' in fm:
            scheduled_count += 1
            scheduled_ids.add(re.search(r'youtube_video_id: "([^"]+)"', fm)[1])
    need(scheduled_count == 8, 'expected eight blocked scheduled source videos')
    payload = json.dumps([data, patches], ensure_ascii=False)
    need(all(v not in payload for v in scheduled_ids), 'scheduled video identifier leaked into proposal')

    peta_source = source / 'peta-fab.md'
    need(peta_source.is_file(), 'PETA_FAB source missing')
    if peta_source.is_file():
        fm = peta_source.read_text().split('---', 2)[1]
        expected = re.findall(r'  - key: "([^"]+)"\n    title: "([^"]+)"\n    original_slug: (null|"[^"]+")', fm)
        peta = [r for r in records if r['kind'] == 'peta_fab_manifestation']
        need(len(peta) == len(expected) == 9, 'nine PETA_FAB manifestations required')
        for r, (key, title, original) in zip(peta, expected):
            slug = None if original == 'null' else original.strip('"')
            need(r['key'] == 'peta_fab:'+key and r['title'] == title and r['original_slug'] == slug, 'PETA_FAB source sequence')
            need(r['source_blob_sha'] == blob_sha(peta_source.read_bytes()), 'PETA_FAB source pin')
            need(r['recording_id'] == HOME+'peta-fab/#recording-'+key, 'PETA_FAB distinct recording ID')
            need(r['work_id'] == (HOME+'signals/'+slug+'/#work' if slug else HOME+'peta-fab/#work-t-before-zero'), 'PETA_FAB work relation')
    need('unmapped:dummy-matter' not in bykey, 'Dummy matter is an attested title alias, not an unmapped work')
    alias = data['work_aliases']
    need(len(alias) == 1 and alias[0]['alias'] == 'Dummy matter', 'one attested Dummy matter alias required')
    need(alias[0]['canonical_slug'] == 'aiphad0c' and alias[0]['canonical_work_id'] == HOME+'signals/aiphad0c/#work', 'Dummy matter must map to AIphaD0c, never t=0')
    need(alias[0]['evidence'] == 'carbon_attested_work_alias' and alias[0]['master_equivalence'] == 'not_verified', 'alias evidence must not imply master identity')
    need(bykey['signal:aiphad0c']['distribution_aliases'] == ['Dummy matter'], 'canonical distribution alias')
    for platform in ['spotify','apple_music']:
        item = bykey['signal:aiphad0c']['platforms'][platform]
        need(item['title'] == item['release'] == 'Dummy matter', 'provider distribution title must be preserved')
    need(bykey['variant:cxc-auf-die-wiesn']['recording_id'] is None, 'variant may not inherit original recording identity')
    need(len(data['releases']) == 11, '11 release pairs required')
    for release in data['releases']:
        keys = release['track_keys']
        need(len(keys) == len(set(keys)), release['name'] + ': duplicate sequence key')
        need(set(release['platforms']) == {'spotify', 'apple_music'}, release['name'] + ': provider pair')
        for p, item in release['platforms'].items():
            need(valid_url(p, item['url'], release=True), release['name'] + ': invalid release URL')
            need(item['track_count'] == len(keys), release['name'] + ': track count')
            actual = [r['key'] for r in records if r['platforms'].get(p, {}).get('release') == release['name']]
            need(set(actual) == set(keys), release['name'] + ': edition membership')
            for key in keys:
                need(bykey[key]['platforms'][p]['release'] == release['name'], key + ': edition mismatch')
    videos = data['registered_video_links']
    need(len(videos) == 5, 'five source-only ordinary videos required')
    need(all(v['public_playback_verified'] is False and v['watch_record_admitted'] is False for v in videos), 'G4 gate may not be promoted')
    need(all(v['evidence'] == 'registered_in_canonical_source_only' for v in videos), 'video evidence must remain source-only')

    proposals = patches['source_fields']
    need(len(proposals) == 70, '70 proposed fields required')
    seen = set()
    for patch in proposals:
        pair = patch['source_path'], patch['field']
        need(pair not in seen, 'duplicate proposed field')
        seen.add(pair)
        need(patch['field'] in FIELDS, 'unsupported proposed field')
        need(patch['applied'] is True and patch['expected_current_value'] is None, 'approved field must be applied from absent baseline')
        need(patch['state'] == 'approved_applied_review_branch' and patch['applied_scope'] == 'review_branch_not_main', 'review-branch application scope')
        r = bykey[patch['record_key']]
        need(patch['source_path'] == r['source_path'] and patch['expected_blob_sha'] == r['baseline_blob_sha'], 'patch baseline source pin')
        need(patch['proposed_value'] == r['platforms'][FIELDS[patch['field']]]['url'], 'patch value differs from observed target')
        path = source / patch['source_path']
        if path.is_file():
            fm = path.read_text().split('---', 2)[1]
            need(patch['field']+': '+json.dumps(patch['proposed_value']) in fm, 'approved link field missing or changed')
    fixes = patches['external_text_fixes']
    need(len(fixes) == 1 and fixes[0]['replacement'].startswith('Signal archive: '), 'Artefact correction')
    need(fixes[0]['state'] == 'applied_verified_public' and fixes[0]['applied'] is True, 'external correction completion record')
    need(all(p['applied'] is True and p['applied_scope'] == 'review_branch_not_main' for p in patches['other_proposals']), 'additional links applied only in review branch')
    peta_links = patches['other_proposals'][0]
    if peta_source.is_file():
        for field in ['spotify_album_url', 'soundcloud_playlist_url']:
            need(peta_links[field] in peta_source.read_text(), 'PETA_FAB approved listening link missing')
    vials = source / '_data/vials.yml'
    need(vials.is_file() and patches['other_proposals'][1]['proposed_value'] in vials.read_text(), 'VIAL.1 clean playlist link missing')
    return errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--source', type=Path)
    args = parser.parse_args()
    try:
        data = json.loads((args.root/'docs/H6_cross_platform_map.json').read_text())
        patches = json.loads((args.root/'docs/H6_metadata_patches.json').read_text())
        errors = validate(data, patches, args.source or args.root)
    except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError) as exc:
        errors = ['Malformed H6 proposal: ' + str(exc)]
    for error in errors:
        print('ERROR:', error)
    if errors:
        raise SystemExit(1)
    print('PASS: 44 distinct entries; SC 44 / Spotify 28 / Apple 28; 70 approved branch fields; two instrumentals; Dummy matter alias and G4 preserved')


if __name__ == '__main__':
    main()
