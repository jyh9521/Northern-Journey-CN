#!/usr/bin/env python3
"""Transactional installer, status checker and clean uninstaller for Northern Journey _P.pak patches."""

import argparse
import json
import os
from pathlib import Path
import sys

import inspect_game

JOURNAL_REL_PATH = 'Skog/Content/Paks/northern-journey-cn.install.json'
PATCH_PAK_REL_PATH = 'Skog/Content/Paks/Skog-WindowsNoEditor_P.pak'


def check_exe_not_locked(game_root):
    exe = game_root / 'Skog/Binaries/Win64/Skog-Win64-Shipping.exe'
    if exe.is_file():
        try:
            with open(exe, 'r+b'):
                pass
        except PermissionError as exc:
            raise ValueError('game executable appears to be running or locked; close Northern Journey first') from exc


def load_build_package(patch_dir):
    pdir = Path(patch_dir).resolve()
    bm_file = pdir / 'build_manifest.json'
    if not bm_file.is_file():
        raise ValueError(f'missing build_manifest.json in {pdir}')
    bm = json.loads(bm_file.read_text(encoding='utf-8'), object_pairs_hook=inspect_game.unique_object)
    out_pak = bm['output_pak']
    if out_pak['target_rel_path'] != PATCH_PAK_REL_PATH:
        raise ValueError(f"unexpected target_rel_path: {out_pak['target_rel_path']}")
    pak_src = pdir / out_pak['filename']
    if not pak_src.is_file():
        raise ValueError(f'missing patch pak payload: {pak_src}')
    raw = pak_src.read_bytes()
    if len(raw) != out_pak['size'] or inspect_game.sha256_file(pak_src) != out_pak['sha256']:
        raise ValueError('patch pak payload failed preflight size/SHA-256 verification')
    return bm, pak_src, raw


def load_journal(journal_file):
    if not journal_file.is_file():
        return None
    data = json.loads(journal_file.read_text(encoding='utf-8'), object_pairs_hook=inspect_game.unique_object)
    if data.get('schema_version') != 1 or data.get('target_rel_path') != PATCH_PAK_REL_PATH:
        raise ValueError('unrecognized installation journal format')
    return data


