#!/usr/bin/env python3
"""Deterministic UE 4.22 _P.pak patch builder and G1/G2 offline verifier for Northern Journey."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import struct
import sys

import extract_ftext
import font_metrics
import inspect_game
import kismet
import locres
import texture_patch
from validate_catalog import read_catalog, validate_catalog


def build_pak_v8_archive(files_map, mount_point='../../../'):
    """Pack a dict of {pak_rel_path: bytes} into a deterministic uncompressed UE 4.22 Pak v8."""
    data_chunks = []
    index_records = []
    offset = 0

    for rel_path in sorted(files_map.keys()):
        inspect_game.validate_relative_path(rel_path)
        payload = files_map[rel_path]
        sha1 = hashlib.sha1(payload).digest()
        local_hdr = (
            struct.pack('<qqqB', 0, len(payload), len(payload), 0)
            + sha1
            + struct.pack('<BI', 0, 0)
        )
        data_chunks.append(local_hdr + payload)
        rec = (
            inspect_game.pack_fstring_ascii(rel_path)
            + struct.pack('<qqqB', offset, len(payload), len(payload), 0)
            + sha1
            + struct.pack('<BI', 0, 0)
        )
        index_records.append(rec)
        offset += len(local_hdr) + len(payload)

    index_blob = (
        inspect_game.pack_fstring_ascii(mount_point)
        + struct.pack('<i', len(index_records))
        + b''.join(index_records)
    )
    index_sha1 = hashlib.sha1(index_blob).digest()
    footer = (
        b'\x00' * 16
        + struct.pack('<BIIqq', 0, inspect_game.PAK_MAGIC, inspect_game.PAK_VERSION_V8, offset, len(index_blob))
        + index_sha1
        + b'\x00' * 128
    )
    return b''.join(data_chunks) + index_blob + footer


def verify_fonts_config(fonts_cfg_path, font_dir):
    cfg = json.loads(Path(fonts_cfg_path).read_text(encoding='utf-8'), object_pairs_hook=inspect_game.unique_object)
    if cfg.get('schema_version') != 1:
        raise ValueError('unsupported fonts.json schema_version')

    loaded_blobs = {}
    font_records = {}
    for font_key, spec in sorted(cfg['fonts'].items()):
        fpath = Path(font_dir) / spec['filename']
        if not fpath.is_file():
            raise ValueError(f"missing required font in {font_dir}: {spec['filename']}")
        raw = fpath.read_bytes()
        if len(raw) != spec['size']:
            raise ValueError(f"font size mismatch for {spec['filename']} (expected {spec['size']}, got {len(raw)})")
        digest = hashlib.sha256(raw).hexdigest()
        if digest != spec['sha256']:
            raise ValueError(f"font SHA-256 mismatch for {spec['filename']} (expected {spec['sha256']}, got {digest})")
        if raw[:4] not in (b'\x00\x01\x00\x00', b'OTTO'):
            raise ValueError(f"invalid TrueType/OpenType sfnt header in {spec['filename']}")
        loaded_blobs[font_key] = raw
        font_records[font_key] = {
            'filename': spec['filename'],
            'size': len(raw),
            'sha256': digest,
            'license': spec['license'],
        }

    ufont_payloads = {}
    for target in cfg['ufont_targets']:
        pak_rel = target['pak_path']
        fkey = target['font_key']
        if fkey not in loaded_blobs:
            raise ValueError(f'unknown font_key in ufont_targets: {fkey}')
        blob = loaded_blobs[fkey]
        vm = target.get('vertical_metrics')
        if vm is not None:
            blob = font_metrics.patch_vertical_metrics(
                blob,
                target_upem=vm['upem'],
                target_ascender=vm['ascender'],
                target_descender=vm['descender'],
                target_line_gap=vm.get('line_gap', 0),
            )
        ufont_payloads[pak_rel] = blob

    return cfg, ufont_payloads, font_records


def read_clean_engine_locres(pak_path):
    pak_size = Path(pak_path).stat().st_size
    with open(pak_path, 'rb') as fp:
        footer = inspect_game.parse_pak_footer(fp, pak_size)
        fp.seek(footer['index_offset'])
        _, entries = inspect_game.parse_pak_index(fp.read(footer['index_size']), pak_size)
        target = 'Engine/Content/Localization/Engine/en/Engine.locres'
        if target not in entries:
            raise ValueError(f'{target} not found in clean Pak')
        return inspect_game.read_pak_entry_bytes(fp, entries[target])


def build_candidate_patch(
    game_dir,
    manifest_path,
    catalog_path,
    fonts_cfg_path,
    font_dir,
    out_dir,
    locres_target='both',
    allow_draft=False,
    quick_pak=False,
    blueprint_catalog_path=None,
    include_umap_strings=False,
    include_textures=False,
    engine_keys_catalog_path=None,
):
    errors, g0_summary = inspect_game.verify_game_inputs(game_dir, manifest_path, quick_pak=quick_pak)
    if errors:
        raise ValueError('G0 input check failed: ' + '; '.join(errors))

    catalog = read_catalog(catalog_path)
    cat_errors = validate_catalog(catalog, release=not allow_draft)
    if cat_errors:
        raise ValueError(f'G1 catalog validation failed ({len(cat_errors)} errors): ' + '; '.join(cat_errors[:5]))

    pak_path = Path(game_dir) / 'Skog/Content/Paks/Skog-WindowsNoEditor.pak'
    discovered_ftexts = extract_ftext.extract_pak_ftexts(pak_path)

    locres_records = []
    disposition_counts = {'translated': 0, 'keep_source': 0, 'intentional_empty': 0, 'untranslated': 0}

    for entry in catalog['strings']:
        disp = entry['disposition']
        disposition_counts[disp] += 1
        ns, key = extract_ftext.parse_ftext_id(entry['id'])
        if (ns, key) not in discovered_ftexts:
            raise ValueError(f"G1 source binding failed: {entry['id']} does not exist in Skog-WindowsNoEditor.pak")
        actual_source = discovered_ftexts[(ns, key)]['source']
        if entry['source'] != actual_source:
            raise ValueError(f"G1 source text mismatch against Pak for {entry['id']}")
        if disp in ('translated', 'intentional_empty'):
            src_crc = locres.ue4_strcrc32_tchar(actual_source)
            locres_records.append((ns, key, src_crc, entry['target']))

    if not locres_records:
        raise ValueError('no active translated or intentional_empty entries to compile')

    if engine_keys_catalog_path is not None and Path(engine_keys_catalog_path).is_file():
        ek_cat = read_catalog(engine_keys_catalog_path)
        ek_errors = validate_catalog(ek_cat, release=not allow_draft)
        if ek_errors:
            raise ValueError(f'G1 engine keys catalog validation failed ({len(ek_errors)} errors): ' + '; '.join(ek_errors[:5]))
        for entry in ek_cat['strings']:
            if entry['disposition'] not in ('translated', 'intentional_empty'):
                continue
            eid = entry['id']
            if not eid.startswith('engine:'):
                raise ValueError(f'Invalid engine key id: {eid}')
            _prefix, ns, key = eid.split(':', 2)
            src_crc = locres.ue4_strcrc32_tchar(entry['source'])
            locres_records.append((ns, key, src_crc, entry['target']))

    fonts_cfg, ufont_payloads, font_records = verify_fonts_config(fonts_cfg_path, font_dir)

    pak_files = dict(ufont_payloads)
    if locres_target in ('game', 'both'):
        pak_files['Skog/Content/Localization/Game/Game.locmeta'] = locres.build_locmeta('en', 'en/Game.locres')
        pak_files['Skog/Content/Localization/Game/en/Game.locres'] = locres.build_locres_v2(locres_records)

    if locres_target in ('engine', 'both'):
        base_engine_lr = read_clean_engine_locres(pak_path)
        pak_files['Engine/Content/Localization/Engine/en/Engine.locres'] = locres.merge_into_locres_v2(
            base_engine_lr,
            locres_records,
        )

    bp_stats = None
    bp_display = None
    bp_sha256 = None
    if blueprint_catalog_path is not None:
        bp_cat = read_catalog(blueprint_catalog_path)
        bp_errors = kismet.validate_blueprint_catalog(bp_cat, release=not allow_draft)
        if bp_errors:
            raise ValueError(f'G1 blueprint catalog validation failed ({len(bp_errors)} errors): ' + '; '.join(bp_errors[:5]))
        patched_bp, bp_stats = kismet.build_patched_blueprint_packages(
            pak_path,
            bp_cat,
            include_umap=include_umap_strings,
        )
        pak_files.update(patched_bp)
        repo_root_tmp = Path(__file__).resolve().parents[1]
        bp_resolved = Path(blueprint_catalog_path).resolve()
        bp_display = bp_resolved.relative_to(repo_root_tmp).as_posix() if bp_resolved.is_relative_to(repo_root_tmp) else bp_resolved.name
        bp_sha256 = inspect_game.sha256_file(blueprint_catalog_path)

    tex_stats = None
    if include_textures:
        repo_root_tmp = Path(__file__).resolve().parents[1]
        logo_png = repo_root_tmp / 'assets/textures/1280x720_Library_Logo.png'
        compass_font = Path(font_dir) / fonts_cfg['fonts']['lxgw_wenkai_screen']['filename']
        patched_tex, tex_stats = texture_patch.build_patched_textures_from_pak(
            pak_path,
            logo_png_path=logo_png,
            compass_font_path=compass_font,
        )
        pak_files.update(patched_tex)

    patch_pak_bytes = build_pak_v8_archive(pak_files)

    out_root = Path(out_dir)
    out_root.mkdir(parents=True, exist_ok=True)
    patch_pak_file = out_root / 'Skog-WindowsNoEditor_P.pak'
    patch_pak_file.write_bytes(patch_pak_bytes)

    # G2 Offline Readback Verification
    verify_patch_pak_readback(patch_pak_file, pak_files, locres_records, locres_target)

    repo_root = Path(__file__).resolve().parents[1]
    notice_rel = fonts_cfg.get('license_notice', '')
    if notice_rel:
        notice_src = repo_root / notice_rel
        if not notice_src.is_file():
            raise ValueError(f'missing font license notice file: {notice_src}')
        shutil.copyfile(notice_src, out_root / Path(notice_rel).name)

    cat_resolved = Path(catalog_path).resolve()
    cat_display = cat_resolved.relative_to(repo_root).as_posix() if cat_resolved.is_relative_to(repo_root) else cat_resolved.name
    patch_sha256 = hashlib.sha256(patch_pak_bytes).hexdigest()
    build_manifest = {
        'schema_version': 1,
        'candidate_id': out_root.name,
        'locale': catalog['locale'],
        'input_profile': g0_summary['profile_id'],
        'g0_verification_mode': g0_summary['verification_mode'],
        'locres_target': locres_target,
        'contains_donor_engine_locres': locres_target in ('engine', 'both'),
        'contains_donor_assets': (locres_target in ('engine', 'both')) or (blueprint_catalog_path is not None) or include_textures,
        'redistributable_publicly': (locres_target == 'game') and (blueprint_catalog_path is None) and (not include_textures),
        'catalog_path': cat_display,
        'catalog_sha256': inspect_game.sha256_file(catalog_path),
        'catalog_counts': disposition_counts,
        'compiled_locres_entries': len(locres_records),
        'blueprint_catalog_path': bp_display,
        'blueprint_catalog_sha256': bp_sha256,
        'blueprint_patch_stats': bp_stats,
        'texture_patch_stats': tex_stats,
        'fonts': font_records,
        'output_pak': {
            'filename': 'Skog-WindowsNoEditor_P.pak',
            'target_rel_path': 'Skog/Content/Paks/Skog-WindowsNoEditor_P.pak',
            'size': len(patch_pak_bytes),
            'sha256': patch_sha256,
            'entry_count': len(pak_files),
            'entries': [
                {
                    'pak_path': k,
                    'size': len(v),
                    'sha256': hashlib.sha256(v).hexdigest(),
                }
                for k, v in sorted(pak_files.items())
            ],
        },
    }
    manifest_out = out_root / 'build_manifest.json'
    manifest_out.write_text(json.dumps(build_manifest, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    return build_manifest


def verify_patch_pak_readback(patch_pak_file, expected_files, expected_locres_records, locres_target):
    size = Path(patch_pak_file).stat().st_size
    with open(patch_pak_file, 'rb') as fp:
        footer = inspect_game.parse_pak_footer(fp, size)
        fp.seek(footer['index_offset'])
        mount_pt, entries = inspect_game.parse_pak_index(fp.read(footer['index_size']), size)
        if mount_pt != '../../../' or set(entries.keys()) != set(expected_files.keys()):
            raise ValueError('G2 readback failed: Pak mount point or entry set mismatch')
        for rel_path, expected_blob in expected_files.items():
            actual_blob = inspect_game.read_pak_entry_bytes(fp, entries[rel_path])
            if actual_blob != expected_blob:
                raise ValueError(f'G2 readback failed: payload mismatch for {rel_path}')

        check_paths = []
        if locres_target in ('game', 'both'):
            meta = locres.parse_locmeta(inspect_game.read_pak_entry_bytes(fp, entries['Skog/Content/Localization/Game/Game.locmeta']))
            if meta['native_culture'] != 'en' or meta['native_locres'] != 'en/Game.locres':
                raise ValueError('G2 readback failed: Game.locmeta content mismatch')
            check_paths.append('Skog/Content/Localization/Game/en/Game.locres')
        if locres_target in ('engine', 'both'):
            check_paths.append('Engine/Content/Localization/Engine/en/Engine.locres')

        for lr_path in check_paths:
            parsed = locres.parse_locres(inspect_game.read_pak_entry_bytes(fp, entries[lr_path]))
            for ns, key, src_crc, target_text in expected_locres_records:
                got = parsed['namespaces'].get(ns, {}).get(key)
                if got is None or got['source_hash'] != src_crc or got['text'] != target_text:
                    raise ValueError(f'G2 readback failed: LocRes record mismatch in {lr_path} for {ns}:{key}')


def main(argv=None):
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--game-dir', type=Path, required=True)
    parser.add_argument('--manifest', type=Path, default=root / 'manifest/inputs.json')
    parser.add_argument('--catalog', type=Path, default=root / 'locales/zh-CN/catalog.json')
    parser.add_argument('--engine-keys-catalog', type=Path, default=root / 'locales/zh-CN/engine_keys.json')
    parser.add_argument('--fonts-config', type=Path, default=root / 'locales/zh-CN/fonts.json')
    parser.add_argument('--font-dir', type=Path, default=root / 'build/dependencies')
    parser.add_argument('--locres-target', choices=('game', 'engine', 'both'), default='both')
    parser.add_argument('--blueprint-catalog', type=Path, default=None, help='optional blueprint_strings.json for local .uasset/.umap Kismet patching')
    parser.add_argument('--include-umap-strings', action='store_true', help='also patch E_to_ride_ StrProperty entries in .umap files when --blueprint-catalog is set')
    parser.add_argument('--include-textures', action='store_true', help='also patch title logo and world map compass Texture2D assets')
    parser.add_argument('--allow-draft', action='store_true', help='allow unapproved draft/untranslated entries during development')
    parser.add_argument('--quick-pak', action='store_true', help='use Pak index SHA-256 for fast local G0 check')
    parser.add_argument('--out-dir', type=Path, required=True)
    args = parser.parse_args(argv)

    try:
        bm = build_candidate_patch(
            game_dir=args.game_dir,
            manifest_path=args.manifest,
            catalog_path=args.catalog,
            fonts_cfg_path=args.fonts_config,
            font_dir=args.font_dir,
            out_dir=args.out_dir,
            locres_target=args.locres_target,
            allow_draft=args.allow_draft,
            quick_pak=args.quick_pak,
            blueprint_catalog_path=args.blueprint_catalog,
            include_umap_strings=args.include_umap_strings,
            include_textures=args.include_textures,
            engine_keys_catalog_path=args.engine_keys_catalog,
        )
    except (OSError, UnicodeError, ValueError) as exc:
        print(f'ERROR: {exc}', file=sys.stderr)
        return 1

    out_pak = bm['output_pak']
    print(
        f"BUILD PASS (G0/G1/G2): candidate={bm['candidate_id']}; entries={bm['compiled_locres_entries']}; "
        f"pak_files={out_pak['entry_count']}; size={out_pak['size']}; sha256={out_pak['sha256']}"
    )
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
