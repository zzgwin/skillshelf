# scripts-guide.md — 脚本加载说明

> pdf-generator 技能 `scripts/` 目录的脚本清单与加载指南。
> 适用于 LLM 选择加载脚本、开发者修改维护、排查转换问题。

## 目录结构

```
scripts/
├── impact_analyzer.py       # 转换前影响分析（PDF 已知限制清单，告知级）
├── html2pdf.py              # HTML→PDF 转换（Chromium 整页渲染 + 渲染前修复 pass 链）
├── postprocess_pdf.py       # PDF 后处理（页码/封面跳过/页眉/页脚，PyMuPDF 盖印，参数化按需启用）
├── check_pdf.py             # PDF 产物验收（页数/空白页/文字量/页尾留白，纯脚本）
├── post_gen_check.py        # HTML 生成后校验（三查之一：版式/结构/几何，Playwright 几何测量 + bs4 结构检查）
├── chart_validator.py       # SVG 图表数学校验（三查之二：坐标/角度/颜色一致性）
├── verify_consistency.py    # 引用/锚点/数字一致性自检（三查之三）
├── extract_old.py           # 旧 HTML 一键提取结构化摘要（复用旧版结构/数据/装饰）
├── calc_chart.py            # SVG 图表坐标参数化计算（donut/line，--out 锚点注入模式）
├── serve_local.py           # 交互式浏览器查看的临时本地服务器（file:// 被工具层拦截时的标准通道）
├── requirements.txt         # Python 依赖清单
├── win/convert.ps1          # Windows 入口脚本（依赖管理 + 影响分析记录 + 备份守护 + 转换）
└── unix/convert.sh          # Unix 入口脚本（同上）
```

全部脚本独立、零共享模块（原 html-generator 的公共语义层已按 PDF 链路实际用量内联到各脚本）。

## 依赖关系

```
图表链（生成期）
  calc_chart.py ──独⽴──> 输出坐标/SVG 片段（--out 注入 HTML 锚点）
  chart_validator.py ──依赖 bs4──> 校验图表数学
  verify_consistency.py ──依赖 bs4（可选 playwright）──> 校验引用/锚点/数字
  post_gen_check.py ──依赖 bs4 + playwright（均可选，缺失自动 SKIP）──> 校验版式几何/结构
  extract_old.py ──依赖 bs4──> 提取旧 HTML 摘要
  serve_local.py ──纯标准库──> 本地文件服务

转换链（交付期）
  win/convert.ps1 / unix/convert.sh
    ├─> impact_analyzer.py（bs4 可选，缺失走正则兜底）
    ├─> html2pdf.py（playwright 必需；pymupdf 可选——渲染后空白页检测）
    └─> （验收）check_pdf.py（pymupdf 必需）
  postprocess_pdf.py（pymupdf 必需；仅用户要求页码/页眉等时运行）
```

**共享常量纪律**：表格拆分口径横跨两个文件——“小表行数上限” `SMALL_TABLE_MAX_ROWS = 5`（post_gen_check.py 第 14 项）与“可拆表表头重复下限” `HEADER_REPEAT_MIN_ROWS = 6`（html2pdf.py），两者必须满足“后者 = 前者 + 1”；高度维度由 html2pdf 大块兜底 pass 按 703px 视口实测（≥300px 强制可拆），不在两侧硬编码。修改时两文件必须同步并跑两端验证。

## 按需加载矩阵

| 场景 | 需要加载的脚本 |
|------|---------------|
| HTML 生成后三查齐发 | post_gen_check.py + chart_validator.py（含 SVG 图表时）+ verify_consistency.py |
| HTML → PDF 转换 | 入口脚本 convert.ps1 / convert.sh（内部串联 impact_analyzer → html2pdf） |
| PDF 后处理（页码/封面跳过/页眉/页脚文本） | postprocess_pdf.py（参数化：--page-number / --cover-skip / --header-text / --footer-text） |
| PDF 产物验收 | check_pdf.py（参数化：--expected-pages / --min-chars / --max-tail-blank / --json） |
| 旧 HTML 一键提取结构化摘要 | extract_old.py（参数化：--json） |
| SVG 图表坐标参数化计算 | calc_chart.py（donut/line 子命令，--out/--anchor 注入模式） |
| 交互式浏览器查看本地 HTML | serve_local.py（--port / --ttl；用完即停） |

## 各脚本职责

### impact_analyzer.py — 转换前影响分析（PDF 精简版）
扫描 HTML 中对 PDF 输出有影响的特性（动画/过渡、浮动定位、交互组件遗留、页眉页脚、数据图表 SVG 数量），输出告知级已知限制清单。**不作为转换确认的触发条件**（PDF 链路默认直转）；items 由 LLM 写入交付说明。bs4 缺失时自动降级正则扫描。

