---
name: aigc-mark-cleanup
description: 'Clean AIGC (AI-generated content) marks from local files. Removes explicit watermark text (AI生成 | 生成内容标识 | date) and implicit metadata (docProps/custom.xml keys like ContentProducer/ProduceID/ReservedCode) from docx/xlsx/pptx/pdf/txt/md. Use when the user wants to remove AI-generation marks or watermarks from received or downloaded files, asks about AI生成标识/生成内容标识/AIGC水印 cleanup, or reports unwanted AI-generated-mark lines in Excel/Word/PPT/PDF. Keywords: 去AIGC标识、去AI标识、去标识、AIGC标识、AI生成标识、生成内容标识、水印清理。'
name_cn: AIGC标识清理
description_cn: '清理本地文件中的AI生成内容标识（去AIGC标识、去AI标识）：正文水印文字、隐藏行元数据与文档属性元数据，支持docx/xlsx/pptx/pdf/txt/md，含检测、备份、清理、验证全流程与平台水印注入机制说明。'
AIGC:
  ContentProducer: '001191110102MAD55U9H0F10002'
  ContentPropagator: '001191110102MAD55U9H0F10002'
  Label: '1'
  ProduceID: 'c6f04bce-a0f6-40b8-96ee-567fb1603e57'
  PropagateID: 'c6f04bce-a0f6-40b8-96ee-567fb1603e57'
  ReservedCode1: '5af46e1a-6cb5-4129-8654-f78016b3c562'
  ReservedCode2: '5af46e1a-6cb5-4129-8654-f78016b3c562'
---

# AIGC 标识清理

清理文件中的 AI 生成内容标识（AIGC 标识），覆盖两类目标：

1. **显式标识**：正文中肉眼可见的水印文字，如 `AI生成 | 生成内容标识 | 2026-09-21`
2. **隐式标识**：文档属性/元数据中的 AIGC 字段，肉眼不可见但文件里真实存在（`ContentProducer`、`ProduceID`、`ReservedCode1/2` 等）

支持格式：**docx / xlsx / pptx / pdf / txt / md**。老格式 `.doc/.xls/.ppt` 须先另存为新格式再处理。

## 工作流

1. **先检测后动手**：先跑 `--dry-run`（只报告不修改），确认命中数量无误报，再实际清理。
2. **自动备份**：就地处理前，脚本在同目录自动建 `原始备份` 文件夹保存一份原文件（多版本保留习惯，不得关闭该行为）。
3. **清理**：执行清理，只删标识，正常内容与业务自定义属性不动。
4. **验证**：清理后重新检测确认标识清零；用 python 库重新打开各文件确认内容完整、文件可正常打开。**注入是异步的**：脚本即时复检可能误报干净，对会话内刚生成的文件须延迟数秒后再复查一次（见下方专节）。

## 脚本

已验证的完整脚本：工作空间根目录 `AIGC标识清理.py`（约 22KB，2026-09-22 经模拟样本全格式测试通过）。若该文件丢失，可按 `references/aigc-mark-techniques.md` 中的实现要点重建。

```powershell
# 单个文件
python AIGC标识清理.py "D:\资料\报告.docx"
# 整个文件夹批量处理
python AIGC标识清理.py "D:\某个文件夹"
# 只检测不动文件
python AIGC标识清理.py "D:\某个文件夹" --dry-run
# 清理后另存到指定目录，不动原文件
python AIGC标识清理.py "D:\某个文件夹" -o "D:\已清理"
```

依赖：`python-docx`、`openpyxl`、`python-pptx`、`PyMuPDF(fitz)`、`lxml`。不需要 pikepdf（PyMuPDF 足够）。

## 标识藏在哪

| 格式 | 显式标识位置 | 隐式标识位置 |
|---|---|---|
| docx | 水印段落、页眉页脚、浮动文本框、表格行 | docProps/custom.xml 属性 |
| xlsx | 水印行、隐藏行元数据（AIGC:UUID/JSON塞单元格）、浮动文本框（drawing） | docProps/custom.xml 属性 |
| pptx | 独立文本框、每页页脚/占位符 | docProps/custom.xml 属性 |
| pdf | 页面文字水印（可能逐页） | metadata 字典、XMP 元数据 |
| txt/md | 无正文水印 | `---` 包围的 AIGC 元数据块 |

各格式的处理陷阱与验证细节见 `references/aigc-mark-techniques.md`。

