"""Unit tests for LocMeta/LocRes v2 compilation, FText extraction, Pak building and transactional installation."""

import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))

import build_patch
import extract_ftext
import inspect_game
import install_patch
import locres
from validate_catalog import source_digest


class LocResAndPatchToolchainTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name).resolve()

        # Synthetic game installation with Engine.locres + 1 Skog widget/function asset
        self.game_dir = self.base / 'Northern journey'
        (self.game_dir / 'Skog/Binaries/Win64').mkdir(parents=True)
        (self.game_dir / 'Skog/Content/Paks').mkdir(parents=True)

        uasset_blob, uexp_blob = inspect_game.build_synthetic_uasset_pair()
        base_engine_lr = locres.build_locres_v2([
            ('Engine', 'ExistingKey', locres.ue4_strcrc32_tchar('Engine Text'), 'Engine Text'),
        ])
        pak_bytes, idx_off, idx_sz, idx_sha256 = inspect_game.build_synthetic_pak_v8({
            'Engine/Content/Localization/Engine/en/Engine.locres': base_engine_lr,
            'Skog/Content/FirstPersonBP/Blueprints/SampleWidget.uasset': uasset_blob,
            'Skog/Content/FirstPersonBP/Blueprints/SampleWidget.uexp': uexp_blob,
        })

        self.exe_file = self.game_dir / 'Skog.exe'
        self.ship_exe = self.game_dir / 'Skog/Binaries/Win64/Skog-Win64-Shipping.exe'
        self.pak_file = self.game_dir / 'Skog/Content/Paks/Skog-WindowsNoEditor.pak'
        self.exe_file.write_bytes(b'MZ-bootstrap')
        self.ship_exe.write_bytes(b'MZ-shipping')
        self.pak_file.write_bytes(pak_bytes)

        self.manifest_path = self.base / 'inputs.json'
        self.manifest_path.write_text(json.dumps({
            'schema_version': 1,
            'profile_id': 'synthetic-11481592',
            'files': [
                {
                    'path': 'Skog.exe',
                    'size': self.exe_file.stat().st_size,
                    'sha256': inspect_game.sha256_file(self.exe_file),
                    'role': 'bootstrapper_executable',
                },
                {
                    'path': 'Skog/Binaries/Win64/Skog-Win64-Shipping.exe',
                    'size': self.ship_exe.stat().st_size,
                    'sha256': inspect_game.sha256_file(self.ship_exe),
                    'role': 'shipping_game_executable',
                },
                {
                    'path': 'Skog/Content/Paks/Skog-WindowsNoEditor.pak',
                    'size': len(pak_bytes),
                    'sha256': hashlib.sha256(pak_bytes).hexdigest(),
                    'role': 'primary_game_archive',
                    'pak_meta': {
                        'version': 8,
                        'footer_size': 189,
                        'encrypted_index': False,
                        'mount_point': '../../../',
                        'entry_count': 3,
                        'index_offset': idx_off,
                        'index_size': idx_sz,
                        'index_sha256': idx_sha256,
                    },
                },
            ],
        }), encoding='utf-8')

        # Synthetic SIL OFL font fixture
        self.font_dir = self.base / 'fonts'
        self.font_dir.mkdir()
        font_bytes = b'\x00\x01\x00\x00synthetic-chinese-ttf-payload'
        (self.font_dir / 'SyntheticCN.ttf').write_bytes(font_bytes)
        self.fonts_cfg_path = self.base / 'fonts.json'
        self.fonts_cfg_path.write_text(json.dumps({
            'schema_version': 1,
            'locale': 'zh-CN',
            'license_notice': 'assets/OFL-1.1.txt',
            'fonts': {
                'main': {
                    'family': 'Synthetic CN',
                    'style': 'Regular',
                    'filename': 'SyntheticCN.ttf',
                    'size': len(font_bytes),
                    'sha256': hashlib.sha256(font_bytes).hexdigest(),
                    'license': 'SIL-OFL-1.1',
                }
            },
            'ufont_targets': [
                {'pak_path': 'Skog/Content/FirstPersonBP/Blueprints/01_biologic.ufont', 'font_key': 'main'},
            ],
        }), encoding='utf-8')

    def test_locmeta_and_locres_v2_unicode_roundtrip(self):
        meta_blob = locres.build_locmeta('en', 'en/Game.locres')
        self.assertEqual(locres.parse_locmeta(meta_blob), {
            'version': 0,
            'native_culture': 'en',
            'native_locres': 'en/Game.locres',
        })

        records = [
            ('', '11111111222222223333333344444444', locres.ue4_strcrc32_tchar('New Game'), '新游戏'),
            ('', 'AAAAAAAABBBBBBBBCCCCCCCCDDDDDDDD', locres.ue4_strcrc32_tchar('Exit Game'), '退出游戏'),
            ('UI', 'SharedText', locres.ue4_strcrc32_tchar('Start'), '新游戏'),
        ]
        lr_blob = locres.build_locres_v2(records)
        parsed = locres.parse_locres(lr_blob)
        self.assertEqual(parsed['version'], 2)
        self.assertEqual(parsed['entry_count'], 3)
        self.assertEqual(parsed['pool_count'], 2)  # '新游戏' deduplicated with RefCount=2
        self.assertEqual(parsed['namespaces']['']['11111111222222223333333344444444']['text'], '新游戏')
        self.assertEqual(parsed['namespaces']['UI']['SharedText']['text'], '新游戏')

    def test_extract_merge_and_stale_review_invalidation(self):
        discovered = extract_ftext.extract_pak_ftexts(self.pak_file)
        self.assertEqual(len(discovered), 2)

        old_digest = source_digest('Old Menu Text')
        existing = {
            'schema_version': 1,
            'locale': 'zh-CN',
            'source_revision': 'old',
            'strings': [{
                'id': 'ftext:11111111222222223333333344444444',
                'resource': 'Skog/Content/FirstPersonBP/Blueprints/SampleWidget.uasset',
                'context': 'main menu',
                'text_role': 'other',
                'source': 'Old Menu Text',
                'source_sha256': old_digest,
                'target': '旧菜单',
                'disposition': 'translated',
                'review': 'reviewed',
                'review_source_sha256': old_digest,
                'reason': '',
            }],
        }
        merged = extract_ftext.build_or_merge_catalog(discovered, existing_catalog=existing)
        by_id = {e['id']: e for e in merged['strings']}
        # Source changed from 'Old Menu Text' -> 'Synthetic Menu', so review MUST downgrade to needs_review!
        self.assertEqual(by_id['ftext:11111111222222223333333344444444']['review'], 'needs_review')
        self.assertEqual(by_id['ftext:AAAAAAAABBBBBBBBCCCCCCCCDDDDDDDD']['disposition'], 'untranslated')

    def test_deterministic_patch_build_and_transactional_install_lifecycle(self):
        s1 = 'Synthetic Menu'
        s2 = 'Hello NPC'
        h1 = source_digest(s1)
        h2 = source_digest(s2)
        catalog_path = self.base / 'poc_catalog.json'
        catalog_path.write_text(json.dumps({
            'schema_version': 1,
            'locale': 'zh-CN',
            'source_revision': 'synthetic-11481592',
            'strings': [
                {
                    'id': 'ftext:11111111222222223333333344444444',
                    'resource': 'Skog/Content/FirstPersonBP/Blueprints/SampleWidget.uasset',
                    'context': 'menu title',
                    'text_role': 'other',
                    'source': s1,
                    'source_sha256': h1,
                    'target': '合成菜单',
                    'disposition': 'translated',
                    'review': 'reviewed',
                    'review_source_sha256': h1,
                    'reason': '',
                },
                {
                    'id': 'ftext:AAAAAAAABBBBBBBBCCCCCCCCDDDDDDDD',
                    'resource': 'Skog/Content/FirstPersonBP/Blueprints/SampleWidget.uasset',
                    'context': 'npc greeting',
                    'text_role': 'dialogue',
                    'source': s2,
                    'source_sha256': h2,
                    'target': '你好，旅人。',
                    'disposition': 'translated',
                    'review': 'reviewed',
                    'review_source_sha256': h2,
                    'reason': '',
                },
            ],
        }, ensure_ascii=False), encoding='utf-8')

        out1 = self.base / 'out1'
        out2 = self.base / 'out2'
        bm1 = build_patch.build_candidate_patch(
            self.game_dir, self.manifest_path, catalog_path, self.fonts_cfg_path, self.font_dir, out1, locres_target='both'
        )
        bm2 = build_patch.build_candidate_patch(
            self.game_dir, self.manifest_path, catalog_path, self.fonts_cfg_path, self.font_dir, out2, locres_target='both'
        )
        # Double build MUST produce byte-identical _P.pak
        self.assertEqual(bm1['output_pak']['sha256'], bm2['output_pak']['sha256'])
        self.assertEqual((out1 / 'Skog-WindowsNoEditor_P.pak').read_bytes(), (out2 / 'Skog-WindowsNoEditor_P.pak').read_bytes())

        # Clean install -> repeat install no-op -> status -> tamper conflict rejection -> clean uninstall
        res1 = install_patch.install_patch(self.game_dir, out1, self.manifest_path)
        self.assertEqual(res1['action'], 'INSTALLED')
        self.assertEqual(install_patch.patch_status(self.game_dir)['state'], 'INSTALLED_VERIFIED')

        res2 = install_patch.install_patch(self.game_dir, out1, self.manifest_path)
        self.assertEqual(res2['action'], 'ALREADY_INSTALLED')

        # External modification must block uninstall/overwrite
        installed_pak = self.game_dir / install_patch.PATCH_PAK_REL_PATH
        orig_bytes = installed_pak.read_bytes()
        installed_pak.write_bytes(orig_bytes + b'X')
        self.assertEqual(install_patch.patch_status(self.game_dir)['state'], 'MODIFIED_CONFLICT')
        with self.assertRaisesRegex(ValueError, 'conflict'):
            install_patch.uninstall_patch(self.game_dir, self.manifest_path)

        # Restore valid bytes and verify clean uninstall leaves original directory clean
        installed_pak.write_bytes(orig_bytes)
        res_un = install_patch.uninstall_patch(self.game_dir, self.manifest_path)
        self.assertEqual(res_un['action'], 'UNINSTALLED')
        self.assertEqual(install_patch.patch_status(self.game_dir)['state'], 'CLEAN_UNPATCHED')
        self.assertFalse(installed_pak.exists())


if __name__ == '__main__':
    unittest.main()
