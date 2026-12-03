# PDF、Markdown、TXT 统一解析与结构化切块设计

## 背景

系统只接受 PDF、Markdown 和 TXT 文档。当前 PDF 通过 MinerU 生成标题、正文、列表、表格和图片等结构化 Block；Markdown 与 TXT 仅按空行拆分为普通文本 Block。这导致 `StructuredChunker` 在非 PDF 文档上缺少结构输入，实际效果退化为段落、句子乃至 token 兜底切分。

本次改进不扩展新的文件格式，而是为现有三种格式建立明确的解析器分流、统一中间模型和共享结构化切块策略。

## 目标

- 继续只允许 `.pdf`、`.md`、`.txt`。
- PDF、Markdown、TXT 分别由专用解析器处理。
- 三种解析器统一输出 `ParsedDocument` 与 `DocumentBlock`。
- 一个共享 `StructuredChunker` 根据 Block 类型切分，不为每种文件复制一套切块器。
- token 仅作为大小预算和最终兜底，不作为首选边界。
- 保留原文定位信息：PDF 使用页码，Markdown/TXT 使用行号。
- 修复结构化切块中已配置但未生效的 overlap。
- 通过策略版本升级防止新旧切块结果被错误复用。

## 非目标

- 不支持 DOCX、HTML、XLSX、PPTX 等其他格式。
- 不在本阶段引入 embedding 相似度或 LLM 语义边界判断。
- 不用 OCR 推断 TXT 或 Markdown 中不存在的图片内容。
- 不为 PDF、Markdown、TXT 分别维护完整切块器。

## 总体架构

```text
文件扩展名校验（PDF / MD / TXT）
                  │
         DocumentParserRegistry
                  │
     ┌────────────┼────────────┐
     │            │            │
MinerUParser  MarkdownParser  TextParser
     │            │            │
     └────────────┼────────────┘
                  │
        ParsedDocument + DocumentBlock[]
                  │
          标准化与契约校验
                  │
       Shared StructuredChunker v2
                  │
          Chunk → Embedding → ES
```

解析器负责识别源格式的语法结构；切块器负责将标准结构组织成适合检索的 chunk。切块器不得依赖 Markdown AST 或 MinerU 原始响应。

## 统一文档模型

### ParsedDocument

```python
@dataclass(frozen=True)
class ParsedDocument:
    filename: str
    file_type: str
    blocks: list[DocumentBlock]
    parsed_text: str
    warnings: list[str]
    raw_outputs: list[dict[str, Any]]
    processing_trace: list[dict[str, Any]]
```

### DocumentBlock

```python
@dataclass(frozen=True)
class DocumentBlock:
    block_id: str
    block_index: int
    block_type: str
    text: str
    page_number: int | None
    line_start: int | None
    line_end: int | None
    metadata: dict[str, Any]
```

`page_number` 继续兼容现有 PDF 与 Elasticsearch 页码字段；Markdown/TXT 使用 `line_start`、`line_end`。后续若需要更复杂定位，可再引入独立 `SourceSpan`，本阶段不增加额外层级。

标准 `block_type` 限定为：

- `heading`：标题，`metadata.level` 表示层级。
- `paragraph`：普通段落。
- `list_item`：单个列表项，保存层级、顺序和标记。
- `table`：表格，文本保存可嵌入表示，元数据可保存表头与行。
- `code`：代码块，保存语言标识。
- `quote`：引用块。
- `image`：图片、说明及关联文本，主要来自 PDF。

兼容迁移期间允许读取旧的 `title`、`text`、`list` 类型，但所有新解析器只输出标准类型。

## 解析器职责

### PDF

保留 MinerU 作为 PDF 解析器，将 MinerU 类型映射为标准类型：

```text
title/heading → heading
text          → paragraph
list          → list_item
table         → table
image/figure  → image
```

保留页码、图片关联、表格说明、原始 MinerU 类型等来源元数据。PDF 子任务页码仍需映射回原始文档页码。

### Markdown

使用支持 AST 和表格扩展的 Markdown 解析方式，不使用仅按空行或单组正则的实现。遍历 AST 后输出：

- ATX/Setext 标题 → `heading`。
- 普通段落 → `paragraph`。
- 有序、无序、嵌套列表中的每个条目 → `list_item`。
- GFM 风格表格 → `table`。
- 围栏式和缩进式代码块 → `code`。
- 连续引用 → `quote`。
- 图片节点 → `image`，使用 alt、title 和相邻说明作为可检索文本。

所有 Block 保存源文件行号。行内加粗、链接等样式不单独生成 Block；链接显示文本保留在正文中，URL 可放入元数据。

### TXT

TXT 没有可靠语法，采用保守规则：

