#!/usr/bin/env python3
"""Deterministic read-only FText extractor and catalog merger for Northern Journey."""

import argparse
import json
import os
from pathlib import Path
import struct
import sys

import inspect_game
from validate_catalog import read_catalog, source_digest


def make_ftext_id(namespace, key):
    return f'ftext:{key}' if not namespace else f'ftext:{namespace}:{key}'


def parse_ftext_id(entry_id):
    if not entry_id.startswith('ftext:'):
        raise ValueError(f'not an ftext entry ID: {entry_id!r}')
    rest = entry_id[len('ftext:'):]
    if ':' in rest:
        ns, key = rest.rsplit(':', 1)
        return ns, key
    return '', rest


def extract_pak_ftexts(pak_path):
    """Return dict mapping (namespace, key) -> {'source': str, 'resources': list[str], 'kinds': set[str]}."""
    pak_file = Path(pak_path)
    pak_size = pak_file.stat().st_size
    discovered = {}

    with open(pak_file, 'rb') as fp:
        footer = inspect_game.parse_pak_footer(fp, pak_size)
        fp.seek(footer['index_offset'])
        _, entries = inspect_game.parse_pak_index(fp.read(footer['index_size']), pak_size)

        for fname in sorted(entries):
            if not (fname.startswith('Skog/') and (fname.endswith('.uasset') or fname.endswith('.umap'))):
                continue
            ubuf = inspect_game.read_pak_entry_bytes(fp, entries[fname])
            inf = inspect_game.parse_uasset_summary(ubuf)
            if not inf:
                continue
            exp_classes = {e['class'] for e in inf['exports']}
            if exp_classes.issubset(inspect_game.SKIP_ONLY_CLASSES):
                continue
            uexp_name = os.path.splitext(fname)[0] + '.uexp'
            if uexp_name not in entries:
                continue
            ebuf = inspect_game.read_pak_entry_bytes(fp, entries[uexp_name])
            hdr_sz = inf['total_hdr_size']

            def record_hit(ns_val, key_val, src_val, kind_label):
                slot = discovered.get((ns_val, key_val))
                if slot is None:
                    discovered[(ns_val, key_val)] = {
                        'source': src_val,
                        'resources': [fname],
                        'kinds': {kind_label},
                    }
                else:
                    if fname not in slot['resources']:
                        slot['resources'].append(fname)
                    slot['kinds'].add(kind_label)

            for exp in inf['exports']:
                if exp['class'] in inspect_game.SKIP_ONLY_CLASSES:
                    continue
                rel_off = exp['offset'] - hdr_sz
                if rel_off < 0 or rel_off + exp['size'] > len(ebuf):
                    continue
                chunk = ebuf[rel_off:rel_off + exp['size']]

                pos = 0
                while True:
                    idx_k = chunk.find(b'\x21\x00\x00\x00', pos)
                    if idx_k == -1:
                        break
                    if idx_k + 37 <= len(chunk) and chunk[idx_k + 36] == 0:
                        cand_key = chunk[idx_k + 4:idx_k + 36].decode('ascii', errors='ignore')
                        if inspect_game.HEX32_RE.match(cand_key):
                            after_k = idx_k + 37
                            if after_k + 4 <= len(chunk):
                                (slen,) = struct.unpack_from('<i', chunk, after_k)
                                if (0 <= slen <= 4096 and after_k + 4 + slen <= len(chunk)) or (
                                    -4096 <= slen < 0 and after_k + 4 + (-slen) * 2 <= len(chunk)
                                ):
                                    src, _ = inspect_game.read_fstring(chunk, after_k)
                                    record_hit('', cand_key, src, 'TextProperty')
                    pos = idx_k + 4

                if exp['class'] == 'Function':
                    i = 0
                    while i < len(chunk) - 6:
                        if chunk[i] == 0x29 and chunk[i + 1] == 0x01 and chunk[i + 2] in (0x1F, 0x20):
                            p = i + 2
                            vals = []
                            ok = True
                            for _ in range(3):
                                if p >= len(chunk) or chunk[p] not in (0x1F, 0x20):
                                    ok = False
                                    break
                                op = chunk[p]
                                p += 1
                                if op == 0x1F:
                                    endp = chunk.find(b'\x00', p)
                                    if endp == -1 or endp - p > 4096:
                                        ok = False
                                        break
                                    vals.append(chunk[p:endp].decode('latin1'))
                                    p = endp + 1
                                else:
                                    endp = p
                                    while endp + 1 < len(chunk) and chunk[endp:endp + 2] != b'\x00\x00':
                                        endp += 2
                                    if endp + 1 >= len(chunk) or endp - p > 8192:
                                        ok = False
                                        break
                                    vals.append(chunk[p:endp].decode('utf-16le', errors='replace'))
                                    p = endp + 2
                            if ok and len(vals) == 3 and inspect_game.HEX32_RE.match(vals[1]):
                                record_hit(vals[2], vals[1], vals[0], 'EX_TextConst')
                                i = p
                                continue
                        i += 1

    return discovered


