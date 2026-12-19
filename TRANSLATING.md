# 翻译与审校工作流

本项目将通用解包回写工具与语言层严格分离。简体中文译文、术语表与文风约定统一存放在 `locales/zh-CN/` 目录下。

## 1. 数据字段与状态不变量

正式翻译目录遵循 `tools/validate_catalog.py` 校验的 JSON 结构（合成参考样例见 `examples/catalog.json`）：

- 每条记录绑定稳定 `id`（对于 `FText` 采用 `ftext:<namespace>:<32位GUID>`；对于蓝图与地图字符串采用包路径加导出名与语义槽位标识，禁止仅用不稳定的行号）、源资产路径 `resource`、场景/说话人说明 `context`、文本角色 `text_role`（`story`、`dialogue`、`other`、`unknown`）、精确原文 `source` 及其 UTF-8 字节 SHA-256 指纹 `source_sha256`。
- `disposition` 严格区分四种处置状态：
  - `untranslated`：`target` 必须为 `null`，`review` 只能为 `draft` 或 `needs_review`。
  - `translated`：`target` 为非空译文字符串。
  - `intentional_empty`：有意留空，`target` 为 `""` 且 `reason` 必填。
  - `keep_source`：有意保留原文（如版本号前缀 `v. `、分辨率 `1366 x 768` 等），`target` 与 `source` 完全一致且 `reason` 必填。
- 源文本发生任何变动时，`source_sha256` 与 `review_source_sha256` 不再一致，校验器会自动拦截过期审校记录。

## 2. 本作翻译技术注意事项

1. **保护换行与按键拼接结构**：
   - 原版对话与日志大量使用 `\r\n\r\n` 分隔自然段（如 `Startmap_Idioten` 与 `Startmap_Spakone`），地图按钮存在手动缩进换行（如 `' Trilobite\r\n       Tomb'`），翻译时需结合目标 UI 宽度保留合理的段落层级。
   - 蓝图交互提示大量采用运行时按键名拼接，如 `'[' + KeyName + '] to open'` 或 `'Have you forgotten which key does what? [' + KeyName + "] and select 'Show current keybind'"`。翻译此类前后缀分片时，必须成对核对同一蓝图函数的拼接顺序，保留方括号 `[`、`]` 与必要的间距，不得破坏按键名插槽。
2. **区分内部标识与可见文本**：
   - 严禁翻译关卡内部名（`StartMap`、`Gronnskog`、`Fjelldal` 等）、存档槽位名（`0_SaveGame` 等）以及任务状态标记（详见 [TECHNICAL.md](TECHNICAL.md) 中的 `FND-004`）。
3. **挪威民俗与地名统一**：
   - 本作背景深植于挪威民间传说与峡湾地貌（如 `Nøkk` / `Nokkpond` 水妖池塘、`Mare` / `Marebog` 梦魇沼泽、`Draugen`、`Troll`、`Nidhogg` 尼德霍格、`Feda fjord` 费达峡湾），批量翻译前需在 `locales/zh-CN/` 建立统一术语表，避免同一地名在地图、日志、路牌与对话中出现不同译法。
4. **中文标点与审校**：
   - 所有中文词条必须先确认 `text_role`，再按 [locales/zh-CN/STYLE.md](locales/zh-CN/STYLE.md) 执行句末标点检查。初稿完成后必须结合说话人身份与实机画面逐条复核，未审校初稿不得标记为 `reviewed` 或 `in_game_verified`。
