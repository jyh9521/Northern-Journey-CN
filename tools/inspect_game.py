#!/usr/bin/env python3
"""Read-only G0 input verifier and UE 4.22 Pak v8 reconnaissance inspector for Northern Journey."""

import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import struct
import sys
import tempfile

PAK_MAGIC = 0x5A6F12E1
PAK_VERSION_V8 = 8
PAK_V8_FOOTER_SIZE = 189
PAK_V8_LOCAL_HEADER_SIZE = 50
UASSET_MAGIC = 0x9E2A83C1
HEX32_RE = re.compile(r'^[0-9A-F]{32}$')

SKIP_ONLY_CLASSES = frozenset({
    'Texture2D', 'LightMapTexture2D', 'ShadowMapTexture2D', 'TextureCube',
    'Material', 'MaterialInstanceConstant', 'LandscapeMaterialInstanceConstant', 'MaterialFunction',
    'StaticMesh', 'SkeletalMesh', 'DestructibleMesh',
    'AnimSequence', 'AnimMontage', 'BlendSpace', 'BlendSpace1D',
    'SoundWave', 'SoundCue', 'SoundAttenuation', 'SoundClass', 'SoundMix', 'ReverbEffect',
    'ParticleSystem', 'PhysicsAsset', 'Skeleton', 'PhysicalMaterial', 'SubsurfaceProfile',
    'LandscapeLayerInfoObject', 'MapBuildDataRegistry',
    'CurveFloat', 'CurveLinearColor', 'CurveVector',
})


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f'duplicate JSON key: {key}')
        result[key] = value
    return result


def pack_fstring_ascii(text):
    if not text:
        return struct.pack('<i', 0)
    raw = text.encode('ascii') + b'\x00'
    return struct.pack('<i', len(raw)) + raw


def read_fstring(buf, off):
    if off + 4 > len(buf):
        raise ValueError('truncated FString length')
    (length,) = struct.unpack_from('<i', buf, off)
    off += 4
    if length == 0:
        return '', off
    if length > 0:
        if off + length > len(buf):
            raise ValueError('truncated UTF-8 FString payload')
        return buf[off:off + length - 1].decode('utf-8', errors='replace'), off + length
    ulen = -length
    byte_len = ulen * 2
    if off + byte_len > len(buf):
        raise ValueError('truncated UTF-16LE FString payload')
    return buf[off:off + byte_len - 2].decode('utf-16le', errors='replace'), off + byte_len


def sha256_file(path):
    with open(path, 'rb') as fp:
        return hashlib.file_digest(fp, 'sha256').hexdigest()


def validate_relative_path(rel_str):
    if not isinstance(rel_str, str) or not rel_str.strip() or '\\' in rel_str:
        raise ValueError(f'invalid manifest path: {rel_str!r}')
    posix = PurePosixPath(rel_str)
    if posix.is_absolute() or '..' in posix.parts or posix.as_posix() != rel_str:
        raise ValueError(f'non-normalized or escaping manifest path: {rel_str!r}')
    return posix


def parse_pak_footer(fp, file_size):
    if file_size < PAK_V8_FOOTER_SIZE:
        raise ValueError(f'file too small for Pak v8 footer: {file_size}')
    fp.seek(file_size - PAK_V8_FOOTER_SIZE)
    footer = fp.read(PAK_V8_FOOTER_SIZE)
    if len(footer) != PAK_V8_FOOTER_SIZE:
        raise ValueError('short read on Pak v8 footer')
    key_guid = footer[:16]
    (encrypted_index, magic, version, index_offset, index_size) = struct.unpack_from('<BIIqq', footer, 16)
    index_sha1 = footer[41:61]
    comp_methods_raw = footer[61:189]
    if magic != PAK_MAGIC:
        raise ValueError(f'invalid Pak magic: 0x{magic:08X}')
    if version != PAK_VERSION_V8:
        raise ValueError(f'unsupported Pak version: {version} (expected {PAK_VERSION_V8})')
    if encrypted_index != 0:
        raise ValueError(f'encrypted Pak index is unsupported: flag={encrypted_index}')
    if index_offset < 0 or index_size <= 0 or index_offset + index_size > file_size - PAK_V8_FOOTER_SIZE:
        raise ValueError(f'out-of-bounds Pak index range: offset={index_offset}, size={index_size}')
    return {
        'encryption_key_guid': key_guid.hex(),
        'encrypted_index': bool(encrypted_index),
        'version': version,
        'index_offset': index_offset,
        'index_size': index_size,
        'index_sha1': index_sha1.hex(),
        'compression_methods_nonzero': any(b != 0 for b in comp_methods_raw),
    }


