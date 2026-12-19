# 《Northern Journey》简体中文汉化工程

面向 Windows PC（Steam 版）《Northern Journey》（北方之旅，内部工程代号 `Skog`）的可复现本地化工程仓库，包含输入身份校验清单、UE 4.22 `LocRes v2` 编译器、`Pak v8` 确定性补丁构建器、事务型安装/卸载脚本以及结构化中文译文目录。原版游戏文件需由玩家自行从正版渠道获取。

> [!NOTE]
> **当前全量文本候选包（`full-ftext-zh-CN-002` 与含蓝图/地图提示的本地完整包 `full-zh-CN-003-all`）均已通过 G0/G1/G2 离线校验与确定性构建，尚未完成实机画面（G3）验收。** 标准 `FText` 目录 [locales/zh-CN/catalog.json](locales/zh-CN/catalog.json) 已覆盖游戏全部 `956` 条 `FText`（`822` 条译文 + `134` 条按理由原样保留），蓝图/地图目录 [locales/zh-CN/blueprint_strings.json](locales/zh-CN/blueprint_strings.json) 已覆盖全部 `189` 条玩家可见的 `EX_StringConst` 拾取/按键交互提示（`109` 个蓝图包）与 `.umap` 滑索路线描述（`5` 张关卡地图）。实机测试由测试者手动启动游戏完成，自动化脚本绝不启动或附加游戏进程。

## 翻译进度与验证边界

| 资源类别 | 纳入翻译/保留 | 离线源绑定审校 | 实机逐屏验收（G3） | 说明 |
|---|---:|---:|---:|---|
| 标准 `FText` 词条 | **956 / 956**（100%） | 956 / 956 | 部分已测（`partial`） | 已译 822 条 + 按理由原样保留 134 条（含 39 条废弃示例图标签与按键/数字占位） |
| 蓝图/地图 `FString` 提示 | **189 / 189**（100%） | 189 / 189 | 部分已测（`partial`） | `166` 条 Kismet 拾取/交互/教程提示 + `23` 条 `.umap` 滑索路线；`tools/kismet.py` 已在全部 4,746 个 `UFunction` 上通过零改动往返校验 |
| 自定义运行时字体 | **4 / 4 套** | 4 / 4 套 | 部分已测（`partial`） | 思源黑体 Regular 2.005（`01_biologic`）+ 霞鹜文楷等宽屏幕阅读版（经 `tools/font_metrics.py` 按原版 `hhea`/`OS/2` 行高比逐套对齐） |
| 候选图像文字贴图 | **3 / 3 需改项**（58 巡检完） | 3 / 3 | 待测（`not_run`） | 已重绘主菜单大标题（`1280x720_Library_Logo` →《北方之旅》）与两张世界地图罗盘（`wmap`/`wmap2` → 北/东/南/西）；工作室标志 `Slid_logo` 保留原版，其余路牌/书页均为无文字图标或伪符文 |

## 支持版本与输入基线

当前仅支持以下固定输入（详细文件大小与 SHA-256 见 [manifest/inputs.json](manifest/inputs.json) 与 [技术说明](TECHNICAL.md)）：

- 平台与发行渠道：Windows x64 Steam 版（AppID `1639790`，`buildid 11481592`）
- 引擎版本：Unreal Engine `4.22`（`++UE4+Release-4.22`）
- 核心包体：`Skog/Content/Paks/Skog-WindowsNoEditor.pak`（无签名、无加密、无压缩 Pak v8）

## 本地构建与事务型安装测试

以下命令在仓库根目录执行，依赖 Python 3.10+ 标准库，不修改任何原版游戏文件（完整字体准备说明见 [BUILDING.md](BUILDING.md)）：

1. **构建全量 `FText` 候选补丁包**（默认读取 [locales/zh-CN/catalog.json](locales/zh-CN/catalog.json)）：

```powershell
$Game = "C:\Program Files (x86)\Steam\steamapps\common\Northern journey"

# 方案 A（纯自研可分发包）：Game.locres + 4 套开源中文字体（不含任何原版提取字节）
python -X utf8 tools/build_patch.py --game-dir $Game --locres-target game --out-dir dist/full-ftext-zh-CN-002

# 方案 B（本地完整体验包）：同时并入本地 Engine.locres、109 个重定位蓝图包、5 张关卡滑索路线与 3 张汉化贴图（仅限本机自建自用，不可公开分发）
python -X utf8 tools/build_patch.py --game-dir $Game --quick-pak --locres-target both --blueprint-catalog locales/zh-CN/blueprint_strings.json --include-umap-strings --include-textures --out-dir dist/full-zh-CN-003-all
```

2. **事务型安装、状态查询与一键卸载还原**（仅向 `Skog/Content/Paks/` 投放或移除 `Skog-WindowsNoEditor_P.pak` 与安装日志，遇到未知第三方 `_P.pak` 或外部改动会自动中止保护）：

```powershell
python -X utf8 tools/install_patch.py install --game-dir $Game --patch-dir dist/full-zh-CN-003-all
python -X utf8 tools/install_patch.py status --game-dir $Game
python -X utf8 tools/install_patch.py uninstall --game-dir $Game
```

3. **实机手动验证建议路径（G3 冒烟清单）**：
   - 启动游戏观察主菜单（`新游戏`、`设置`、`快速存档槽`、`版本 `）字形清晰度与按钮边距；
   - 打开 `设置` 面板检查分辨率、帧率、视野开关及底部三行重置路径说明是否换行自然、无裁剪；
   - 点击 `新游戏` 观察序章划船独白（`在遥远的北方边地……`、船只漏水台词），上岸后与吹笛人、治安官、村里的傻子、先知、医生及发明家对话；
   - 按 `[J]` 检查日志面板（任务列表、物品、钥匙与右侧关卡标签）、按 `[M]` 检查大地图地名、按 `[Esc]` 检查暂停存档槽位与键位表；
   - 若方案 A（`full-ftext-zh-CN-002`）进游戏后字体已替换但文本仍为英文，说明引擎打包配置仅扫描 `Engine` 目标，可切换安装 `dist/full-ftext-zh-CN-002-dual` 对照确认。

## 公共离线检查（无需游戏与字体文件）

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

## 文档导航与许可边界

- 工程与格式：[技术说明](TECHNICAL.md) · [文件格式记录](docs/FILE_FORMATS.md) · [构建说明](BUILDING.md) · [踩坑与风险记录](docs/PITFALLS.md)
- 质量与规范：[翻译工作流](TRANSLATING.md) · [中文风格规范](locales/zh-CN/STYLE.md) · [术语表](locales/zh-CN/glossary.json) · [验收门禁](docs/ACCEPTANCE.md) · [已知问题](docs/KNOWN_ISSUES.md)

本仓库原创工具代码与工程文档采用 [MIT](LICENSE) 许可，原创中文译文采用 [CC BY-SA 4.0](LICENSE-translations.md) 许可。构建所用的思源黑体与霞鹜文楷屏幕阅读版遵循 SIL Open Font License 1.1（完整声明见 [assets/OFL-1.1.txt](assets/OFL-1.1.txt) 与 [许可与分发边界](LICENSING.md)）。本仓库不提交、不分发任何原版 `.pak`、`.uasset`、可执行文件或提取出的专有资产。
