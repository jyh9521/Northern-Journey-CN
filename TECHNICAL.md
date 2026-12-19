# 技术说明与侦察记录

本文档记录《Northern Journey》（Steam Windows x64）固定版本的逆向侦察事实、输入清单、资源分类与待验证假设。二进制结构细节归档于 [docs/FILE_FORMATS.md](docs/FILE_FORMATS.md)，质量门禁定义归档于 [docs/ACCEPTANCE.md](docs/ACCEPTANCE.md)。

## 1. 分析目标构建（G0 输入基线）

- 游戏与平台：《Northern Journey》（内部 UE4 工程名 `Skog`，开发商 Slid studio），Windows x64 Steam 版
- Steam 标识：AppID `1639790`，`buildid 11481592`
- 引擎构建：`++UE4+Release-4.22`（编译时间标识 `Jun 18 2019`）
- 输入清单文件：[manifest/inputs.json](manifest/inputs.json)
- 核验脚本：`tools/inspect_game.py`（Python 3.10+ 标准库实现）

| 相对路径 | 字节长度 | SHA-256 | 角色 |
|---|---:|---|---|
| `Skog.exe` | 336,384 | `cd60a1546f5700b72b90fd40408f5f98940d7baeefd378b553f70a980d9a235e` | 根目录启动引导器 |
| `Manifest_NonUFSFiles_Win64.txt` | 1,644 | `4c210d0d372bd9b1ed623ecf525ecae87100c591bb0f18a2f4dc52120dc8cc0f` | 非 UFS 文件清单 |
| `Skog/Binaries/Win64/Skog-Win64-Shipping.exe` | 48,723,968 | `16ce669234b8d21c06c8ee2c7c6d5129cc55c8fdc6cf23fc9ab9c71dc9269ac1` | 游戏主程序（Shipping） |
| `Skog/Content/Paks/Skog-WindowsNoEditor.pak` | 6,964,746,796 | `4e654964620a46b0f86d25e0c086916cf6908897314e85d7291f7cd64ed41cb7` | 主资源归档（Pak v8，索引 SHA-256 `fa4b7a89b60c5a3b9852cda60e15432ac46641f4addcac7edd6c9f2069f8bff6`） |

游戏安装目录中的 `Northern_Journey_OST/` 原声音乐与 `Engine/Extras/Redist/` 运行库安装器不参与本地化构建。

## 2. 资源清册

以下数据由 `python -X utf8 tools/inspect_game.py inventory` 对 `Skog-WindowsNoEditor.pak` 实测得出：

