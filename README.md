# 《北方之旅 (Northern Journey)》简体中文汉化补丁 · 地图系统 · 内置修改器

面向 Windows PC（Steam 版）《Northern Journey》（北方之旅，内部工程代号 `Skog`）的完整简体中文汉化与可选扩展工程，包含**全量简体中文汉化补丁**、**独立离线地形地图系统**与**独立中文内置修改器**三大解耦模块。
- **支持版本**：Windows x64 Steam 版（AppID `1639790`，`buildid 11481592`，Unreal Engine `4.22`）
- **测试情况**：v1.0.0 已完成完整通关测试（记录于 2026-12-29）

---

## 快速安装（推荐）

1. 前往本仓库右侧 [**Releases**](https://github.com/jyh9521/Northern-Journey-CN/releases) 页面，下载最新版 **`Northern-Journey-CN-AllInOne.zip`**。
2. 将压缩包内的 `Skog` 文件夹直接解压覆盖到游戏根目录，例如：
   ```text
   C:\Program Files (x86)\Steam\steamapps\common\Northern journey\
   ```
3. 启动游戏即可体验完整简体中文汉化与实时小地图/大地图系统。内置修改器默认隐藏且不开启任何修改项，不影响原版体验。

---

## 三大独立解耦模块

三个模块完全独立、互不耦合，玩家可按需自由组合、单独关闭或一键卸载：

| 模块 | 安装位置 | 核心特性 |
|---|---|---|
| **简体中文汉化补丁** | `Skog/Content/Paks/Skog-WindowsNoEditor_P.pak` | 全量文本、蓝图提示、滑索路线、键位名、字体与核心贴图完整汉化 |
| **独立地图系统 (`NJMap`)** | `Skog/Binaries/Win64/ue4ss/Mods/NJMap/` | 全部 20 个正式关卡 1024×1024 离线等高线地形图/洞窟结构图、实时小地图、全屏交互大地图、持久化探索足迹与地标标注 |
| **独立内置修改器 (`NJTrainer`)** | `Skog/Binaries/Win64/ue4ss/Mods/NJTrainer/` | DX11 ImGui 中文悬浮层，含无敌锁血、无限药水/弹药、飞行穿墙、武器解锁、关卡直达与原生控制台快捷指令（默认隐藏关闭） |

### 按需关闭或卸载单个模块
- **单独关闭地图或修改器**：编辑 `Skog/Binaries/Win64/ue4ss/Mods/mods.txt`，将对应行改为 `0` 即可：
  ```ini
  NJMap : 1      ; 改为 0 关闭地图系统
  NJTrainer : 1  ; 改为 0 关闭内置修改器
  ```
- **仅保留纯汉化补丁**：删除 `Skog/Binaries/Win64/dwmapi.dll` 与 `Skog/Binaries/Win64/ue4ss/` 文件夹即可。
- **卸载汉化补丁**：删除 `Skog/Content/Paks/Skog-WindowsNoEditor_P.pak` 即可恢复英文原版。

---

## 游戏内快捷键

| 快捷键 | 功能 |
|---|---|
| **`M`** | 呼出 / 关闭全屏交互大地图（滚轮缩放、左键拖拽、右键放置/清除自定义标记、悬停地标查看距离与高差、切换小地图四角位置） |
| **`N`** | 显示 / 隐藏实时小地图（默认左上角并自动避让原版 HUD，支持左上/右上/左下/右下四角切换并记忆设置，启动界面与主菜单自动隐藏） |
| **`Insert`** 或 **`F1`** | 呼出 / 隐藏内置修改器面板 |
| **`Esc`** | 关闭当前打开的大地图或修改器面板 |
| **`~`** 或 **`F10`** | 呼出 UE4 原生控制台 |

---

## 汉化内容总览

| 资源类别 | 覆盖范围 | 说明 |
|---|---|---|
| **标准 `FText` 词条** | **956 / 956（100%）** | 全量对话、日志、界面、设置项、物品与成就文本完整汉化（[locales/zh-CN/catalog.json](locales/zh-CN/catalog.json)） |
| **蓝图 / 地图 `FString` 提示** | **189 / 189（100%）** | 全部 `166` 条拾取/交互/教程提示与 `23` 条 `.umap` 滑索路线描述（[locales/zh-CN/blueprint_strings.json](locales/zh-CN/blueprint_strings.json)） |
| **键位名称汉化** | **完整覆盖** | UE 4.22 键盘与鼠标按键本地化名称（[locales/zh-CN/engine_keys.json](locales/zh-CN/engine_keys.json)） |
| **中文字体替换** | **4 / 4 套** | 思源黑体 Regular 2.005 + 霞鹜文楷等宽屏幕阅读版，经 `tools/font_metrics.py` 按原版 `hhea`/`OS/2` 行高比逐套对齐 |
| **图像文字贴图重绘** | **3 / 3 项** | 主菜单大标题（《北方之旅》）与两张世界地图罗盘方位字（北/东/南/西） |

---

## 开发者本地构建

本仓库支持完全确定性的本地构建（Python 3.10+ 与 Visual Studio 2022 C++ BuildTools）：

```powershell
$Game = "C:\Program Files (x86)\Steam\steamapps\common\Northern journey"

# 1. 构建完整汉化补丁 _P.pak
python -X utf8 tools/build_patch.py --game-dir $Game --quick-pak --locres-target both --blueprint-catalog locales/zh-CN/blueprint_strings.json --include-umap-strings --include-textures --out-dir dist/full-zh-CN-003-all

# 2. 离线生成全部 20 个关卡地形底图（输出至 trainer/maps/）
python -X utf8 tools/generate_maps.py

# 3. 编译共享 DX11 渲染宿主并打包独立模块及一体化发布包
python -X utf8 trainer/build_trainer.py

# 4. 本机事务型一键安装 / 卸载
python -X utf8 tools/install_patch.py install --game-dir $Game --patch-dir dist/full-zh-CN-003-all
python -X utf8 trainer/install_trainer.py install --game-dir $Game
```

---

## 文档导航与开源许可

- 工程与格式：[技术说明](TECHNICAL.md) · [文件格式记录](docs/FILE_FORMATS.md) · [构建说明](BUILDING.md) · [地图与修改器说明](trainer/README.md)
- 翻译与规范：[翻译工作流](TRANSLATING.md) · [中文风格规范](locales/zh-CN/STYLE.md) · [术语表](locales/zh-CN/glossary.json)

本仓库原创工具代码与工程文档采用 [MIT](LICENSE) 许可，原创中文译文采用 [CC BY-SA 4.0](LICENSE-translations.md) 许可。构建所用的思源黑体与霞鹜文楷屏幕阅读版遵循 SIL Open Font License 1.1（完整声明见 [assets/OFL-1.1.txt](assets/OFL-1.1.txt) 与 [许可与分发边界](LICENSING.md)）。本仓库源码不提交任何原版游戏资产或可执行文件。

---
[伯翎飞云](https://blog.blfy.cc/)
