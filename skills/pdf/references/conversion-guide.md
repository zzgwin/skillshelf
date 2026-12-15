# PDF 转换指南 conversion-guide（转换端专用）

> **定位**：HTML → PDF 转换的全流程细则。pdf-generator-spec.md Phase 3 已浓缩主流程；本文件承载完整细则，**在触发 PDF 交付特性（页码/页眉/页数自校准）或排查转换问题时按节读取**。
>
> 章节：§1 转换链路总览 / §2 保真度与已知限制 / §3 渲染前修复 pass（内置机制）/ §4 影响分析 / §5 产物验收与 FAIL 处置 / §6 后处理参数 / §7 页数自校准 / §8 环境兜底与排错 / §9 转换脚本说明。

## 1. 转换链路总览

标准链路（pdf-generator-spec.md Phase 3，全自动无确认环节）：

```
三查通过（post_gen_check + chart_validator + verify_consistency 全 FAIL 清零）
  ↓
convert.ps1 / convert.sh（入口：依赖管理 + 影响分析记录 + 备份守护 + 调用 html2pdf.py）
  ↓
check_pdf.py --max-tail-blank 40（产物验收）
  ↓（仅用户指定页数时）
页数自校准（§7）
  ↓（仅用户要求页码/封面不计页码/页眉时）
postprocess_pdf.py（§6，两条路由见 pdf-generator-spec.md Phase 3 第 5 步）
  ↓
交付 PDF（含已知限制告知清单）
```

**入口只此一条**：Windows `scripts/win/convert.ps1 -InputFile {html} -OutputFile {pdf}`；macOS/Linux `scripts/unix/convert.sh --input {html} --output {pdf}`。入口自动管理 Python 环境（conda 优先 → venv 兜底，首次自动装依赖 + Playwright Chromium）、转换前自动备份旧产物（`convert-backup/` 留 3 份）、转换前自动跑影响分析并打印已知限制。

## 2. 转换保真度与已知限制

| 维度 | 表现 |
|---|---|
| 视觉保真 | ~95%，近乎 1:1 还原 HTML 渲染（背景/渐变/圆角/阴影/Flex/Grid 全部原生保留） |
| 语义保真 | 100%（Chromium 整页渲染，零语义提取——HTML 里看得见的，PDF 里必然存在） |
| 内容丢失 | 无路径（交互静态化只隐藏纯交互控件且展开全部面板/折叠体；`display:none` 的含内容元素被内容恢复 pass 强制展开） |
| 已知限制 | ① 动画/过渡定格为静帧（生成端规则已保证冻结态完整）；② 浮动定位（position/float）在分页处可能位置偏移；③ 交互组件静态化（Tab 全展开、按钮隐藏，内容不丢） |

**HTML 是源文件**——以 HTML 为准，PDF 由它打印渲染而来，所见即所得。

## 3. 渲染前修复 pass 清单（html2pdf.py 内置，禁止手写替代的原因）

`html2pdf.py` 在 `page.pdf()` 之前执行十余个修复 pass，手写转换脚本无法覆盖，会引入以下已被机制根除的缺陷：

| pass | 作用 |
|---|---|
| 打印 CSS 注入 | body 归零、封面/尾页满页、分页策略（`.card`/`.callout`/`.stat`/`.timeline li`/图表级 avoid）、`tbody tr` 行级 avoid（所有表）、`h1-h3` 防孤悬页尾、表头 nowrap |
| Tab 篇章标题提取 | Tab 按钮文字提升为面板标题（内容恢复，防"篇章标签丢失"） |
| 内容恢复 | `<details>` 全展开、`display:none` 含内容元素恢复、max-height 折叠体展开、visibility/opacity 隐藏恢复 |
| 封面/尾页布局适配 | 三桶分类：横向 flex 封面保留布局 / 居中封面注入堆叠居中 / 非居中封面按原水平对齐（防封面拍平/错位两类事故） |
| 图表 DOM 修复 | 可滚动图表容器缩放、绝对定位偏移修复、overflow:hidden 裁切展开 |
| 尾部清理 | 移除 body 末尾空容器（防多余空白页） |
| 可滚动超宽表格缩放 | `overflow-x:auto` 表格等比缩小至页宽内（防裁切） |
| 窄列保护 | colgroup 短内容列最小宽度自动提升（序号/状态列防竖排拆行） |
| 表头跨页重复 | ≥6 行可拆表恢复 thead 跨页重复（≤5 行小表整块呈现，无需重复） |
| 大块分页兜底 | 渲染前按 **703px 打印视口**实测，**≥300px 的表**强制 `break-inside:auto` + 行级 avoid + 表头重复；**≥300px 的纯文字 `.card`** 同样改为可拆（根除“整块推页留白”，2026-11-10 验收报告 39%~47% 留白事故） |
| 页眉页脚提取 | `.page-header`/`.page-footer` 文本提取为 Chromium 每页模板 |
| 封面边距自适应 | 启用页眉/页脚后按实际边距修正封面 min-height（防封面溢出产生空白页） |
| 渲染后清理 | 尾页空白页检测删除（PyMuPDF） |