def build_or_merge_catalog(discovered, locale='zh-CN', source_revision='steam-win64-11481592', existing_catalog=None, prefixes=None):
    existing_by_id = {}
    if existing_catalog is not None:
        for item in existing_catalog.get('strings', []):
            existing_by_id[item['id']] = item

    ordered_items = []
    for (ns, key) in sorted(discovered.keys(), key=lambda pair: (discovered[pair]['resources'][0], pair[0], pair[1])):
        info = discovered[(ns, key)]
        primary_res = info['resources'][0]
        if prefixes and not any(primary_res.startswith(pref) for pref in prefixes):
            continue
        entry_id = make_ftext_id(ns, key)
        src = info['source']
        digest = source_digest(src)
        kinds_str = '+'.join(sorted(info['kinds']))
        default_ctx = f'{kinds_str} ({len(info["resources"])} pkg)'

        old = existing_by_id.get(entry_id)
        if old is None:
            ordered_items.append({
                'id': entry_id,
                'resource': primary_res,
                'context': default_ctx,
                'text_role': 'unknown',
                'source': src,
                'source_sha256': digest,
                'target': None,
                'disposition': 'untranslated',
                'review': 'draft',
                'review_source_sha256': None,
                'reason': '',
            })
        else:
            merged = {
                'id': entry_id,
                'resource': primary_res,
                'context': old['context'] or default_ctx,
                'text_role': old['text_role'],
                'source': src,
                'source_sha256': digest,
                'target': old['target'],
                'disposition': old['disposition'],
                'review': old['review'],
                'review_source_sha256': old['review_source_sha256'],
                'reason': old['reason'],
            }
            if old['source_sha256'] != digest and merged['disposition'] != 'untranslated':
                merged['review'] = 'needs_review'
            ordered_items.append(merged)

    return {
        'schema_version': 1,
        'locale': locale,
        'source_revision': source_revision,
        'strings': ordered_items,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--game-dir', type=Path, required=True)
    parser.add_argument('--manifest', type=Path, default=Path(__file__).resolve().parents[1] / 'manifest/inputs.json')
    parser.add_argument('--locale', default='zh-CN')
    parser.add_argument('--merge', type=Path, help='existing catalog JSON to preserve translations and review states')
    parser.add_argument('--filter-prefix', action='append', help='optional Pak path prefix filter (e.g. Skog/Content/NPC/)')
    parser.add_argument('--quick-pak', action='store_true', help='verify Pak index SHA-256 instead of full 6.96 GB hash')
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args(argv)

    errors, summary = inspect_game.verify_game_inputs(args.game_dir, args.manifest, quick_pak=args.quick_pak)
    if errors:
        for err in errors:
            print(f'ERROR: {err}', file=sys.stderr)
        return 1

    existing = read_catalog(args.merge) if args.merge and args.merge.is_file() else None
    pak_path = Path(args.game_dir) / 'Skog/Content/Paks/Skog-WindowsNoEditor.pak'
    discovered = extract_pak_ftexts(pak_path)
    catalog = build_or_merge_catalog(
        discovered,
        locale=args.locale,
        source_revision=summary['profile_id'],
        existing_catalog=existing,
        prefixes=args.filter_prefix,
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(catalog, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    print(f"EXTRACT PASS: entries={len(catalog['strings'])}; locale={args.locale}; out={args.out}")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
