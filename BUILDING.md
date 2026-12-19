# 构建与验证流程

本文档记录《Northern Journey》本地化补丁的依赖准备、确定性构建、事务型安装还原及离线验证规程。

## 1. 工程配置与固定输入

| 项目 | 当前值 |
|---|---|
| 目标游戏与构建 | 《Northern Journey》Windows x64 Steam 版（AppID `1639790`，`buildid 11481592`） |
| 支持的输入清单 | [manifest/inputs.json](manifest/inputs.json) |
| 语言目录与字体配置 | [locales/zh-CN/catalog.json](locales/zh-CN/catalog.json)（全量 `FText`）、[locales/zh-CN/blueprint_strings.json](locales/zh-CN/blueprint_strings.json)（蓝图/地图 `FString`）、[locales/zh-CN/fonts.json](locales/zh-CN/fonts.json) |
| 运行环境要求 | Windows / Linux，Python 3.10+ 标准库（零第三方 Python 包依赖），Git |
| 构建入口 | `tools/build_patch.py`（工作目录为仓库根目录） |
| 安装与恢复入口 | `tools/install_patch.py`（`install` / `status` / `uninstall`） |
| 补丁归档文件名 | `Skog-WindowsNoEditor_P.pak`（投放至 `Skog/Content/Paks/`） |
| 可复现性实测结果 | 独立双次构建输出 SHA-256 逐字节完全一致（`94de8eab3cb8426d09e0911a98beb92f48dcf69c040c46af2c909c7222f41220`） |

## 2. 准备开源字体依赖

大体积字体二进制文件不纳入 Git 跟踪，统一放置于本地忽略目录 `build/dependencies/`，由 `tools/build_patch.py` 按 [locales/zh-CN/fonts.json](locales/zh-CN/fonts.json) 中的精确字节长度与 SHA-256 强校验后打包，并自动向输出目录附带 [assets/OFL-1.1.txt](assets/OFL-1.1.txt)：

| 本地路径 | 字节长度 | SHA-256 | 许可证 |
|---|---:|---|---|
| `build/dependencies/SourceHanSansSC-Regular.otf` | 16,529,832 | `f1d8611151880c6c336aabeac4640ef434fa13cbfbf1ffe82d0a71b2a5637256` | SIL OFL 1.1 |
| `build/dependencies/LXGWWenKaiMonoGBScreen.ttf` | 26,375,494 | `2cda8fb9db28d5b3f8928e464e4a7be9d137fab6e93acd04441b0358ce0c3b26` | SIL OFL 1.1 |

## 3. 构建与回读校验（G0 / G1 / G2）

在仓库根目录执行（`$Game` 指向干净的原版 Steam 游戏目录，构建过程对其全程只读）：

```powershell
$Game = "C:\Program Files (x86)\Steam\steamapps\common\Northern journey"

# 1. 构建纯自研 Game.locres 候选包（执行完整 6.96 GB 原包 G0 SHA-256 核验 + G1 目录核验 + G2 Pak/LocRes 回读校验）
python -X utf8 tools/build_patch.py --game-dir $Game --locres-target game --out-dir dist/full-ftext-zh-CN-002

# 2. 构建含蓝图 Kismet 交互/拾取提示的本地包（109 个重定位蓝图，~101.7 MB，仅限本机自建自用）
python -X utf8 tools/build_patch.py --game-dir $Game --quick-pak --locres-target both --blueprint-catalog locales/zh-CN/blueprint_strings.json --out-dir dist/full-zh-CN-003-bp

# 3. 构建含蓝图 + 5 张关卡 .umap 滑索路线 + 3 张汉化贴图（大标题与地图罗盘）的完整本地包（~263.9 MB，仅限本机自建自用）
python -X utf8 tools/build_patch.py --game-dir $Game --quick-pak --locres-target both --blueprint-catalog locales/zh-CN/blueprint_strings.json --include-umap-strings --include-textures --out-dir dist/full-zh-CN-003-all
```

实测构建摘要（退出码 `0`）：

- `full-ftext-zh-CN-002`（纯自研 `Game.locres` + 4 套字体）：`822` 条已译词条（另有 `134` 条 `keep_source`，合计 `956 / 956` 条），输出 `95,733,944` 字节（6 个条目，双次构建 SHA-256 `94de8eab3cb8426d09e0911a98beb92f48dcf69c040c46af2c909c7222f41220`）
- `full-zh-CN-003-bp`（含 `166` 条 Kismet `EX_StringConst` 蓝图重定位）：输出 `101,683,738` 字节（225 个条目，双次构建 SHA-256 `8764f07e18e5d90394c0635a9d47fc3d34bf0cae8fd3dc3f1ba29568116abfe3`）
- `full-zh-CN-003-all`（含 `23` 条 `.umap` 滑索路线、TTF 垂直行高对齐与 `3` 张 `PF_DXT5` 汉化贴图）：输出 `263,879,543` 字节（241 个条目，SHA-256 `45995288fb6f925205501155c9a96e31d5975bb8e936a225aab7cae5739f147e`）

如需从原版包重新提取或增量合并全部 956 条 `FText` 至本地工作目录：

```powershell
python -X utf8 tools/extract_ftext.py --game-dir $Game --quick-pak --merge locales/zh-CN/catalog.json --out work/merged_all_ftext.json
```

## 4. 事务型安装、升级与卸载恢复

`tools/install_patch.py` 在写入前校验 G0 原版基线、检测游戏进程锁与未知第三方 `_P.pak` 冲突，采用临时文件预写校验后原子替换，并在 `Skog/Content/Paks/northern-journey-cn.install.json` 记录安装账本：

```powershell
# 安装或升级指定候选包
python -X utf8 tools/install_patch.py install --game-dir $Game --patch-dir dist/full-ftext-zh-CN-002

# 查看当前安装状态与哈希校验结果
python -X utf8 tools/install_patch.py status --game-dir $Game

# 安全卸载（核对账本哈希一致后仅移除补丁与账本，并重验原版 G0 基线）
python -X utf8 tools/install_patch.py uninstall --game-dir $Game
```

## 5. 无需游戏文件的公共回归检查

以下命令在本地与 `.github/workflows/offline.yml` 中完全一致，均应以退出码 `0` 通过：

```powershell
python -X utf8 -m unittest discover -s tests -v
python -X utf8 tools/check_docs.py
python -X utf8 tools/check_doc_voice.py
python -X utf8 tools/validate_catalog.py examples/catalog.json --release
python -X utf8 tools/validate_catalog.py locales/zh-CN/poc_catalog.json --release
python -X utf8 tools/validate_catalog.py locales/zh-CN/catalog.json --release
python -X utf8 tools/kismet.py --validate locales/zh-CN/blueprint_strings.json
python -X utf8 tools/inspect_game.py --self-test
```