### html2pdf.py — HTML→PDF 转换
Playwright 无头 Chromium 按打印态整页渲染（`page.pdf()`），视觉保真 ~95%、零语义提取、零内容丢失。内置渲染前修复 pass 链（完整清单见 `references/conversion-guide.md` §3）：打印 CSS 注入（含 `tbody tr` 行级 avoid）、Tab 篇章标题提取、内容恢复、封面/尾页三桶布局适配、图表 DOM 修复、尾部清理、超宽表格缩放、窄列保护、可拆表表头重复（≥6 行）、大块分页兜底（703px 视口，表/卡 ≥300px 强制可拆）、页眉页脚模板提取、封面边距自适应、渲染后空白页删除。仅依赖 playwright；pymupdf 可选（空白页检测，缺失降级警告）。

### postprocess_pdf.py — PDF 后处理
PyMuPDF 盖印页码/页眉/页脚（Chromium 原生页脚是全局的，无法跳封面/正文从 1 起，故由本脚本补齐）。与 html2pdf.py 的 footer_template 机制互斥（两条路由见 pdf-generator-spec.md Phase 3）。

### check_pdf.py — PDF 产物验收
纯脚本校验：页数、空白页、每页文字量、页尾留白（真残页判定：内容 <40 字符且留白 >N%）。封面/尾页豁免。只读。

### post_gen_check.py — HTML 生成后校验（三查之一）
16 项检查（几何 9 项 Playwright + 结构 7 项 bs4；编号 11 已移除——原 Word 白名单契约，PDF 链路不适用，详见文件头注释）。判定逻辑明细见其文件头注释。只读。

### chart_validator.py — 图表数学校验（三查之二）
饼/环/折/面积/雷达/散点六类数学校验（坐标连续性、角度和、数据-标签对应、颜色一致等）；未覆盖类型诚实提示。只读。

### verify_consistency.py — 引用一致性自检（三查之三）
cite↔source 配对、内部锚点配对、指标数字一致性、SVG 文字重叠（Playwright 可选）。只读。

### calc_chart.py — 图表坐标计算
donut/line 坐标程序化生成；`--out {html} --anchor {锚名}` 锚点注入模式（幂等可重跑，坐标零手抄）。

### extract_old.py — 旧 HTML 摘要提取
结构/数据/装饰/档位四维摘要，秒级替代通读整份旧文件。

### serve_local.py — 临时本地服务器
只服务单个 HTML 文件、绑定 127.0.0.1、自动挑端口、--ttl 自动退出；浏览器工具拦截 file:// 时的标准通道。**常驻服务器：调用方必须走后台命令模板启停，用完即停。**

**导入入口脚本自检项**：win/convert.ps1 与 unix/convert.sh 的环境管理逻辑（conda → venv 兜底、依赖补装、Playwright Chromium 安装）内置在入口内，运行前无需手工准备环境。

## 运行方式

### 通过入口脚本运行（转换链唯一入口）
```powershell
# Windows
.\scripts\win\convert.ps1 -InputFile ".temp\report.html" -OutputFile "report.pdf"
```

```bash
# Unix
./scripts/unix/convert.sh --input ".temp/report.html" --output "report.pdf"
```

### 直接运行 Python 脚本（生成期三查 / 校验 / 后处理）
```bash
python scripts/post_gen_check.py input.html [--json]
python scripts/chart_validator.py input.html [--json]
python scripts/verify_consistency.py input.html [--json]
python scripts/check_pdf.py output.pdf --max-tail-blank 40
python scripts/postprocess_pdf.py input.pdf output.pdf --page-number --cover-skip
python scripts/impact_analyzer.py input.html --json
```

> Python 运行时自动将 `scripts/` 目录加入 `sys.path`（脚本内已处理），同目录 `.py` 之间如日后新增 import 也可直接引用。

## 修改指南

- **改表格拆分阈值**：`post_gen_check.py` 的 `SMALL_TABLE_MAX_ROWS`（小表上限）与 `html2pdf.py` 的 `HEADER_REPEAT_MIN_ROWS`（表头重复下限）必须保持“后者 = 前者 + 1”，并跑一张含 ≤5 行小表与 6~14 行中等表的样例 HTML 验证（小表不报、中等表报 FAIL；转换后中等表跨页且新页有表头）。高度阈值（≥300px）只在 html2pdf 大块兜底 pass 中改。
- **改渲染 pass**：只改 `html2pdf.py` 对应 pass；改完先跑一遍现有样例 HTML 对比 PDF 页数与空白页（回归）。
- **改校验项编号/逻辑**：post_gen_check 修改后同步更新其文件头注释与 pdf-generator-spec.md「生成后强制脚本校验」段（现引用"第 1-4、8、10、12-13、15 项几何 + 第 5~7、9、14、16-17 项结构"）。
- **新增打印规则**：html2pdf 注入 CSS 的选择器只认通用类名；新增防护时同步在 class-registry.md 表 1 登记类名与行为。

