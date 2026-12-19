#!/usr/bin/env python3
"""UE 4.22 LocMeta v0 and LocRes v1/v2 (Optimized_CRC32) parser, compiler and merger."""

import struct

LOCMETA_MAGIC = bytes.fromhex('4fee4ca1684855836c4c46bd70da507c')
LOCRES_MAGIC = bytes.fromhex('0e147475674a03fc4a15909dc3377f1b')


def _build_crc32_table():
    table = []
    for i in range(256):
        crc = i
        for _ in range(8):
            crc = ((crc >> 1) ^ 0xEDB88320) if (crc & 1) else (crc >> 1)
        table.append(crc & 0xFFFFFFFF)
    return tuple(table)


CRC32_TABLE = _build_crc32_table()


def ue4_strcrc32_tchar(text, init=0):
    """Compute UE 4.22 FCrc::StrCrc32<TCHAR> (4 bytes per UTF-16LE code unit)."""
    if not text:
        return 0
    u16 = text.encode('utf-16le')
    crc = (~init) & 0xFFFFFFFF
    table = CRC32_TABLE
    for i in range(0, len(u16), 2):
        code = u16[i] | (u16[i + 1] << 8)
        crc = (crc >> 8) ^ table[(crc ^ (code & 0xFF)) & 0xFF]
        crc = (crc >> 8) ^ table[(crc ^ ((code >> 8) & 0xFF)) & 0xFF]
        crc = (crc >> 8) ^ table[(crc ^ ((code >> 16) & 0xFF)) & 0xFF]
        crc = (crc >> 8) ^ table[(crc ^ ((code >> 24) & 0xFF)) & 0xFF]
    return (~crc) & 0xFFFFFFFF


def pack_fstring(text):
    """Serialize UE4 FString: positive length for pure ASCII, negative UTF-16LE count for non-ASCII."""
    if not text:
        return struct.pack('<i', 0)
    if text.isascii():
        raw = text.encode('ascii') + b'\x00'
        return struct.pack('<i', len(raw)) + raw
    raw_u16 = text.encode('utf-16le') + b'\x00\x00'
    code_units = len(raw_u16) // 2
    return struct.pack('<i', -code_units) + raw_u16


def read_fstring(buf, off):
    if off + 4 > len(buf):
        raise ValueError('truncated FString length')
    (length,) = struct.unpack_from('<i', buf, off)
    off += 4
    if length == 0:
        return '', off
    if length > 0:
        if off + length > len(buf) or buf[off + length - 1] != 0:
            raise ValueError('invalid or truncated ANSICHAR FString')
        return buf[off:off + length - 1].decode('latin1'), off + length
    ulen = -length
    byte_len = ulen * 2
    if off + byte_len > len(buf) or buf[off + byte_len - 2:off + byte_len] != b'\x00\x00':
        raise ValueError('invalid or truncated UTF-16LE FString')
    return buf[off:off + byte_len - 2].decode('utf-16le'), off + byte_len


def build_locmeta(native_culture='en', native_locres='en/Game.locres'):
    return LOCMETA_MAGIC + struct.pack('<B', 0) + pack_fstring(native_culture) + pack_fstring(native_locres)


def parse_locmeta(buf):
    if len(buf) < 17 or buf[:16] != LOCMETA_MAGIC:
        raise ValueError('invalid LocMeta magic')
    version = buf[16]
    if version != 0:
        raise ValueError(f'unsupported LocMeta version: {version}')
    off = 17
    native_culture, off = read_fstring(buf, off)
    native_locres, off = read_fstring(buf, off)
    if off != len(buf):
        raise ValueError('trailing bytes in LocMeta')
    return {
        'version': version,
        'native_culture': native_culture,
        'native_locres': native_locres,
    }