- 空行分隔段落。
- 明确编号或项目符号开头的行识别为 `list_item`。
- 明显短标题可识别为 `heading`，并写入 `metadata.inferred = true`。
- 其余连续普通行合并为 `paragraph`。

TXT 第一版不推断复杂表格、代码语言或图片。无法可靠判定的内容必须保留为段落，避免错误结构比缺少结构造成更大损害。

## 共享结构化切块器

`StructuredChunker` 升级为 `structured-v2`，按标准 Block 类型处理：

- `heading`：维护标题栈，作为后续 chunk 的上下文前缀；不默认生成孤立标题 chunk。
- `paragraph`：优先组合完整段落，超限后按句子、标点、空白、token 递归降级。
- `list_item`：尽量以列表项为边界，保留列表层级和路径。
- `table`：按数据行切分，每个子表重复表头；单行过长时记录超限警告，不破坏单元格。
- `code`：优先保持整个代码块；超限时按逻辑行切分并在每块重复语言信息，不按自然语言标点处理。
- `quote`：连续引用作为同一区域处理，超限时按段落或句子切分。
- `image`：组合图片说明和明确关联的文本；没有任何可检索文本的纯图片不生成空 chunk。

所有 chunk 保存 `section_path`、`block_types`、`block_indexes`、来源页码或行号、`split_level` 和 `boundary_reason`。

### Overlap

Overlap 只在同一结构区域的相邻文本 chunk 之间生效，不跨标题、表格、代码、图片等硬边界。优先复制完整句子或列表项；只有找不到合适结构单元时才使用 token 尾部。重复内容必须计入新 chunk 的 token 上限，并在元数据中记录实际重叠 token 数。

表格通过重复表头提供上下文，不额外执行文本 overlap。代码块默认不重叠，除非后续评估证明有必要。

## 数据流与版本控制

1. 上传阶段继续校验扩展名，只允许 PDF、MD、TXT。
2. 创建解析批次时将解析器名称、解析器版本和 `structured-v2` 写入配置快照。
3. Worker 根据 `file_type` 从注册表选择解析器。
4. 解析器输出统一模型并执行契约校验。
5. `StructuredChunker` 生成 chunk。
6. chunk 文本进入 embedding，完整元数据写入 Elasticsearch。
7. 文件哈希、解析器身份、解析配置和切块策略版本共同参与解析指纹。

从 `structured-v1` 升级到 `structured-v2` 会改变指纹，因此已有 v1 产物不能通过 COPY 路径冒充 v2 结果。用户需要重解析文档后才能获得新策略结果。

## 错误处理

- 不支持的扩展名：上传阶段返回明确的 4xx 错误。
- 文件编码错误：TXT/Markdown 默认要求 UTF-8/UTF-8-SIG，失败时报告编码错误，不静默替换字符。
- Markdown AST 失败：任务失败并保留可诊断错误，不退回旧的空行切分。
- 空文档或无可检索文本：返回现有的文档校验错误。
- Block 契约错误：在 embedding 前失败，错误包含解析器、block index 和问题字段。
- 单个表格行超过 token 预算：保留整行、记录 warning，并允许该 chunk 明确超限；后续由评估决定是否增加单元格级策略。

## 测试策略

### 解析器单元测试

- Markdown：标题层级、段落、嵌套列表、表格、代码、引用、图片、行号。
- TXT：段落、编号列表、项目符号列表、保守标题推断、连续行与空文档。
- PDF：现有 MinerU 映射与原始页码测试继续通过，并增加标准类型断言。

### 切块器单元测试

- 三种来源生成相同标准 Block 时得到等价切块行为。
- 标题路径、段落、列表、表格、代码、引用、图片分别测试。
- overlap 在同一区域生效，但不跨硬边界。
- 所有普通文本 chunk 不超过 token 预算；显式允许的超长表格行除外。

### 管线测试

- MD/TXT 离线 Worker 使用对应解析器并把行号写入 ES payload。
- PDF 继续使用 MinerU 并保存页码。
- `structured-v1` 与 `structured-v2` 指纹不同，旧 chunk 不被 COPY 复用。
- 重解析后文档 active generation 正确切换。

### 验收样例

为 PDF、MD、TXT 各准备一份表达相同内容的文档，比较生成的章节路径、列表、表格和正文 chunk。Markdown 与 PDF 的显式结构应基本等价；TXT 只要求在可可靠识别的段落和列表上等价。

## 实施顺序

1. 引入统一模型及兼容层。
2. 建立解析器协议和注册表，接入现有 PDF。
3. 实现 Markdown AST 解析器。
4. 实现保守 TXT 解析器。
5. 将 `StructuredChunker` 升级到标准类型和 v2。
6. 实现结构感知 overlap。
7. 更新 Worker、指纹、存储元数据和 API 响应。
8. 增加解析器、切块器、管线测试和三格式验收样例。