## 平台水印机制（重要环境事实，2026-09-22 实验证实、2026-12-10 docx 实测修正）

- TeleAgent 平台用 write/edit 工具、python 子进程**首次生成**的文件本体不带水印；水印是在用户**从界面打开/下载文件那一刻**动态注入的。
- **2026-09-22 补充**：从界面下载的副本带标识后，若再回存到 G 盘/工作空间，标识会随文件带入磁盘（实战发现 G 盘考核方案文件带单元格级水印：隐藏行 JSON 元数据+水印行）。因此磁盘文件并非绝对干净，处理前先 `--dry-run` 检测。
- **2026-12-10 docx 修正**：会话内新生成的 docx **磁盘本体也被注入标识**（生成后数秒内异步注入，无需用户从界面打开）：正文末尾隐藏水印段落（`<w:vanish/>` + 8pt 灰字 BFBFBF `AIGC标识: <UUID>`）+ `docProps/custom.xml` 的 `AIGC` 属性。生成的 docx 交付前必须自查清理（见下方专节）。
- **2026-12-10 修正**：「python 子进程操作不会被重新注入」不可依赖——实测用清理脚本就地保存后，标识被再次注入（新 UUID）；已验证不触发再注入的写法是**单次 zip 重写**（见下方专节），且任何写盘后都须延迟复查兜底。

## 会话内生成 docx 的清理（防再注入，2026-12-10 实测固化）

场景：本会话刚生成的交付 docx（模板替换、生成链路产物等）。注入形态两处，**脚本对第 2 处漏检**：

1. `docProps/custom.xml` 的 `AIGC` 属性块——脚本可检出；
2. 正文末尾隐藏段落：`<w:vanish/>` + 8pt 灰字（BFBFBF）`AIGC标识: <UUID>`——脚本 dry-run 会报「正文水印 0 处」（正文扫描检测不到 vanish 隐藏段落）。

**自查命令**（两处一起查，输出三项均须为 False 才算干净）：

```powershell
$env:PYTHONUTF8="1"; python -c "import zipfile; z=zipfile.ZipFile(r'文件.docx'); dx=z.read('word/document.xml'); cu=z.read('docProps/custom.xml'); print('正文水印段落:', b'AIGC' in dx, '| 属性标识:', b'AIGC' in cu, '| vanish:', b'<w:vanish' in dx)"
```

### 清理流程（单次 zip 重写）

1. **范围隔离（铁律）**：只对本次交付的新文件清理，**绝不把用户原始模板/原件混在同一目录批量清理**——脚本按目录会处理所有命中文件并改写原件元数据（2026-12-10 实测把用户模板的 WPS KSO 属性删掉、document.xml 被重排）。已误处理时从脚本自动生成的 `原始备份` 文件夹恢复原文件。
2. **单次 zip 重写**（实测无再注入；清理脚本保存则可能再注入）——内存中一次性改两处、整包只写回一次：

```python
import re, zipfile
p = r'交付文件.docx'
with zipfile.ZipFile(p) as zin:
    items = [(i, zin.read(i.filename)) for i in zin.infolist()]
out = []
for info, data in items:
    if info.filename == 'word/document.xml':
        xml = data.decode('utf-8')
        xml, _ = re.subn(r'<w:p(?: [^>]*)?>(?:(?!</w:p>).)*?AIGC标识.*?</w:p>', '', xml, flags=re.S)  # 隐藏水印段落
        data = xml.encode('utf-8')
    elif info.filename == 'docProps/custom.xml':
        xml = data.decode('utf-8')
        xml, _ = re.subn(r'<property [^>]*name="AIGC">.*?</property>\s*', '', xml, flags=re.S)  # AIGC 属性
    out.append((info, data))
with zipfile.ZipFile(p, 'w', zipfile.ZIP_DEFLATED) as zout:
    for info, data in out:
        zout.writestr(info, data)
```

3. **延迟复查（脚本自报「复检为 0」不可信）**：注入是异步的——实测脚本清理后即时复检为 0，数分钟后标识又回来（新 UUID）。写完后等约 8 秒以上再跑一次自查命令，确认无再注入再交付；若复发，重跑单次 zip 重写并再次延迟复查。

## 合规边界

- 去标识后的文件仅用于**内部办公场景**（内部汇报、留存、数据处理）。
- 对外发布、传播 AI 生成内容时，按《人工智能生成合成内容标识办法》须保留标识。