def parse_pak_index(idx_bytes, pak_size):
    off = 0
    mount_point, off = read_fstring(idx_bytes, off)
    if off + 4 > len(idx_bytes):
        raise ValueError('truncated Pak entry count')
    (num_entries,) = struct.unpack_from('<i', idx_bytes, off)
    off += 4
    if num_entries < 0 or num_entries > 1_000_000:
        raise ValueError(f'unreasonable Pak entry count: {num_entries}')
    entries = {}
    for _ in range(num_entries):
        fname, off = read_fstring(idx_bytes, off)
        validate_relative_path(fname)
        if off + 45 > len(idx_bytes):
            raise ValueError(f'truncated FPakEntry for {fname}')
        pos, csize, usize, cmeth = struct.unpack_from('<qqqB', idx_bytes, off)
        off += 25
        sha1 = idx_bytes[off:off + 20]
        off += 20
        if cmeth != 0:
            if off + 4 > len(idx_bytes):
                raise ValueError(f'truncated compression block count for {fname}')
            (num_blocks,) = struct.unpack_from('<i', idx_bytes, off)
            if num_blocks < 0 or off + 4 + num_blocks * 16 > len(idx_bytes):
                raise ValueError(f'invalid compression blocks for {fname}')
            off += 4 + num_blocks * 16
        if off + 5 > len(idx_bytes):
            raise ValueError(f'truncated encryption tail for {fname}')
        enc, blk_sz = struct.unpack_from('<BI', idx_bytes, off)
        off += 5
        if enc != 0:
            raise ValueError(f'encrypted Pak entry unsupported: {fname}')
        if pos < 0 or csize < 0 or usize < 0 or pos + PAK_V8_LOCAL_HEADER_SIZE + csize > pak_size:
            raise ValueError(f'out-of-bounds Pak entry payload: {fname}')
        if fname in entries:
            raise ValueError(f'duplicate Pak entry path: {fname}')
        entries[fname] = {
            'offset': pos,
            'compressed_size': csize,
            'uncompressed_size': usize,
            'compression_method': cmeth,
            'encrypted': enc,
            'block_size': blk_sz,
            'sha1': sha1.hex(),
        }
    if off != len(idx_bytes):
        raise ValueError(f'unconsumed trailing bytes in Pak index: {len(idx_bytes) - off}')
    return mount_point, entries


def read_pak_entry_bytes(fp, entry):
    if entry['compression_method'] != 0 or entry['encrypted'] != 0:
        raise ValueError('compressed or encrypted Pak entry cannot be read raw')
    fp.seek(entry['offset'])
    local_hdr = fp.read(PAK_V8_LOCAL_HEADER_SIZE)
    if len(local_hdr) != PAK_V8_LOCAL_HEADER_SIZE:
        raise ValueError('short read on local FPakEntry header')
    _, l_csize, l_usize, l_cmeth = struct.unpack_from('<qqqB', local_hdr, 0)
    if l_cmeth != 0 or l_csize != entry['compressed_size'] or l_usize != entry['uncompressed_size']:
        raise ValueError('local FPakEntry header mismatch against Pak index')
    return fp.read(entry['uncompressed_size'])


