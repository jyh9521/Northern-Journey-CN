#!/usr/bin/env python3
"""Build script for Northern Journey Chinese In-Game Trainer (UE4SS + DX11 ImGui)."""

import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import urllib.request
import zipfile

REPO_ROOT = Path(__file__).resolve().parent.parent
TRAINER_DIR = REPO_ROOT / 'trainer'
DEPS_DIR = REPO_ROOT / 'work' / 'trainer_deps'
BUILD_OBJ_DIR = REPO_ROOT / 'work' / 'trainer_obj'

DEPS = {
    'ue4ss': (
        'https://github.com/UE4SS-RE/RE-UE4SS/releases/download/v4.0.0/UE4SS_v4.0.0.zip',
        'UE4SS_v4.0.0.zip',
    ),
    'imgui': (
        'https://github.com/ocornut/imgui/archive/refs/tags/v1.91.8.zip',
        'imgui-1.91.8.zip',
    ),
    'minhook': (
        'https://github.com/TsudaKageyu/minhook/archive/refs/tags/v1.3.3.zip',
        'minhook-1.3.3.zip',
    ),
}


def ensure_deps():
    DEPS_DIR.mkdir(parents=True, exist_ok=True)
    for key, (url, zip_name) in DEPS.items():
        zip_path = DEPS_DIR / zip_name
        extract_dir = DEPS_DIR / key
        if not zip_path.is_file():
            print(f'[deps] Downloading {url} ...')
            req = urllib.request.Request(url, headers={'User-Agent': 'NJTrainerBuilder'})
            with urllib.request.urlopen(req, timeout=90) as resp:
                zip_path.write_bytes(resp.read())
        if not extract_dir.is_dir():
            print(f'[deps] Extracting {zip_name} -> {extract_dir}')
            with zipfile.ZipFile(zip_path) as zf:
                zf.extractall(extract_dir)


def find_vcvars64():
    vswhere = Path(os.environ.get('ProgramFiles(x86)', r'C:\Program Files (x86)')) / 'Microsoft Visual Studio' / 'Installer' / 'vswhere.exe'
    if vswhere.is_file():
        res = subprocess.run(
            [str(vswhere), '-latest', '-products', '*', '-property', 'installationPath'],
            capture_output=True, text=True, check=False
        )
        vs_path = Path(res.stdout.strip())
        cand = vs_path / 'VC' / 'Auxiliary' / 'Build' / 'vcvars64.bat'
        if cand.is_file():
            return cand
    for edition in ('BuildTools', 'Community', 'Professional', 'Enterprise'):
        cand = Path(rf'C:\Program Files (x86)\Microsoft Visual Studio\2022\{edition}\VC\Auxiliary\Build\vcvars64.bat')
        if cand.is_file():
            return cand
    raise RuntimeError('Visual Studio 2022 vcvars64.bat not found. Please install VS 2022 BuildTools (C++ workload).')


def compile_overlay_dll(out_dll: Path):
    imgui_root = next((DEPS_DIR / 'imgui').glob('imgui-*'))
    minhook_root = next((DEPS_DIR / 'minhook').glob('minhook-*'))
    src_dir = TRAINER_DIR / 'src'

    c_sources = [
        minhook_root / 'src' / 'buffer.c',
        minhook_root / 'src' / 'hook.c',
        minhook_root / 'src' / 'trampoline.c',
        minhook_root / 'src' / 'hde' / 'hde64.c',
    ]
    cpp_sources = [
        imgui_root / 'imgui.cpp',
        imgui_root / 'imgui_draw.cpp',
        imgui_root / 'imgui_tables.cpp',
        imgui_root / 'imgui_widgets.cpp',
        imgui_root / 'backends' / 'imgui_impl_win32.cpp',
        imgui_root / 'backends' / 'imgui_impl_dx11.cpp',
        src_dir / 'ipc_bridge.cpp',
        src_dir / 'map_system.cpp',
        src_dir / 'overlay.cpp',
        src_dir / 'dllmain.cpp',
    ]

    BUILD_OBJ_DIR.mkdir(parents=True, exist_ok=True)
    out_dll.parent.mkdir(parents=True, exist_ok=True)

    includes = [
        f'/I"{src_dir}"',
        f'/I"{imgui_root}"',
        f'/I"{imgui_root / "backends"}"',
        f'/I"{minhook_root / "include"}"',
        f'/I"{minhook_root / "src"}"',
        f'/I"{minhook_root / "src" / "hde"}"',
    ]
    inc_str = ' '.join(includes)
    c_str = ' '.join(f'"{p}"' for p in c_sources)
    cpp_str = ' '.join(f'"{p}"' for p in cpp_sources)

    vcvars = find_vcvars64()
    bat_path = BUILD_OBJ_DIR / 'compile.bat'
    bat_content = f'''@echo off
call "{vcvars}" >nul
if errorlevel 1 exit /b 1
cd /d "{BUILD_OBJ_DIR}"
del /q *.obj 2>nul
cl /nologo /c /O2 /MT /W1 /DWIN32_LEAN_AND_MEAN /DNOMINMAX {inc_str} {c_str}
if errorlevel 1 exit /b 1
cl /nologo /c /O2 /MT /std:c++17 /EHsc /utf-8 /W3 /DWIN32_LEAN_AND_MEAN /DNOMINMAX {inc_str} {cpp_str}
if errorlevel 1 exit /b 1
link /nologo /DLL /OUT:"{out_dll}" *.obj d3d11.lib dxgi.lib user32.lib gdi32.lib windowscodecs.lib ole32.lib shell32.lib
if errorlevel 1 exit /b 1
'''
    bat_path.write_text(bat_content, encoding='ascii')

    print('[build] Compiling nj_trainer_ui.dll with MSVC x64 ...')
    proc = subprocess.run(
        ['cmd.exe', '/c', str(bat_path)],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        encoding='mbcs',
        errors='replace',
    )
    if proc.stdout and proc.stdout.strip():
        print(proc.stdout.strip())
    if proc.stderr and proc.stderr.strip():
        print(proc.stderr.strip(), file=sys.stderr)
    if proc.returncode != 0:
        raise RuntimeError(f'MSVC build failed with exit code {proc.returncode}')
    print(f'[build] Built {out_dll} ({out_dll.stat().st_size:,} bytes)')


