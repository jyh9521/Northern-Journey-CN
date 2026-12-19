#!/usr/bin/env python3
"""Deterministic SFNT (TrueType/OpenType) vertical metrics matcher for UE 4.22 .ufont targets."""

from __future__ import annotations

import struct


def _sfnt_checksum(data: bytes | bytearray | memoryview) -> int:
    pad = (-len(data)) & 3
    total = 0
    limit = len(data) - (len(data) & 3)
    for off in range(0, limit, 4):
        total = (total + struct.unpack_from('>I', data, off)[0]) & 0xFFFFFFFF
    if pad:
        tail = bytes(data[limit:]) + b'\x00' * pad
        total = (total + struct.unpack_from('>I', tail, 0)[0]) & 0xFFFFFFFF
    return total


def _parse_table_directory(font_bytes: bytes | bytearray) -> dict[str, tuple[int, int, int]]:
    """Return {tag: (dir_entry_offset, table_offset, table_length)}."""
    if len(font_bytes) < 12 or font_bytes[:4] not in (b'\x00\x01\x00\x00', b'OTTO'):
        raise ValueError('Unsupported SFNT header (expected TrueType or OpenType CFF)')
    num_tables = struct.unpack_from('>H', font_bytes, 4)[0]
    tables: dict[str, tuple[int, int, int]] = {}
    for i in range(num_tables):
        dir_off = 12 + i * 16
        tag_b, _csum, off, length = struct.unpack_from('>4sIII', font_bytes, dir_off)
        tables[tag_b.decode('latin1')] = (dir_off, off, length)
    return tables


def read_vertical_metrics(font_bytes: bytes) -> dict[str, int]:
    """Read unitsPerEm and hhea (ascender, descender, line_gap) from an SFNT font."""
    tables = _parse_table_directory(font_bytes)
    head_off = tables['head'][1]
    hhea_off = tables['hhea'][1]
    (upem,) = struct.unpack_from('>H', font_bytes, head_off + 18)
    asc, desc, lgap = struct.unpack_from('>hhh', font_bytes, hhea_off + 4)
    return {
        'upem': upem,
        'ascender': asc,
        'descender': desc,
        'line_gap': lgap,
    }


def patch_vertical_metrics(
    font_bytes: bytes,
    target_upem: int,
    target_ascender: int,
    target_descender: int,
    target_line_gap: int = 0,
) -> bytes:
    """Adjust hhea and OS/2 vertical metrics proportionally to match a reference font's line height.

    Never shrinks ascender/descender below the source font's native glyph bounds so glyphs cannot clip.
    Recomputes modified table checksums and head.checkSumAdjustment deterministically.
    """
    out = bytearray(font_bytes)
    tables = _parse_table_directory(out)
    for req in ('head', 'hhea'):
        if req not in tables:
            raise ValueError(f'SFNT font missing required table: {req}')

    head_dir, head_off, head_len = tables['head']
    hhea_dir, hhea_off, hhea_len = tables['hhea']
    (upem,) = struct.unpack_from('>H', out, head_off + 18)
    cur_asc, cur_desc, _cur_lgap = struct.unpack_from('>hhh', out, hhea_off + 4)

    new_asc = max(cur_asc, round(upem * (target_ascender / target_upem)))
    new_desc = min(cur_desc, round(upem * (target_descender / target_upem)))
    target_total = round(upem * ((target_ascender - target_descender + target_line_gap) / target_upem))
    new_lgap = max(0, target_total - (new_asc - new_desc))

    # Update hhea table
    struct.pack_into('>hhh', out, hhea_off + 4, new_asc, new_desc, new_lgap)
    struct.pack_into('>I', out, hhea_dir + 4, _sfnt_checksum(memoryview(out)[hhea_off:hhea_off + hhea_len]))

    # Update OS/2 table if present (sTypoAscender/Descender/LineGap + usWinAscent/Descent)
    if 'OS/2' in tables:
        os2_dir, os2_off, os2_len = tables['OS/2']
        if os2_len >= 78:
            struct.pack_into('>hhhHH', out, os2_off + 68, new_asc, new_desc, new_lgap, max(0, new_asc), max(0, -new_desc))
            struct.pack_into('>I', out, os2_dir + 4, _sfnt_checksum(memoryview(out)[os2_off:os2_off + os2_len]))

    # Recompute head table checksum and file-wide checkSumAdjustment
    struct.pack_into('>I', out, head_off + 8, 0)
    struct.pack_into('>I', out, head_dir + 4, _sfnt_checksum(memoryview(out)[head_off:head_off + head_len]))
    file_sum = _sfnt_checksum(out)
    struct.pack_into('>I', out, head_off + 8, (0xB1B0AFBA - file_sum) & 0xFFFFFFFF)

    return bytes(out)