| 资源/模块 | 可见内容 | 编码与格式 | 依赖关系 | 范围状态 | 证据状态 |
|---|---|---|---|---|---|
| UMG / Actor `TextProperty` | 主菜单、设置面板、地图地名、暂停界面、日志标签、传送提示 | UE4 `FText`（`HistoryType::Base`，空命名空间 + 32 位十六进制键 + ASCII/UTF-16 源串） | `LocRes v2` 映射表 + 4 个自定义运行时字体 | `included`（372 条唯一键，593 处） | `verified` |
| 蓝图字节码 `EX_TextConst` | 全流程 NPC 对话、角色名、日志任务目标与物品描述、HUD 状态提示 | Kismet 字节码 `0x29 0x01`（`SourceString`、`Key`、`Namespace` 三元组） | `LocRes v2` 映射表 + 对应 UI 控件字体 | `included`（584 条唯一键，599 处；与上项合并去重后共 956 条） | `verified` |
| 蓝图独立 `EX_StringConst` | 拾取武器/弹药/药水提示、约 70 类按键交互后缀（`] to open` 等）、帧率警告、存档距今时间单位 | Kismet 字节码 `0x1F`（以 `\0` 结尾的 ASCII 字面量，经 `Concat_StrStr` / `Conv_StringToText` 输出） | 需转为 `EX_UnicodeStringConst`（`0x20` UTF-16LE）并重算函数字节码偏移与跳转目标 | `included`（仅限可见显示串；内部状态键必须排除，总计 385 条待分类） | `verified` |
| Actor 实例 `StrProperty` | 关卡内滑索目的地提示（属性名 `E_to_ride_`，共 21 种路线文本）与 `gate_kule` 的 `' life'` | `.umap` / `.uasset` 属性序列化 `FString` | 修改后需同步更新属性块 `Size`、`FObjectExport.SerialSize` 及同包后续导出偏移 | `included`（可见属性串；`BindingName`、`PropertyPath` 等内部属性排除） | `verified` |
| 自定义 UI 字体（4 套） | 菜单、HUD、对话、日志、武器栏文字渲染 | 4 个 `.ufont`（原始 TrueType `.ttf`）+ 4 个 `UFontFace` + 4 个 `UFont`（均为 `EFontCacheType::Runtime`） | Slate FreeType 运行时栅格化 | `included` | `verified` |
| 引擎后备字体 | 未指定自定义字体时的 Slate 后备字形 | `Engine/Content/Slate/Fonts/DroidSansFallback.ttf`（3,939,852 字节） | 引擎内置 `Roboto` 复合字体链 | `keep_source`（仅作兜底参考） | `verified` |
| 路牌、书页与标识贴图 | 关卡木质路牌（`*_skilt*`）、起始区书页（`Grotte_bok1..4_diffuse`）、菜单/标题标识（`logo2..4`）、区域地图底图 | `Texture2D`（路牌与书页多为 `PF_DXT1` + `.ubulk`，区域地图底图为内联 `PF_B8G8R8A8`） | 纹理替换包与全部 Mip 层级同步重生成 | `undetermined`（52 个候选包待导出图像逐一甄别是否存在英文文字） | `verified` |
| 过场视频与语音字幕 | 无独立视频文件；NPC 语音均为短促音效或无语义拟声词，语义完全由 `NPC_HUD` 文本承载 | 无 `.mp4`/`.bk2`/`.webm`；`SoundWave` 共 1,900 个音频资产 | 不涉及独立视频重混流或时间轴外挂字幕 | `not_applicable` | `verified` |
| 3D `TextRenderComponent` | 材质展示标签（`Concrete, Grime` 等 39 处） | 离线距离场字体渲染组件 | 全部位于未随正式流程加载的 `StarterContent/Maps/StarterMap.umap` | `excluded`（非正式关卡内容） | `verified` |

## 3. 核心逆向发现记录

### FND-001：主包体为无签名、无加密、无压缩的 Pak v8 归档

- **置信度**：`verified`
- **测试构建**：Steam `buildid 11481592`
- **方法与观测**：读取 `Skog-WindowsNoEditor.pak` 末尾 189 字节 `FPakInfo` 结构并解析索引区。观测到 `Magic = 0x5A6F12E1`、`Version = 8`、`bEncryptedIndex = 0`、`EncryptionKeyGuid = 0`；目录中不存在 `.sig` 签名校验文件。解析全部 `20,783` 条 `FPakEntry` 记录后确认 `compressed_entries = 0`、`encrypted_entries = 0`，挂载点为 `../../../`，精确消耗索引区全部 `2,328,301` 字节。
- **工程影响**：无需 AES 密钥或签名绕过补丁，无需修改 `Skog-Win64-Shipping.exe`；可直接向 `Skog/Content/Paks/` 投放带 `_P.pak` 后缀的高优先级补丁包覆盖目标文件，保留原版 6.96 GB 主包体只读不变。

### FND-002：原版未打包 `Game.locres`，但已配置 `Game` 本地化路径并原生支持 `LocRes v1/v2`

