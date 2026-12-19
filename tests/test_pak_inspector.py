"""Unit tests for the UE 4.22 Pak v8 reconnaissance inspector and fail-closed G0 input verifier."""
import hashlib
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
import inspect_game


class PakInspectorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.game_dir = self.base / 'Northern journey'
        (self.game_dir / 'Skog/Content/Paks').mkdir(parents=True)

        uasset_blob, uexp_blob = inspect_game.build_synthetic_uasset_pair()
        self.pak_bytes, idx_off, idx_sz, idx_sha256 = inspect_game.build_synthetic_pak_v8({
            'Skog/Content/FirstPersonBP/Blueprints/TestFont.ufont': b'\x00\x01\x00\x00synthetic-ttf',
            'Skog/Content/FirstPersonBP/Blueprints/Map/map_test.uasset': uasset_blob,
            'Skog/Content/FirstPersonBP/Blueprints/Map/map_test.uexp': uexp_blob,
        })
        self.exe_file = self.game_dir / 'Skog.exe'
        self.pak_file = self.game_dir / 'Skog/Content/Paks/Skog-WindowsNoEditor.pak'
        self.exe_file.write_bytes(b'MZ-synthetic-exe')
        self.pak_file.write_bytes(self.pak_bytes)

        self.manifest_data = {
            'schema_version': 1,
            'profile_id': 'synthetic-build',
            'files': [
                {
                    'path': 'Skog.exe',
                    'size': self.exe_file.stat().st_size,
                    'sha256': hashlib.sha256(self.exe_file.read_bytes()).hexdigest(),
                    'role': 'bootstrapper_executable',
                },
                {
                    'path': 'Skog/Content/Paks/Skog-WindowsNoEditor.pak',
                    'size': len(self.pak_bytes),
                    'sha256': hashlib.sha256(self.pak_bytes).hexdigest(),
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
        }
        self.manifest_path = self.base / 'inputs.json'
        self.manifest_path.write_text(json.dumps(self.manifest_data), encoding='utf-8')

    def test_valid_full_and_quick_g0_verification(self):
        errors, summary = inspect_game.verify_game_inputs(self.game_dir, self.manifest_path, quick_pak=False)
        self.assertEqual(errors, [])
        self.assertEqual(summary['verification_mode'], 'full-g0-sha256')

        errors_q, summary_q = inspect_game.verify_game_inputs(self.game_dir, self.manifest_path, quick_pak=True)
        self.assertEqual(errors_q, [])
        self.assertEqual(summary_q['verification_mode'], 'quick-pak-index')

    def test_rejects_modified_byte_and_missing_file(self):
        self.exe_file.write_bytes(b'MZ-synthetic-exX')
        errors, _ = inspect_game.verify_game_inputs(self.game_dir, self.manifest_path)
        self.assertEqual(len(errors), 1)
        self.assertIn('SHA-256 mismatch', errors[0])

        self.exe_file.unlink()
        errors_missing, _ = inspect_game.verify_game_inputs(self.game_dir, self.manifest_path)
        self.assertEqual(len(errors_missing), 1)
        self.assertIn('missing required file', errors_missing[0])

    def test_rejects_path_traversal_in_manifest(self):
        self.manifest_data['files'][0]['path'] = '../outside.exe'
        self.manifest_path.write_text(json.dumps(self.manifest_data), encoding='utf-8')
        with self.assertRaises(ValueError):
            inspect_game.verify_game_inputs(self.game_dir, self.manifest_path)

    def test_rejects_encrypted_pak_footer(self):
        mutated = bytearray(self.pak_bytes)
        # Byte 16 of the 189-byte Pak v8 footer is bEncryptedIndex
        mutated[len(mutated) - inspect_game.PAK_V8_FOOTER_SIZE + 16] = 1
        self.pak_file.write_bytes(bytes(mutated))
        self.manifest_data['files'][1]['sha256'] = hashlib.sha256(bytes(mutated)).hexdigest()
        self.manifest_path.write_text(json.dumps(self.manifest_data), encoding='utf-8')
        errors, _ = inspect_game.verify_game_inputs(self.game_dir, self.manifest_path)
        self.assertEqual(len(errors), 1)
        self.assertIn('encrypted Pak index is unsupported', errors[0])

    def test_inventory_extracts_ftext_kismet_and_strproperty_counts(self):
        report = inspect_game.scan_pak_inventory(self.pak_file)
        self.assertEqual(report['total_pak_entries'], 3)
        self.assertEqual(report['skog_packages'], 1)
        self.assertEqual(len(report['custom_ufonts']), 1)
        self.assertEqual(len(report['widget_blueprints']), 1)
        tc = report['text_counts']
        self.assertEqual(tc['serialized_ftext_unique'], 1)
        self.assertEqual(tc['kismet_extextconst_unique'], 1)
        self.assertEqual(tc['combined_ftext_unique'], 2)
        self.assertEqual(tc['kismet_exstringconst_unique'], 1)
        self.assertEqual(tc['strproperty_unique'], 1)


if __name__ == '__main__':
    unittest.main()
