"""Unit tests for SFNT vertical metrics matching and checksum recomputation."""

from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import font_metrics


def _make_minimal_ttf(upem=2048, asc=1900, desc=-500, lgap=0):
    # Build minimal valid SFNT with head (54B -> padded 56B), hhea (36B), OS/2 (78B -> padded 80B)
    head = bytearray(54)
    struct.pack_into('>H', head, 18, upem)
    hhea = bytearray(36)
    struct.pack_into('>hhh', hhea, 4, asc, desc, lgap)
    os2 = bytearray(78)
    struct.pack_into('>hhhHH', os2, 68, asc, desc, lgap, asc, -desc)

    tables = [('OS/2', bytes(os2)), ('head', bytes(head)), ('hhea', bytes(hhea))]
    hdr = struct.pack('>IHHHH', 0x00010000, len(tables), 32, 1, 16)
    dir_size = 12 + len(tables) * 16
    offset = dir_size
    dir_entries = bytearray()
    body = bytearray()
    for tag, data in tables:
        csum = font_metrics._sfnt_checksum(data)
        dir_entries.extend(struct.pack('>4sIII', tag.encode('latin1'), csum, offset, len(data)))
        body.extend(data)
        pad = (-len(data)) & 3
        body.extend(b'\x00' * pad)
        offset += len(data) + pad
    return bytes(hdr + dir_entries + body)


class FontMetricsTests(unittest.TestCase):
    def test_patch_matches_eagle_lake_ratio_and_validates_checksum(self):
        src = _make_minimal_ttf(upem=2048, asc=1900, desc=-500, lgap=0)
        patched = font_metrics.patch_vertical_metrics(src, target_upem=2048, target_ascender=2420, target_descender=-925, target_line_gap=0)
        m = font_metrics.read_vertical_metrics(patched)
        self.assertEqual(m, {'upem': 2048, 'ascender': 2420, 'descender': -925, 'line_gap': 0})
        # Verify SFNT global checksum adjustment invariant: sum(file) == 0xB1B0AFBA mod 2^32
        self.assertEqual(font_metrics._sfnt_checksum(patched), 0xB1B0AFBA)

    def test_patch_never_clips_native_bounds(self):
        src = _make_minimal_ttf(upem=1000, asc=1160, desc=-288, lgap=0)
        patched = font_metrics.patch_vertical_metrics(src, target_upem=1000, target_ascender=800, target_descender=-255, target_line_gap=21)
        m = font_metrics.read_vertical_metrics(patched)
        self.assertEqual(m['ascender'], 1160)
        self.assertEqual(m['descender'], -288)
        self.assertEqual(m['line_gap'], 0)
        self.assertEqual(font_metrics._sfnt_checksum(patched), 0xB1B0AFBA)


if __name__ == '__main__':
    unittest.main()
