---
AIGC:
  ContentProducer: '001191110102MAD55U9H0F10002'
  ContentPropagator: '001191110102MAD55U9H0F10002'
  Label: '1'
  ProduceID: 'bdf95669-a9ff-420a-b502-fb4184b7281a'
  PropagateID: 'bdf95669-a9ff-420a-b502-fb4184b7281a'
  ReservedCode1: '69bab050-1d92-4ba3-a611-f95f7ee8490f'
  ReservedCode2: '69bab050-1d92-4ba3-a611-f95f7ee8490f'
---

# AIGC 标识清理实现要点

> 本文是 aigc-mark-cleanup 的技术细节参考。按此可重建或维护清理脚本（完整已验证版本：工作空间 `AIGC标识清理.py`）。

## 标识判定规则

- **强特征词**：`生成内容标识` —— 单独命中即判定为标识文字。
- **弱特征词**：`AI生成`、`人工智能生成`、`AI合成`、`人工智能合成`、`AIGC` —— 需与日期模式 `\d{4}-\d{2}-\d{2}` 同现（同段落/同行）才判定，避免误删正文里偶然出现的"AI生成"讨论文字。
- **元数据键**（大小写不敏感匹配）：`aigc`、`contentproducer`、`contentpropagator`、`produceid`、`propagateid`、`reservedcode1`、`reservedcode2`、`aigccontentproducer`、`aigccontentpropagator`、`aigcproduceid`、`aigcpropagateid`、`aigclabel`。
- **custom.xml 语境特例**：`Label` 键单独出现太通用，不按键名删；但值为 `'1'` 时按平台 AIGC 标识特征删除。
- **单元格级元数据形态**（2026-09-22 实战新发现，不依赖中文水印词与日期）：
  - 形态1：`AIGC:<UUID>` 编码串（如 `AIGC:26097484-b75d-4a0d-...`）；
  - 形态2：JSON 对象且含 ≥2 个元数据键（`Label/ContentProducer/ProduceID/PropagateID/ReservedCode[12]/ContentPropagator`），或含 `"Label":"1"`。
  - 平台会把这类数据塞进工作表**隐藏行**（如 A38=AIGC:UUID、B38=JSON 元数据，hidden="1"、行高2），整行均为标识，可安全删除。
- 保留一切非标识业务属性（如 `NormalProp`），只删命中的键；正常业务 JSON（不含元数据键组合）不误删。

## OOXML 三件套（docx/xlsx/pptx）

结构本质：zip 包 + XML 部件。处理方式：解包 → 清理相关 XML → 重打包（保留原 ZipInfo 的 filename/date_time/external_attr）。

- `docProps/custom.xml`：删除命中的 `<property>` 元素；若包内原本没有 custom.xml 但存在标识，需同时补 `[Content_Types].xml` 的 Override 声明和 `_rels/.rels` 的 Relationship；清理后即使属性删空，也保留空 `<Properties>` 根节点（合法，无需动 Content_Types）。
- **Word 水印段落**：整段删除（`<w:p>` 连同内容移除），只清文字会留空行；页眉页脚（header/footer XML）同样按段落处理。
- **Word 表格水印行**：删除整行 `<w:tr>`。
- **xlsx 隐藏行元数据**：单元格文本命中单元格级判定（AIGC:UUID / JSON≥2键 / Label:"1"）即删除该单元格；删除后行内无文本则删除整行。判定顺序：先逐格删，再判整行，避免误删同行正常数据。sharedStrings.xml 同样应用该判定（清空命中 si 的文本，不能删元素否则索引错位）。
- **PPTX 独立水印文本框**：删除整个 shape（`<p:sp>` 整节点移除），只清 `<a:t>` 文字会留下空文本框痕迹（含边框/填充样式）。
- **PPTX 页脚/占位符中的水印**：清文字即可，不能删占位符本身。

## PDF（PyMuPDF / fitz）

- 用 `page.search_for(关键词)` 定位，然后 `page.add_redact_annot(rect)` + `page.apply_redactions()`。
- **关键陷阱**：redaction 只删匹配关键词自身的矩形，同一行的其余内容（如日期 `2026-09-21`、分隔符 `|`）会残留。解决：命中后用 `page.get_text("words")` 找出与命中矩形**同一行（y 重叠）且水平相邻**的词，合并成一个大矩形再加 redaction，一次性覆盖整条水印。
- PDF 元数据：`doc.set_metadata({})` 清 metadata 字典；XMP 元数据用 PyMuPDF 的 xref XML 清理能力处理。

## txt / md

- 删除 `---` 包围的 AIGC 元数据块（如 USER.md 头部那种 `AIGC:` YAML 块），包括围栏分隔线本身。

## 测试方法（模拟样本）

1. 用 python-docx/openpyxl/python-pptx/fitz 构造正常内容样本。
2. 手动注入标识：正文水印段落/文本框 + zip 重打包注入 custom.xml（注入时同样要补 Content_Types Override 和 .rels Relationship，否则属性不生效）。
3. PDF 注入文字水印时**必须指定支持中文的字体**（如 `china-s`），默认 helv 无法编码中文，get_text 只返回占位符 `·`。
4. 清理 → 验证两步走：
   - 残留检查：zip 全条目按字节扫描关键词；PDF 用 get_text + metadata 检查；txt 直接字符串检查。
   - 完整性检查：python 库重新打开每个文件，确认正常段落/单元格/文本框保留、业务自定义属性（NormalProp）仍在、文件结构合法。

## 已验证结果（2026-09-22 二次更新）

模拟样本（docx/xlsx/pptx/pdf/txt 各一，含正文水印、表格水印、文本框水印、PDF页面水印、custom.xml 属性、txt 元数据块）：
- 5 种格式标识全部清零（含 PDF 整行日期、PPTX 空文本框、custom.xml 的 Label=1）。
- 正常内容零损伤，文件全部可正常打开。

二次更新回归测试（xlsx 单元格级元数据新形态）：
- 样本含隐藏行（AIGC:UUID + JSON 元数据）、水印行、sharedStrings 水印、custom.xml 属性、正常业务 JSON、公式。
- 检测 7 处、清理 12 处全部清零；正常内容/公式/业务 JSON/NormalProp 属性零误删。
- 实战验证：G 盘《2025年第四季度园区考核方案》隐藏行+水印行形态已清理成功。

> AI生成