# 踩坑记录与逆向风险防范

本文档记录在《Northern Journey》（UE 4.22 / `Skog`）逆向分析与工具开发中的关键技术陷阱，供后续开发提取与打包工具时对照核查。

## PIT-001：UE 4.22 Pak v8 的 `CompressionMethodIndex` 为 1 字节 `u8` 而非 4 字节 `u32`

- **现象**：按 UE 4.23+ 的 Pak v8+ 结构将 `FPakEntry` 中的 `CompressionMethodIndex` 当作 4 字节 `u32` 读取时，首条记录之后立即错位 3 字节，导致后续条目误判为包含数百万个压缩块并抛出缓冲区越界异常。
- **原因**：UE 4.22 引入 `PakFile_Version_FnameBasedCompressionMethod`（版本号 `8`）时，`CompressionMethodIndex` 序列化宽度为 **1 字节** `u8`（无压缩条目头总长 `8+8+8+1+20+1+4 = 50` 字节）；直到 UE 4.23（同为版本 8 子变体及版本 9+）才扩展为 4 字节 `u32`。
- **防范措施**：`tools/inspect_game.py` 已显式按 `<qqqB` 解析并在索引末尾强制校验 `off == len(idx_bytes)`；后续 `_P.pak` 打包器也必须输出 50 字节标准的 UE 4.22 Pak v8 条目头，否则游戏启动挂载补丁包时会直接崩溃。

## PIT-002：蓝图内部逻辑键与可见提示共用 `EX_StringConst`

- **现象**：在 `Function` 字节码中，既有 `'\r\n          + 25 Health'`、`'] to open'` 等玩家可见拼接文本，也有 `'StartMap'`、`'Gronnskog'`、`'0_SaveGame'`、`'Quest22'`、`'AllDead'`、`'Angrep'` 等内部控制字符串。
- **风险**：若误将关卡名、任务标记或存档槽位字符串翻译为中文，会导致 `JournalHUD` 中的 `EqualEqual_StrStr` 任务匹配全部失效、跨地图传送失败以及既有存档无法读取。
- **防范措施**：禁止全量导出 `EX_StringConst` 供直接翻译；提取器必须追踪字节码调用链或维护经审计的包+偏移/语义槽位白名单，并为内部键编写回归断言。

## PIT-003：`EX_StringConst` 转 `EX_UnicodeStringConst` 会改变 Kismet VM 虚拟偏移

- **现象**：在 UE4 蓝图虚拟机中，`EX_StringConst`（`0x1F`）仅按 Latin-1 单字节解码，直接写入 UTF-8 多字节中文会在游戏内显示为乱码；必须切换操作码为 `EX_UnicodeStringConst`（`0x20`，UTF-16LE 双字节以 `0x0000` 结尾）。
- **风险**：`UFunction` 内的 `EX_Jump`、`EX_JumpIfNot`、`EX_PushExecutionFlow` 使用反序列化后的 VM 内存字节偏移（并非简单的磁盘文件偏移，因为对象指针与属性引用在 64 位内存中占 8 字节而在磁盘索引中占 4 字节，但 `0x1F` 与 `0x20` 字面量本身在磁盘与 VM 内存中占用的字节数均随字符串长度线性伸缩）。若修改字符串长度后未同步重算函数内跨越该字面量的所有 VM 跳转偏移及 `ScriptBytecodeSize` / `ScriptStorageSize`，执行蓝图分支时会跳入指令中间导致非法字节码崩溃。
- **防范措施**：回写器必须完整解析 `UFunction` 字节码中的每条 Kismet 操作码，分别累计序列化磁盘偏移与 64 位内存虚拟偏移，精确修正所有跨越修改点的跳转目标，并在 G2 门禁中对原版全部函数执行“反汇编 → 无编辑重编码 → 字节完全一致”往返校验。

## PIT-004：`FirstPersonExampleMap.umap` 是正式游戏关卡，不可当作引擎模板废弃图跳过

- **现象**：包内存在 `Skog/Content/FirstPersonBP/Maps/FirstPersonExampleMap.umap`（`.umap` 1.65 MB + `.uexp` 36.8 MB）。
- **核实结果**：开发者直接基于 UE4 第一人称模板地图改建了正式流程关卡（`JournalHUD` 字节码中存在对 `'FirstPersonExampleMap'` 的显式关卡名判断，且图内包含 `one-way line out of snake pit` 等正式滑索实例属性）。与之相反，`Skog/Content/StarterContent/Maps/StarterMap.umap` 才是未使用的引擎材质展示图。
- **防范措施**：提取地图实例属性（如 `E_to_ride_`）时必须包含 `FirstPersonExampleMap.umap`，仅将 `StarterContent/Maps/*` 列入排除列表。
