---
name: pdf
description: "Full-spectrum PDF skill: visually polished document generation via token-driven
  design system (15 doc types, HTML/CSS cover + ReportLab body), plus reading,
  merging, splitting, form filling, watermarking, encryption, and OCR.
  CREATE: \"make a PDF\", \"generate report\", \"beautiful document\", \"cover page\",
  \"client-ready\", \"polished PDF\", \"write a proposal\".
  READ: \"extract text from PDF\", \"read this PDF\", \"what's in this document\".
  MANIPULATE: \"merge PDFs\", \"split pages\", \"rotate\", \"add watermark\", \"encrypt\".
  FILL: \"fill in this form\", \"complete form fields\".
  REFORMAT: \"reformat this document\", \"apply our style\", \"convert markdown to PDF\"."
name_cn: "PDF助手"
description_cn: "支持读取、编辑和处理PDF文件，可用于提取文字和表格、合并与拆分页面、旋转与加水印、生成新PDF、填写表单以及对扫描件进行 OCR 识别，适合日常文档整理与内容提取。"
license: Proprietary + MIT (PDF skill components)
AIGC:
  ContentProducer: '001191110102MAD55U9H0F10002'
  ContentPropagator: '001191110102MAD55U9H0F10002'
  Label: '1'
  ProduceID: '44ea6c46-86f0-47b6-8fdb-05f7e2c7e788'
  PropagateID: '44ea6c46-86f0-47b6-8fdb-05f7e2c7e788'
  ReservedCode1: '4f139b7e-882f-40cf-8e3c-73ed2a5dc0bb'
  ReservedCode2: '4f139b7e-882f-40cf-8e3c-73ed2a5dc0bb'
---

# PDF Skill — Full-Spectrum Document Processing

**Full-spectrum PDF processing: generate from scratch, read, fill, reformat, and manipulate.**

## Route Table

| User intent | Route | Engine |
|---|---|---|
| Generate a visually polished PDF from scratch | **CREATE** | 主路径：内置 pdf-generator 管线（骨架+色板+三查+html2pdf/convert）→ Chromium print-to-PDF；降级路径：内置管线不可用时回退 make.sh run（ReportLab 管线）。两条路径只交付 PDF |
| Fill form fields in an existing PDF | **FILL** | `pdf_fill_inspect.py` → `pdf_fill_write.py` |
| Reformat / restyle an existing document | **REFORMAT** | `pdf_reformat_parse.py` → `make.sh reformat` (original script pipeline, not the CREATE main path) |
| Update / regenerate a PDF previously produced by this skill's CREATE main path | **EDIT** | 「HTML 回改工作流」：改 HTML 源 → Chromium 重转（见 Route A 后章节） |
| Read / extract text, tables from PDF | **READ** | `pdfplumber` / `paddleocr-doc-parsing` |
| Merge, split, rotate, watermark, encrypt | **MANIPULATE** | `pypdf` / `qpdf` / fallback scripts |
## Template Compliance Policy

When a user provides a PDF template for generating a new PDF, faithfully replicate its format — page dimensions, margins, fonts, colors, header/footer structure, and section layout. Do NOT substitute or improvise design elements.

If following the template makes it impossible to fulfill the user's requirements, describe the specific conflict and obtain explicit consent before deviating. Do NOT silently deviate.

**Example:** "您的需求需要在页面顶部添加一个额外的信息栏，但模版的页边距设置不允许在该位置放置内容。是否允许调整页边距？"

## Content Extraction Strategy

**Rule:** when in doubt between CREATE and REFORMAT, ask whether the user has an existing document. If yes → REFORMAT. If no → CREATE.

CREATE 主路径走本技能内置 pdf-generator 管线（完整规范见 `pdf-generator-spec.md`）；内置管线不可用（Playwright/Chromium 装不上、convert 报错等）时降级到 make.sh run（ReportLab 管线）。REFORMAT 仍走原脚本管线（`make.sh reformat`），scripts/ 全部保留。