## 4. 影响分析与已知限制告知

`impact_analyzer.py` 在 convert 入口自动运行（`--json` 模式），扫描结果直接打印到转换日志：

```
[INFO] PDF 已知限制（告知级，交付说明中列出）:
  - 动画/过渡效果将定格为静帧（基础样式承载的最终视觉不受影响）
  - 已检测到页眉，将提取为每页重复显示（Playwright header/footer template）
```

- **告知级，无阻塞**：PDF 无内容丢失路径，所有已知限制不构成转换确认的触发条件（2026-11-09 定稿）
- 输出 JSON 的 `items` 列表须在交付说明中原样列出；`need_remind=false` 时交付说明写"无已知限制"
- 手动运行：`python scripts/impact_analyzer.py {html} --json`

## 5. PDF 产物验收（check_pdf）

```bash
python scripts/check_pdf.py <pdf文件> [--expected-pages N] [--min-chars N] [--max-tail-blank 40] [--json]
```

| 检查项 | 启用条件 | 校验方法 |
|---|---|---|
| 文件可打开、页数 >0 | 总是 | PyMuPDF 读取页数 |
| 总页数达标 | 仅 `--expected-pages N` 时（默认 ±2 达标；`--direction max|min` 仅在与用户明确约定精确页数时使用，日常不设页数上/下限） | PyMuPDF 逐页统计 |
| 无空白页 | 总是 | 每页必须有文本或图片，中间空白页报 FAIL |
| 单页文字量正常 | 总是（`--min-chars N` 可调阈值，默认 2） | 纯文本页字符数低于阈值报 FAIL（纯图片页跳过） |
| 页尾留白 | 仅 `--max-tail-blank N` 时（默认传 40） | 逐页测正文页内容底部（文字块 + 含描边矢量 + 位图；排除右下角页码与纯色背景矩形）；封面/尾页豁免。**口径**：不再按留白百分比一刀切判级——含真实内容自然收尾、仅尾部留白大的页视为**正常分页**（PASS）；**仅"页面有效字符 <40（近空白/残句）且留白 >N%"的真残页**才 FAIL。留白 WARN（40%~60%）放行前必须读该页文字块分布实证断点（典型根因即长表/图卡被整块 avoid 推页），不得只凭百分比 |

**常见 FAIL 处置**：

| 现象 | 根因排查 | 修复 |
|---|---|---|
| 空白页 / 近空残页 | 尾部空容器；`break-before:page` 撞上一个自然分页；封面 min-height 溢出 | 删尾部空 div；去掉多余分页标记；交给入口的尾部清理 + 边距自适应 pass 后复转 |
| 页数偏差大（指定页数时） | 先判断类型：某些页底部 >200px 空白 = 分页浪费型；各页填充均匀但整体多/少 = 内容量型 | 分别见 §7 处置表 |
| 留白大页（WARN） | 大表/大卡整块 avoid 推页 | 跑 `check_pdf.py --diagnose` 看断点（第几页/哪个元素/留多少）；表格默认应可拆，只有 ≤5 行且 <300px 小表才写 avoid（post_gen_check 第 14 项生成期拦截，转换端 ≥300px 自动解禁） |
| 页面文字量低 | 内容被 CSS 隐藏（visibility/opacity/JS 控制） | 交给内容恢复 pass；生成端别用 display:none 承载内容 |

## 6. PDF 后处理参数

PDF 转换由 html2pdf.py 通过 Chromium `page.pdf()` 完成，该接口的原生页眉页脚是全局的（所有页统一显示，无法跳过封面、无法让正文从 1 起）。因此"封面不计页码""正文页码从 1 起"等需求需通过后处理脚本 `postprocess_pdf.py` 实现（两条路由与 HTML 侧做法见 pdf-generator-spec.md Phase 3 第 5 步——生成端在写 HTML 时就要决定加不加 `.page-footer`）。

```
python scripts/postprocess_pdf.py <input.pdf> <output.pdf> [--page-number] [--cover-skip] [--header-text "文本"] [--footer-text "文本"]
```

| 参数 | 作用 |
|---|---|
| `--page-number` | 在正文页右下角盖印"第 N 页 / 共 M 页" |
| `--cover-skip` | 封面页（第 1 页）不计页码，正文从第 1 页起编号 |
| `--header-text "文本"` | 正文页顶部盖印页眉文字（居中、灰字、带底线） |
| `--footer-text "文本"` | 正文页左下角盖印页脚文本 |

执行顺序：页眉 → 页脚文本 → 页码；输出到新文件（输入输出可为同一路径外的不同名）。依赖 pymupdf。

## 7. PDF 页数自校准（仅用户指定页数时启用）

PDF 用 Chromium 渲染分页，大量"推页留白"（含图卡/表格/卡片放不下时整块推到下页，前页空一大片）导致页数与内容量非线性——删了几行文字但页数不变很常见。因此 PDF 自校准比线性字数估算多一步"偏差类型判断"：