def verify_game_inputs(game_dir, manifest_path, quick_pak=False):
    game_root = Path(game_dir).resolve()
    if not game_root.is_dir():
        return [f'game directory not found: {game_root}'], {}
    manifest = json.loads(Path(manifest_path).read_text(encoding='utf-8'), object_pairs_hook=unique_object)
    if manifest.get('schema_version') != 1 or not isinstance(manifest.get('files'), list):
        return ['unsupported input manifest schema'], {}

    errors = []
    checked = []
    for item in manifest['files']:
        rel_posix = validate_relative_path(item['path'])
        target = (game_root / Path(*rel_posix.parts)).resolve()
        if not target.is_relative_to(game_root):
            errors.append(f"{item['path']}: path escapes game root")
            continue
        if not target.is_file():
            errors.append(f"{item['path']}: missing required file")
            continue
        actual_size = target.stat().st_size
        if actual_size != item['size']:
            errors.append(f"{item['path']}: size mismatch (expected {item['size']}, got {actual_size})")
            continue

        pak_meta = item.get('pak_meta')
        if pak_meta is not None:
            try:
                with open(target, 'rb') as fp:
                    footer = parse_pak_footer(fp, actual_size)
                    if footer['version'] != pak_meta['version']:
                        errors.append(f"{item['path']}: Pak version mismatch")
                    if footer['index_offset'] != pak_meta['index_offset'] or footer['index_size'] != pak_meta['index_size']:
                        errors.append(f"{item['path']}: Pak index bounds mismatch")
                    fp.seek(footer['index_offset'])
                    idx_bytes = fp.read(footer['index_size'])
                    idx_sha256 = hashlib.sha256(idx_bytes).hexdigest()
                    if idx_sha256 != pak_meta['index_sha256']:
                        errors.append(f"{item['path']}: Pak index SHA-256 mismatch (expected {pak_meta['index_sha256']}, got {idx_sha256})")
                    mount_pt, entries = parse_pak_index(idx_bytes, actual_size)
                    if mount_pt != pak_meta['mount_point'] or len(entries) != pak_meta['entry_count']:
                        errors.append(f"{item['path']}: Pak mount/entry count mismatch")
            except (OSError, ValueError) as exc:
                errors.append(f"{item['path']}: Pak validation failed: {exc}")
                continue

        if pak_meta is not None and quick_pak:
            checked.append({'path': item['path'], 'mode': 'pak-index-sha256-only'})
        else:
            digest = sha256_file(target)
            if digest != item['sha256']:
                errors.append(f"{item['path']}: SHA-256 mismatch (expected {item['sha256']}, got {digest})")
            else:
                checked.append({'path': item['path'], 'mode': 'full-sha256'})

    summary = {
        'profile_id': manifest.get('profile_id', ''),
        'verification_mode': 'quick-pak-index' if quick_pak else 'full-g0-sha256',
        'checked_files': checked,
    }
    return errors, summary


def parse_uasset_summary(buf):
    if len(buf) < 64:
        return None
    magic, legacy_ver = struct.unpack_from('<Ii', buf, 0)
    if magic != UASSET_MAGIC:
        return None
    off = 8
    if legacy_ver != -4:
        off += 4
    off += 8
    if legacy_ver <= -2:
        (num_custom,) = struct.unpack_from('<i', buf, off)
        if num_custom < 0 or off + 4 + num_custom * 20 > len(buf):
            return None
        off += 4 + num_custom * 20
    (total_hdr_size,) = struct.unpack_from('<i', buf, off)
    off += 4
    _, off = read_fstring(buf, off)
    off += 4
    name_count, name_offset = struct.unpack_from('<ii', buf, off)
    off += 16
    export_count, export_offset = struct.unpack_from('<ii', buf, off)
    off += 8
    import_count, import_offset = struct.unpack_from('<ii', buf, off)
    off += 8
    (depends_offset,) = struct.unpack_from('<i', buf, off)

    names = []
    noff = name_offset
    for _ in range(name_count):
        n, noff = read_fstring(buf, noff)
        noff += 4
        names.append(n)

    def get_name(idx_val, num_val=0):
        base = names[idx_val] if 0 <= idx_val < len(names) else f'?{idx_val}'
        return f'{base}_{num_val - 1}' if num_val > 0 else base

    imports = []
    ioff = import_offset
    for _ in range(import_count):
        _, _, cn_i, cn_n, outer, on_i, on_n = struct.unpack_from('<iiiiiii', buf, ioff)
        ioff += 28
        imports.append((get_name(cn_i, cn_n), get_name(on_i, on_n), outer))

    def resolve_index(idx_val):
        if idx_val < 0:
            imp_idx = -idx_val - 1
            if 0 <= imp_idx < len(imports):
                return imports[imp_idx][1]
        elif idx_val > 0:
            return f'Export#{idx_val}'
        return 'None'

    exports = []
    if export_count > 0:
        candidates = [x for x in (import_offset, depends_offset, total_hdr_size, len(buf)) if x > export_offset]
        next_after_exp = min(candidates)
        esz = (next_after_exp - export_offset) // export_count
        eoff = export_offset
        for _ in range(export_count):
            cls_idx, _, _, _, on_i, on_n = struct.unpack_from('<iiiiii', buf, eoff)
            _, serial_size, serial_offset = struct.unpack_from('<Iqq', buf, eoff + 24)
            exports.append({
                'class': resolve_index(cls_idx),
                'name': get_name(on_i, on_n),
                'size': serial_size,
                'offset': serial_offset,
            })
            eoff += esz

    return {'total_hdr_size': total_hdr_size, 'names': names, 'imports': imports, 'exports': exports}