---

## Route A: CREATE (visually polished PDF generation from scratch)

**主路径走本技能内置 pdf-generator 管线（生成规范完整见 `pdf-generator-spec.md`）；内置管线不可用时，立即降级到自有 ReportLab 管线。不重试、不卡死、不询问。**

### 主路径：内置 pdf-generator（优先）

1. **读生成规范** — `pdf-generator-spec.md`（本技能内置，PDF 生成完整规范：模式骨架/色板/生成规则/三查/转换验收全在此）
2. **按其三阶段执行** — Phase 1 意图分析（7 模式骨架 / 8 组色板 / 配图策略 / 装饰档位，读 `references/skeletons/` 与 `references/palettes.json`）→ Phase 2 生成 HTML 到 `.temp/` 并三查齐发（`post_gen_check.py` + `chart_validator.py` + `verify_consistency.py`）→ Phase 3 `scripts/win/convert.ps1 -InputFile .temp/{主题}.html -OutputFile {主题}.pdf` 转 PDF 并 `check_pdf.py` 验收
3. **中间 HTML 文件放 `.temp/`** — 不作为交付物，不向用户展示
4. **只交付 PDF** — 最终只把 PDF 文件交给用户

### 降级路径：ReportLab 管线（内置 pdf-generator 管线不可用时）

**触发条件**：内置 pdf-generator 管线不可用——Playwright/Chromium 缺失且无法安装、`convert.ps1`/`html2pdf.py` 连续报错无法修复等。确认内置管线跑不通后直接切降级路径，不反复重试。

**执行步骤**：

1. **内容编排** — 智能体将用户需求转化为 content.json（JSON 数组），最小示例：

```json
[
  {"type":"h1", "text":"第一章 标题"},
  {"type":"body", "text":"正文段落内容。"},
  {"type":"h2", "text":"子标题"},
  {"type":"bullet", "text":"条目内容"},
  {"type":"table", "headers":["列1","列2"], "rows":[["值1","值2"]]},
  {"type":"pagebreak"}
]
```

支持块类型：h1 h2 h3 body bullet numbered callout table chart flowchart math code pagebreak spacer bibliography。完整块类型示例见 `make.sh` 的 demo 命令。

2. **一键生成** — 调用 make.sh 完成配色 -> 封面 -> 正文 -> 合并全流程：

```bash
bash scripts/make.sh run \
  --title "标题" \
  --type report \
  --subtitle "副标题" \
  --author "作者" \
  --date "日期" \
  --content content.json \
  --out output.pdf
```

文档类型可选：report proposal resume portfolio academic general minimal stripe diagonal frame editorial magazine darkroom terminal poster

3. **Windows 兼容注意**：make.sh 内 `PY="python3"` 在 Windows 上应改用 `python`。若 bash 不可用，可直接按 make.sh 内 4 步顺序调用 Python 脚本：`python scripts/pdf_palette.py` -> `python scripts/pdf_cover.py` -> `node scripts/pdf_render_cover.js` -> `python scripts/pdf_render_body.py` -> `python scripts/pdf_merge.py`。封面渲染若无 Playwright，pdf_render_body.py 可用 ReportLab Canvas 降级生成封面。

4. **交付** — 最终 PDF 交给用户

**降级后必须告知用户**：
"内置 pdf-generator 转换链不可用，已降级使用 ReportLab 管线生成 PDF。视觉保真度低于主路径（ReportLab 无 CSS 灵活排版，图表依赖 matplotlib）。建议修复 Playwright/Chromium 环境以启用主路径获得最佳效果。"

**两路径能力差异**：

| 维度 | 主路径（内置 pdf-generator） | 降级路径（ReportLab） |
|---|---|---|
| 视觉保真度 | ~95%（Chromium 近乎 1:1 还原 HTML） | ~70%（编程式绘制，排版能力受限） |
| 图表 | SVG，程序计算坐标，chart_validator 校验 | matplotlib 渲染，依赖 matplotlib 安装 |
| 表格/卡片 | CSS flex/grid 自由布局 | ReportLab Table，布局固定 |
| 封面 | HTML 渐变+光斑，视觉丰富 | 预设模式（fullbleed/split/typographic 等 8 种） |
| 依赖 | Playwright + Chromium | reportlab + pypdf + matplotlib + node（仅封面需要 Playwright） |