| 步骤 | 说明 |
|---|---|
| 转换后立即查页数 | 转 PDF 后**先跑** `check_pdf.py <pdf> --expected-pages N`（仅页数，轻量），**不要先做后处理** |
| 判断偏差类型 | 用 PyMuPDF 逐页查最后一个文字 span 的 `y_bottom`：若某些页距页面底部 >200px 空白 → **分页浪费型**偏差；若各页填充均匀但整体多了/少了 → **内容量型**偏差（该检测已工具化：`check_pdf.py --max-tail-blank 40` 直接输出逐页留白百分比，见 §5） |
| 内容量型偏差 | **N±2 内一律放行**（页数为期望值，不设上/下限，禁止因口头区间的上/下限差 1 页返工）→ 直接进入后处理；仅超出 N±2 时 → 按缺口页数 × (当前内容量 ÷ 当前页数) 一次性增删，重转后再查，一次到容差内即停 |
| 分页浪费型偏差 | 先修结构（缩小图卡高度、收紧卡片 padding、拆分跨页大表为主表+续表），再重转查页数——此时增删文字无效（推页行为未变） |
| 后处理只跑一次 | 页数收敛后才运行 `postprocess_pdf.py`(盖印页码/页眉)，禁止在页数循环中跑 |

> 已发生事故：2026-09-24 验收报告 PDF 生成时 6 轮"改→转→查"循环耗时 28 分钟。根因：①未区分"分页浪费"与"内容量不足"，在分页浪费时试图增删文字收效甚微；②图卡 break-inside:avoid 整块推页产生大量留白。

## 8. 环境兜底与排错

- **硬性禁令的原因**（禁令本体见 pdf-generator-spec.md Phase 3）：`html2pdf.py` 内置十余个渲染前修复 pass（§3 清单），手写脚本无法覆盖，会退化出封面拍平、内容隐藏丢失、高表推页留白等已根除的缺陷。如脚本报错，应排查报错原因并修复调用方式（如安装缺失依赖、检查文件路径），而非自行编写替代脚本。
- **conda 环境故障时的 venv 兜底**：如 `convert.ps1` 因 conda 环境损坏（`python.exe` 缺失或依赖包缺失）而失败，可直接用 venv 的 python.exe（`$env:USERPROFILE\.html-convert-env\Scripts\python.exe`）调用转换脚本绕过 conda 层。
- 转换脚本自动管理 Python 虚拟环境（venv/conda），首次运行自动安装依赖（含 Playwright Chromium 下载）。

### PermissionError（目标文件被占用）三步处置（2026-10-22 事故固化）

转换写目标文件报 `PermissionError: [Errno 13]` 时，禁止原样重试，按三步处置：

1. **诊断占用类型**（PowerShell 独占打开测试）：
   `try { $fs=[System.IO.File]::Open("目标文件",'Open','ReadWrite','None'); $fs.Close(); "未被锁定" } catch { "被锁定" }`
   - 目标文件被锁定 → 用户阅读器正打开着（本机最常见）；
   - 换一个新文件名仍报错 → 多为并行会话向同名文件写入（多会话在同一工作目录转换同名主题会撞车）或杀软拦截，**不要反复重试**，改用带语义的独立名（如"-修复版"）；
   - 文件不存在仍报错 → 检查目录 ACL / 杀软。
2. **单文件占用**：按用户同名规则换名输出（{主题}-新 / -新2 递增，或语义化如 -修复版），交付时说明新文件名与原名未被覆盖的原因；用户打开中的原文件保持不动。
3. **报错但目标文件已存在时，必须抽查内容归属后才可使用**：用 PyMuPDF 抽取该文件首页文本，与源 HTML 的标题特征、关键数据点（3~5 项）比对。已发生事故：并行会话恰好也写同名文件，落盘的是另一套数据体系的报告；归属不符的文件不是本任务产物，不得交付，也不得当作"转换失败"的排查对象重复折腾。

## 9. 转换脚本说明

详见 `scripts/scripts-guide.md`。本技能脚本全部独立、零共享依赖：`html2pdf.py`（转换，仅依赖 playwright/可选 pymupdf）、`impact_analyzer.py`（影响分析，bs4 可选）、`check_pdf.py`（验收，pymupdf）、`postprocess_pdf.py`（后处理，pymupdf）、生成期校验三件套（`post_gen_check.py` / `chart_validator.py` / `verify_consistency.py`）与工具（`calc_chart.py` / `serve_local.py` / `extract_old.py`）。`scripts/post_gen_check.py` 与 `scripts/html2pdf.py` 分列两个相关常量：`SMALL_TABLE_MAX_ROWS = 5`（小表行数上限，≤5 行才允许整表 avoid）与 `HEADER_REPEAT_MIN_ROWS = 6`（可拆表表头重复下限，两者应满足“后者 = 前者 + 1”），修改时两文件必须同步。依赖清单见 `scripts/requirements.txt`。

> AI生成