- **置信度**：`verified`
- **测试构建**：Steam `buildid 11481592`
- **方法与观测**：检查包内全部 `.locres` 与 `.ini` 文件。包内仅存在 `Engine`（版本 `2`，`ELocResVersion::Optimized_CRC32`，`7,062` 条词条、`730` 个命名空间）、`OnlineSubsystem`（版本 `1`，`ELocResVersion::Compact`，`24` 条词条）与 `OnlineSubsystemUtils` 三个 `en` 目录下的 `.locres`，不存在 `Skog/Content/Localization/Game/`。使用 `FCrc::StrCrc32<TCHAR>`（按每 UTF-16 代码单元 4 字节步进计算 IEEE 802.3 CRC32）对 `Engine.locres` 全部 `730` 个命名空间哈希与全部 `7,062` 个键哈希逐一核对，命中率均为 `100%`（`730/730` 与 `7062/7062`）。同时，`Engine/Config/BaseGame.ini` 明确配置了 `+LocalizationPaths=%GAMEDIR%Content/Localization/Game` 与 `DefaultCulture=en`，且主程序 `Skog-Win64-Shipping.exe` 内置 `_P.pak` 补丁挂载后缀识别。
- **工程影响**：`tools/locres.py` 与 `tools/build_patch.py` 已按实测 `LocRes v2` 规格生成 `Skog-WindowsNoEditor_P.pak`，并提供纯自研 `Game.locres`（`--locres-target game`）与本地合并 `Engine.locres`（`--locres-target both`）两种构建模式供 G3 实机对照确认。

### FND-003：游戏文本呈 `FText` 与蓝图 `FString` 双轨并存

- **置信度**：`verified`
- **测试构建**：Steam `buildid 11481592`
- **方法与观测**：对全部 `4,301` 个含逻辑、界面或地图导出的资产包逐导出块扫描。除 956 条标准 `FText` 外，开发者在大量交互蓝图中使用 `Concat_StrStr` 将按键名与 `EX_StringConst` 拼接后再调用 `Conv_StringToText` 送入 HUD（例如 `Startmap_Spakone.uexp` 中的 `+1 Portable Health flask`、`ArmbrostAmmo.uexp` 中的 ` Bear Crossbow bolt`、`Full Bear Crossbow bolts (Max `、各类机关蓝图中的 `] to open` / `] to pull lever`，以及 `.umap` 关卡实例上的 `E_to_ride_` 滑索路线描述）。
- **工程影响**：仅生成 `.locres` 只能汉化主菜单、大部分静态 UI、日志条目与 NPC 对话主体，无法覆盖拾取反馈、动态按键交互提示与滑索目的地提示。工具链必须同时包含 `LocRes v2` 生成器与针对白名单蓝图/地图字符串的 `.uasset`/`.uexp` 重写器。

### FND-004：蓝图内部使用挪威语与英语 `FString` 进行状态机、关卡名及存档比对

- **置信度**：`verified`
- **测试构建**：Steam `buildid 11481592`
- **方法与观测**：检查 `JournalHUD.uasset`、`PauseMenu.uasset`、`MultiLevelStore.uasset` 及多个敌人/机关蓝图的名称表与字节码字面量。`JournalHUD` 存在 `CallFunc_EqualEqual_StrStr_ReturnValue` 至 `ReturnValue15` 以及 `CallFunc_GetCurrentLevelName_ReturnValue`，字节码中的 `'StartMap'`、`'Gronnskog'`、`'Gravhauger'`、`'Fjelldal'`、`'Drommeskog'`、`'0_SaveGame'`、`'GameSave'`、`'Quest22'`、`'AllDead'`、`'Angrep'`、`'Ferdig'` 等字符串直接参与逻辑分支判断、关卡跳转与 `CSWAutoSaveAndLoadSystem` 存档读写。
- **工程影响**：严禁对 `EX_StringConst` 或 `StrProperty` 做无差别全局提取替换。蓝图字符串提取必须基于指令上下文（仅提取流入 `SetText`、`Conv_StringToText` 或已知显示变量的字符串）建立显式白名单，确保存档与任务触发逻辑 100% 兼容原版。

### FND-005：全部 11 个 UI 控件蓝图均使用 4 套 `EFontCacheType::Runtime` 动态 TrueType 字体