### Key rules

- 不要向用户交付 HTML 文件，只交付 PDF（主路径）；降级路径不产生 HTML
- 中间 HTML 文件存放在 `.temp/` 目录，任务完成后可清理（仅主路径）
- 视觉设计、配色、排版、图表全部由内置 pdf-generator 规范（`pdf-generator-spec.md` + `references/`）负责（主路径）；降级路径由 pdf_palette.py + ReportLab 负责
- 如用户提供 PDF 模板，仍遵循 Template Compliance Policy（见上方）
- **降级规则**：内置 pdf-generator 管线不可用后不反复重试、不询问用户是否降级，直接切 ReportLab 管线；交付时如实告知能力差异
- If the user asks to update a PDF previously generated via CREATE main path (内置 pdf-generator), follow the **HTML 回改工作流** section below — never incrementally edit the PDF body (PDF is not an editable format; in-place edits will be lost on next regeneration)

---

## Route A+: HTML 回改工作流（EDIT — 修改本技能主路径产物，强制路线）

**适用**：CREATE 主路径（内置 pdf-generator → HTML → Chromium）转出的 PDF。**不适用**：外部 PDF / 降级路径（ReportLab）产物 / REFORMAT 产物（均无 HTML 源）。

**来源判定（进入本工作流的判据，满足任一）**：
① 用户说明该 PDF 由本技能/TeleAgent 从 HTML 转出（含「用 XX 版继续改」式表述）；
② 本次会话内刚走 CREATE 主路径生成过；
③ 未说明且会话查不到，但能定位到候选 HTML 源 → 同源性数值判定：`python scripts/diff_pdf_text.py <用户PDF> <HTML现转临时PDF>` 读 `SIM=x.xx`——

| SIM | 判定 |
|---|---|
| ≥ 0.80 | 同一文档 → 认定主路径产物（无论有无手改差异），进入本工作流 |
| < 0.35 | 不是同一文档（同名碰巧/外部文件）→ 走原路由（FILL/READ/MANIPULATE/REFORMAT） |
| 0.35 ~ 0.80 | 灰区：展示差异清单给用户，交互确认是否为之前生成的文档，不猜 |

> SIM 只回答「是不是同一份文档」，不用于手改检测——手改检测看 DIFF 差异清单（步骤 2）。两个职责不得混用。手改再重（改掉全文 20%）SIM 仍 ≈ 0.80+，正确落在同源档；不同文档 SIM 通常 < 0.30。阈值 0.80/0.35 与用户确认固化，勿随意改动。
>
> `NO_TEXT_LAYER=<侧>`（扫描件/加密件，pdfplumber 提不到文本）：不出数值判定，直接交互问用户「该 PDF 读不到文本层，是否为你之前生成的那份」，不猜。

---

### 步骤

1. **定位 HTML 源**：`.temp/` 下的同名 `.html`（或用户提供）。没有候选源 → 判据③不成立；判据①②成立但源丢失 → 走本章节末「HTML 源丢失」（必须交互，不得静默）。
2. **漂移检测（强制，同名与换名重出一视同仁）**：当前 HTML 现转临时 PDF 到 `.temp/`（`scripts/win/convert.ps1 -InputFile <HTML> -OutputFile <临时PDF>`）→ `$env:PYTHONUTF8="1"; python scripts/diff_pdf_text.py <用户PDF> <临时PDF>`：
   - `DIFF=0,0` → 未手改（纯阅读痕迹）→ 免打扰进步骤 3，交付时提一句即可；
   - 有差异 = 用户手改 → **必须** question 二选一：**A 以 PDF 手改为准（推荐）**：差异逐条回填 HTML 源 → 叠加本次需求修改 → 重转，交付时说明「手改已保留」；**B 放弃手改**：按需求直接改 HTML 重转，交付时逐条披露丢失内容；
   - 用户对话中已明确表态的按表态执行（同 docx 技能规则）。
