#!/usr/bin/env python3
"""UE 4.22 Kismet bytecode parser, relocator, and .uasset/.uexp string patcher.

Pure Python standard library implementation verified against all 4,746 UFunction
exports in Northern Journey (UE 4.22, Win64 cooked packages).
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field
from typing import Callable


PACKAGE_FILE_TAG = 0x9E2A83C1


def read_fstring(buf: bytes | memoryview, off: int) -> tuple[str, int]:
    (length,) = struct.unpack_from('<i', buf, off)
    off += 4
    if length == 0:
        return '', off
    if length > 0:
        text = bytes(buf[off:off + length - 1]).decode('latin1')
        return text, off + length
    n = -length
    text = bytes(buf[off:off + (n - 1) * 2]).decode('utf-16-le')
    return text, off + n * 2


def encode_fstring(text: str) -> bytes:
    if not text:
        return struct.pack('<i', 0)
    try:
        raw = text.encode('ascii')
        return struct.pack('<i', len(raw) + 1) + raw + b'\x00'
    except UnicodeEncodeError:
        raw = text.encode('utf-16-le')
        return struct.pack('<i', -(len(raw) // 2 + 1)) + raw + b'\x00\x00'


@dataclass
class UAssetSummary:
    total_header_size: int
    export_offset: int
    bulk_data_start_offset_pos: int
    bulk_data_start_offset: int
    names: list[str]
    imports: list[dict]
    exports: list[dict]


def parse_uasset_summary(uasset_bytes: bytes, uexp_len: int | None = None) -> UAssetSummary:
    """Parse UE 4.22 FPackageFileSummary, NameMap, ImportMap, and ExportMap."""
    off = 0
    tag, legacy_ver, legacy_ue3, fv_ue4, fv_lic = struct.unpack_from('<Iiiii', uasset_bytes, off)
    if tag != PACKAGE_FILE_TAG:
        raise ValueError(f'Invalid uasset package tag: 0x{tag:08X}')
    off += 20
    (cv_count,) = struct.unpack_from('<i', uasset_bytes, off)
    off += 4 + cv_count * 20
    (total_header_size,) = struct.unpack_from('<i', uasset_bytes, off)
    off += 4
    _, off = read_fstring(uasset_bytes, off)  # FolderName
    (_pkg_flags, name_count, name_offset) = struct.unpack_from('<Iii', uasset_bytes, off)
    off += 12
    (_g_count, _g_offset) = struct.unpack_from('<ii', uasset_bytes, off)
    off += 8
    (export_count, export_offset, import_count, import_offset, _depends_offset) = struct.unpack_from(
        '<iiiii', uasset_bytes, off
    )
    off += 20
    # SoftPackageReferencesCount/Offset (8) + SearchableNamesOffset (4) + ThumbnailTableOffset (4) + Guid (16)
    off += 8 + 4 + 4 + 16
    (gen_count,) = struct.unpack_from('<i', uasset_bytes, off)
    off += 4 + gen_count * 8
    # SavedByEngineVersion (FEngineVersion: 2+2+2+4 + FString)
    off += 10
    _, off = read_fstring(uasset_bytes, off)
    # CompatibleWithEngineVersion (FEngineVersion: 2+2+2+4 + FString)
    off += 10
    _, off = read_fstring(uasset_bytes, off)
    # CompressionFlags (4) + CompressedChunks (TArray<FCompressedChunk>: count + count*16)
    off += 4
    (cc_count,) = struct.unpack_from('<i', uasset_bytes, off)
    off += 4 + cc_count * 16
    # PackageSource (4) + AdditionalPackagesToCook (TArray<FString>)
    off += 4
    (aptc_count,) = struct.unpack_from('<i', uasset_bytes, off)
    off += 4
    for _ in range(aptc_count):
        _, off = read_fstring(uasset_bytes, off)
    # AssetRegistryDataOffset (4) + BulkDataStartOffset (8)
    off += 4
    bulk_pos = off
    (bulk_off,) = struct.unpack_from('<q', uasset_bytes, bulk_pos)
    if uexp_len is not None and bulk_off != total_header_size + uexp_len - 4:
        raise ValueError(
            f'BulkDataStartOffset mismatch: header has {bulk_off}, '
            f'expected {total_header_size + uexp_len - 4} at pos {bulk_pos}'
        )

    names: list[str] = []
    noff = name_offset
    for _ in range(name_count):
        s, noff = read_fstring(uasset_bytes, noff)
        noff += 4  # NonCasePreservingHash + CasePreservingHash
        names.append(s)

    imports: list[dict] = []
    ioff = import_offset
    for _ in range(import_count):
        cp_i, _cp_n, cn_i, _cn_n, outer, on_i, _on_n = struct.unpack_from('<iiiiiii', uasset_bytes, ioff)
        ioff += 28
        imports.append({
            'class_pkg': names[cp_i] if 0 <= cp_i < len(names) else '',
            'class_name': names[cn_i] if 0 <= cn_i < len(names) else '',
            'outer': outer,
            'name': names[on_i] if 0 <= on_i < len(names) else '',
        })

    exports: list[dict] = []
    eoff = export_offset
    for idx in range(export_count):
        class_idx, super_idx, template_idx, outer_idx = struct.unpack_from('<iiii', uasset_bytes, eoff)
        obj_name_i, obj_name_n = struct.unpack_from('<ii', uasset_bytes, eoff + 16)
        serial_size, serial_offset = struct.unpack_from('<qq', uasset_bytes, eoff + 28)
        cls_name = imports[-class_idx - 1]['name'] if class_idx < 0 else ''
        exports.append({
            'index': idx,
            'class_index': class_idx,
            'class_name': cls_name,
            'outer_index': outer_idx,
            'name': names[obj_name_i] if 0 <= obj_name_i < len(names) else '',
            'name_number': obj_name_n,
            'serial_size': serial_size,
            'serial_offset': serial_offset,
            'export_table_offset': eoff,
        })
        eoff += 104

    return UAssetSummary(
        total_header_size=total_header_size,
        export_offset=export_offset,
        bulk_data_start_offset_pos=bulk_pos,
        bulk_data_start_offset=bulk_off,
        names=names,
        imports=imports,
        exports=exports,
    )


def skip_uobject_props(blob: bytes | memoryview, off: int, names: list[str]) -> int:
    while True:
        ni, _nn = struct.unpack_from('<ii', blob, off)
        off += 8
        name = names[ni] if 0 <= ni < len(names) else ''
        if name == 'None':
            return off
        ti, _tn = struct.unpack_from('<ii', blob, off)
        off += 8
        ptype = names[ti] if 0 <= ti < len(names) else ''
        size, _arr_idx = struct.unpack_from('<ii', blob, off)
        off += 8
        if ptype == 'StructProperty':
            off += 8 + 16
        elif ptype == 'BoolProperty':
            off += 1
        elif ptype in ('ByteProperty', 'EnumProperty', 'ArrayProperty', 'SetProperty'):
            off += 8
        elif ptype == 'MapProperty':
            off += 16
        has_guid = blob[off]
        off += 1
        if has_guid:
            off += 16
        off += size


@dataclass
class UFunctionLayout:
    script_header_offset: int  # offset of (ScriptBytecodeSize, ScriptStorageSize) inside export blob
    script_offset: int
    mem_size: int
    disk_size: int
    footer_offset: int
    event_graph_func: int
    event_graph_call_offset: int


def parse_ufunction_layout(blob: bytes, names: list[str]) -> UFunctionLayout:
    off = skip_uobject_props(blob, 0, names)
    (has_guid,) = struct.unpack_from('<i', blob, off)
    off += 4 + (16 if has_guid else 0)
    off += 4  # SuperStruct
    (child_count,) = struct.unpack_from('<i', blob, off)
    off += 4 + child_count * 4
    script_hdr_off = off
    mem_size, disk_size = struct.unpack_from('<ii', blob, off)
    off += 8
    script_off = off
    footer_off = script_off + disk_size
    if footer_off + 12 > len(blob):
        raise ValueError(f'UFunction footer truncated: footer_off={footer_off}, len={len(blob)}')
    (fflags,) = struct.unpack_from('<I', blob, footer_off)
    pos = footer_off + 4
    if fflags & 0x40:  # FUNC_Net
        pos += 2
    eg_func, eg_off = struct.unpack_from('<ii', blob, pos)
    return UFunctionLayout(
        script_header_offset=script_hdr_off,
        script_offset=script_off,
        mem_size=mem_size,
        disk_size=disk_size,
        footer_offset=footer_off,
        event_graph_func=eg_func,
        event_graph_call_offset=eg_off,
    )


@dataclass
class StringConstRef:
    disk_start: int
    disk_end: int
    mem_start: int
    mem_end: int
    text: str
    is_unicode: bool
    call_ctx: str


@dataclass
class LocalCallArgRef:
    callee_export_index: int  # 0-based export index
    arg_disk_start: int
    arg_disk_end: int
    arg_mem_start: int
    arg_mem_end: int
    arg_opcode: int
    int_value: int


class KismetParser:
    """UE 4.22 Kismet bytecode parser tracking exact disk and 64-bit VM memory offsets."""

    NAME_MEM_SIZE = 12  # FScriptName on 64-bit UE 4.22

    def __init__(
        self,
        data: bytes,
        names: list[str] | None = None,
        imports: list[dict] | None = None,
        exports: list[dict] | None = None,
    ):
        self.data = data
        self.names = names or []
        self.imports = imports or []
        self.exports = exports or []
        self.off = 0
        self.mem = 0
        self.in_text_const = 0
        self.call_stack: list[str] = []
        self.expr_mem_starts: set[int] = set()
        self.stmt_mem_starts: set[int] = set()
        self.jump_fields: list[tuple[int, int, int]] = []  # (disk_pos_u32, target_mem, opcode)
        self.rel_skip_fields: list[tuple[int, int, int, int]] = []  # (disk_pos_u32, old_skip, ctx_mem_start, ctx_mem_end)
        self.standalone_strings: list[StringConstRef] = []
        self.local_int_calls: list[LocalCallArgRef] = []

    def resolve_ptr(self, idx: int) -> str:
        if idx < 0:
            i = -idx - 1
            return self.imports[i]['name'] if 0 <= i < len(self.imports) else f'imp:{idx}'
        if idx > 0:
            i = idx - 1
            return self.exports[i]['name'] if 0 <= i < len(self.exports) else f'exp:{idx}'
        return 'None'

    def read_u8(self) -> int:
        v = self.data[self.off]
        self.off += 1
        self.mem += 1
        return v

    def read_u16(self) -> int:
        (v,) = struct.unpack_from('<H', self.data, self.off)
        self.off += 2
        self.mem += 2
        return v

    def read_u32(self) -> int:
        (v,) = struct.unpack_from('<I', self.data, self.off)
        self.off += 4
        self.mem += 4
        return v

    def read_i32(self) -> int:
        (v,) = struct.unpack_from('<i', self.data, self.off)
        self.off += 4
        self.mem += 4
        return v

    def read_i64(self) -> int:
        (v,) = struct.unpack_from('<q', self.data, self.off)
        self.off += 8
        self.mem += 8
        return v

    def read_f32(self) -> float:
        (v,) = struct.unpack_from('<f', self.data, self.off)
        self.off += 4
        self.mem += 4
        return v

    def read_ptr(self) -> int:
        (v,) = struct.unpack_from('<i', self.data, self.off)
        self.off += 4
        self.mem += 8
        return v

    def read_name(self) -> tuple[int, int]:
        ni, nn = struct.unpack_from('<ii', self.data, self.off)
        self.off += 8
        self.mem += self.NAME_MEM_SIZE
        return (ni, nn)

    def read_cstring(self) -> str:
        end = self.data.index(0, self.off)
        raw = self.data[self.off:end]
        n = end - self.off + 1
        self.off += n
        self.mem += n
        return raw.decode('latin1')

    def read_ucstring(self) -> str:
        pos = self.off
        while pos + 1 < len(self.data):
            if self.data[pos] == 0 and self.data[pos + 1] == 0:
                raw = self.data[self.off:pos]
                n = pos - self.off + 2
                self.off += n
                self.mem += n
                return raw.decode('utf-16-le')
            pos += 2
        raise ValueError('Unterminated UTF-16LE string in Kismet bytecode')

    def read_code_offset(self, op: int) -> int:
        pos = self.off
        v = self.read_u32()
        self.jump_fields.append((pos, v, op))
        return v

    def read_params(self) -> None:
        while True:
            if self.read_expr() == 0x16:  # EX_EndFunctionParms
                break

    def read_expr(self) -> int:
        self.expr_mem_starts.add(self.mem)
        expr_ds, expr_ms = self.off, self.mem
        op = self.read_u8()

        if op in (0x00, 0x01, 0x02, 0x48):
            # EX_LocalVariable, EX_InstanceVariable, EX_DefaultVariable, EX_LocalOutVariable
            self.read_ptr()
        elif op == 0x04:  # EX_Return
            self.read_expr()
        elif op == 0x06:  # EX_Jump
            self.read_code_offset(op)
        elif op == 0x07:  # EX_JumpIfNot
            self.read_code_offset(op)
            self.read_expr()
        elif op == 0x09:  # EX_Assert
            self.read_u16()
            self.read_u8()
            self.read_expr()
        elif op in (0x0B, 0x16, 0x17, 0x25, 0x26, 0x27, 0x28, 0x2A, 0x30, 0x32, 0x4A, 0x4D, 0x50, 0x53, 0x57, 0x5A, 0x62):
            pass
        elif op == 0x0F:  # EX_Let
            self.read_ptr()
            self.read_expr()
            self.read_expr()
        elif op in (0x12, 0x19, 0x1A):
            # EX_ClassContext, EX_Context, EX_Context_FailSilent
            self.read_expr()
            pos = self.off
            skip_val = self.read_u32()
            self.read_ptr()
            ctx_ms = self.mem
            self.read_expr()
            self.rel_skip_fields.append((pos, skip_val, ctx_ms, self.mem))
        elif op in (0x13, 0x2E, 0x42, 0x65):
            self.read_ptr()
            self.read_expr()
        elif op in (0x14, 0x52, 0x54, 0x55, 0x58, 0x5C, 0x5F, 0x60, 0x63, 0x6B):
            self.read_expr()
            self.read_expr()
        elif op == 0x18:  # EX_Skip
            self.read_code_offset(op)
            self.read_expr()
        elif op in (0x1B, 0x45):  # EX_VirtualFunction, EX_LocalVirtualFunction
            ni, _ = self.read_name()
            fname = self.names[ni] if 0 <= ni < len(self.names) else str(ni)
            self.call_stack.append(fname)
            try:
                self.read_params()
            finally:
                self.call_stack.pop()
        elif op in (0x1C, 0x46, 0x68):  # EX_FinalFunction, EX_LocalFinalFunction, EX_CallMath
            ptr = self.read_ptr()
            self.call_stack.append(self.resolve_ptr(ptr))
            try:
                if op == 0x46 and ptr > 0:
                    # Capture first integer parameter for ExecuteUbergraph_* entry point relocation
                    arg_ds, arg_ms = self.off, self.mem
                    first_op = self.data[self.off]
                    if first_op == 0x1D:  # EX_IntConst
                        val = struct.unpack_from('<i', self.data, self.off + 1)[0]
                        self.read_expr()
                        self.local_int_calls.append(
                            LocalCallArgRef(ptr - 1, arg_ds, self.off, arg_ms, self.mem, first_op, val)
                        )
                        self.read_params()
                    elif first_op == 0x2C:  # EX_IntConstByte
                        val = self.data[self.off + 1]
                        self.read_expr()
                        self.local_int_calls.append(
                            LocalCallArgRef(ptr - 1, arg_ds, self.off, arg_ms, self.mem, first_op, val)
                        )
                        self.read_params()
                    elif first_op in (0x25, 0x26):  # EX_IntZero, EX_IntOne
                        val = 0 if first_op == 0x25 else 1
                        self.read_expr()
                        self.local_int_calls.append(
                            LocalCallArgRef(ptr - 1, arg_ds, self.off, arg_ms, self.mem, first_op, val)
                        )
                        self.read_params()
                    else:
                        self.read_params()
                else:
                    self.read_params()
            finally:
                self.call_stack.pop()
        elif op == 0x1D:  # EX_IntConst
            self.read_i32()
        elif op == 0x1E:  # EX_FloatConst
            self.read_f32()
        elif op == 0x1F:  # EX_StringConst
            s = self.read_cstring()
            if self.in_text_const == 0:
                ctx = ' > '.join(self.call_stack) if self.call_stack else 'TOP'
                self.standalone_strings.append(StringConstRef(expr_ds, self.off, expr_ms, self.mem, s, False, ctx))
        elif op == 0x20:  # EX_ObjectConst
            self.read_ptr()
        elif op == 0x21:  # EX_NameConst
            self.read_name()
        elif op in (0x22, 0x23):  # EX_RotationConst, EX_VectorConst
            self.read_f32(); self.read_f32(); self.read_f32()
        elif op in (0x24, 0x2C):  # EX_ByteConst, EX_IntConstByte
            self.read_u8()
        elif op == 0x29:  # EX_TextConst
            self.in_text_const += 1
            try:
                t = self.read_u8()
                if t == 0:
                    pass
                elif t == 1:
                    self.read_expr(); self.read_expr(); self.read_expr()
                elif t in (2, 3):
                    self.read_expr()
                elif t == 4:
                    self.read_ptr(); self.read_expr(); self.read_expr()
                else:
                    raise ValueError(f'Unknown TextLiteralType {t}')
            finally:
                self.in_text_const -= 1
        elif op == 0x2B:  # EX_TransformConst
            for _ in range(10):
                self.read_f32()
        elif op in (0x2D, 0x49, 0x4E, 0x4F, 0x51, 0x56, 0x66):
            self.read_expr()
        elif op == 0x2F:  # EX_StructConst
            self.read_ptr()
            self.read_i32()
            while self.read_expr() != 0x30:
                pass
        elif op == 0x31:  # EX_SetArray
            self.read_expr()
            while self.read_expr() != 0x32:
                pass
        elif op in (0x33, 0x4C, 0x5B):  # EX_SkipOffsetConst, EX_PushExecutionFlow
            self.read_code_offset(op)
        elif op == 0x34:  # EX_UnicodeStringConst
            s = self.read_ucstring()
            if self.in_text_const == 0:
                ctx = ' > '.join(self.call_stack) if self.call_stack else 'TOP'
                self.standalone_strings.append(StringConstRef(expr_ds, self.off, expr_ms, self.mem, s, True, ctx))
        elif op in (0x35, 0x36):  # EX_Int64Const, EX_UInt64Const
            self.read_i64()
        elif op == 0x38:  # EX_PrimitiveCast
            self.read_u8()
            self.read_expr()
        elif op == 0x39:  # EX_SetSet
            self.read_expr()
            self.read_i32()
            while self.read_expr() != 0x3A:
                pass
        elif op == 0x3A:
            pass
        elif op == 0x3B:  # EX_SetMap
            self.read_expr()
            self.read_i32()
            while self.read_expr() != 0x3C:
                self.read_expr()
        elif op == 0x3C:
            pass
        elif op == 0x3D:  # EX_SetConst
            self.read_ptr()
            self.read_i32()
            while self.read_expr() != 0x3E:
                pass
        elif op == 0x3E:
            pass
        elif op == 0x3F:  # EX_MapConst
            self.read_ptr()
            self.read_ptr()
            self.read_i32()
            while self.read_expr() != 0x40:
                self.read_expr()
        elif op == 0x40:
            pass
        elif op == 0x4B:  # EX_InstanceDelegate
            self.read_name()
        elif op == 0x59:  # EX_ArrayConst
            self.read_ptr()
            self.read_i32()
            while self.read_expr() != 0x5A:
                pass
        elif op in (0x5E, 0x61):  # EX_BindDelegate
            self.read_name()
            self.read_expr()
            self.read_expr()
        elif op == 0x64:  # EX_LetValueOnPersistentFrame
            self.read_ptr()
            self.read_expr()
        elif op == 0x67:  # EX_CallMulticastDelegate
            self.read_ptr()
            self.read_params()
        elif op == 0x69:  # EX_SwitchValue
            num_cases = self.read_u16()
            self.read_code_offset(op)
            self.read_expr()
            for _ in range(num_cases):
                self.read_expr()
                self.read_code_offset(op)
                self.read_expr()
            self.read_expr()
        elif op == 0x6A:  # EX_InstrumentationEvent
            t = self.read_u8()
            if t == 4:
                self.read_name()
        else:
            raise ValueError(f'Unknown UE 4.22 Kismet opcode 0x{op:02X} at disk={expr_ds} mem={expr_ms}')
        return op

    def parse_all(self) -> None:
        while self.off < len(self.data):
            self.stmt_mem_starts.add(self.mem)
            if self.read_expr() == 0x53:  # EX_EndOfScript
                break


def encode_kismet_string_expr(text: str) -> bytes:
    """Encode a Kismet string literal as EX_StringConst (0x1F) if ASCII, else EX_UnicodeStringConst (0x34)."""
    try:
        raw = text.encode('ascii')
        return b'\x1f' + raw + b'\x00'
    except UnicodeEncodeError:
        raw = text.encode('utf-16-le')
        return b'\x34' + raw + b'\x00\x00'


def rewrite_kismet_script(
    script: bytes,
    expected_mem_size: int,
    replacements_by_mem: dict[int, tuple[str, str]],
) -> tuple[bytes, int, int, Callable[[int], int]]:
    """Rewrite targeted EX_StringConst expressions in a single UFunction bytecode block.

    replacements_by_mem maps mem_start -> (expected_source_text, replacement_text).
    Returns (new_script, new_mem_size, new_disk_size, map_mem_fn).
    """
    kp = KismetParser(script)
    kp.parse_all()
    if kp.off != len(script) or kp.mem != expected_mem_size:
        raise ValueError(
            f'Pre-rewrite Kismet parse mismatch: disk={kp.off}/{len(script)}, mem={kp.mem}/{expected_mem_size}'
        )
    for _pos, old_skip, c_start, c_end in kp.rel_skip_fields:
        if old_skip != c_end - c_start:
            raise ValueError(f'Pre-rewrite EX_Context skip mismatch: {old_skip} != {c_end - c_start}')

    if not replacements_by_mem:
        return script, expected_mem_size, len(script), (lambda m: m)

    # Locate and verify all requested replacements
    by_mem_ref = {ref.mem_start: ref for ref in kp.standalone_strings}
    edits: list[tuple[StringConstRef, bytes, int]] = []  # (ref, new_bytes, mem_delta)
    for mem_pos, (expected_src, new_text) in sorted(replacements_by_mem.items()):
        ref = by_mem_ref.get(mem_pos)
        if ref is None:
            raise ValueError(f'EX_StringConst not found at mem_offset={mem_pos}')
        if ref.text != expected_src:
            raise ValueError(
                f'EX_StringConst source mismatch at mem={mem_pos}: expected {expected_src!r}, got {ref.text!r}'
            )
        new_expr = encode_kismet_string_expr(new_text)
        old_len = ref.disk_end - ref.disk_start
        mem_delta = len(new_expr) - old_len  # For both 0x1F and 0x34, disk size == mem size
        edits.append((ref, new_expr, mem_delta))

    # Build cumulative delta map for VM memory offsets
    # Any offset <= ref.mem_start is unaffected by ref; any offset >= ref.mem_end shifts by mem_delta.
    mem_deltas = [(ref.mem_end, delta) for ref, _nb, delta in edits]
    disk_deltas = [(ref.disk_end, delta) for ref, _nb, delta in edits]

    def map_mem(old_m: int) -> int:
        shift = 0
        for end_m, d in mem_deltas:
            if old_m >= end_m:
                shift += d
        return old_m + shift

    def map_disk(old_d: int) -> int:
        shift = 0
        for end_d, d in disk_deltas:
            if old_d >= end_d:
                shift += d
        return old_d + shift

    # Assemble new script bytes
    out = bytearray()
    cursor = 0
    for ref, new_expr, _delta in edits:
        out.extend(script[cursor:ref.disk_start])
        out.extend(new_expr)
        cursor = ref.disk_end
    out.extend(script[cursor:])

    # Patch all absolute VM jump targets
    for disk_pos, old_target, op in kp.jump_fields:
        new_disk_pos = map_disk(disk_pos)
        new_target = map_mem(old_target)
        struct.pack_into('<I', out, new_disk_pos, new_target)

    # Patch all relative EX_Context SkipOffsetForNull fields
    for disk_pos, _old_skip, c_start, c_end in kp.rel_skip_fields:
        new_disk_pos = map_disk(disk_pos)
        new_skip = map_mem(c_end) - map_mem(c_start)
        struct.pack_into('<I', out, new_disk_pos, new_skip)

    new_script = bytes(out)
    new_mem_size = map_mem(expected_mem_size)
    new_disk_size = len(new_script)

    # Post-rewrite strict verification
    verify = KismetParser(new_script)
    verify.parse_all()
    if verify.off != new_disk_size or verify.mem != new_mem_size:
        raise ValueError(
            f'Post-rewrite Kismet verify failed: disk={verify.off}/{new_disk_size}, mem={verify.mem}/{new_mem_size}'
        )
    for _pos, skip_v, c_start, c_end in verify.rel_skip_fields:
        if skip_v != c_end - c_start:
            raise ValueError(f'Post-rewrite EX_Context skip verify failed: {skip_v} != {c_end - c_start}')
    for _pos, tgt, op in verify.jump_fields:
        if tgt not in verify.expr_mem_starts and tgt != new_mem_size:
            raise ValueError(f'Post-rewrite jump target {tgt} (op=0x{op:02X}) not on expression boundary')

    return new_script, new_mem_size, new_disk_size, map_mem


def rewrite_stub_entry_points(
    script: bytes,
    expected_mem_size: int,
    exports: list[dict],
    ubergraph_mappers: dict[int, Callable[[int], int]],
) -> tuple[bytes, int, int, bool]:
    """Relocate ExecuteUbergraph_* integer EntryPoint arguments in a sibling stub UFunction."""
    kp = KismetParser(script, exports=exports)
    kp.parse_all()
    if kp.off != len(script) or kp.mem != expected_mem_size:
        raise ValueError('Stub pre-rewrite Kismet parse mismatch')

    calls_to_patch = []
    for call in kp.local_int_calls:
        mapper = ubergraph_mappers.get(call.callee_export_index)
        if mapper is None:
            continue
        new_val = mapper(call.int_value)
        if new_val != call.int_value:
            calls_to_patch.append((call, new_val))

    if not calls_to_patch:
        return script, expected_mem_size, len(script), False

    # Build replacement chunks for each changed call argument
    edits: list[tuple[LocalCallArgRef, bytes, int]] = []
    for call, new_val in calls_to_patch:
        if call.arg_opcode == 0x1D:
            new_arg = b'\x1d' + struct.pack('<i', new_val)
        elif call.arg_opcode == 0x2C and 0 <= new_val <= 255:
            new_arg = bytes([0x2C, new_val])
        else:
            # Promote EX_IntZero / EX_IntOne / EX_IntConstByte(>255) to EX_IntConst (0x1D)
            new_arg = b'\x1d' + struct.pack('<i', new_val)
        delta = len(new_arg) - (call.arg_disk_end - call.arg_disk_start)
        edits.append((call, new_arg, delta))

    mem_deltas = [(c.arg_mem_end, d) for c, _na, d in edits]
    disk_deltas = [(c.arg_disk_end, d) for c, _na, d in edits]

    def map_mem(old_m: int) -> int:
        return old_m + sum(d for end_m, d in mem_deltas if old_m >= end_m)

    def map_disk(old_d: int) -> int:
        return old_d + sum(d for end_d, d in disk_deltas if old_d >= end_d)

    out = bytearray()
    cursor = 0
    for call, new_arg, _d in edits:
        out.extend(script[cursor:call.arg_disk_start])
        out.extend(new_arg)
        cursor = call.arg_disk_end
    out.extend(script[cursor:])

    for disk_pos, old_target, _op in kp.jump_fields:
        struct.pack_into('<I', out, map_disk(disk_pos), map_mem(old_target))
    for disk_pos, _old_skip, c_start, c_end in kp.rel_skip_fields:
        struct.pack_into('<I', out, map_disk(disk_pos), map_mem(c_end) - map_mem(c_start))

    new_script = bytes(out)
    new_mem_size = map_mem(expected_mem_size)
    new_disk_size = len(new_script)

    verify = KismetParser(new_script, exports=exports)
    verify.parse_all()
    if verify.off != new_disk_size or verify.mem != new_mem_size:
        raise ValueError('Stub post-rewrite Kismet verify failed')
    return new_script, new_mem_size, new_disk_size, True


def patch_uasset_package(
    uasset_bytes: bytes,
    uexp_bytes: bytes,
    func_replacements: dict[str, dict[int, tuple[str, str]]] | None = None,
    strprop_replacements: list[dict] | None = None,
) -> tuple[bytes, bytes]:
    """Patch Kismet EX_StringConst and/or StrProperty entries in a cooked UE 4.22 package.

    func_replacements: {func_name: {mem_offset: (expected_source, new_text)}}
    strprop_replacements: [{'uexp_offset': int, 'prop_name': str, 'source': str, 'target': str}]
    Returns (new_uasset_bytes, new_uexp_bytes). If no replacements are given, returns exact inputs.
    """
    func_replacements = func_replacements or {}
    strprop_replacements = strprop_replacements or []
    if not func_replacements and not strprop_replacements:
        return uasset_bytes, uexp_bytes

    summary = parse_uasset_summary(uasset_bytes, uexp_len=len(uexp_bytes))
    th = summary.total_header_size
    names = summary.names
    exports = summary.exports

    # Extract per-export blobs (we preserve exact layout and trailing 4-byte PACKAGE_FILE_TAG)
    blobs: list[bytes] = []
    for e in exports:
        rel = e['serial_offset'] - th
        blobs.append(uexp_bytes[rel:rel + e['serial_size']])

    # Pass 1: Rewrite UFunction exports that have EX_StringConst replacements
    ubergraph_mappers: dict[int, Callable[[int], int]] = {}
    matched_funcs: set[str] = set()
    for idx, e in enumerate(exports):
        if e['class_name'] != 'Function':
            continue
        fmap = func_replacements.get(e['name'])
        if not fmap:
            continue
        matched_funcs.add(e['name'])
        blob = blobs[idx]
        lay = parse_ufunction_layout(blob, names)
        script = blob[lay.script_offset:lay.footer_offset]
        new_script, new_ms, new_ds, mapper = rewrite_kismet_script(script, lay.mem_size, fmap)
        new_blob = (
            blob[:lay.script_header_offset]
            + struct.pack('<ii', new_ms, new_ds)
            + new_script
            + blob[lay.footer_offset:]
        )
        blobs[idx] = new_blob
        ubergraph_mappers[idx] = mapper

    missing_funcs = set(func_replacements.keys()) - matched_funcs
    if missing_funcs:
        raise ValueError(f'Functions not found in package: {sorted(missing_funcs)}')

    # Pass 2: Relocate sibling UFunction stubs calling any modified UFunction
    if ubergraph_mappers:
        for idx, e in enumerate(exports):
            if e['class_name'] != 'Function' or idx in ubergraph_mappers:
                continue
            blob = blobs[idx]
            lay = parse_ufunction_layout(blob, names)
            if lay.disk_size == 0:
                continue
            script = blob[lay.script_offset:lay.footer_offset]
            new_script, new_ms, new_ds, changed = rewrite_stub_entry_points(
                script, lay.mem_size, exports, ubergraph_mappers
            )
            if changed:
                blobs[idx] = (
                    blob[:lay.script_header_offset]
                    + struct.pack('<ii', new_ms, new_ds)
                    + new_script
                    + blob[lay.footer_offset:]
                )

    # Pass 3: Rewrite StrProperty entries inside their owning export
    if strprop_replacements:
        strprop_idx = names.index('StrProperty')
        # Group by owning export (and sort descending by offset inside each export)
        by_exp: dict[int, list[tuple[int, dict]]] = {}
        for item in strprop_replacements:
            uoff = item['uexp_offset']
            owner_idx = None
            for idx, e in enumerate(exports):
                rel = e['serial_offset'] - th
                if rel <= uoff < rel + e['serial_size']:
                    owner_idx = idx
                    local_off = uoff - rel
                    break
            if owner_idx is None:
                raise ValueError(f'StrProperty at uexp offset 0x{uoff:x} does not fall in any export')
            by_exp.setdefault(owner_idx, []).append((local_off, item))

        for owner_idx, items in by_exp.items():
            blob = bytearray(blobs[owner_idx])
            for local_off, item in sorted(items, key=lambda pair: pair[0], reverse=True):
                prop_idx = names.index(item['prop_name'])
                ni, nn, ti, tn, psize, arr_idx = struct.unpack_from('<iiiiii', blob, local_off)
                if ni != prop_idx or nn != 0 or ti != strprop_idx or tn != 0:
                    raise ValueError(f'StrProperty tag mismatch at export {owner_idx} +0x{local_off:x}')
                has_guid = blob[local_off + 24]
                val_off = local_off + 25 + (16 if has_guid else 0)
                cur_val, end_off = read_fstring(blob, val_off)
                if end_off - val_off != psize:
                    raise ValueError(f'StrProperty size mismatch at export {owner_idx} +0x{local_off:x}')
                if cur_val != item['source']:
                    raise ValueError(
                        f'StrProperty source mismatch: expected {item["source"]!r}, got {cur_val!r}'
                    )
                encoded = encode_fstring(item['target'])
                struct.pack_into('<i', blob, local_off + 16, len(encoded))
                blob[val_off:end_off] = encoded
            blobs[owner_idx] = bytes(blob)

    # Reassemble .uexp in exact original export order, preserving any inter-export gaps (if any) and 4B tail tag
    out_uexp = bytearray()
    out_uasset = bytearray(uasset_bytes)
    order = sorted(range(len(exports)), key=lambda i: exports[i]['serial_offset'])
    prev_end = 0
    for idx in order:
        e = exports[idx]
        orig_rel = e['serial_offset'] - th
        if orig_rel > prev_end:
            out_uexp.extend(uexp_bytes[prev_end:orig_rel])
        new_rel = len(out_uexp)
        new_blob = blobs[idx]
        out_uexp.extend(new_blob)
        prev_end = orig_rel + e['serial_size']
        # Update FObjectExport SerialSize (offset +28) and SerialOffset (offset +36)
        struct.pack_into('<qq', out_uasset, e['export_table_offset'] + 28, len(new_blob), th + new_rel)

    # Copy trailing bytes (including 4-byte PACKAGE_FILE_TAG 0x9E2A83C1)
    out_uexp.extend(uexp_bytes[prev_end:])
    new_uexp = bytes(out_uexp)
    if struct.unpack_from('<I', new_uexp, len(new_uexp) - 4)[0] != PACKAGE_FILE_TAG:
        raise ValueError('Reassembled .uexp missing trailing PACKAGE_FILE_TAG')

    # Update BulkDataStartOffset in FPackageFileSummary
    struct.pack_into('<q', out_uasset, summary.bulk_data_start_offset_pos, th + len(new_uexp) - 4)
    return bytes(out_uasset), new_uexp


def parse_blueprint_entry_binding(entry: dict) -> dict:
    """Parse binary binding metadata from a blueprint_strings.json catalog entry."""
    eid = entry['id']
    resource = entry['resource']
    if eid.startswith('kismet:'):
        # kismet:<rel_pkg>:<func_name>@<mem_offset>
        rest = eid[len('kismet:'):]
        pkg_and_func, mem_str = rest.rsplit('@', 1)
        _rel_pkg, func_name = pkg_and_func.rsplit(':', 1)
        return {
            'kind': 'kismet_string',
            'pak_path': resource,
            'function_name': func_name,
            'mem_offset': int(mem_str, 10),
        }
    if eid.startswith('umap_strprop:'):
        # umap_strprop:<rel_pkg>:<prop_name>@0x<uexp_offset>
        rest = eid[len('umap_strprop:'):]
        pkg_and_prop, off_str = rest.rsplit('@', 1)
        _rel_pkg, prop_name = pkg_and_prop.rsplit(':', 1)
        return {
            'kind': 'umap_strprop',
            'pak_path': resource,
            'prop_name': prop_name,
            'uexp_offset': int(off_str, 16),
        }
    raise ValueError(f'Unsupported blueprint catalog entry id prefix: {eid}')


def validate_blueprint_catalog(catalog: dict, *, release: bool = True) -> list[str]:
    """Validate blueprint_strings.json schema, hashes, bracket pairing, and Chinese sentence endings."""
    import hashlib
    from locale_policies import zh_sentence_endings

    errors: list[str] = []
    if catalog.get('schema_version') != 1:
        errors.append('schema_version must be 1')
    if not isinstance(catalog.get('locale'), str) or not catalog['locale']:
        errors.append('locale must be a nonempty string')
    if not isinstance(catalog.get('source_revision'), str) or not catalog['source_revision']:
        errors.append('source_revision must be a nonempty string')
    strings = catalog.get('strings')
    if not isinstance(strings, list) or not strings:
        errors.append('strings must be a nonempty array')
        return errors

    seen_ids: set[str] = set()
    for item in strings:
        eid = item.get('id', '')
        if not eid or eid in seen_ids:
            errors.append(f'duplicate or empty id: {eid!r}')
            continue
        seen_ids.add(eid)
        try:
            parse_blueprint_entry_binding(item)
        except (KeyError, ValueError) as exc:
            errors.append(f'{eid}: invalid binding: {exc}')
        src = item.get('source', '')
        tgt = item.get('target', '')
        expected_sha = hashlib.sha256(src.encode('utf-8')).hexdigest()
        if item.get('source_sha256') != expected_sha:
            errors.append(f'{eid}: source_sha256 mismatch')
        if release:
            if item.get('disposition') != 'translated':
                errors.append(f'{eid}: expected disposition=translated in release mode')
            if item.get('review') not in ('reviewed', 'in_game_verified'):
                errors.append(f'{eid}: unreviewed entry in release mode')
            if item.get('review_source_sha256') != expected_sha:
                errors.append(f'{eid}: review_source_sha256 does not match source_sha256')
            if not tgt:
                errors.append(f'{eid}: empty target')
        # Preserve exact ASCII bracket/parenthesis counts for runtime Concat_StrStr fragments
        for ch in ('[', ']', '(', ')'):
            if src.count(ch) != tgt.count(ch):
                errors.append(f'{eid}: bracket count mismatch for {ch!r}: src={src.count(ch)} tgt={tgt.count(ch)}')
        # Enforce Chinese sentence-ending rule (no trailing full stop in comma-free non-story text)
        for pos in zh_sentence_endings.full_stop_positions(tgt):
            errors.append(f'{eid}: zh_sentence_ending violation at char {pos + 1}')
    return errors


def build_patched_blueprint_packages(
    pak_path,
    blueprint_catalog: dict,
    *,
    include_umap: bool = False,
) -> tuple[dict[str, bytes], dict[str, int]]:
    """Read target .uasset/.umap + .uexp from original Pak, patch them, and return {pak_rel: bytes}."""
    from pathlib import Path
    import inspect_game

    by_pkg_funcs: dict[str, dict[str, dict[int, tuple[str, str]]]] = {}
    by_pkg_strprops: dict[str, list[dict]] = {}
    stats = {'kismet_strings': 0, 'umap_strprops': 0, 'patched_packages': 0}

    for entry in blueprint_catalog['strings']:
        if entry.get('disposition') != 'translated':
            continue
        binding = parse_blueprint_entry_binding(entry)
        pkg_path = binding['pak_path']
        if binding['kind'] == 'kismet_string':
            by_pkg_funcs.setdefault(pkg_path, {}).setdefault(binding['function_name'], {})[
                binding['mem_offset']
            ] = (entry['source'], entry['target'])
            stats['kismet_strings'] += 1
        elif binding['kind'] == 'umap_strprop':
            if not include_umap:
                continue
            by_pkg_strprops.setdefault(pkg_path, []).append({
                'uexp_offset': binding['uexp_offset'],
                'prop_name': binding['prop_name'],
                'source': entry['source'],
                'target': entry['target'],
            })
            stats['umap_strprops'] += 1

    target_pkgs = sorted(set(by_pkg_funcs.keys()) | set(by_pkg_strprops.keys()))
    patched_files: dict[str, bytes] = {}
    pak_size = Path(pak_path).stat().st_size
    with open(pak_path, 'rb') as fp:
        footer = inspect_game.parse_pak_footer(fp, pak_size)
        fp.seek(footer['index_offset'])
        _, pak_entries = inspect_game.parse_pak_index(fp.read(footer['index_size']), pak_size)
        for pkg_path in target_pkgs:
            base = pkg_path[:-7] if pkg_path.endswith('.uasset') else pkg_path[:-5]
            uexp_path = base + '.uexp'
            if pkg_path not in pak_entries or uexp_path not in pak_entries:
                raise ValueError(f'Missing package pair in Pak: {pkg_path}')
            ua = inspect_game.read_pak_entry_bytes(fp, pak_entries[pkg_path])
            uexp = inspect_game.read_pak_entry_bytes(fp, pak_entries[uexp_path])
            new_ua, new_uexp = patch_uasset_package(
                ua,
                uexp,
                func_replacements=by_pkg_funcs.get(pkg_path),
                strprop_replacements=by_pkg_strprops.get(pkg_path),
            )
            # Post-patch G2 summary readback check
            parse_uasset_summary(new_ua, uexp_len=len(new_uexp))
            patched_files[pkg_path] = new_ua
            patched_files[uexp_path] = new_uexp
            stats['patched_packages'] += 1

    return patched_files, stats


def main(argv=None) -> int:
    import argparse
    import json
    import sys
    from pathlib import Path

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--validate', type=Path, help='validate a blueprint_strings.json catalog')
    parser.add_argument('--allow-draft', action='store_true')
    args = parser.parse_args(argv)
    if args.validate:
        data = json.loads(args.validate.read_text(encoding='utf-8'))
        errs = validate_blueprint_catalog(data, release=not args.allow_draft)
        if errs:
            for err in errs[:20]:
                print(f'ERROR: {err}', file=sys.stderr)
            print(f'FAIL: {len(errs)} blueprint catalog error(s)', file=sys.stderr)
            return 1
        print(f"PASS: {len(data['strings'])} blueprint/map entries; locale={data['locale']}")
        return 0
    parser.print_help()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