def scan_pak_inventory(pak_path):
    pak_file = Path(pak_path)
    pak_size = pak_file.stat().st_size
    with open(pak_file, 'rb') as fp:
        footer = parse_pak_footer(fp, pak_size)
        fp.seek(footer['index_offset'])
        idx_bytes = fp.read(footer['index_size'])
        mount_point, entries = parse_pak_index(idx_bytes, pak_size)

        ext_counts = Counter(os.path.splitext(name)[1].lower() for name in entries)
        ufonts = sorted(name for name in entries if name.startswith('Skog/') and name.endswith('.ufont'))
        umaps = sorted(name for name in entries if name.startswith('Skog/') and name.endswith('.umap'))

        skog_packages = 0
        widget_blueprints = []
        image_text_candidates = []
        ftext_prop_keys = set()
        kismet_text_keys = set()
        kismet_standalone_strings = set()
        str_properties = set()
        ftext_prop_total = 0
        kismet_text_total = 0
        kismet_str_total = 0
        str_prop_total = 0

        for fname in sorted(entries):
            if not (fname.startswith('Skog/') and (fname.endswith('.uasset') or fname.endswith('.umap'))):
                continue
            skog_packages += 1
            ubuf = read_pak_entry_bytes(fp, entries[fname])
            inf = parse_uasset_summary(ubuf)
            if not inf:
                continue

            exp_classes = {e['class'] for e in inf['exports']}
            if 'WidgetBlueprintGeneratedClass' in exp_classes:
                widget_blueprints.append(fname)

            low = fname.lower()
            if 'Texture2D' in exp_classes and (
                fname.startswith('Skog/Content/FirstPersonBP/Blueprints/Map/')
                or any(k in low for k in ('skilt', 'bok1_diffuse', 'bok2_diffuse', 'bok3_diffuse', 'bok4_diffuse', 'boker_diffuse', 'logo'))
            ):
                image_text_candidates.append(fname)

            if exp_classes.issubset(SKIP_ONLY_CLASSES):
                continue

            uexp_name = os.path.splitext(fname)[0] + '.uexp'
            if uexp_name not in entries:
                continue
            ebuf = read_pak_entry_bytes(fp, entries[uexp_name])
            hdr_sz = inf['total_hdr_size']
            names = inf['names']

            for exp in inf['exports']:
                if exp['class'] in SKIP_ONLY_CLASSES:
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
                        if HEX32_RE.match(cand_key):
                            after_k = idx_k + 37
                            if after_k + 4 <= len(chunk):
                                (slen,) = struct.unpack_from('<i', chunk, after_k)
                                if (0 <= slen <= 4096 and after_k + 4 + slen <= len(chunk)) or (
                                    -4096 <= slen < 0 and after_k + 4 + (-slen) * 2 <= len(chunk)
                                ):
                                    src, _ = read_fstring(chunk, after_k)
                                    ftext_prop_total += 1
                                    ftext_prop_keys.add(('', cand_key, src))
                    pos = idx_k + 4

                if exp['class'] == 'Function':
                    i = 0
                    consumed = set()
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
                            if ok and len(vals) == 3 and HEX32_RE.match(vals[1]):
                                kismet_text_total += 1
                                kismet_text_keys.add((vals[2], vals[1], vals[0]))
                                consumed.update(range(i, p))
                                i = p
                                continue
                        i += 1

                    for match in re.finditer(rb'\x1f([\x20-\x7e\r\n\t]{2,500})\x00', chunk):
                        if match.start() not in consumed:
                            kismet_str_total += 1
                            kismet_standalone_strings.add(match.group(1).decode('ascii', errors='ignore'))
                else:
                    if 'StrProperty' in names:
                        sp_bytes = struct.pack('<ii', names.index('StrProperty'), 0)
                        p = 0
                        while True:
                            hit = chunk.find(sp_bytes, p)
                            if hit == -1:
                                break
                            if hit >= 8 and hit + 21 <= len(chunk):
                                pn_i, _ = struct.unpack_from('<ii', chunk, hit - 8)
                                sz, _, has_guid = struct.unpack_from('<iiB', chunk, hit + 8)
                                if 0 <= pn_i < len(names) and has_guid == 0 and 4 <= sz <= 4096 and hit + 17 + sz <= len(chunk):
                                    sval, _ = read_fstring(chunk, hit + 17)
                                    if sval:
                                        str_prop_total += 1
                                        str_properties.add((names[pn_i], sval))
                            p = hit + 4

    combined_ftext = ftext_prop_keys | kismet_text_keys
    return {
        'pak_version': footer['version'],
        'mount_point': mount_point,
        'total_pak_entries': len(entries),
        'compressed_entries': sum(1 for e in entries.values() if e['compression_method'] != 0),
        'encrypted_entries': sum(1 for e in entries.values() if e['encrypted'] != 0),
        'skog_packages': skog_packages,
        'skog_maps': len(umaps),
        'custom_ufonts': ufonts,
        'widget_blueprints': widget_blueprints,
        'image_text_texture_candidates': len(image_text_candidates),
        'text_counts': {
            'serialized_ftext_occurrences': ftext_prop_total,
            'serialized_ftext_unique': len(ftext_prop_keys),
            'kismet_extextconst_occurrences': kismet_text_total,
            'kismet_extextconst_unique': len(kismet_text_keys),
            'combined_ftext_unique': len(combined_ftext),
            'kismet_exstringconst_occurrences': kismet_str_total,
            'kismet_exstringconst_unique': len(kismet_standalone_strings),
            'strproperty_occurrences': str_prop_total,
            'strproperty_unique': len(str_properties),
        },
        'top_extensions': dict(ext_counts.most_common(12)),
    }