## 脚本编写规范——重量级外部程序单会话复用（强制，2026-09-24 固化）

新增/修改 scripts/ 下脚本时，重量级外部程序（Playwright Chromium）必须在单次脚本运行内单会话复用，禁止在函数级各自启停：一次启动打开，做完该脚本内全部工作再退出。会话存在随机崩溃风险，需配套"崩溃后重开一次（仅一次，防循环）"的自愈逻辑；崩溃后无法重跑的检查项按各检查的降级路径处理并**显式输出降级原因**（禁止空括号吞异常）。

## 入口脚本语法检查（强制，2026-10-27 固化）

修改 `win/convert.ps1` / `unix/convert.sh` 后，保存与交付前**必须跑语法检查**——编辑工具报"成功"不等于落盘文件语法完整：2026-10-27 已发生两次 multiedit 编辑成功但留下结构性残渣的事故（convert.ps1 残留 19 行孤儿代码块；convert.sh 残留游离 `fi`，属致命语法错误——bash 直接拒跑整条转换链）。长文件、多处相近锚点、连续多次编辑时尤其高危。

检查命令（改完即跑，退出码/计数 0 = 通过）：

```powershell
# .sh：任一 bash 均可（macOS/Linux 自带；Windows 用 Git bash 或 WSL）
bash -n "<convert.sh 绝对路径>"
# Windows 本机 Git bash 示例：
& "C:\Program Files\Git\bin\bash.exe" -n "<convert.sh 绝对路径>"; $LASTEXITCODE

# .ps1：PS 5.1 内置解析器（无需 PS7）
$errs = $null; $null = [System.Management.Automation.Language.Parser]::ParseFile("<convert.ps1 绝对路径>", [ref]$null, [ref]$errs); $errs.Count
```

Python 脚本改动后跑 `python -m py_compile <文件>`，同属本规范。三类检查全部通过才可视为改动落盘完成。

## HTML 修订编辑规则（自 pdf-generator-spec.md 迁入，开发者文档）

> pdf-generator-spec.md 只保留摘要指针。做 HTML 增补/修订时必须遵守以下 5 条：

1. **multiedit 的 oldString 锚点避开中文弯引号**：multiedit 对含弯引号""''的 oldString 确定性失配（对照实验：multiedit 含弯引号 4/4 失败、不含 8/8 成功；edit 工具不受影响、含弯引号 2/2 成功——问题仅在 multiedit 参数处理层）。multiedit 锚点改选不含弯引号的连续文本段；避不开时改用单 edit（实测可用弯引号锚点）或先 grep 核对锚点精确形态再构造。
2. **multiedit 报错后禁止直接重发全部 edits**：工具文档声称"全成功或全不应用"，实测行为是逐个应用、失败跳过——报错时文件已处于部分应用状态。必须先 grep 逐项核对实际应用情况，只补发未生效的编辑；直接重发全部会把已应用项重复插入，造成内容重复事故。
3. **multiedit 参数名必须核对（强制）**：multiedit 的每个编辑项参数必须写 `oldString` / `newString`，**禁止写成 `oldText` 等错误字段名**——参数名写错会让工具异常执行，可能把整个文件内容替换成单条片段（事故：60KB HTML 被替换成 10 行 CSS，产物丢失）。批量编辑前逐项核对参数名与锚点；**大文件（>20KB）的修改优先用顺序 edit 而非 multiedit**，降低批量编辑风险。
4. **编辑后必须重读确认再继续（强制）**：任何 write/edit/multiedit 覆盖文件后，先 read 确认内容完整（行数合理、关键锚点存在）再继续下一步；发现异常（如行数骤减、内容残缺）立即停止并评估，不得在损坏文件上继续写或覆盖。

5. **中文文件批量改写禁用 PowerShell 管道（强制）**：Windows PowerShell 5.1 裸 `Get-Content`/`Set-Content` 处理无 BOM 的 UTF-8 中文文件会产生乱码（事故：整篇中文 HTML 改写后报废）。改中文 HTML 及含中文锚点的 md 优先 edit/multiedit；需脚本批处理时用 Python `io.open(..., encoding="utf-8")` 显式编码。改写后按第 4 条重读，确认中文锚点未乱。

## 沿革

- 2026-11-09：从 html-generator 裁剪为 pdf-generator（PDF 专用链路）。Word/Markdown 转换端 12 个脚本（html2docx 四层、html2md、docx_utils、sem_common、apply_typography、postprocess_docx、check_word、stamp_check）与交互验证（verify_interactive）移除；长表阈值等常量按 PDF 链路实际用量内联；post_gen_check 第 11 项（Word 白名单契约）移除——PDF 走 Chromium 整页渲染，无内容丢弃路径。

> AI生成