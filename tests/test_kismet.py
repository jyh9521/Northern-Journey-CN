"""Unit tests for UE 4.22 Kismet bytecode parser, offset relocator, and blueprint catalog validator."""

import hashlib
from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import kismet


def _make_synthetic_script():
    """Build a synthetic UE 4.22 Kismet bytecode block with EX_JumpIfNot, EX_Context, EX_StringConst, and EX_SkipOffsetConst."""
    # Layout (mem offsets):
    #   0: EX_JumpIfNot(target = end_label) + EX_True(0x27) -> 1 + 4 + 1 = 6 bytes (disk=6, mem=6)
    #   6: EX_Context(EX_Self(0x17), skip_for_null, rval_ptr=0, ctx_expr=EX_StringConst("Hi"))
    #      EX_Context header: 1(0x19) + 1(0x17) + 4(skip) + 4(ptr disk)/8(ptr mem)
    #      ctx_expr: EX_StringConst("Hi") -> 1(0x1F) + 3("Hi\0") = 4 bytes (disk=4, mem=4)
    #      skip_for_null = 4
    #      Total EX_Context: disk = 1+1+4+4+4 = 14 (6..20), mem = 1+1+4+8+4 = 18 (6..24)
    #  24 (mem) / 20 (disk): end_label: EX_SkipOffsetConst(0x5B, target = end_label_2) -> 5 bytes (disk 20..25, mem 24..29)
    #  29 (mem) / 25 (disk): end_label_2: EX_Return(0x04) + EX_Nothing(0x0B) + EX_EndOfScript(0x53) -> 3 bytes (disk 25..28, mem 29..32)
    end_label_mem = 24
    end_label_2_mem = 29
    script = (
        b'\x07' + struct.pack('<I', end_label_mem) + b'\x27'
        + b'\x19\x17' + struct.pack('<I', 4) + struct.pack('<i', 0) + b'\x1fHi\x00'
        + b'\x5b' + struct.pack('<I', end_label_2_mem)
        + b'\x04\x0b\x53'
    )
    return script, 32, 20  # (script, mem_size, string_mem_start = 6+1+1+4+8 = 20)


class KismetRelocatorTests(unittest.TestCase):
    def test_zero_edit_roundtrip(self):
        script, mem_size, _ = _make_synthetic_script()
        new_script, new_ms, new_ds, mapper = kismet.rewrite_kismet_script(script, mem_size, {})
        self.assertEqual(new_script, script)
        self.assertEqual(new_ms, mem_size)
        self.assertEqual(new_ds, len(script))
        self.assertEqual(mapper(24), 24)

    def test_unicode_string_rewrite_relocates_jumps_and_context_skip(self):
        script, mem_size, str_mem = _make_synthetic_script()
        # Replace "Hi" (0x1F + 3B = 4B) with "你好" (0x34 + 6B = 7B) -> delta = +3
        new_script, new_ms, new_ds, mapper = kismet.rewrite_kismet_script(
            script, mem_size, {str_mem: ('Hi', '你好')}
        )
        self.assertEqual(new_ms, mem_size + 3)
        self.assertEqual(new_ds, len(script) + 3)
        self.assertEqual(mapper(0), 0)
        self.assertEqual(mapper(24), 27)
        self.assertEqual(mapper(29), 32)
        # Verify re-parsed jump targets and EX_Context skip
        kp = kismet.KismetParser(new_script)
        kp.parse_all()
        self.assertEqual(kp.mem, new_ms)
        self.assertEqual(kp.off, new_ds)
        self.assertEqual(kp.jump_fields[0][1], 27)  # EX_JumpIfNot -> 24 + 3
        self.assertEqual(kp.jump_fields[1][1], 32)  # EX_SkipOffsetConst -> 29 + 3
        self.assertEqual(kp.rel_skip_fields[0][1], 7)  # EX_Context skip -> 4 + 3
        self.assertEqual(len(kp.standalone_strings), 1)
        self.assertTrue(kp.standalone_strings[0].is_unicode)
        self.assertEqual(kp.standalone_strings[0].text, '你好')

    def test_stub_entrypoint_relocation_and_byte_promotion(self):
        # Stub calling export 1 (1-based) with EX_IntConstByte(250), shifted by +20 -> 270 (promoted to EX_IntConst!)
        # 0x46 (1) + ptr=1 (4 disk / 8 mem) + 0x2C 0xFA (2) + 0x16 (1) + 0x04 0x0B 0x53 (3) = 11 disk, 15 mem
        stub = b'\x46' + struct.pack('<i', 1) + b'\x2c\xfa\x16\x04\x0b\x53'
        exports = [{'name': 'ExecuteUbergraph_Test'}]
        new_stub, new_ms, new_ds, changed = kismet.rewrite_stub_entry_points(
            stub, 15, exports, {0: lambda m: m + 20}
        )
        self.assertTrue(changed)
        # Promoted 2B (0x2C + u8) -> 5B (0x1D + i32), delta = +3
        self.assertEqual(new_ds, 14)
        self.assertEqual(new_ms, 18)
        kp = kismet.KismetParser(new_stub, exports=exports)
        kp.parse_all()
        self.assertEqual(len(kp.local_int_calls), 1)
        self.assertEqual(kp.local_int_calls[0].arg_opcode, 0x1D)
        self.assertEqual(kp.local_int_calls[0].int_value, 270)

    def test_blueprint_catalog_validator_rejects_bracket_mismatch(self):
        src = 'Full arrows (Max '
        src_sha = hashlib.sha256(src.encode('utf-8')).hexdigest()
        bad_cat = {
            'schema_version': 1,
            'locale': 'zh-CN',
            'source_revision': 'steam-win64-11481592',
            'strings': [{
                'id': 'kismet:Objekter/Items/Pil_Pickup.uasset:ExecuteUbergraph_Pil_Pickup@100',
                'resource': 'Skog/Content/Objekter/Items/Pil_Pickup.uasset',
                'context': 'EX_StringConst',
                'text_role': 'other',
                'source': src,
                'source_sha256': src_sha,
                'target': '弓箭已满（上限 ',  # wrong fullwidth '(' instead of ASCII '('
                'disposition': 'translated',
                'review': 'reviewed',
                'review_source_sha256': src_sha,
                'reason': '',
            }],
        }
        errs = kismet.validate_blueprint_catalog(bad_cat, release=True)
        self.assertTrue(any('bracket count mismatch' in e for e in errs))

        bad_cat['strings'][0]['target'] = '弓箭已满 (上限 '
        self.assertEqual(kismet.validate_blueprint_catalog(bad_cat, release=True), [])


if __name__ == '__main__':
    unittest.main()