def install_patch(game_dir, patch_dir, manifest_path, quick_pak=True):
    game_root = Path(game_dir).resolve()
    errors, g0_summary = inspect_game.verify_game_inputs(game_root, manifest_path, quick_pak=quick_pak)
    if errors:
        raise ValueError('preflight G0 clean-original check failed: ' + '; '.join(errors))
    check_exe_not_locked(game_root)

    bm, _, pak_bytes = load_build_package(patch_dir)
    expected_sha256 = bm['output_pak']['sha256']

    target_pak = (game_root / PATCH_PAK_REL_PATH).resolve()
    journal_file = (game_root / JOURNAL_REL_PATH).resolve()
    if not target_pak.is_relative_to(game_root) or not journal_file.is_relative_to(game_root):
        raise ValueError('resolved target paths escape game root')

    journal = load_journal(journal_file)
    action = 'INSTALLED'
    if target_pak.exists():
        if journal is None:
            raise ValueError(f'conflict: {PATCH_PAK_REL_PATH} exists without an installation journal; aborting')
        current_sha256 = inspect_game.sha256_file(target_pak)
        if current_sha256 != journal['installed_sha256']:
            raise ValueError('conflict: installed _P.pak was modified externally since journal record; aborting')
        if current_sha256 == expected_sha256:
            return {'action': 'ALREADY_INSTALLED', 'candidate_id': bm['candidate_id'], 'sha256': expected_sha256}
        action = 'UPGRADED'
    elif journal is not None:
        action = 'REPAIRED'

    stage_pak = target_pak.with_suffix('.pak.staging')
    stage_journal = journal_file.with_suffix('.json.staging')
    try:
        stage_pak.write_bytes(pak_bytes)
        if inspect_game.sha256_file(stage_pak) != expected_sha256:
            raise ValueError('staging write verification failed')

        new_journal = {
            'schema_version': 1,
            'candidate_id': bm['candidate_id'],
            'locale': bm['locale'],
            'input_profile': g0_summary['profile_id'],
            'operation': 'add',
            'target_rel_path': PATCH_PAK_REL_PATH,
            'installed_size': len(pak_bytes),
            'installed_sha256': expected_sha256,
        }
        stage_journal.write_text(json.dumps(new_journal, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')

        os.replace(stage_pak, target_pak)
        os.replace(stage_journal, journal_file)
    finally:
        if stage_pak.exists():
            stage_pak.unlink()
        if stage_journal.exists():
            stage_journal.unlink()

    if inspect_game.sha256_file(target_pak) != expected_sha256:
        raise ValueError('post-commit SHA-256 verification failed')
    return {'action': action, 'candidate_id': bm['candidate_id'], 'sha256': expected_sha256}


def uninstall_patch(game_dir, manifest_path, quick_pak=True):
    game_root = Path(game_dir).resolve()
    check_exe_not_locked(game_root)
    target_pak = (game_root / PATCH_PAK_REL_PATH).resolve()
    journal_file = (game_root / JOURNAL_REL_PATH).resolve()

    journal = load_journal(journal_file)
    if journal is None:
        if target_pak.exists():
            raise ValueError(f'conflict: {PATCH_PAK_REL_PATH} exists without our installation journal; refusing removal')
        return {'action': 'NOT_INSTALLED'}

    if target_pak.exists():
        actual_sha256 = inspect_game.sha256_file(target_pak)
        if actual_sha256 != journal['installed_sha256']:
            raise ValueError('conflict: installed _P.pak hash differs from journal; refusing destructive removal')
        target_pak.unlink()

    journal_file.unlink()
    errors, _ = inspect_game.verify_game_inputs(game_root, manifest_path, quick_pak=quick_pak)
    if errors:
        raise ValueError('post-uninstall original baseline check failed: ' + '; '.join(errors))
    return {'action': 'UNINSTALLED', 'removed_candidate': journal['candidate_id']}


def patch_status(game_dir):
    game_root = Path(game_dir).resolve()
    target_pak = game_root / PATCH_PAK_REL_PATH
    journal_file = game_root / JOURNAL_REL_PATH
    journal = load_journal(journal_file)
    pak_exists = target_pak.is_file()
    if not pak_exists and journal is None:
        return {'state': 'CLEAN_UNPATCHED'}
    if pak_exists and journal is None:
        return {'state': 'UNMANAGED_CONFLICT', 'sha256': inspect_game.sha256_file(target_pak)}
    if not pak_exists and journal is not None:
        return {'state': 'PARTIAL_MISSING_PAK', 'candidate_id': journal['candidate_id']}
    actual_sha256 = inspect_game.sha256_file(target_pak)
    if actual_sha256 != journal['installed_sha256']:
        return {'state': 'MODIFIED_CONFLICT', 'candidate_id': journal['candidate_id'], 'sha256': actual_sha256}
    return {'state': 'INSTALLED_VERIFIED', 'candidate_id': journal['candidate_id'], 'sha256': actual_sha256}


def main(argv=None):
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)

    p_inst = sub.add_parser('install', help='install or upgrade a verified _P.pak candidate')
    p_inst.add_argument('--game-dir', type=Path, required=True)
    p_inst.add_argument('--patch-dir', type=Path, required=True)
    p_inst.add_argument('--manifest', type=Path, default=root / 'manifest/inputs.json')
    p_inst.add_argument('--full-g0', action='store_true', help='hash all 6.96 GB of base Pak during preflight')

    p_un = sub.add_parser('uninstall', help='remove owned _P.pak and verify original baseline')
    p_un.add_argument('--game-dir', type=Path, required=True)
    p_un.add_argument('--manifest', type=Path, default=root / 'manifest/inputs.json')
    p_un.add_argument('--full-g0', action='store_true')

    p_st = sub.add_parser('status', help='report current patch installation state')
    p_st.add_argument('--game-dir', type=Path, required=True)

    args = parser.parse_args(argv)
    try:
        if args.command == 'install':
            res = install_patch(args.game_dir, args.patch_dir, args.manifest, quick_pak=not args.full_g0)
            print(f"INSTALL PASS: action={res['action']}; candidate={res['candidate_id']}; sha256={res['sha256']}")
        elif args.command == 'uninstall':
            res = uninstall_patch(args.game_dir, args.manifest, quick_pak=not args.full_g0)
            print(f"UNINSTALL PASS: action={res['action']}")
        elif args.command == 'status':
            res = patch_status(args.game_dir)
            print('STATUS:', json.dumps(res, ensure_ascii=False))
    except (OSError, UnicodeError, ValueError) as exc:
        print(f'ERROR: {exc}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
