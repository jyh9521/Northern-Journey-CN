# 文件格式记录

本文档记录在《Northern Journey》Steam `buildid 11481592`（Unreal Engine 4.22）上实测确认的二进制格式规格。所有多字节整数均为小端序（Little-Endian）。

## 1. UE 4.22 Pak v8 归档（`Skog-WindowsNoEditor.pak`）

- **置信度**：`verified`（由 `tools/inspect_game.py` 完整解析 `20,783` 条记录且无剩余未消费字节）
- **通用字符串表示（`FString`）**：开头为 `s32 Length`。`Length == 0` 表示空串；`Length > 0` 表示后续紧跟 `Length` 字节 UTF-8/ASCII 数据（含末尾 `0x00`）；`Length < 0` 表示后续紧跟 `(-Length) * 2` 字节 UTF-16LE 数据（含末尾 `0x0000`）。

### 1.1 尾部结构 `FPakInfo`（固定 189 字节，位于 `EOF - 189`）

| 相对尾部偏移 | 大小 | 类型 | 字段名 | 实测原版值与说明 |
|---:|---:|---|---|---|
| `0x00` | 16 | `bytes[16]` | `EncryptionKeyGuid` | 全 `0x00`（未启用密钥槽） |
| `0x10` | 1 | `u8` | `bEncryptedIndex` | `0x00`（索引未加密） |
| `0x11` | 4 | `u32` | `Magic` | `0x5A6F12E1` |
| `0x15` | 4 | `u32` | `Version` | `8`（`PakFile_Version_FnameBasedCompressionMethod`） |
| `0x19` | 8 | `s64` | `IndexOffset` | `6962418306`（索引区起始绝对文件偏移） |
| `0x21` | 8 | `s64` | `IndexSize` | `2328301`（索引区字节长度） |
| `0x29` | 20 | `bytes[20]` | `IndexHash` | 索引区原始字节的 SHA-1 摘要 |
| `0x3D` | 128 | `bytes[128]` | `CompressionMethods` | 4 个固定 32 字节 ASCII 压缩算法名槽位（原版全 `0x00`） |

### 1.2 索引区与局部文件头 `FPakEntry`（Pak v8 无压缩布局）

索引区起始为 `FString MountPoint`（原版为 `"../../../"`）与 `s32 NumEntries`（原版为 `20783`），随后连续排列每条记录的 `FString Filename` + `FPakEntry`：

| 字段顺序 | 大小 | 类型 | 字段名 | 说明 |
|---|---:|---|---|---|
| 1 | 8 | `s64` | `Offset` | 索引区中为文件在 `.pak` 内的绝对偏移；文件数据前的局部头中恒为 `0` |
| 2 | 8 | `s64` | `CompressedSize` | 压缩后字节数（无压缩时等于 `UncompressedSize`） |
| 3 | 8 | `s64` | `UncompressedSize` | 原始文件字节数 |
| 4 | 1 | `u8` | `CompressionMethodIndex` | UE 4.22 Pak v8 中为 **1 字节** `u8`（`0` 表示无压缩；注意 UE 4.23+ 改为 4 字节 `u32`） |
| 5 | 20 | `bytes[20]` | `Hash` | 条目载荷字节的 SHA-1 摘要 |
| 6 | 变长 | 可选数组 | `CompressionBlocks` | 仅当 `CompressionMethodIndex != 0` 时存在：`s32 Count` + `Count * 16` 字节 |
| 7 | 1 | `u8` | `Flags` | 加密与删除标志位（原版恒为 `0x00`） |
| 8 | 4 | `u32` | `CompressionBlockSize` | 无压缩条目中恒为 `0` |

无压缩条目在数据区的布局为：`50` 字节局部 `FPakEntry` 头 + `UncompressedSize` 字节原始资产内容。补丁包采用标准命名 `Skog-WindowsNoEditor_P.pak` 时，前缀匹配主包项目平台名且末尾 `_P.pak` 触发 `FPakPlatformFile::GetPakOrderFromPakFilePath` 的补丁优先级加成，在相同虚拟挂载路径下覆盖原版同名资产。

## 2. UE 4.22 本地化元数据与资源表（`.locmeta` / `.locres`）

- **置信度**：`verified`（基于包内 `Engine.locmeta` 与 `en/Engine.locres` 实测确认）

### 2.1 `LocMeta`（版本 0）

- `0x00..0x0F`：16 字节魔数 `4F EE 4C A1 68 48 55 83 6C 4C 46 BD 70 DA 50 7C`
- `0x10`：`u8 Version = 0`
- `0x11`：`FString NativeCulture`（`"en"`）
- 后续：`FString NativeLocRes`（例如 `"en/Game.locres"`）

### 2.2 `LocRes`（版本 1 `Compact` 与版本 2 `Optimized_CRC32`）

