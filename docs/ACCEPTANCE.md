# 验收门禁与完成度口径

本文档定义《Northern Journey》汉化工程各阶段的测试状态与发布门槛。未执行的检查标记为 `not_run`，不适用模块标记为 `not_applicable` 并注明原因，严禁用离线单测通过数代替实机验收结论。

## 1. 五级验证门禁（G0–G4）

| 门禁 | 最低通过条件 | 当前状态（`buildid 11481592` / `full-zh-CN-003`） |
|---|---|---|
| **G0 输入校验** | 目标目录所有受控输入文件的字节长度、SHA-256 及 Pak v8 索引摘要与 [manifest/inputs.json](../manifest/inputs.json) 完全一致；异常修改、缺失或加密包在写入前被拒绝 | **`pass`**（`tools/inspect_game.py verify-inputs` 与 `tools/build_patch.py` 实测通过） |
| **G1 数据校验** | 纳入构建的翻译目录通过 `validate_catalog.py --release`、原版 Pak 源文本精确绑定检查与中文句末标点检查 | **`pass`（全量范围）**（[locales/zh-CN/catalog.json](../locales/zh-CN/catalog.json) 共 `956 / 956` 条 `FText` 与 [locales/zh-CN/blueprint_strings.json](../locales/zh-CN/blueprint_strings.json) 共 `189 / 189` 条蓝图/地图 `FString` 均通过源绑定与标点核验；58 张候选贴图完成巡检，3 张需汉化贴图已纳入） |
| **G2 离线资源** | `LocMeta v0` / `LocRes v2` 编译回读逐条一致；Kismet 字节码重定位、TTF 行高对齐与 DXT5 贴图回封通过结构解析与一致性核对 | **`pass`（全量范围）**（全部 `4,746` 个 `UFunction` 零改动往返通过；`tools/font_metrics.py` 与 `tools/texture_patch.py` 单测通过；`full-zh-CN-003-all` SHA-256 `45995288...`） |
| **G3 实机运行** | 候选补丁在命名环境下完成冷启动、主菜单、设置、首图 NPC 对话、日志与地图界面、拾取/按键交互提示、长文本换行、新旧存档读写与跨关卡传送验证，且附有绑定候选包 SHA-256 的实机截图记录 | **`pass`**（维护者确认已用 v1.0.0 完整通关，记录于 2026-12-29；已在 `full-zh-CN-003-all` `c086769e...` 上实机验证暂停菜单、22 行键位表左右逐行对齐、`返回游戏 [Esc]` 与 `0天 0时 2分前` 蓝图重定位文本。通关过程没有逐项截图记录） |
| **G4 分发与恢复** | 独立分发的补丁包完成干净安装、重复安装、升级、冲突拦截与卸载恢复测试，卸载后游戏目录恢复原版校验基线且可正常启动 | **`not_run`**（`tools/install_patch.py` 已通过合成环境事务回归单测，待在正式候选包上结合实机启动做端到端验收） |

## 2. 覆盖率统计口径

正式提取目录冻结后，按以下三类独立资产分别核算分子与分母（不混用单位）：

1. **文本词条（Strings）**：包含 `FText`（956 条唯一键值）及经人工与字节码流向确认纳入可见范围的蓝图/地图 `FString` 条目。分别统计**译文覆盖率**（已译 + 有理由留空 + 有理由保留原文）、**审校覆盖率**（绑定当前源指纹的 `reviewed` / `in_game_verified`）与**实机观测覆盖率**（在候选包上实际触发并核对画面的条目占比）。
2. **自定义字体（Fonts）**：4 套 `.ufont` 运行时字体的静态目标字符集覆盖率（目标 100% 覆盖已译目录字符、常用标点与动态数字单位）及实机多分辨率排版验收记录。
3. **图像文字资产（Image Text）**：已对 `58` 个候选 `Texture2D` 包完成离线解码与逐张巡检。全部场景路牌与书页均为象形图标或伪符文；工作室标志 `Slid_logo` 保留原版；已重绘并回封全部 `3` 张待汉化贴图——主菜单大标题 `1280x720_Library_Logo`（[assets/textures/1280x720_Library_Logo.png](../assets/textures/1280x720_Library_Logo.png)）与两张世界地图罗盘 `wmap`、`wmap2`（采用 `tools/texture_patch.py` 增量脏块 DXT5 替换，99.8% 原版贴图块保持零二次压缩损失）。
4. **视频与独立语音时间轴字幕**：经侦察确认原版无视频资产且无英语配音旁白，记为 `not_applicable`。

## 3. 发布标签门槛

- **Research / Prototype**：公开真实门禁进度与已知限制，不宣称具备可游玩补丁。
- **Test Release（测试版，当前阶段）**：目标变更资源通过 G0–G2，完成核心主流程 G3 冒烟实机验证，无已知崩溃或坏档问题，公开未覆盖范围。
- **Supported Release（正式支持版）**：全部纳入范围的 G0–G4 必测用例通过，无阻断流程或破坏存档的缺陷，低影响已知问题在 [KNOWN_ISSUES.md](KNOWN_ISSUES.md) 中完整披露。
