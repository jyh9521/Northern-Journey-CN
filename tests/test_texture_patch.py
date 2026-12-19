"""Unit tests for pure-Python DXT5 encoding, decoding, and dirty-box in-place block patching."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import texture_patch


class TexturePatchTests(unittest.TestCase):
    def test_dxt5_transparent_and_opaque_roundtrip(self):
        # 8x4 image: left 4x4 block fully transparent, right 4x4 block solid warm white
        rgba = bytearray(8 * 4 * 4)
        for y in range(4):
            for x in range(4, 8):
                p = (y * 8 + x) * 4
                rgba[p:p + 4] = bytes((248, 252, 248, 255))
        enc = texture_patch.encode_dxt5_image(bytes(rgba), 8, 4)
        self.assertEqual(len(enc), 32)
        self.assertEqual(enc[:16], b'\x00' * 16)
        dec = texture_patch.decode_dxt5_image(enc, 8, 4)
        # Left block stays alpha=0, right block stays bright white opaque
        self.assertEqual(dec[3], 0)
        p_right = (1 * 8 + 5) * 4
        self.assertGreaterEqual(dec[p_right], 240)
        self.assertEqual(dec[p_right + 3], 255)

    def test_dirty_box_preserves_untouched_blocks_bit_identically(self):
        # 8x8 image (2x2 blocks); mark only top-left block (0..4, 0..4) dirty
        orig = b'\x11' * 16 + b'\x22' * 16 + b'\x33' * 16 + b'\x44' * 16
        mod_rgba = bytes((255, 255, 255, 255)) * 64
        patched = texture_patch.patch_dxt5_blocks_in_place(orig, 8, 8, mod_rgba, [(0, 0, 4, 4)])
        self.assertNotEqual(patched[:16], orig[:16])
        self.assertEqual(patched[16:], orig[16:])


if __name__ == '__main__':
    unittest.main()
