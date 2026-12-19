# 《Northern Journey》简体中文汉化工程

面向 Windows PC（Steam 版）《Northern Journey》（北方之旅，内部工程代号 `Skog`）的本地化工程仓库，包含输入身份校验清单、UE 4.22 Pak v8 只读侦察工具、翻译数据契约校验器以及逆向格式档案。原版游戏文件需由玩家自行从正版渠道获取。

> [!NOTE]
> **当前处于侦察与工具链初始化阶段（Research / Prototype），尚未生成可游玩的汉化补丁包。** 已完成固定 Steam 版本（`buildid 11481592`）的 G0 输入校验基线、包体结构解构与全量文本存储机制盘点；最小概念验证（PoC）提取重打包与实机渲染测试尚未执行。

## 目标版本与输入基线

当前仅针对以下固定输入建立字节级校验（详细文件大小与 SHA-256 见 [manifest/inputs.json](manifest/inputs.json) 与 [技术说明](TECHNICAL.md)）：

- 平台与发行渠道：Windows x64 Steam 版（AppID `1639790`，`buildid 11481592`）
- 引擎版本：Unreal Engine `4.22`（`++UE4+Release-4.22`）
- 核心包体：`Skog/Content/Paks/Skog-WindowsNoEditor.pak`（Pak v8，无 `.sig` 签名、无索引加密、无条目压缩，共 `20,783` 个条目）

其他商店分支、历史构建或已安装第三方修改的目录均按未验证输入处理，由 `tools/inspect_game.py` 在只读预检阶段直接拒绝。

## 侦察结论与资源盘点摘要

通过 `tools/inspect_game.py` 对 `9,292` 个 `Skog/` 资产包进行静态解析，游戏内的可见文本与渲染资源分布如下（完整证据链见 [TECHNICAL.md](TECHNICAL.md) 与 [文件格式记录](docs/FILE_FORMATS.md)）：

| 资源类别 | 盘点规模 | 存储与渲染机制 | 当前状态 |
|---|---:|---|---|
| 序列化 `FText` 属性 | 372 条唯一键值（593 处引用） | UMG 控件与 Actor 的 `TextProperty`（32 位十六进制 GUID 键） | 已盘点，待提取 |
| 蓝图字节码 `EX_TextConst` | 584 条唯一键值（599 处引用） | Kismet 字节码 `0x29 0x01` 本地化字面量（含 NPC 对话、日志条目） | 已盘点，待提取 |
| 合并唯一 `FText` 条目 | **956 条** | 原生配置已包含 `%GAMEDIR%Content/Localization/Game`，可通过 `LocRes v2` 映射 | 待 PoC 实机验证 |
| 蓝图独立 `EX_StringConst` | 385 条唯一字符串（715 处） | 含拾取提示、按键交互后缀（如 `] to open`）与内部状态键混存 | 待按语境分离显示串与内部键 |
| 序列化 `StrProperty` | 118 组唯一键值（365 处） | 含索道交互描述 `E_to_ride_`（21 类路线名）及存档/关卡内部名 | 待按属性白名单提取 |
| 自定义运行时字体 | 4 个 `.ufont` | 原始 TrueType 字体，对应 `UFont` 均为 `EFontCacheType::Runtime` | 待合并中文字形并测试排版 |
| 候选图像文字贴图 | 52 个 `Texture2D` 包 | 路牌（`*_skilt*`）、书页（`Grotte_bok*`）、地图与菜单标识 | 待逐张核查英文像素文字 |
| 3D `TextRenderComponent` | 39 处（全部位于模板演示图） | 仅存在于未使用的 `StarterContent/Maps/StarterMap.umap` | 正式关卡不涉及 |

## 离线检查与本地验证命令

以下命令在仓库根目录执行，依赖 Python 3.10+ 标准库（当前在 Windows + Python 3.14 环境下验证），无需第三方 Python 包，也不会启动或修改游戏文件。

1. 运行合成单元测试、文档链接检查、文档作者口吻检查与参考目录校验：

```powershell
python -X utf8 -m unittest discover -s tests -v
python -X utf8 tools/check_docs.py
python -X utf8 tools/check_doc_voice.py
python -X utf8 tools/validate_catalog.py examples/catalog.json --release
python -X utf8 tools/inspect_game.py --self-test
```

2. 若本机已安装目标 Steam 版游戏，可对游戏目录执行只读 G0 输入校验与包体资源盘点（将路径替换为本机安装目录）：

```powershell
python -X utf8 tools/inspect_game.py verify-inputs --game-dir "C:\Program Files (x86)\Steam\steamapps\common\Northern journey"
python -X utf8 tools/inspect_game.py inventory --game-dir "C:\Program Files (x86)\Steam\steamapps\common\Northern journey" --json-out work/recon_summary.json
```

`examples/catalog.json` 仅用于验证数据契约与中文句末标点规则的合成样例，不代表本作已完成任何游戏文本翻译或实机验收。

## 后续工程路线

1. **最小概念验证（PoC）**：构建挂载优先级更高的补丁包 `Skog-WindowsNoEditor_99_zhCN_P.pak`，打包替换后的运行时中文字体（4 个 `.ufont`）、测试用 `Game.locres`（覆盖主菜单与首张地图 NPC 对话）以及单条蓝图 `FString` 交互提示，在实机验证渲染、换行与存档兼容性。
2. **双轨提取与回写工具链**：为 956 条 `FText` 建立 `LocRes v2` 生成器；为玩家可见的 `EX_StringConst`（转写为 `EX_UnicodeStringConst` 并同步维护 `Function` 虚拟字节码跳转偏移）与 `E_to_ride_` 等 `StrProperty` 建立精确白名单回写器，严禁触碰 `EqualEqual_StrStr` 任务/关卡/存档内部标识。
3. **翻译、审校与图像本地化**：按 [翻译工作流](TRANSLATING.md) 与 [中文风格规范](locales/zh-CN/STYLE.md) 建立 `locales/zh-CN/` 正式目录，并对路牌、书页及标题贴图按需重绘。

## 文档导航与许可边界

- 工程与格式：[技术说明](TECHNICAL.md) · [文件格式记录](docs/FILE_FORMATS.md) · [构建说明](BUILDING.md) · [踩坑与风险记录](docs/PITFALLS.md)
- 质量与规范：[翻译工作流](TRANSLATING.md) · [中文风格规范](locales/zh-CN/STYLE.md) · [验收门禁](docs/ACCEPTANCE.md) · [已知问题](docs/KNOWN_ISSUES.md)

本仓库原创代码与工程文档采用 [MIT](LICENSE) 许可，原创译文采用 [CC BY-SA 4.0](LICENSE-translations.md) 许可。第三方字体、工具与原版游戏资产遵循各自原始权利与条款，详见 [许可与分发边界](LICENSING.md)。本仓库不提交、不分发任何原版 `.pak`、`.uasset`、可执行文件或提取出的完整专有资产。