def build_synthetic_pak_v8(files_dict, mount_point='../../../'):
    data_chunks = []
    index_records = []
    offset = 0
    for rel_path, payload in files_dict.items():
        sha1 = hashlib.sha1(payload).digest()
        local_hdr = struct.pack('<qqqB', 0, len(payload), len(payload), 0) + sha1 + struct.pack('<BI', 0, 0)
        assert len(local_hdr) == PAK_V8_LOCAL_HEADER_SIZE
        data_chunks.append(local_hdr + payload)
        rec = (
            pack_fstring_ascii(rel_path)
            + struct.pack('<qqqB', offset, len(payload), len(payload), 0)
            + sha1
            + struct.pack('<BI', 0, 0)
        )
        index_records.append(rec)
        offset += len(local_hdr) + len(payload)

    index_blob = pack_fstring_ascii(mount_point) + struct.pack('<i', len(index_records)) + b''.join(index_records)
    index_sha1 = hashlib.sha1(index_blob).digest()
    footer = (
        b'\x00' * 16
        + struct.pack('<BIIqq', 0, PAK_MAGIC, PAK_VERSION_V8, offset, len(index_blob))
        + index_sha1
        + b'\x00' * 128
    )
    assert len(footer) == PAK_V8_FOOTER_SIZE
    return b''.join(data_chunks) + index_blob + footer, offset, len(index_blob), hashlib.sha256(index_blob).hexdigest()


