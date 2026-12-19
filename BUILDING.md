# 构建与验证流程

本文档管理《Northern Journey》本地化工程的输入准备、离线校验与构建规程。当前仓库处于侦察与工具链初始化阶段，仅提供只读输入核验、包体盘点与数据/文档检查命令；补丁包打包脚本将在最小概念验证（PoC）完成后接入。

## 1. 工程配置记录

| 项目 | 当前值 |
|---|---|
| 目标游戏与构建 | 《Northern Journey》Windows x64 Steam 版（AppID `1639790`，`buildid 11481592`） |
| 支持的输入清单 | [manifest/inputs.json](manifest/inputs.json) |
| 目标语言层 | `zh-CN`（语言规则独立存放在 `locales/zh-CN/`） |
| 运行环境要求 | Windows / Linux，Python 3.10+（无第三方 Python 依赖包），Git |
| 侦察与输入校验入口 | `tools/inspect_game.py`（工作目录为仓库根目录） |
| 计划补丁输出形态 | `dist/Skog-WindowsNoEditor_99_zhCN_P.pak`（尚未实现） |
| 可复现性目标 | 固定输入清单与确定性条目排序下的字节级可复现输出（待 G2 工具链阶段建档） |

## 2. 无需游戏文件的公共离线检查

在仓库根目录执行（PowerShell、cmd.exe 或 POSIX shell 均可）：

```powershell
python -X utf8 -m unittest discover -s tests -v
python -X utf8 tools/check_docs.py
python -X utf8 tools/check_doc_voice.py
python -X utf8 tools/validate_catalog.py examples/catalog.json --release
python -X utf8 tools/inspect_game.py --self-test
```

这组命令同时在 `.github/workflows/offline.yml` 中作为每次推送与合并请求的回归门禁执行，不依赖任何专有游戏文件。

## 3. 本机原版游戏 G0 核验与盘点

在不修改游戏目录任何字节的前提下，核对本机 Steam 游戏目录与 [manifest/inputs.json](manifest/inputs.json) 是否完全一致：

```powershell
# 完整 G0 校验（含 6.96 GB 主 Pak 全量 SHA-256 计算）
python -X utf8 tools/inspect_game.py verify-inputs --game-dir "C:\Program Files (x86)\Steam\steamapps\common\Northern journey"

# 快速索引校验（校验可执行文件全量 SHA-256 + Pak v8 尾部与 2.3 MB 索引区 SHA-256，不替代正式构建前的完整 G0 校验）
python -X utf8 tools/inspect_game.py verify-inputs --game-dir "C:\Program Files (x86)\Steam\steamapps\common\Northern journey" --quick-pak

# 扫描全部 9,292 个 Skog 资产包并输出统计摘要至忽略目录 work/
python -X utf8 tools/inspect_game.py inventory --game-dir "C:\Program Files (x86)\Steam\steamapps\common\Northern journey" --json-out work/recon_summary.json
```

路径包含空格或非 ASCII 字符时请保留双引号。本地提取临时文件、测试构建产物与诊断摘要一律写入 `.gitignore` 已忽略的 `work/`、`build/` 或 `dist/` 目录，提交前必须核对 `git status` 文件列表。