def parse_locres(buf):
    if len(buf) < 29 or buf[:16] != LOCRES_MAGIC:
        raise ValueError('invalid LocRes magic')
    version = buf[16]
    if version not in (1, 2):
        raise ValueError(f'unsupported LocRes version: {version}')
    (str_arr_off,) = struct.unpack_from('<q', buf, 17)
    off = 25
    declared_entries = None
    if version >= 2:
        (declared_entries,) = struct.unpack_from('<I', buf, off)
        off += 4

    if str_arr_off < off or str_arr_off + 4 > len(buf):
        raise ValueError('out-of-bounds LocRes string array offset')

    soff = str_arr_off
    (pool_count,) = struct.unpack_from('<I', buf, soff)
    soff += 4
    pool = []
    for _ in range(pool_count):
        s, soff = read_fstring(buf, soff)
        ref_count = None
        if version >= 2:
            if soff + 4 > len(buf):
                raise ValueError('truncated LocRes v2 string refcount')
            (ref_count,) = struct.unpack_from('<i', buf, soff)
            soff += 4
        pool.append((s, ref_count))
    if soff != len(buf):
        raise ValueError(f'unconsumed trailing bytes in LocRes string pool: {len(buf) - soff}')

    (ns_count,) = struct.unpack_from('<I', buf, off)
    off += 4
    namespaces = {}
    parsed_entries = 0
    for _ in range(ns_count):
        ns_hash = None
        if version >= 2:
            (ns_hash,) = struct.unpack_from('<I', buf, off)
            off += 4
        ns_name, off = read_fstring(buf, off)
        if version >= 2 and ns_hash != ue4_strcrc32_tchar(ns_name):
            raise ValueError(f'namespace StrCrc32 mismatch for {ns_name!r}')
        (key_count,) = struct.unpack_from('<I', buf, off)
        off += 4
        ns_dict = {}
        for _ in range(key_count):
            k_hash = None
            if version >= 2:
                (k_hash,) = struct.unpack_from('<I', buf, off)
                off += 4
            k_name, off = read_fstring(buf, off)
            if version >= 2 and k_hash != ue4_strcrc32_tchar(k_name):
                raise ValueError(f'key StrCrc32 mismatch for {k_name!r}')
            src_hash, str_idx = struct.unpack_from('<Ii', buf, off)
            off += 8
            if not (0 <= str_idx < len(pool)):
                raise ValueError(f'out-of-bounds pool index {str_idx} for key {k_name!r}')
            ns_dict[k_name] = {
                'source_hash': src_hash,
                'text': pool[str_idx][0],
            }
            parsed_entries += 1
        namespaces[ns_name] = ns_dict

    if off != str_arr_off:
        raise ValueError(f'LocRes index section did not end at string pool ({off} != {str_arr_off})')
    if declared_entries is not None and declared_entries != parsed_entries:
        raise ValueError(f'LocRes entry count mismatch ({declared_entries} != {parsed_entries})')

    return {
        'version': version,
        'entry_count': parsed_entries,
        'pool_count': len(pool),
        'namespaces': namespaces,
    }


def build_locres_v2(records):
    """Compile (namespace, key, source_hash, display_text) tuples into deterministic UE 4.22 LocRes v2."""
    grouped = {}
    for namespace, key, source_hash, display_text in records:
        ns_map = grouped.setdefault(namespace, {})
        if key in ns_map:
            raise ValueError(f'duplicate LocRes key in namespace {namespace!r}: {key!r}')
        ns_map[key] = (source_hash & 0xFFFFFFFF, display_text)

    sorted_namespaces = sorted(grouped.keys())
    pool_index = {}
    pool_items = []  # [text, ref_count]
    ns_chunks = [struct.pack('<I', len(sorted_namespaces))]
    total_entries = 0

    for ns_name in sorted_namespaces:
        ns_map = grouped[ns_name]
        sorted_keys = sorted(ns_map.keys())
        ns_chunks.append(struct.pack('<I', ue4_strcrc32_tchar(ns_name)))
        ns_chunks.append(pack_fstring(ns_name))
        ns_chunks.append(struct.pack('<I', len(sorted_keys)))
        for k_name in sorted_keys:
            src_hash, disp_text = ns_map[k_name]
            if disp_text not in pool_index:
                pool_index[disp_text] = len(pool_items)
                pool_items.append([disp_text, 0])
            idx = pool_index[disp_text]
            pool_items[idx][1] += 1
            ns_chunks.append(struct.pack('<I', ue4_strcrc32_tchar(k_name)))
            ns_chunks.append(pack_fstring(k_name))
            ns_chunks.append(struct.pack('<Ii', src_hash, idx))
            total_entries += 1

    body = b''.join(ns_chunks)
    header_size = 16 + 1 + 8 + 4  # magic(16) + ver(1) + str_arr_off(8) + entries_count(4) = 29
    str_arr_off = header_size + len(body)

    pool_chunks = [struct.pack('<I', len(pool_items))]
    for text, ref_count in pool_items:
        pool_chunks.append(pack_fstring(text))
        pool_chunks.append(struct.pack('<i', ref_count))

    header = LOCRES_MAGIC + struct.pack('<BqI', 2, str_arr_off, total_entries)
    return header + body + b''.join(pool_chunks)


def merge_into_locres_v2(base_locres_bytes, override_records):
    """Overlay (namespace, key, source_hash, display_text) records onto an existing LocRes."""
    parsed = parse_locres(base_locres_bytes)
    merged = {}
    for ns_name, keys in parsed['namespaces'].items():
        ns_out = merged.setdefault(ns_name, {})
        for k_name, info in keys.items():
            ns_out[k_name] = (info['source_hash'], info['text'])

    for ns_name, k_name, src_hash, disp_text in override_records:
        merged.setdefault(ns_name, {})[k_name] = (src_hash & 0xFFFFFFFF, disp_text)

    flat = []
    for ns_name, keys in merged.items():
        for k_name, (src_hash, disp_text) in keys.items():
            flat.append((ns_name, k_name, src_hash, disp_text))
    return build_locres_v2(flat)