def build_synthetic_uasset_pair():
    names = ['Function', 'WidgetBlueprintGeneratedClass', 'StrProperty', 'LabelProp', 'ExecTest', 'SampleWidget_C']
    name_blob = b''.join(pack_fstring_ascii(n) + b'\x00\x00\x00\x00' for n in names)

    # Import 0 (-1): Function, Import 1 (-2): WidgetBlueprintGeneratedClass
    imp0 = struct.pack('<iiiiiii', 0, 0, 0, 0, 0, 0, 0)
    imp1 = struct.pack('<iiiiiii', 0, 0, 1, 0, 0, 1, 0)
    import_blob = imp0 + imp1

    # Export 0 (Widget): serialized FText + StrProperty
    key1 = '11111111222222223333333344444444'
    ftext_blob = b'\x00\x00\x00\x00\x00' + pack_fstring_ascii('') + pack_fstring_ascii(key1) + pack_fstring_ascii('Synthetic Menu')
    sval_blob = pack_fstring_ascii('one-way line')
    strprop_blob = struct.pack('<iiiiiiB', 3, 0, 2, 0, len(sval_blob), 0, 0) + sval_blob
    exp0_payload = ftext_blob + strprop_blob

    # Export 1 (Function): Kismet EX_TextConst (0x29 0x01) + standalone EX_StringConst (0x1F)
    key2 = 'AAAAAAAABBBBBBBBCCCCCCCCDDDDDDDD'
    extext_blob = b'\x29\x01\x1fHello NPC\x00\x1f' + key2.encode('ascii') + b'\x00\x1f\x00'
    exstr_blob = b'\x1f] to open\x00'
    exp1_payload = extext_blob + exstr_blob

    uexp_blob = exp0_payload + exp1_payload + struct.pack('<I', UASSET_MAGIC)

    # Compute header layout: summary (68 bytes) + name_blob + export_blob (2 * 104) + import_blob
    summary_size = 68
    name_offset = summary_size
    export_offset = name_offset + len(name_blob)
    export_blob_size = 2 * 104
    import_offset = export_offset + export_blob_size
    depends_offset = import_offset + len(import_blob)
    total_hdr_size = depends_offset

    def make_export(cls_idx, obj_name_idx, serial_size, serial_offset):
        head = struct.pack('<iiiiiiIqq', cls_idx, 0, 0, 0, obj_name_idx, 0, 0, serial_size, serial_offset)
        return head + b'\x00' * (104 - len(head))

    exp0 = make_export(-2, 5, len(exp0_payload), total_hdr_size)
    exp1 = make_export(-1, 4, len(exp1_payload), total_hdr_size + len(exp0_payload))
    export_blob = exp0 + exp1

    summary = struct.pack(
        '<IiiiiiiIiiiiiiiii',
        UASSET_MAGIC,
        -7,
        0,
        0,
        0,
        0,
        total_hdr_size,
        0,  # empty FolderName length=0 packed as uint32 0, followed by pkg_flags
        0,
        len(names),
        name_offset,
        0,
        0,
        2,
        export_offset,
        2,
        import_offset,
    )
    # Wait: unpack summary layout in parse_uasset_summary:
    # magic(4), legacy_ver(4, -7), legacy_ue3(4), ver_ue4(4), ver_lic(4), num_custom(4, 0),
    # total_hdr_size(4), folder_name(4, 0), pkg_flags(4), name_count(4), name_offset(4),
    # gather_count(4), gather_offset(4), export_count(4), export_offset(4), import_count(4), import_offset(4), depends_offset(4) -> 18 * 4 = 72 bytes!
    summary_size = 72
    name_offset = summary_size
    export_offset = name_offset + len(name_blob)
    import_offset = export_offset + export_blob_size
    depends_offset = import_offset + len(import_blob)
    total_hdr_size = depends_offset
    exp0 = make_export(-2, 5, len(exp0_payload), total_hdr_size)
    exp1 = make_export(-1, 4, len(exp1_payload), total_hdr_size + len(exp0_payload))
    export_blob = exp0 + exp1
    summary = struct.pack(
        '<IiiiiiiiIiiiiiiiii',
        UASSET_MAGIC,
        -7,
        0,
        0,
        0,
        0,
        total_hdr_size,
        0,
        0,
        len(names),
        name_offset,
        0,
        0,
        2,
        export_offset,
        2,
        import_offset,
        depends_offset,
    )
    uasset_blob = summary + name_blob + export_blob + import_blob
    assert len(uasset_blob) == total_hdr_size
    return uasset_blob, uexp_blob