def patch_ue4ss_ini(ini_path: Path):
    text = ini_path.read_text(encoding='utf-8')
    replacements = [
        (r'(?m)^MajorVersion\s*=.*$', 'MajorVersion = 4'),
        (r'(?m)^MinorVersion\s*=.*$', 'MinorVersion = 22'),
        (r'(?m)^DebugBuild\s*=.*$', 'DebugBuild = false'),
        (r'(?m)^ConsoleEnabled\s*=.*$', 'ConsoleEnabled = 0'),
        (r'(?m)^GuiConsoleEnabled\s*=.*$', 'GuiConsoleEnabled = 0'),
        (r'(?m)^GuiConsoleVisible\s*=.*$', 'GuiConsoleVisible = 0'),
    ]
    for pat, repl in replacements:
        text = re.sub(pat, repl, text)
    ini_path.write_text(text, encoding='utf-8')


def patch_mods_txt(mods_txt: Path, enable_map: bool = True, enable_trainer: bool = True):
    lines = mods_txt.read_text(encoding='utf-8').splitlines()
    # Remove any existing NJMap / NJTrainer entries to avoid duplicates
    cleaned = [
        line for line in lines
        if not line.strip().startswith('NJTrainer') and not line.strip().startswith('NJMap')
    ]
    insert_lines = []
    if enable_map:
        insert_lines.append('NJMap : 1')
    if enable_trainer:
        insert_lines.append('NJTrainer : 1')
    if not insert_lines:
        return

    out = []
    inserted = False
    for line in cleaned:
        if not inserted and line.strip().startswith('; Built-in keybinds'):
            out.extend(insert_lines)
            out.append('')
            inserted = True
        out.append(line)
    if not inserted:
        out.extend(insert_lines)
    mods_txt.write_text('\n'.join(out) + '\n', encoding='utf-8')


def assemble_dist(out_dir: Path, dll_path: Path, include_map: bool = True, include_trainer: bool = True):
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    ue4ss_src = DEPS_DIR / 'ue4ss'
    shutil.copy2(ue4ss_src / 'dwmapi.dll', out_dir / 'dwmapi.dll')
    shutil.copytree(ue4ss_src / 'ue4ss', out_dir / 'ue4ss')

    patch_ue4ss_ini(out_dir / 'ue4ss' / 'UE4SS-settings.ini')
    patch_mods_txt(out_dir / 'ue4ss' / 'Mods' / 'mods.txt', enable_map=include_map, enable_trainer=include_trainer)

    shared_dir = out_dir / 'ue4ss' / 'Mods' / 'shared'
    shared_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(dll_path, shared_dir / 'nj_overlay_host.dll')

    if include_map:
        map_dst = out_dir / 'ue4ss' / 'Mods' / 'NJMap'
        shutil.copytree(TRAINER_DIR / 'lua' / 'Mods' / 'NJMap', map_dst)
        maps_src = TRAINER_DIR / 'maps'
        if maps_src.is_dir():
            shutil.copytree(maps_src, map_dst / 'maps')
        (map_dst / 'runtime').mkdir(parents=True, exist_ok=True)

    if include_trainer:
        trainer_dst = out_dir / 'ue4ss' / 'Mods' / 'NJTrainer'
        shutil.copytree(TRAINER_DIR / 'lua' / 'Mods' / 'NJTrainer', trainer_dst)
        (trainer_dst / 'runtime').mkdir(parents=True, exist_ok=True)

    print(f'[pack] Assembled UE4SS package (map={include_map}, trainer={include_trainer}) at: {out_dir}')