3. **修改 HTML 源**：按用户需求编辑，遵循 `pdf-generator-spec.md` 规范。
4. **校验 HTML**：`post_gen_check.py`（含 SVG 图表时加 `chart_validator.py`），不通过先修复。
5. **重转 PDF**：`scripts/win/convert.ps1 -InputFile <HTML> -OutputFile <PDF>`；优先同名输出（借 convert 备份兜底）；**步骤 2 未完成禁止转换——PDF 无验章机制（pdf-generator convert 入口对 PDF 仅备份兜底），本步前置对拍是唯一防线**。
6. **后处理与验收**：用户要求页码/封面不计页码时跑 `postprocess_pdf.py`（两条路由规则以 `pdf-generator-spec.md` / `references/conversion-guide.md` §6 为准：HTML 写 `.page-footer` 走全局页脚，不写则后处理盖印）；`check_pdf.py --max-tail-blank 40` 必跑（页数敏感、要求页页紧凑的报告可传 30）。
7. **只交付 PDF**：HTML 留 `.temp/`，不向用户展示。

**铁律**：
1. 主路径产物的唯一正确改法 = **先改 HTML 源，再重转 PDF**。禁止对 PDF 做增量正文编辑（PDF 非可编辑格式，就地改会在下次重转时丢失）。
2. 重转前必须完成步骤 2 对拍——PDF 无验章，convert 入口仅备份兜底，**步骤 2 是唯一防线**。

### HTML 源丢失（判据①②成立但源没了）—— 必须 question 交互，不得静默选择

- **a) 重建 HTML**：用 `scripts/pdf_reformat_parse.py` 从当前 PDF 提取内容（JSON）→ 按 CREATE 主路径重建 HTML → 正常走本工作流。如实告知还原度损失：正文文本可恢复，封面渐变/卡片布局/图表等富排版无法从 PDF 完整还原，需重排；
- **b) 仅页级操作**：需求若只是删页/合并/旋转/水印/加密 → 转 MANIPULATE 路由直接处理，无需重建；
- 若用户需求必须改正文但不接受重建损失 → 如实告知无第三条路（PDF 无法增量改正文），由用户决断。

---

## Route B: FILL (form field completion)

```bash
# Step 1: inspect
python scripts/pdf_fill_inspect.py --input form.pdf

# Step 2: fill
python scripts/pdf_fill_write.py --input form.pdf --out filled.pdf \
  --values '{"FirstName": "Jane", "Agree": "true", "Country": "US"}'
```

| Field type | Value format |
|---|---|
| `text` | Any string |
| `checkbox` | `"true"` or `"false"` |
| `dropdown` | Must match a choice value from inspect output |
| `radio` | Must match a radio value |

See `forms.md` for advanced form handling (annotations-based workflow).

---

## Route C: REFORMAT (apply design to existing document)

```bash
bash scripts/make.sh reformat \
  --input source.md --title "My Report" --type report --out output.pdf
```

Supported input: `.md` `.txt` `.pdf` `.json`

---

## Route D: READ (content extraction)

### Decision Tree

**Step 1: Detect document type**
```python
import pdfplumber
with pdfplumber.open("file.pdf") as pdf:
    sample = "".join(page.extract_text() or "" for page in pdf.pages[:3])
    is_scanned = len(sample.strip()) < 50
```

- Text extraction yields content → **native PDF** → `pdfplumber`
- Empty or garbled text → **scanned/complex** → `paddleocr-doc-parsing`

**Step 2a: Native PDF**
```python
import pdfplumber
with pdfplumber.open("file.pdf") as pdf:
    for page in pdf.pages:
        text = page.extract_text()
        tables = page.extract_tables()
```