def run_self_test():
    uasset_blob, uexp_blob = build_synthetic_uasset_pair()
    pak_bytes, idx_off, idx_sz, idx_sha256 = build_synthetic_pak_v8({
        'Skog/Content/FirstPersonBP/Blueprints/TestFont.ufont': b'\x00\x01\x00\x00synthetic-ttf',
        'Skog/Content/FirstPersonBP/Blueprints/SampleWidget.uasset': uasset_blob,
        'Skog/Content/FirstPersonBP/Blueprints/SampleWidget.uexp': uexp_blob,
    })
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp) / 'game'
        (root / 'Skog/Content/Paks').mkdir(parents=True)
        pak_file = root / 'Skog/Content/Paks/Skog-WindowsNoEditor.pak'
        exe_file = root / 'Skog.exe'
        pak_file.write_bytes(pak_bytes)
        exe_file.write_bytes(b'MZ-synthetic-bootstrapper')

        manifest = {
            'schema_version': 1,
            'profile_id': 'synthetic-self-test',
            'files': [
                {
                    'path': 'Skog.exe',
                    'size': exe_file.stat().st_size,
                    'sha256': hashlib.sha256(exe_file.read_bytes()).hexdigest(),
                    'role': 'bootstrapper_executable',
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
        }
        manifest_file = Path(tmp) / 'inputs.json'
        manifest_file.write_text(json.dumps(manifest), encoding='utf-8')

        errors, _ = verify_game_inputs(root, manifest_file)
        if errors:
            raise AssertionError(f'self-test G0 pass case failed: {errors}')

        inv = scan_pak_inventory(pak_file)
        tc = inv['text_counts']
        if tc['combined_ftext_unique'] != 2 or tc['kismet_exstringconst_unique'] != 1 or tc['strproperty_unique'] != 1:
            raise AssertionError(f'self-test inventory counts unexpected: {tc}')

        exe_file.write_bytes(b'MZ-synthetic-bootstrappeX')
        tamper_errors, _ = verify_game_inputs(root, manifest_file)
        if not tamper_errors:
            raise AssertionError('self-test failed to reject tampered byte')

    print('SELF_TEST PASS: Pak v8 parser, G0 verifier and asset inventory checks succeeded')
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--self-test', action='store_true', help='run synthetic Pak v8 and G0 self-tests')
    sub = parser.add_subparsers(dest='command')

    p_verify = sub.add_parser('verify-inputs', help='verify clean original game files against manifest/inputs.json')
    p_verify.add_argument('--game-dir', type=Path, required=True)
    p_verify.add_argument('--manifest', type=Path, default=Path(__file__).resolve().parents[1] / 'manifest/inputs.json')
    p_verify.add_argument('--quick-pak', action='store_true', help='verify Pak footer and index SHA-256 without hashing all 6.96 GB')

    p_inv = sub.add_parser('inventory', help='run read-only Pak v8 resource and text-mechanism census')
    p_inv.add_argument('--game-dir', type=Path, required=True)
    p_inv.add_argument('--json-out', type=Path, help='optional path to write JSON census summary')

    args = parser.parse_args(argv)
    if args.self_test:
        return run_self_test()

    if args.command == 'verify-inputs':
        try:
            errors, summary = verify_game_inputs(args.game_dir, args.manifest, quick_pak=args.quick_pak)
        except (OSError, UnicodeError, ValueError) as exc:
            print(f'ERROR: {exc}', file=sys.stderr)
            return 2
        if errors:
            for err in errors:
                print(f'ERROR: {err}')
            print(f'G0 FAIL: {len(errors)} error(s)')
            return 1
        print(f"G0 PASS: profile={summary['profile_id']}; mode={summary['verification_mode']}; files={len(summary['checked_files'])}")
        return 0

    if args.command == 'inventory':
        pak_path = Path(args.game_dir) / 'Skog/Content/Paks/Skog-WindowsNoEditor.pak'
        if not pak_path.is_file():
            print(f'ERROR: Pak archive not found: {pak_path}', file=sys.stderr)
            return 2
        try:
            report = scan_pak_inventory(pak_path)
            if args.json_out:
                args.json_out.parent.mkdir(parents=True, exist_ok=True)
                args.json_out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
        except (OSError, ValueError) as exc:
            print(f'ERROR: {exc}', file=sys.stderr)
            return 2
        tc = report['text_counts']
        print(
            f"INVENTORY PASS: pak_v{report['pak_version']} entries={report['total_pak_entries']}; "
            f"skog_pkgs={report['skog_packages']}; maps={report['skog_maps']}; ufonts={len(report['custom_ufonts'])}; "
            f"widgets={len(report['widget_blueprints'])}; ftext_unique={tc['combined_ftext_unique']}; "
            f"kismet_str_unique={tc['kismet_exstringconst_unique']}; strprop_unique={tc['strproperty_unique']}"
        )
        return 0

    parser.print_help()
    return 2


if __name__ == '__main__':
    raise SystemExit(main())