def assemble_all_in_one_release(release_dir: Path, release_zip: Path, pak_path: Path, ue4ss_dir: Path):
    if release_dir.exists():
        shutil.rmtree(release_dir)
    release_dir.mkdir(parents=True, exist_ok=True)

    # 1. Localization _P.pak
    paks_dst = release_dir / 'Skog' / 'Content' / 'Paks'
    paks_dst.mkdir(parents=True, exist_ok=True)
    shutil.copy2(pak_path, paks_dst / pak_path.name)

    # 2. Decoupled UE4SS modules (NJMap + NJTrainer)
    win64_dst = release_dir / 'Skog' / 'Binaries' / 'Win64'
    win64_dst.mkdir(parents=True, exist_ok=True)
    shutil.copy2(ue4ss_dir / 'dwmapi.dll', win64_dst / 'dwmapi.dll')
    shutil.copytree(ue4ss_dir / 'ue4ss', win64_dst / 'ue4ss')

    # 3. License & README
    ofl = pak_path.parent / 'OFL-1.1.txt'
    if ofl.is_file():
        shutil.copy2(ofl, release_dir / 'OFL-1.1.txt')

    readme_text = """《北方之旅 (Northern Journey)》中文汉化补丁 + 独立地图系统 + 独立内置修改器
作者：伯翎飞云 (https://blog.blfy.cc/)

====================================================================
一、安装方法（一键解压）
====================================================================
将本压缩包内的 `Skog` 文件夹直接解压覆盖到游戏根目录，例如：
  C:\\Program Files (x86)\\Steam\\steamapps\\common\\Northern journey\\

覆盖后，三个模块会自动就位且互不干扰：
  1. 汉化补丁：Skog/Content/Paks/Skog-WindowsNoEditor_P.pak
  2. 地图系统：Skog/Binaries/Win64/ue4ss/Mods/NJMap/
  3. 内置修改器：Skog/Binaries/Win64/ue4ss/Mods/NJTrainer/

* 内置修改器默认完全隐藏，且所有修改项默认关闭，不影响原版体验。

====================================================================
二、快捷键说明
====================================================================
  [M]           呼出 / 关闭全屏交互地形大地图
                （滚轮缩放、左键拖拽、右键放置/清除标记、切换小地图四角位置）
  [N]           显示 / 隐藏实时小地图（默认左上角，启动界面与主菜单自动隐藏）
  [Insert / F1] 呼出 / 隐藏内置修改器面板
  [Esc]         关闭当前打开的大地图或修改器面板
  [~ / F10]     呼出 UE4 原生控制台

====================================================================
三、独立解耦开关与卸载
====================================================================
三个模块完全解耦，可按需单独关闭或删除：
  - 关闭/保留单个扩展模块：
    编辑 Skog/Binaries/Win64/ue4ss/Mods/mods.txt，将对应行改为 0 即可：
      NJMap : 1      （改为 0 关闭地图系统）
      NJTrainer : 1  （改为 0 关闭内置修改器）
  - 只保留纯汉化补丁（彻底移除地图与修改器）：
    删除 Skog/Binaries/Win64/dwmapi.dll 与 Skog/Binaries/Win64/ue4ss/ 文件夹即可。
  - 卸载汉化补丁：
    删除 Skog/Content/Paks/Skog-WindowsNoEditor_P.pak 即可恢复英文原版。
"""
    (release_dir / '使用说明.txt').write_text(readme_text, encoding='utf-8')

    if release_zip.exists():
        release_zip.unlink()
    with zipfile.ZipFile(release_zip, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for file_path in sorted(release_dir.rglob('*')):
            if file_path.is_file():
                zf.write(file_path, file_path.relative_to(release_dir))
    print(f'[release] Built all-in-one release package: {release_zip} ({release_zip.stat().st_size / 1048576:.2f} MB)')


def main():
    parser = argparse.ArgumentParser(description='Build Northern Journey decoupled Map + Trainer modules & release bundle.')
    parser.add_argument('--out-dir', default='dist/nj-trainer', help='Combined UE4SS package directory (for install_trainer.py)')
    parser.add_argument('--pak', default='dist/full-zh-CN-003-all/Skog-WindowsNoEditor_P.pak', help='Localization _P.pak to bundle')
    args = parser.parse_args()

    ensure_deps()
    out_dir = (REPO_ROOT / args.out_dir).resolve()
    built_dll = BUILD_OBJ_DIR / 'nj_overlay_host.dll'
    compile_overlay_dll(built_dll)

    # Assemble combined (for install_trainer.py) + standalone decoupled modules
    assemble_dist(out_dir, built_dll, include_map=True, include_trainer=True)
    assemble_dist((REPO_ROOT / 'dist' / 'nj-map').resolve(), built_dll, include_map=True, include_trainer=False)
    assemble_dist((REPO_ROOT / 'dist' / 'nj-trainer-only').resolve(), built_dll, include_map=False, include_trainer=True)

    pak_path = (REPO_ROOT / args.pak).resolve()
    if pak_path.is_file():
        assemble_all_in_one_release(
            (REPO_ROOT / 'dist' / 'Northern-Journey-CN-AllInOne').resolve(),
            (REPO_ROOT / 'dist' / 'Northern-Journey-CN-AllInOne.zip').resolve(),
            pak_path,
            out_dir,
        )
    else:
        print(f'[warn] Localization pak not found at {pak_path}; skipping all-in-one release zip.')

    print('[done] Build succeeded.')


if __name__ == '__main__':
    main()