- **置信度**：`verified`
- **测试构建**：Steam `buildid 11481592`
- **方法与观测**：解析 `Skog/Content/FirstPersonBP/Blueprints/` 下的 `01_biologic_Font1`、`ArchitectsDaughter-Regular_Font`、`EagleLake-Regular_Font`、`Milonga-Regular_Font` 四个 `UFont` 资产及其关联 `UFontFace` 与 `.ufont`。四个 `.ufont` 头部均为 `00 01 00 00` 标准 TrueType 字体，文件体积在 `15,944` 至 `207,368` 字节之间（仅含拉丁字符集），且 `UFont` 均标记为 `EFontCacheType::Runtime`。进一步检索 `Skog-Win64-Shipping.exe` 静态链接的 FreeType 模块表，确认同时编译启用了 `truetype`、`cff`、`sfnt`、`psaux` 与 `pshinter` 驱动。
- **工程影响**：运行时字体槽位既支持 TrueType（`.ttf`）也支持 OpenType CFF（`.otf`）。`poc-zh-CN-001` 已将技术计数/地图字体 `01_biologic.ufont` 映射为 `SourceHanSansSC-Regular.otf`，将对话、菜单与手写日志三套字体映射为 `LXGWWenKaiMonoGBScreen.ttf`，待实机核验行距与边距。

### FND-006：Kismet 字节码字符串转写为中文时需同步修正函数内与跨函数虚拟偏移

- **置信度**：`verified`（已通过 `Messenger_JumpRun.uexp`、`Slynge_Pickup.uexp` 与 `NPC_HUD.uexp` 的 `UFunction` 原始字节反汇编证实）
- **测试构建**：Steam `buildid 11481592`
- **方法与观测**：解构 `UFunction` 导出块确认：头部依次存储属性区、`SuperStruct`（`s32`）、`Children` 数组（`s32 Count` + `Count * 4` 字节）、64 位内存字节码长度 `ScriptBytecodeSize`（`s32`）与磁盘序列化长度 `ScriptStorageSize`（`s32`）。不仅同一函数内的 `EX_Jump`（`0x06`）、`EX_JumpIfNot`（`0x07`）、`EX_PushExecutionFlow`（`0x49`）使用 VM 内存偏移，而且同一蓝图类中的事件桩函数（如 `ReceiveBeginPlay`、`ReceiveTick`、`BndEvt__*`）在调用 `ExecuteUbergraph_*` 时传入的 `EntryPoint`（`EX_IntConst` `0x1D`），以及延时节点 `FLatentActionInfo` 结构体中的 `Linkage` 整数字段，同样直接硬编码了目标指令在 `ExecuteUbergraph_*` 内的 VM 内存偏移。
- **工程影响**：后续蓝图字节码回写器在将 `EX_StringConst`（`0x1F`）重编码为 `EX_UnicodeStringConst`（`0x20`）时，必须以整个蓝图包为单位构建 `ExecuteUbergraph_*` 的指令边界偏移映射表，同步修正函数内部跳转、兄弟桩函数调用入口 `EntryPoint` 以及 `FLatentActionInfo.Linkage`。

## 4. 待解问题与下一步验证项

1. **PoC 验证项 1（`Game.locres` 自动挂载）**：在 `_P.pak` 中放置 `Skog/Content/Localization/Game/Game.locmeta` 与 `Skog/Content/Localization/Game/en/Game.locres` 后，实机确认 `StartHud` 主菜单按钮与首张地图 NPC 对话是否直接显示中文；同时对比并入 `Engine.locres` 的备选路径。
2. **PoC 验证项 2（4 套字体度量适配）**：按原版 4 套字体的视觉气质（科技像素风 `01_biologic`、手写笔记风 `ArchitectsDaughter`、奇幻衬线风 `EagleLake`、装饰衬线风 `Milonga`）选取合规开源中文字体合并 `.ufont`，在 1080p 与 4K 分辨率下实机检查行距、基线偏移及按钮/日志槽位是否发生裁剪。
3. **PoC 验证项 3（图像文字贴图排查）**：编写离线贴图预览脚本（仅输出至本地忽略目录 `work/`），逐张人工核查 52 个路牌、书页、地图及标题 `Texture2D` 候选包，冻结最终 `included` 图像文字清单。
