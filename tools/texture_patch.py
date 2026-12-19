#!/usr/bin/env python3
"""UE 4.22 inline PF_DXT5 Texture2D encoder, dirty-box block patcher, and compass inpainting."""

from __future__ import annotations

from pathlib import Path
import struct

import inspect_game
import kismet


def _rgb565_encode(r: int, g: int, b: int) -> int:
    return ((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3)


def _rgb565_decode(c: int) -> tuple[int, int, int]:
    r = ((c >> 11) & 31) * 255 // 31
    g = ((c >> 5) & 63) * 255 // 63
    b = (c & 31) * 255 // 31
    return r, g, b


def encode_dxt5_block(pixels: list[tuple[int, int, int, int]]) -> bytes:
    """Encode a 4x4 RGBA block (16 tuples) into a 16-byte DXT5 (BC3) block."""
    # Fast path for completely transparent blocks
    a_min = 255
    a_max = 0
    for _r, _g, _b, a in pixels:
        if a < a_min:
            a_min = a
        if a > a_max:
            a_max = a
    if a_max == 0:
        return b'\x00' * 16

    # 1. Alpha block (8 bytes): 8-level interpolation when a0 > a1
    a0, a1 = a_max, a_min
    if a0 == a1:
        alpha_bits = 0
    else:
        apal = [
            a0,
            a1,
            (6 * a0 + a1) // 7,
            (5 * a0 + 2 * a1) // 7,
            (4 * a0 + 3 * a1) // 7,
            (3 * a0 + 4 * a1) // 7,
            (2 * a0 + 5 * a1) // 7,
            (a0 + 6 * a1) // 7,
        ]
        alpha_bits = 0
        for i, (_r, _g, _b, a) in enumerate(pixels):
            best_idx = 0
            best_err = abs(a - apal[0])
            for j in range(1, 8):
                err = abs(a - apal[j])
                if err < best_err:
                    best_err = err
                    best_idx = j
            alpha_bits |= best_idx << (3 * i)
    alpha_bytes = bytes((a0, a1)) + alpha_bits.to_bytes(6, 'little')

    # 2. Color block (8 bytes): bounding-box RGB565 endpoints (weighted to non-transparent pixels)
    r_min = g_min = b_min = 255
    r_max = g_max = b_max = 0
    for r, g, b, a in pixels:
        if a == 0:
            continue
        if r < r_min: r_min = r
        if r > r_max: r_max = r
        if g < g_min: g_min = g
        if g > g_max: g_max = g
        if b < b_min: b_min = b
        if b > b_max: b_max = b
    c0 = _rgb565_encode(r_max, g_max, b_max)
    c1 = _rgb565_encode(r_min, g_min, b_min)
    if c0 < c1:
        c0, c1 = c1, c0
    if c0 == c1:
        color_bits = 0
    else:
        r0, g0, b0 = _rgb565_decode(c0)
        r1, g1, b1 = _rgb565_decode(c1)
        cpal = (
            (r0, g0, b0),
            (r1, g1, b1),
            ((2 * r0 + r1) // 3, (2 * g0 + g1) // 3, (2 * b0 + b1) // 3),
            ((r0 + 2 * r1) // 3, (g0 + 2 * g1) // 3, (b0 + 2 * b1) // 3),
        )
        color_bits = 0
        for i, (r, g, b, a) in enumerate(pixels):
            if a == 0:
                continue
            best_idx = 0
            dr, dg, db = r - cpal[0][0], g - cpal[0][1], b - cpal[0][2]
            best_err = dr * dr + dg * dg + db * db
            for j in range(1, 4):
                dr, dg, db = r - cpal[j][0], g - cpal[j][1], b - cpal[j][2]
                err = dr * dr + dg * dg + db * db
                if err < best_err:
                    best_err = err
                    best_idx = j
            color_bits |= best_idx << (2 * i)
    return alpha_bytes + struct.pack('<HHI', c0, c1, color_bits)


def decode_dxt5_image(data: bytes, width: int, height: int) -> bytes:
    """Decode DXT5 (BC3) image bytes to tightly packed RGBA bytes."""
    out = bytearray(width * height * 4)
    bw = (width + 3) // 4
    bh = (height + 3) // 4
    off = 0
    for by in range(bh):
        for bx in range(bw):
            a0, a1 = data[off], data[off + 1]
            abits = int.from_bytes(data[off + 2:off + 8], 'little')
            if a0 > a1:
                apal = (a0, a1, (6*a0+a1)//7, (5*a0+2*a1)//7, (4*a0+3*a1)//7, (3*a0+4*a1)//7, (2*a0+5*a1)//7, (a0+6*a1)//7)
            else:
                apal = (a0, a1, (4*a0+a1)//5, (3*a0+2*a1)//5, (2*a0+3*a1)//5, (a0+4*a1)//5, 0, 255)
            c0, c1, cbits = struct.unpack_from('<HHI', data, off + 8)
            off += 16
            r0, g0, b0 = _rgb565_decode(c0)
            r1, g1, b1 = _rgb565_decode(c1)
            cpal = (
                (r0, g0, b0),
                (r1, g1, b1),
                ((2 * r0 + r1) // 3, (2 * g0 + g1) // 3, (2 * b0 + b1) // 3),
                ((r0 + 2 * r1) // 3, (g0 + 2 * g1) // 3, (b0 + 2 * b1) // 3),
            )
            for py in range(4):
                y = by * 4 + py
                if y >= height:
                    continue
                row_off = y * width * 4
                for px in range(4):
                    x = bx * 4 + px
                    if x >= width:
                        continue
                    i = py * 4 + px
                    r, g, b = cpal[(cbits >> (2 * i)) & 3]
                    a = apal[(abits >> (3 * i)) & 7]
                    p = row_off + x * 4
                    out[p] = r
                    out[p + 1] = g
                    out[p + 2] = b
                    out[p + 3] = a
    return bytes(out)


def encode_dxt5_image(rgba: bytes, width: int, height: int) -> bytes:
    """Encode a full RGBA image buffer to DXT5 (BC3)."""
    bw = (width + 3) // 4
    bh = (height + 3) // 4
    out = bytearray(bw * bh * 16)
    mv = memoryview(rgba)
    stride = width * 4
    dst = 0
    for by in range(bh):
        y0 = by * 4
        for bx in range(bw):
            x0 = bx * 4
            block = []
            for py in range(4):
                y = min(y0 + py, height - 1)
                row = y * stride
                for px in range(4):
                    x = min(x0 + px, width - 1)
                    p = row + x * 4
                    block.append((mv[p], mv[p + 1], mv[p + 2], mv[p + 3]))
            out[dst:dst + 16] = encode_dxt5_block(block)
            dst += 16
    return bytes(out)


def patch_dxt5_blocks_in_place(
    orig_dxt5: bytes,
    width: int,
    height: int,
    modified_rgba: bytes,
    dirty_boxes: list[tuple[int, int, int, int]],
) -> bytes:
    """Re-encode ONLY DXT5 4x4 blocks intersecting dirty_boxes, keeping all other blocks bit-identical."""
    bw = (width + 3) // 4
    bh = (height + 3) // 4
    if len(orig_dxt5) != bw * bh * 16:
        raise ValueError(f'Unexpected DXT5 buffer length: {len(orig_dxt5)} != {bw * bh * 16}')
    out = bytearray(orig_dxt5)
    mv = memoryview(modified_rgba)
    stride = width * 4
    touched: set[tuple[int, int]] = set()
    for x0, y0, x1, y1 in dirty_boxes:
        bx0 = max(0, x0 // 4)
        by0 = max(0, y0 // 4)
        bx1 = min(bw - 1, (x1 - 1) // 4)
        by1 = min(bh - 1, (y1 - 1) // 4)
        for by in range(by0, by1 + 1):
            for bx in range(bx0, bx1 + 1):
                touched.add((bx, by))

    for bx, by in sorted(touched):
        px0 = bx * 4
        py0 = by * 4
        block = []
        for py in range(4):
            y = min(py0 + py, height - 1)
            row = y * stride
            for px in range(4):
                x = min(px0 + px, width - 1)
                p = row + x * 4
                block.append((mv[p], mv[p + 1], mv[p + 2], mv[p + 3]))
        dst = (by * bw + bx) * 16
        out[dst:dst + 16] = encode_dxt5_block(block)
    return bytes(out)


def locate_inline_mip0_dxt5(uasset_bytes: bytes, uexp_bytes: bytes) -> dict:
    """Locate single-mip inline PF_DXT5 payload offset and dimensions inside a UE 4.22 .uexp."""
    summary = kismet.parse_uasset_summary(uasset_bytes, uexp_len=len(uexp_bytes))
    tex_exps = [e for e in summary.exports if e['class_name'] == 'Texture2D']
    if len(tex_exps) != 1:
        raise ValueError(f'Expected 1 Texture2D export, found {len(tex_exps)}')
    e = tex_exps[0]
    rel = e['serial_offset'] - summary.total_header_size
    blob = uexp_bytes[rel:rel + e['serial_size']]

    off = kismet.skip_uobject_props(blob, 0, summary.names)
    (has_guid,) = struct.unpack_from('<i', blob, off)
    off += 4 + (16 if has_guid else 0) + 4  # HasGuid + 2x FStripDataFlags
    (b_cooked,) = struct.unpack_from('<i', blob, off)
    off += 4
    if not b_cooked:
        raise ValueError('Texture2D is not cooked')
    off += 8 + 8  # PixelFormat FName + int64 SkipOffset
    sx, sy, _slices = struct.unpack_from('<iii', blob, off)
    off += 12
    pf_str, off = kismet.read_fstring(blob, off)
    if pf_str != 'PF_DXT5':
        raise ValueError(f'Expected PF_DXT5, got {pf_str}')
    _first_mip, mip_count = struct.unpack_from('<ii', blob, off)
    off += 8
    if mip_count != 1:
        raise ValueError(f'Expected single-mip Texture2D, got mip_count={mip_count}')
    off += 4  # bCooked
    bflags, _elem_cnt, size_on_disk, _off_in_file = struct.unpack_from('<iiiq', blob, off)
    off += 20
    if (bflags & 0x0040) == 0:
        raise ValueError(f'Mip 0 is not inline (flags=0x{bflags:x})')
    expected_size = ((sx + 3) // 4) * ((sy + 3) // 4) * 16
    if size_on_disk != expected_size:
        raise ValueError(f'Mip 0 byte size mismatch: {size_on_disk} != {expected_size}')
    return {
        'uexp_payload_offset': rel + off,
        'size': size_on_disk,
        'width': sx,
        'height': sy,
    }


def patch_texture2d_uexp_dxt5(uasset_bytes: bytes, uexp_bytes: bytes, new_dxt5: bytes) -> bytes:
    """Replace inline single-mip PF_DXT5 payload in-place inside .uexp (zero size change)."""
    loc = locate_inline_mip0_dxt5(uasset_bytes, uexp_bytes)
    if len(new_dxt5) != loc['size']:
        raise ValueError(f'DXT5 payload length mismatch: {len(new_dxt5)} != {loc["size"]}')
    off = loc['uexp_payload_offset']
    return uexp_bytes[:off] + new_dxt5 + uexp_bytes[off + loc['size']:]


def _inpaint_compass_map(rgba_bytes: bytes, width: int, height: int, letter_boxes: dict[str, tuple[int, int, int, int]],
                         font_path: Path, font_size: int, ink_alpha: int) -> bytes:
    """Erase N/E/S/W dark ink strokes inside letter_boxes and draw 北/东/南/西 preserving original parchment."""
    from PIL import Image, ImageDraw, ImageFilter, ImageFont

    img = Image.frombytes('RGBA', (width, height), rgba_bytes)
    for box in letter_boxes.values():
        x0, y0, x1, y1 = box
        w, h = x1 - x0, y1 - y0
        sub = img.crop(box)
        bg_est = sub.convert('L').filter(ImageFilter.BoxBlur(radius=9))
        sub_l = sub.convert('L')
        sub_px = sub.load()
        l_px = sub_l.load()
        bg_px = bg_est.load()
        mask = [[sub_px[x, y][3] > 180 and (bg_px[x, y] - l_px[x, y]) > 24 for x in range(w)] for y in range(h)]
        for _ in range(2):
            nxt = [row[:] for row in mask]
            for y in range(h):
                for x in range(w):
                    if mask[y][x]:
                        for dy in (-1, 0, 1):
                            for dx in (-1, 0, 1):
                                ny, nx = y + dy, x + dx
                                if 0 <= ny < h and 0 <= nx < w and sub_px[nx, ny][3] > 180:
                                    nxt[ny][nx] = True
            mask = nxt
        known = [[not mask[y][x] for x in range(w)] for y in range(h)]
        vals = [[list(sub_px[x, y]) for x in range(w)] for y in range(h)]
        for _ in range(24):
            updates = []
            for y in range(h):
                for x in range(w):
                    if not known[y][x]:
                        rs = gs = bs = cnt = 0
                        for dy in (-1, 0, 1):
                            for dx in (-1, 0, 1):
                                if dx == 0 and dy == 0:
                                    continue
                                ny, nx = y + dy, x + dx
                                if 0 <= ny < h and 0 <= nx < w and known[ny][nx]:
                                    r, g, b, _ = vals[ny][nx]
                                    rs += r; gs += g; bs += b; cnt += 1
                        if cnt:
                            updates.append((x, y, [rs // cnt, gs // cnt, bs // cnt, vals[y][x][3]]))
            if not updates:
                break
            for x, y, rgb in updates:
                vals[y][x] = rgb
                known[y][x] = True
        for _ in range(4):
            nxt_vals = [[v[:] for v in row] for row in vals]
            for y in range(1, h - 1):
                for x in range(1, w - 1):
                    if mask[y][x]:
                        rs = gs = bs = 0
                        for dy in (-1, 0, 1):
                            for dx in (-1, 0, 1):
                                r, g, b, _ = vals[y + dy][x + dx]
                                rs += r; gs += g; bs += b
                        nxt_vals[y][x][0] = rs // 9
                        nxt_vals[y][x][1] = gs // 9
                        nxt_vals[y][x][2] = bs // 9
            vals = nxt_vals
        out_px = img.load()
        for y in range(h):
            for x in range(w):
                if mask[y][x]:
                    r, g, b, a = vals[y][x]
                    out_px[x0 + x, y0 + y] = (r, g, b, a)

    cn_map = {'N': '北', 'E': '东', 'S': '南', 'W': '西'}
    font = ImageFont.truetype(str(font_path), font_size)
    overlay = Image.new('RGBA', (width, height), (0, 0, 0, 0))
    odraw = ImageDraw.Draw(overlay)
    for k, (x0, y0, x1, y1) in letter_boxes.items():
        odraw.text(((x0 + x1) / 2, (y0 + y1) / 2), cn_map[k], font=font, fill=(14, 14, 12, ink_alpha), anchor='mm')
    overlay = overlay.filter(ImageFilter.GaussianBlur(radius=0.35))
    return Image.alpha_composite(img, overlay).tobytes()


WMAP_BOXES = {
    'N': (88, 1188, 113, 1212),
    'S': (89, 1352, 112, 1378),
    'W': (8, 1272, 34, 1296),
    'E': (168, 1272, 189, 1296),
}

WMAP2_BOXES = {
    'N': (1178, 2102, 1222, 2144),
    'S': (1178, 2430, 1222, 2476),
    'W': (1006, 2268, 1054, 2310),
    'E': (1344, 2266, 1394, 2312),
}


def build_patched_textures_from_pak(
    pak_path: Path,
    logo_png_path: Path,
    compass_font_path: Path,
) -> tuple[dict[str, bytes], dict[str, int]]:
    """Build patched Texture2D .uasset/.uexp pairs for the title logo and 2 world-map compasses."""
    from PIL import Image

    patched: dict[str, bytes] = {}
    pak_size = Path(pak_path).stat().st_size
    with open(pak_path, 'rb') as fp:
        footer = inspect_game.parse_pak_footer(fp, pak_size)
        fp.seek(footer['index_offset'])
        _, entries = inspect_game.parse_pak_index(fp.read(footer['index_size']), pak_size)

        # 1. Main menu title logo (1280x720_Library_Logo)
        logo_pkg = 'Skog/Content/Objekter/Meny/1280x720_Library_Logo.uasset'
        logo_uexp_p = logo_pkg[:-7] + '.uexp'
        ua = inspect_game.read_pak_entry_bytes(fp, entries[logo_pkg])
        uexp = inspect_game.read_pak_entry_bytes(fp, entries[logo_uexp_p])
        loc = locate_inline_mip0_dxt5(ua, uexp)
        logo_img = Image.open(logo_png_path).convert('RGBA')
        if logo_img.size != (loc['width'], loc['height']):
            raise ValueError(f'Logo PNG size mismatch: {logo_img.size} != {(loc["width"], loc["height"])}')
        new_logo_dxt5 = encode_dxt5_image(logo_img.tobytes(), loc['width'], loc['height'])
        patched[logo_pkg] = ua
        patched[logo_uexp_p] = patch_texture2d_uexp_dxt5(ua, uexp, new_logo_dxt5)

        # 2. World map compasses (wmap & wmap2) with dirty-box DXT5 patching (99.8% original blocks untouched)
        for pkg, boxes, fsize in (
            ('Skog/Content/FirstPersonBP/Blueprints/Map/wmap.uasset', WMAP_BOXES, 24),
            ('Skog/Content/FirstPersonBP/Blueprints/Map/wmap2.uasset', WMAP2_BOXES, 40),
        ):
            uexp_p = pkg[:-7] + '.uexp'
            ua = inspect_game.read_pak_entry_bytes(fp, entries[pkg])
            uexp = inspect_game.read_pak_entry_bytes(fp, entries[uexp_p])
            loc = locate_inline_mip0_dxt5(ua, uexp)
            orig_dxt5 = uexp[loc['uexp_payload_offset']:loc['uexp_payload_offset'] + loc['size']]
            orig_rgba = decode_dxt5_image(orig_dxt5, loc['width'], loc['height'])
            mod_rgba = _inpaint_compass_map(orig_rgba, loc['width'], loc['height'], boxes, compass_font_path, fsize, 225)
            dirty = [(x0 - 4, y0 - 4, x1 + 4, y1 + 4) for (x0, y0, x1, y1) in boxes.values()]
            new_dxt5 = patch_dxt5_blocks_in_place(orig_dxt5, loc['width'], loc['height'], mod_rgba, dirty)
            patched[pkg] = ua
            patched[uexp_p] = patch_texture2d_uexp_dxt5(ua, uexp, new_dxt5)

    return patched, {'patched_textures': 3}