**Exceptions** (treat as Step 2b): multi-column layout, dense merged-cell tables, embedded formulas, non-Latin scripts.

**Step 2b: Scanned / complex document**
```bash
python <paddleocr-skill-path>/scripts/vl_caller.py --file-path "file.pdf" --pretty
```

---

## Route E: MANIPULATE (merge, split, rotate, watermark, encrypt)

### Merge
```python
from pypdf import PdfWriter, PdfReader
writer = PdfWriter()
for f in ["doc1.pdf", "doc2.pdf"]:
    for page in PdfReader(f).pages:
        writer.add_page(page)
with open("merged.pdf", "wb") as out:
    writer.write(out)
```

### Split
```python
reader = PdfReader("input.pdf")
for i, page in enumerate(reader.pages):
    writer = PdfWriter(); writer.add_page(page)
    with open(f"page_{i+1}.pdf", "wb") as out:
        writer.write(out)
```

### Rotate
```python
page = reader.pages[0]; page.rotate(90); writer.add_page(page)
```

### Watermark
```python
watermark = PdfReader("watermark.pdf").pages[0]
for page in reader.pages:
    page.merge_page(watermark); writer.add_page(page)
```

### Encrypt
```python
writer.encrypt("userpassword", "ownerpassword")
```

### Extract Metadata
```python
meta = reader.metadata
print(meta.title, meta.author, meta.subject)
```

### CLI tools (if available)

| Tool | Fallback |
|---|---|
| `pdftotext` | `python scripts/fallback_text_extract.py` |
| `qpdf` | `python scripts/fallback_pdf_ops.py` |
| `pdftk` | `python scripts/fallback_pdf_ops.py` |
| `pdfimages` | `python scripts/fallback_pdf_to_images.py` |

---

## Quick Reference

| Task | Best Tool |
|---|---|
| Create polished PDF | 主路径：内置 pdf-generator（骨架+色板+html2pdf/convert）→ Chromium；降级路径：make.sh run（ReportLab） |
| Extract text | `pdfplumber` |
| Extract tables | `pdfplumber.extract_tables()` |
| OCR scanned PDF | `paddleocr-doc-parsing` |
| Merge PDFs | `pypdf` |
| Split PDFs | `pypdf` |
| Fill forms | `pdf_fill_inspect.py` + `pdf_fill_write.py` |
| Rotate / watermark / encrypt | `pypdf` |
| Reformat document | PDF REFORMAT pipeline |

---

## Dependencies

### Python packages
- `pypdf` · `pdfplumber` · `reportlab` · `Pillow` · `pypdfium2` · `matplotlib`
- 内置 pdf-generator 主路径另需：`beautifulsoup4` · `lxml` · `playwright` · `pymupdf`（见 `scripts/requirements.txt`）

### Node.js (optional, for HTML cover rendering)
- `playwright` + Chromium

### System CLI tools (optional)
- `poppler-utils` · `qpdf` · `pdftk`

### Windows install hints
- `poppler-utils`: `winget install oschwartz10612.Poppler`
- `qpdf`: `winget install qpdf.qpdf`
- If CLI install fails: use `scripts/fallback_*.py` scripts

---

## Mandatory policy: installation and fallback constraints

- If a required dependency is missing, attempt installation first.
- If installation fails, use the predefined degraded-mode scripts.
- Do NOT invent alternate pipelines unless both steps were attempted and insufficient.
- For CREATE route: if the built-in pdf-generator pipeline is unavailable, fall back to make.sh run (ReportLab pipeline). See Route A for details.
- For REFORMAT route (uses original script pipeline): if Playwright is unavailable, use ReportLab Canvas fallback for covers.

---

## Next Steps

- For form filling with annotations: see `forms.md`
- For advanced features and JS libraries: see `reference.md`
- For design system details: read `design/design.md` before any REFORMAT work
- For CREATE (PDF 生成) 完整规范：读 `pdf-generator-spec.md`（模式骨架/色板/生成规则/三查/转换验收）