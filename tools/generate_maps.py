#!/usr/bin/env python3
"""Offline topographic & architectural map generator for Northern Journey (UE 4.22).

Reads Skog-WindowsNoEditor.pak directly (read-only) and generates:
  - 1024x1024 PNG topographic/structural base maps for all 20 playable levels
  - maps_manifest.json with exact world-to-image coordinate bounds and static POIs

Outputs to trainer/maps/ by default (and is packaged by trainer/build_trainer.py).
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import struct
import sys
from typing import Any

import numpy as np
from PIL import Image, ImageDraw, ImageFilter

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "tools"))
import inspect_game as ig  # noqa: E402

DEFAULT_PAK = Path(
    r"C:\Program Files (x86)\Steam\steamapps\common\Northern journey\Skog\Content\Paks\Skog-WindowsNoEditor.pak"
)
DEFAULT_OUT = REPO_ROOT / "trainer" / "maps"

MAP_SIZE = 1024

# Official playable levels in progression order
LEVELS: list[tuple[str, str]] = [
    ("StartMap", "费达峡湾·启程"),
    ("StartMap1", "死水井"),
    ("Gronnskog", "林间小径 / 绿谷"),
    ("Gravhauger", "渡鸦沼泽"),
    ("Mellom1", "河丘"),
    ("UnderTjern", "水妖池塘 / 三叶虫墓穴"),
    ("Skog", "酸木林"),
    ("Fjordvegg", "坠碎崖"),
    ("Fjelldal", "绿隙谷 / 花岗裂谷"),
    ("Toppfjell", "闹鬼冰川"),
    ("Trollgrotte", "巨魔洞窟 上层"),
    ("Trollgrotte2", "巨魔洞窟 深处"),
    ("Drommeskog", "酸木林·梦境"),
    ("Ruin", "失温荒原 / 遗迹"),
    ("Mare", "梦魇沼泽"),
    ("Nidhogg", "暗喉洞"),
    ("Nidhugg2", "淹没地脉"),
    ("Prest", "死水井教堂"),
    ("Portal2", "太初深渊"),
    ("Slutten", "终章·归途"),
]

# Static POI classification rules (by Blueprint / Actor class name)
def classify_poi_class(cls: str) -> tuple[str, str] | None:
    if cls == "PlayerStart":
        return ("spawn", "起点")
    if cls == "LevelWarp_C":
        return ("portal", "关卡出口")
    if cls == "Health_Perm_C":
        return ("upgrade", "生命上限")
    if cls == "SkjoldMont_C":
        return ("upgrade", "护盾硬币")
    if cls == "HealthPortable_C":
        return ("flask", "应急药水")
    if cls == "TaubaneStart_C":
        return ("zipline", "滑索起点")
    if cls.endswith("_Pickup_C") and not any(
        k in cls for k in ("Pil_", "Ammo")
    ):
        pretty = cls.replace("_Pickup_C", "")
        return ("weapon", f"装备:{pretty}")
    return None


def parse_uexp_properties(buf: bytes, names: list[str], start: int, end: int) -> tuple[dict[str, Any], int]:
    """Parse UE 4.22 serialized UObject FPropertyTag list."""
    off = start
    props: dict[str, Any] = {}
    n_names = len(names)
    while off + 8 <= end:
        name_idx, _ = struct.unpack_from("<ii", buf, off)
        off += 8
        if not (0 <= name_idx < n_names):
            break
        pname = names[name_idx]
        if pname == "None":
            break
        if off + 8 > end:
            break
        type_idx, _ = struct.unpack_from("<ii", buf, off)
        off += 8
        if not (0 <= type_idx < n_names):
            break
        ptype = names[type_idx]
        if off + 8 > end:
            break
        size, _ = struct.unpack_from("<ii", buf, off)
        off += 8

        struct_type = None
        if ptype == "StructProperty":
            if off + 25 > end:
                break
            st_idx, _ = struct.unpack_from("<ii", buf, off)
            off += 8
            struct_type = names[st_idx] if 0 <= st_idx < n_names else "?"
            off += 16  # StructGuid
            has_guid = buf[off]
            off += 1
            if has_guid:
                off += 16
        elif ptype == "BoolProperty":
            if off + 2 > end:
                break
            bval = buf[off]
            off += 1
            has_guid = buf[off]
            off += 1
            if has_guid:
                off += 16
            props[pname] = bool(bval)
            continue
        elif ptype in ("ByteProperty", "EnumProperty", "ArrayProperty", "SetProperty"):
            if off + 9 > end:
                break
            off += 8
            has_guid = buf[off]
            off += 1
            if has_guid:
                off += 16
        elif ptype == "MapProperty":
            if off + 17 > end:
                break
            off += 16
            has_guid = buf[off]
            off += 1
            if has_guid:
                off += 16
        else:
            if off + 1 > end:
                break
            has_guid = buf[off]
            off += 1
            if has_guid:
                off += 16

        if size < 0 or off + size > end:
            break
        payload = buf[off : off + size]
        off += size

        if ptype == "IntProperty" and size == 4:
            props[pname] = struct.unpack_from("<i", payload, 0)[0]
        elif ptype == "FloatProperty" and size == 4:
            props[pname] = struct.unpack_from("<f", payload, 0)[0]
        elif ptype == "ObjectProperty" and size == 4:
            props[pname] = struct.unpack_from("<i", payload, 0)[0]
        elif ptype == "StructProperty":
            if struct_type in ("Vector", "Rotator") and size == 12:
                props[pname] = struct.unpack_from("<fff", payload, 0)
            elif struct_type == "Vector4" and size == 16:
                props[pname] = struct.unpack_from("<ffff", payload, 0)
            elif struct_type == "Box" and size == 25:
                props[pname] = struct.unpack_from("<ffffffB", payload, 0)
    return props, off


def extract_heightmap_texture(uexp: bytes, rel_off: int, size: int, names: list[str]) -> tuple[int, int, np.ndarray] | None:
    """Extract Mip0 PF_B8G8R8A8 heightmap from a Landscape Texture2D export."""
    _, end_off = parse_uexp_properties(uexp, names, rel_off, rel_off + size)
    tail = uexp[end_off : rel_off + size]
    marker = b"PF_B8G8R8A8\x00"
    pos = tail.find(marker)
    if pos < 16:
        return None
    # Layout before marker: SizeX(4), SizeY(4), NumSlices(4), FStringLen(4), "PF_B8G8R8A8\0"(12)
    size_x, size_y, _num_slices, _str_len = struct.unpack_from("<iiii", tail, pos - 16)
    if not (4 <= size_x <= 2048 and 4 <= size_y <= 2048):
        return None
    # After marker: FirstMip(4), NumMips(4), bCooked(4), BulkFlags(4), ElemCount(4), SizeOnDisk(4), OffsetInFile(8)
    mip_hdr = pos + len(marker)
    if mip_hdr + 32 > len(tail):
        return None
    _first_mip, _num_mips, _bcooked, _flags, elem_count, size_on_disk, _file_off = struct.unpack_from(
        "<iiiiiiq", tail, mip_hdr
    )
    expected = size_x * size_y * 4
    data_start = mip_hdr + 32
    if elem_count != expected or data_start + expected > len(tail):
        return None
    raw = np.frombuffer(tail, dtype=np.uint8, count=expected, offset=data_start).reshape((size_y, size_x, 4))
    # UE4 Landscape height encoding in BGRA8: R = high byte, G = low byte
    b = raw[:, :, 0]
    g = raw[:, :, 1].astype(np.uint16)
    r = raw[:, :, 2].astype(np.uint16)
    _a = raw[:, :, 3]
    h16 = (r << 8) | g
    return size_x, size_y, h16


def extract_level_data(fp, entries: dict, map_name: str) -> dict[str, Any]:
    umap_key = f"Skog/Content/FirstPersonBP/Maps/{map_name}.umap"
    uexp_key = f"Skog/Content/FirstPersonBP/Maps/{map_name}.uexp"
    umap = ig.read_pak_entry_bytes(fp, entries[umap_key])
    uexp = ig.read_pak_entry_bytes(fp, entries[uexp_key])
    summary = ig.parse_uasset_summary(umap)
    hdr = summary["total_hdr_size"]
    names = summary["names"]
    exports = summary["exports"]

    # Cache parsed properties for SceneComponents / RootComponents
    scene_props: dict[int, dict[str, Any]] = {}
    landscape_roots: dict[int, tuple[tuple[float, float, float], tuple[float, float, float]]] = {}
    landscape_comps: list[dict[str, Any]] = []
    static_meshes: list[tuple[float, float, float, float, float]] = []  # x, y, z, scale_xy, scale_z
    water_z_samples: list[float] = []
    pois: list[dict[str, Any]] = []

    def get_props(export_idx_1based: int) -> dict[str, Any]:
        if export_idx_1based in scene_props:
            return scene_props[export_idx_1based]
        if not (1 <= export_idx_1based <= len(exports)):
            return {}
        ex = exports[export_idx_1based - 1]
        rel = ex["offset"] - hdr
        p, _ = parse_uexp_properties(uexp, names, rel, rel + ex["size"])
        scene_props[export_idx_1based] = p
        return p

    def get_world_transform(comp_idx: int) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
        p = get_props(comp_idx)
        loc = p.get("RelativeLocation", (0.0, 0.0, 0.0))
        scl = p.get("RelativeScale3D", (1.0, 1.0, 1.0))
        parent = p.get("AttachParent", 0)
        if isinstance(parent, int) and parent > 0 and parent != comp_idx:
            ploc, pscl = get_world_transform(parent)
            loc = (
                ploc[0] + loc[0] * pscl[0],
                ploc[1] + loc[1] * pscl[1],
                ploc[2] + loc[2] * pscl[2],
            )
            scl = (scl[0] * pscl[0], scl[1] * pscl[1], scl[2] * pscl[2])
        return loc, scl

    # Pass 1: find Landscape actors, LandscapeComponents, StaticMeshComponents, POIs
    for idx0, ex in enumerate(exports):
        idx1 = idx0 + 1
        cls = ex["class"]

        if cls in ("Landscape", "LandscapeProxy"):
            p = get_props(idx1)
            rc = p.get("RootComponent", 0)
            if isinstance(rc, int) and rc > 0:
                loc, scl = get_world_transform(rc)
                landscape_roots[rc] = (loc, scl)

        elif cls == "LandscapeComponent":
            p = get_props(idx1)
            hm_idx = p.get("HeightmapTexture", 0)
            if isinstance(hm_idx, int) and hm_idx > 0:
                landscape_comps.append(p)

        elif cls == "StaticMeshComponent":
            p = get_props(idx1)
            loc = p.get("RelativeLocation")
            if isinstance(loc, tuple):
                scl = p.get("RelativeScale3D", (1.0, 1.0, 1.0))
                if not isinstance(scl, tuple):
                    scl = (1.0, 1.0, 1.0)
                # Resolve parent if attached
                parent = p.get("AttachParent", 0)
                if isinstance(parent, int) and parent > 0:
                    ploc, pscl = get_world_transform(parent)
                    loc = (
                        ploc[0] + loc[0] * pscl[0],
                        ploc[1] + loc[1] * pscl[1],
                        ploc[2] + loc[2] * pscl[2],
                    )
                    scl = (scl[0] * pscl[0], scl[1] * pscl[1], scl[2] * pscl[2])
                sxy = max(abs(scl[0]), abs(scl[1]))
                sz = abs(scl[2])
                # Filter extreme skyboxes / giant background spheres
                if sxy < 180.0 and abs(loc[0]) < 500000 and abs(loc[1]) < 500000:
                    static_meshes.append((loc[0], loc[1], loc[2], sxy, sz))

        else:
            # Check water actors for approximate water level
            clow = cls.lower()
            if any(w in clow for w in ("water", "vann", "elven", "fjord", "ocean", "lake")):
                p = get_props(idx1)
                rc = p.get("RootComponent", 0)
                if isinstance(rc, int) and rc > 0:
                    wloc, _ = get_world_transform(rc)
                    if -200000 < wloc[2] < 200000:
                        water_z_samples.append(wloc[2])

            poi_info = classify_poi_class(cls)
            if poi_info is not None:
                p = get_props(idx1)
                rc = p.get("RootComponent", 0)
                if not (isinstance(rc, int) and rc > 0):
                    rc = p.get("CapsuleComponent", 0)
                if isinstance(rc, int) and rc > 0:
                    ploc, _ = get_world_transform(rc)
                    pois.append(
                        {
                            "type": poi_info[0],
                            "label": poi_info[1],
                            "x": round(float(ploc[0]), 1),
                            "y": round(float(ploc[1]), 1),
                            "z": round(float(ploc[2]), 1),
                        }
                    )

    # Extract Landscape heightmap textures
    tex_cache: dict[int, tuple[int, int, np.ndarray] | None] = {}
    ls_patches: list[dict[str, Any]] = []
    for p in landscape_comps:
        hm_idx = p.get("HeightmapTexture", 0)
        if hm_idx not in tex_cache:
            tex_ex = exports[hm_idx - 1]
            rel = tex_ex["offset"] - hdr
            tex_cache[hm_idx] = extract_heightmap_texture(uexp, rel, tex_ex["size"], names)
        tex = tex_cache[hm_idx]
        if tex is None:
            continue
        tw, th, h16 = tex
        parent = p.get("AttachParent", 0)
        origin, scale = landscape_roots.get(parent, ((0.0, 0.0, 0.0), (100.0, 100.0, 100.0)))
        if parent not in landscape_roots and isinstance(parent, int) and parent > 0:
            origin, scale = get_world_transform(parent)

        sec_x = int(p.get("SectionBaseX", 0))
        sec_y = int(p.get("SectionBaseY", 0))
        comp_quads = int(p.get("ComponentSizeQuads", 63))
        sub_quads = int(p.get("SubsectionSizeQuads", comp_quads))
        num_sub = int(p.get("NumSubsections", 1))
        sb = p.get("HeightmapScaleBias", (1.0 / tw, 1.0 / th, 0.0, 0.0))

        # Reconstruct component height grid (comp_quads+1 x comp_quads+1)
        sub_verts = sub_quads + 1
        grid_n = comp_quads + 1
        comp_h = np.zeros((grid_n, grid_n), dtype=np.float32)

        u0_base = int(round(sb[2] * tw))
        v0_base = int(round(sb[3] * th))
        for sy_i in range(num_sub):
            for sx_i in range(num_sub):
                u0 = u0_base + sx_i * sub_verts
                v0 = v0_base + sy_i * sub_verts
                u1 = min(tw, u0 + sub_verts)
                v1 = min(th, v0 + sub_verts)
                patch = h16[v0:v1, u0:u1]
                dy = sy_i * sub_quads
                dx = sx_i * sub_quads
                ph, pw = patch.shape
                # Convert UE4 uint16 height to world Z
                z_patch = ((patch.astype(np.float32) - 32768.0) / 128.0) * scale[2] + origin[2]
                comp_h[dy : dy + ph, dx : dx + pw] = z_patch

        ls_patches.append(
            {
                "sec_x": sec_x,
                "sec_y": sec_y,
                "quads": comp_quads,
                "origin": origin,
                "scale": scale,
                "z": comp_h,
            }
        )

    return {
        "map_name": map_name,
        "ls_patches": ls_patches,
        "static_meshes": static_meshes,
        "water_z_samples": water_z_samples,
        "pois": pois,
    }


def lerp_palette(t: np.ndarray, stops: list[tuple[float, tuple[int, int, int]]]) -> np.ndarray:
    """Vectorized multi-stop RGB gradient interpolation."""
    t = np.clip(t, 0.0, 1.0)
    rgb = np.zeros(t.shape + (3,), dtype=np.float32)
    for i in range(len(stops) - 1):
        t0, c0 = stops[i]
        t1, c1 = stops[i + 1]
        mask = (t >= t0) & (t <= t1 if i == len(stops) - 2 else t < t1)
        if np.any(mask):
            f = (t[mask] - t0) / max(1e-6, (t1 - t0))
            for ch in range(3):
                rgb[mask, ch] = c0[ch] + (c1[ch] - c0[ch]) * f
    return rgb


def render_landscape_map(level_data: dict[str, Any]) -> tuple[Image.Image, dict[str, float]]:
    patches = level_data["ls_patches"]
    static_meshes = level_data["static_meshes"]
    pois = level_data["pois"]

    # Determine world bounds from all landscape patches
    xs_min, xs_max, ys_min, ys_max = [], [], [], []
    for p in patches:
        ox, oy, _ = p["origin"]
        sx, sy, _ = p["scale"]
        x0 = ox + p["sec_x"] * sx
        y0 = oy + p["sec_y"] * sy
        x1 = ox + (p["sec_x"] + p["quads"]) * sx
        y1 = oy + (p["sec_y"] + p["quads"]) * sy
        xs_min.append(min(x0, x1))
        xs_max.append(max(x0, x1))
        ys_min.append(min(y0, y1))
        ys_max.append(max(y0, y1))

    min_x, max_x = min(xs_min), max(xs_max)
    min_y, max_y = min(ys_min), max(ys_max)

    # Expand slightly if POIs lie slightly outside landscape
    for poi in pois:
        if abs(poi["x"] - 0.5 * (min_x + max_x)) < (max_x - min_x) * 1.2:
            min_x = min(min_x, poi["x"])
            max_x = max(max_x, poi["x"])
        if abs(poi["y"] - 0.5 * (min_y + max_y)) < (max_y - min_y) * 1.2:
            min_y = min(min_y, poi["y"])
            max_y = max(max_y, poi["y"])

    # Make square with 5% padding
    span = max(max_x - min_x, max_y - min_y, 2000.0) * 1.10
    cx = 0.5 * (min_x + max_x)
    cy = 0.5 * (min_y + max_y)
    min_x, max_x = cx - 0.5 * span, cx + 0.5 * span
    min_y, max_y = cy - 0.5 * span, cy + 0.5 * span

    # Rasterize all patches onto a MAP_SIZE x MAP_SIZE float height grid
    H = np.full((MAP_SIZE, MAP_SIZE), np.nan, dtype=np.float32)
    for p in patches:
        ox, oy, _ = p["origin"]
        sx, sy, _ = p["scale"]
        q = p["quads"]
        x0 = ox + p["sec_x"] * sx
        y0 = oy + p["sec_y"] * sy
        x1 = ox + (p["sec_x"] + q) * sx
        y1 = oy + (p["sec_y"] + q) * sy

        px0 = max(0, int(math.floor((min(x0, x1) - min_x) / span * (MAP_SIZE - 1))))
        px1 = min(MAP_SIZE - 1, int(math.ceil((max(x0, x1) - min_x) / span * (MAP_SIZE - 1))))
        py0 = max(0, int(math.floor((min(y0, y1) - min_y) / span * (MAP_SIZE - 1))))
        py1 = min(MAP_SIZE - 1, int(math.ceil((max(y0, y1) - min_y) / span * (MAP_SIZE - 1))))
        if px1 <= px0 or py1 <= py0:
            continue

        xs = np.linspace(px0, px1, px1 - px0 + 1, dtype=np.float32)
        ys = np.linspace(py0, py1, py1 - py0 + 1, dtype=np.float32)
        wx = min_x + xs / (MAP_SIZE - 1) * span
        wy = min_y + ys / (MAP_SIZE - 1) * span

        gx = np.clip((wx - x0) / sx, 0.0, float(q))
        gy = np.clip((wy - y0) / sy, 0.0, float(q))

        ix0 = np.floor(gx).astype(np.int32)
        iy0 = np.floor(gy).astype(np.int32)
        ix1 = np.minimum(ix0 + 1, q)
        iy1 = np.minimum(iy0 + 1, q)
        fx = (gx - ix0)[None, :]
        fy = (gy - iy0)[:, None]

        zgrid = p["z"]
        z00 = zgrid[iy0[:, None], ix0[None, :]]
        z10 = zgrid[iy0[:, None], ix1[None, :]]
        z01 = zgrid[iy1[:, None], ix0[None, :]]
        z11 = zgrid[iy1[:, None], ix1[None, :]]
        interp = (z00 * (1 - fx) + z10 * fx) * (1 - fy) + (z01 * (1 - fx) + z11 * fx) * fy
        H[py0 : py1 + 1, px0 : px1 + 1] = interp

    valid = ~np.isnan(H)
    if not np.any(valid):
        return render_static_mesh_map(level_data)

    valid_vals = H[valid]
    z_lo = float(np.percentile(valid_vals, 2))
    z_hi = float(np.percentile(valid_vals, 98))
    if z_hi - z_lo < 100.0:
        z_hi = z_lo + 100.0

    # Fill NaN for gradient computation
    H_filled = np.where(valid, H, z_lo)

    # Normalized elevation
    t = np.clip((H_filled - z_lo) / (z_hi - z_lo), 0.0, 1.0)

    # Nordic dark topographic palette (water/lowlands -> moss -> slate -> alpine rock)
    palette = [
        (0.00, (24, 44, 58)),
        (0.12, (32, 56, 66)),
        (0.25, (44, 66, 54)),
        (0.45, (64, 78, 58)),
        (0.68, (94, 88, 72)),
        (0.86, (124, 118, 104)),
        (1.00, (158, 156, 148)),
    ]
    rgb = lerp_palette(t, palette)

    # Water level tint if detected from water actors
    water_samples = level_data["water_z_samples"]
    if water_samples:
        water_z = float(np.median(water_samples))
        if z_lo < water_z < z_hi:
            underwater = valid & (H < water_z)
            depth = np.clip((water_z - H_filled) / max(300.0, (water_z - z_lo)), 0.0, 1.0)
            water_rgb = lerp_palette(depth, [(0.0, (42, 86, 108)), (1.0, (18, 38, 54))])
            rgb[underwater] = water_rgb[underwater]
            # Subtle shoreline highlight
            shore = valid & (np.abs(H - water_z) < max(25.0, (z_hi - z_lo) * 0.008))
            rgb[shore] = rgb[shore] * 0.65 + np.array([150.0, 175.0, 170.0], dtype=np.float32) * 0.35

    # Hillshade (NW directional light)
    pixel_world = span / MAP_SIZE
    dy_g, dx_g = np.gradient(H_filled, pixel_world)
    # Exaggerate slope gently for crisp cartographic relief
    exag = 1.6
    nx = -dx_g * exag
    ny = -dy_g * exag
    nz = np.ones_like(nx)
    nlen = np.sqrt(nx * nx + ny * ny + nz * nz)
    nx /= nlen
    ny /= nlen
    nz /= nlen
    lx, ly, lz = -0.55, -0.55, 0.63
    shade = np.clip(nx * lx + ny * ly + nz * lz, 0.25, 1.0)
    rgb *= (0.48 + 0.72 * shade)[:, :, None]

    # Topographic contour lines
    num_contours = 14.0
    step = (z_hi - z_lo) / num_contours
    phase = np.floor(H_filled / max(step, 1.0))
    contour = np.zeros_like(valid)
    contour[:-1, :] |= phase[:-1, :] != phase[1:, :]
    contour[:, :-1] |= phase[:, :-1] != phase[:, 1:]
    contour &= valid
    rgb[contour] = rgb[contour] * 0.62 + np.array([18.0, 16.0, 14.0], dtype=np.float32) * 0.38

    # Background outside landscape
    bg = np.array([15.0, 19.0, 24.0], dtype=np.float32)
    rgb[~valid] = bg

    img = Image.fromarray(np.clip(rgb, 0, 255).astype(np.uint8), mode="RGB")

    # Overlay StaticMesh structures (bridges, ruins, houses, cliffs) subtly
    draw = ImageDraw.Draw(img, "RGBA")
    for mx, my, mz, sxy, _sz in static_meshes:
        if min_x <= mx <= max_x and min_y <= my <= max_y:
            px = (mx - min_x) / span * (MAP_SIZE - 1)
            py = (my - min_y) / span * (MAP_SIZE - 1)
            r = max(0.8, min(2.4, (sxy * 110.0) / span * MAP_SIZE))
            draw.ellipse((px - r, py - r, px + r, py + r), fill=(212, 196, 162, 22))

    # Subtle cartographic grid
    _draw_cartographic_grid(draw)

    bounds = {
        "min_x": round(min_x, 2),
        "max_x": round(max_x, 2),
        "min_y": round(min_y, 2),
        "max_y": round(max_y, 2),
        "z_min": round(z_lo, 2),
        "z_max": round(z_hi, 2),
    }
    return img, bounds


def render_static_mesh_map(level_data: dict[str, Any]) -> tuple[Image.Image, dict[str, float]]:
    """Render architectural/cave structural map for levels without UE4 Landscape."""
    static_meshes = level_data["static_meshes"]
    pois = level_data["pois"]

    pts = [(m[0], m[1], m[2], m[3]) for m in static_meshes]
    if not pts:
        pts = [(p["x"], p["y"], p["z"], 2.0) for p in pois]
    if not pts:
        img = Image.new("RGB", (MAP_SIZE, MAP_SIZE), (18, 22, 28))
        return img, {"min_x": -5000.0, "max_x": 5000.0, "min_y": -5000.0, "max_y": 5000.0, "z_min": 0.0, "z_max": 1000.0}

    arr = np.array(pts, dtype=np.float32)
    # Trim extreme 2% outliers so distant skyboxes/decor don't shrink the playable area
    min_x = float(np.percentile(arr[:, 0], 2))
    max_x = float(np.percentile(arr[:, 0], 98))
    min_y = float(np.percentile(arr[:, 1], 2))
    max_y = float(np.percentile(arr[:, 1], 98))
    z_lo = float(np.percentile(arr[:, 2], 5))
    z_hi = float(np.percentile(arr[:, 2], 95))
    if z_hi - z_lo < 100.0:
        z_hi = z_lo + 100.0

    # Ensure all POIs fit inside bounds
    for poi in pois:
        min_x = min(min_x, poi["x"])
        max_x = max(max_x, poi["x"])
        min_y = min(min_y, poi["y"])
        max_y = max(max_y, poi["y"])

    span = max(max_x - min_x, max_y - min_y, 2000.0) * 1.14
    cx = 0.5 * (min_x + max_x)
    cy = 0.5 * (min_y + max_y)
    min_x, max_x = cx - 0.5 * span, cx + 0.5 * span
    min_y, max_y = cy - 0.5 * span, cy + 0.5 * span

    img = Image.new("RGB", (MAP_SIZE, MAP_SIZE), (15, 19, 25))
    # Layer 1: soft structural glow for corridors/caverns
    glow = Image.new("RGBA", (MAP_SIZE, MAP_SIZE), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(glow, "RGBA")
    # Layer 2: crisp height-colored mesh footprints
    crisp = Image.new("RGBA", (MAP_SIZE, MAP_SIZE), (0, 0, 0, 0))
    cdraw = ImageDraw.Draw(crisp, "RGBA")

    # Sort by Z ascending so higher platforms draw on top of lower ones
    order = np.argsort(arr[:, 2])
    palette = [
        (0.00, (44, 72, 98)),    # deep cavern / submerged
        (0.35, (68, 96, 102)),   # mid-low
        (0.65, (124, 114, 92)),  # stone / ruins
        (1.00, (176, 166, 144)), # upper ledges / peaks
    ]

    for idx in order:
        mx, my, mz, sxy = float(arr[idx, 0]), float(arr[idx, 1]), float(arr[idx, 2]), float(arr[idx, 3])
        if not (min_x <= mx <= max_x and min_y <= my <= max_y):
            continue
        px = (mx - min_x) / span * (MAP_SIZE - 1)
        py = (my - min_y) / span * (MAP_SIZE - 1)
        t = np.array([max(0.0, min(1.0, (mz - z_lo) / (z_hi - z_lo)))], dtype=np.float32)
        c = lerp_palette(t, palette)[0]
        r_col = (int(c[0]), int(c[1]), int(c[2]))

        rad = max(2.2, min(14.0, (sxy * 260.0) / span * MAP_SIZE))
        gdraw.ellipse((px - rad * 1.8, py - rad * 1.8, px + rad * 1.8, py + rad * 1.8), fill=(*r_col, 28))
        cdraw.ellipse((px - rad, py - rad, px + rad, py + rad), fill=(*r_col, 135))

    glow = glow.filter(ImageFilter.GaussianBlur(radius=4))
    img = Image.alpha_composite(img.convert("RGBA"), glow)
    img = Image.alpha_composite(img, crisp).convert("RGB")

    draw = ImageDraw.Draw(img, "RGBA")
    _draw_cartographic_grid(draw)

    bounds = {
        "min_x": round(min_x, 2),
        "max_x": round(max_x, 2),
        "min_y": round(min_y, 2),
        "max_y": round(max_y, 2),
        "z_min": round(z_lo, 2),
        "z_max": round(z_hi, 2),
    }
    return img, bounds


def _draw_cartographic_grid(draw: ImageDraw.ImageDraw) -> None:
    step = MAP_SIZE // 8
    for i in range(1, 8):
        pos = i * step
        draw.line((pos, 0, pos, MAP_SIZE), fill=(210, 200, 175, 22), width=1)
        draw.line((0, pos, MAP_SIZE, pos), fill=(210, 200, 175, 22), width=1)


def deduplicate_pois(pois: list[dict[str, Any]], min_dist: float = 250.0) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for p in pois:
        dup = False
        for q in out:
            if q["type"] == p["type"]:
                dx = q["x"] - p["x"]
                dy = q["y"] - p["y"]
                if dx * dx + dy * dy < min_dist * min_dist:
                    dup = True
                    break
        if not dup:
            out.append(p)
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate offline maps for Northern Journey.")
    parser.add_argument("--pak", type=Path, default=DEFAULT_PAK, help="Path to Skog-WindowsNoEditor.pak")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="Output directory for PNGs and manifest")
    args = parser.parse_args()

    if not args.pak.is_file():
        print(f"ERROR: Pak file not found: {args.pak}", file=sys.stderr)
        return 1

    args.out.mkdir(parents=True, exist_ok=True)
    manifest: dict[str, Any] = {"version": 1, "image_size": MAP_SIZE, "levels": {}}

    with open(args.pak, "rb") as fp:
        fp.seek(0, 2)
        fsize = fp.tell()
        footer = ig.parse_pak_footer(fp, fsize)
        fp.seek(footer["index_offset"])
        idx_bytes = fp.read(footer["index_size"])
        _, entries = ig.parse_pak_index(idx_bytes, fsize)

        for map_name, cn_name in LEVELS:
            data = extract_level_data(fp, entries, map_name)
            has_ls = len(data["ls_patches"]) > 0
            if has_ls:
                img, bounds = render_landscape_map(data)
                mode = "landscape"
            else:
                img, bounds = render_static_mesh_map(data)
                mode = "mesh"

            png_name = f"{map_name}.png"
            img.save(args.out / png_name, optimize=True)
            pois = deduplicate_pois(data["pois"])

            manifest["levels"][map_name] = {
                "cn_name": cn_name,
                "image": png_name,
                "mode": mode,
                "bounds": bounds,
                "pois": pois,
            }
            print(
                f"[map] {map_name:14s} ({mode:9s}) patches={len(data['ls_patches']):3d} "
                f"sm={len(data['static_meshes']):4d} pois={len(pois):2d} "
                f"span={bounds['max_x'] - bounds['min_x']:.0f}"
            )

    manifest_path = args.out / "maps_manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    # Also write a simple line-based metadata file for zero-dependency C++ parsing
    cfg_lines = []
    for map_name, info in manifest["levels"].items():
        b = info["bounds"]
        cfg_lines.append(
            f"LEVEL|{map_name}|{info['cn_name']}|{info['image']}|{info['mode']}|"
            f"{b['min_x']}|{b['max_x']}|{b['min_y']}|{b['max_y']}|{b['z_min']}|{b['z_max']}"
        )
        for p in info["pois"]:
            cfg_lines.append(f"POI|{map_name}|{p['type']}|{p['label']}|{p['x']}|{p['y']}|{p['z']}")
    (args.out / "maps_manifest.txt").write_text("\n".join(cfg_lines) + "\n", encoding="utf-8")

    print(f"\nDone! Generated {len(LEVELS)} maps in {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