原版包内同时存在版本 `1`（`OnlineSubsystem.locres`）与版本 `2`（`Engine.locres`）；`tools/locres.py` 统一编译输出版本 `2`（`ELocResVersion::Optimized_CRC32`）：

- `0x00..0x0F`：16 字节魔数 `0E 14 74 75 67 4A 03 FC 4A 15 90 9D C3 37 7F 1B`
- `0x10`：`u8 Version = 2`
- `0x11..0x18`：`s64 LocalizedStringArrayOffset`（去重译文字符串池的文件偏移）
- `0x19..0x1C`：`u32 EntriesCount`（总词条计数；仅 `Version >= 2` 存在）
- `0x1D..`：`u32 NamespaceCount`，每个命名空间含 `FTextKey Namespace`（`Version >= 2` 时为 `u32 StrHash` + `FString Str`，`Version == 1` 时仅 `FString Str`）、`u32 KeyCount`，随后每个键含 `FTextKey Key`、`u32 SourceStringHash` 以及 `s32 LocalizedStringIndex`。
- 尾部字符串池：`u32 StringCount`，每项在 `Version == 2` 下为 `FString DisplayString`（非 ASCII 字符串必须采用负长度 UTF-16LE 编码）+ `s32 RefCount`（`Version == 1` 无 `RefCount`）。
- **哈希算法实测验证**：`StrHash` 与 `SourceStringHash` 均使用 `FCrc::StrCrc32<TCHAR>`（空串返回 `0`；非空串将每个 UTF-16LE 代码单元扩展为 4 字节小端无符号整数喂入标准 `0xEDB88320` CRC32）。该实现已在原版 `Engine.locres` 的全部 `730` 个命名空间与 `7,062` 个键上完成 100% 匹配验证。

## 3. Cooked 无版本化资产包（`.uasset` / `.uexp` / `.umap`）

- **置信度**：`verified`
- 原版所有资产包在打包（Cook）时剥离了引擎版本号（`FileVersionUE4 == 0`，`LegacyFileVersion == -7`），拆分存储为头部索引文件 `.uasset`（或 `.umap`）、序列化导出体 `.uexp`（末尾附加 4 字节包魔数 `C1 83 2A 9E`）及大块原始贴图/音频数据 `.ubulk`。
- `FObjectExport` 在本游戏 UE 4.22 架构下固定每项 **104 字节**，其中偏移 `+24` 为 `u32 ObjectFlags`、`+28` 为 `s64 SerialSize`、`+36` 为 `s64 SerialOffset`（以 `.uasset` 起始为基准的逻辑合并偏移，对应 `.uexp` 内的实际偏移为 `SerialOffset - TotalHeaderSize`）。
- 任一导出块大小变化 `delta` 时，必须同步更新：
  1. 该导出块的 `SerialSize`；
  2. 同一包内所有排在其后的导出块的 `SerialOffset`（均加上 `delta`）；
  3. `.uexp` 尾部 `C1 83 2A 9E` 保持在文件最后 4 字节。

## 4. 文本与字体内部结构

### 4.1 属性区 `FText`（`ETextHistoryType::Base = 0`）

`u32 Flags` + `s8 HistoryType (0x00)` + `FString Namespace` + `FString Key`（32 位大写十六进制 GUID）+ `FString SourceString`。

### 4.2 Kismet 字节码文本与字符串操作码

在 `Function` 导出块的脚本字节码区内：

- `EX_TextConst`（`0x29`）后接子类型 `0x01`（`EBlueprintTextLiteralType::LocalizedText`），依次嵌入三个字符串操作码：`SourceString`、`LocalizationKey`、`LocalizationNamespace`（每个子串以 `0x1F` 单字节 `\0` 结尾或 `0x20` UTF-16LE `\0\0` 结尾）。
- `EX_StringConst`（`0x1F`）：后接以 `0x00` 结尾的 Latin-1/ASCII 字节序列，无长度前缀。
- `EX_UnicodeStringConst`（`0x20`）：后接以 `0x00 0x00` 结尾的 UTF-16LE 字节序列，无长度前缀。

### 4.3 运行时字体包（`.ufont` + `UFontFace` + `UFont`）

- `01_biologic.ufont`、`ArchitectsDaughter-Regular.ufont`、`EagleLake-Regular.ufont`、`Milonga-Regular.ufont` 均为无额外封装头的标准 TrueType（`00 01 00 00`）字体文件。
- `UFontFace`（如 `01_biologic.uasset`）仅记录编辑器导入源路径 `SourceFilename` 与加载策略，引擎在 Cook 后按同名 `.ufont` 路径直接从 Pak 读取字体字节流。
- `UFont`（如 `01_biologic_Font1.uasset`）的 `FontCacheType` 均为 `EFontCacheType::Runtime`，由 Slate 内置 FreeType 在运行时动态栅格化字形。
