# 许可与分发边界

本文档界定仓库内各类材料的许可归属与再分发边界；具体法律文本以根目录正式许可证与上游权利声明为准。

## 1. 许可划分总表

| 材料范围 | 适用条款 |
|---|---|
| 仓库内自研工具代码、测试与工程文档 | [MIT License](LICENSE) |
| 项目贡献者编写的原创中文译文与术语表 | [CC BY-SA 4.0](LICENSE-translations.md) |
| 后续引入的开源中文字体或第三方开源组件 | 遵循各自原始许可证与署名文件要求 |
| 原版《Northern Journey》可执行文件、`.pak`、`.uasset`、贴图、音频及英文源文本 | 归原权利人（Slid studio）所有，不在本项目开源许可授权范围内 |

## 2. 仓库与发布包红线

1. **禁止入库的专有内容**：原版 `Skog-WindowsNoEditor.pak`、`Skog.exe`、`Skog-Win64-Shipping.exe`、解包出的完整 `.uasset`/`.uexp`/`.ubulk`/`.umap`/`.ufont`、原版音频以及未获授权的商业字体一律禁止提交至 Git 仓库或上传至公共构建产物。
2. **混合翻译文件说明**：当翻译目录同时包含用于定位校验的英文原文片段与项目原创中文译文时，CC BY-SA 4.0 仅覆盖项目原创译文部分，不赋予任何人对原版游戏文本或资产的额外权利。
3. **第三方开源字体清单与分发区分**：
   - **Source Han Sans SC Regular 2.005**（`SourceHanSansSC-Regular.otf`，SHA-256 `f1d8611151880c6c336aabeac4640ef434fa13cbfbf1ffe82d0a71b2a5637256`，Adobe 出品，遵循 SIL Open Font License 1.1）
   - **LXGW WenKai Mono GB Screen**（`LXGWWenKaiMonoGBScreen.ttf`，SHA-256 `2cda8fb9db28d5b3f8928e464e4a7be9d137fab6e93acd04441b0358ce0c3b26`，LXGW / The Klee Project Authors 出品，遵循 SIL Open Font License 1.1）
   - 构建器在生成候选包时自动随包写入完整版权与许可证文件 [assets/OFL-1.1.txt](assets/OFL-1.1.txt)，且不修改原始字体内部表结构或保留字体名称。
   - **公开分发红线**：仅 `--locres-target game` 构建产物（如 `poc-zh-CN-001`，`contains_donor_engine_locres: false`）不含任何原版游戏包提取字节，满足独立补丁分发条件；`--locres-target both` / `engine` 产物因合并了本地原版 `Engine.locres` 条目，在 `build_manifest.json` 中显式标记 `redistributable_publicly: false`，仅供本机离线/实机排查使用，严禁公开上传分发。
