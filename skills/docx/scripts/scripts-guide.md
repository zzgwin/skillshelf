# scripts-guide.md — 脚本加载说明

> docx-generator 技能 `scripts/` 目录的模块拆分架构与加载指南（自 html-generator 分叉，转换脚本与上游同源）。
> 适用于 LLM 选择加载脚本、开发者修改维护、排查转换问题。

## 目录结构

```
scripts/
├── sem_common.py            # 公共语义识别层
├── docx_utils.py            # Word OXML 工具层（字体/调色板/OXML操作）
├── html2docx_core.py        # 核心层处理
├── html2docx_enhanced.py    # 增强层处理
├── html2docx_scene.py       # 场景层处理
├── html2docx_advanced.py    # 高级层处理
├── html2docx.py             # 主入口 + 分发器
├── impact_analyzer.py       # 转换前影响分析（降级清单，convert 入口内运行）
├── postprocess_docx.py      # Word 后处理（TOC/分节/页码/封面，参数化按需启用；--table-header 基线防护已由 convert 入口 docx 转换成功后自动执行，2026-11-06）
├── stamp_check.py           # 产物盖章检测（只读；convert 入口覆盖同名 docx 前验章，DRIFT=exit 1）
├── check_word.py            # Word 产物校验（按用户要求启用检查项）+ --render-pdf 渲染测量模式（docx→PDF，自动探测 soffice）
├── check_pdf.py             # PDF 产物验收（页数/空白页/文字量，纯脚本；本技能用于 Word 审计三连跑第 3 步）
├── post_gen_check.py        # HTML 生成后校验（表头拆行/标签裁剪/图表标签侵入/SVG渲染完整性/封面数据栏折行，几何测量）
├── extract_old.py            # 旧 HTML 一键提取结构化摘要（结构/数据/装饰/档位；替代子代理通读旧文件，2026-10-28 新增）
├── calc_chart.py             # SVG 图表坐标参数化计算（donut/line，输出可直接粘贴的 path/polyline；2026-10-28 新增）
├── serve_local.py            # 交互式浏览器查看的临时本地服务器（单文件服务/自动端口；file:// 被工具层拦截时的标准通道）
├── estimate_pages.py         # 转换前页数估页器（Playwright 块高装箱模拟 Word 分页；自有脚本，2026-11-09 新增）
├── requirements.txt         # Python 依赖清单
├── win/convert.ps1          # Windows 入口脚本（docx 专用；含 -ExpectedPages/-TocPlanned 页数闸门）
└── unix/convert.sh         # Unix 入口脚本（macOS/Linux/Git Bash；链路与参数对齐 win 版，2026-11-10 恢复）
```

## 依赖关系图

```
                     ┌──────────────────────────────────────────────┐
                     │              sem_common.py                   │
                     │  （语义识别 / IR 归约 / 数据解析）            │
                     └──────────────────┬───────────────────────────┘
                                        │
                                        ▼
                             impact_analyzer.py
                             （影响分析，convert 入口内运行）
                             只加载 sem_common


                     ┌──────────────────────────────────────────────┐
                     │              docx_utils.py                   │
                     │  （字体 / 调色板 / 颜色解析 / OXML 操作）     │
                     └──┬───────────────────────────────────────────┘
                        │
            ┌───────────┼───────────────────┐
            ▼           ▼                   ▼
        html2docx_core   html2docx_enhanced   html2docx_scene    html2docx_advanced
        （6种核心IR）     （4种增强IR）         （5种场景IR）       （10种高级IR）
                │                               ↑                   ↑
                └───────────────────────────────┘                   │
                       跨层依赖：                                     │
                       scene → core.process_table                    │
                       advanced → core.process_table                 │
                       advanced → core._extract_img_bytes             │
                        │                   │                   │
                        └───────────────────┴───────────────────┘
                                          ▼
                                html2docx.py
                                （主入口 + 分发器）
                                import 全部模块
```

## 按需加载矩阵

| 场景 | 需要加载的脚本 |
|------|---------------|
| HTML → Word 转换 | html2docx.py（自动加载 sem_common → docx_utils → core → enhanced → scene → advanced） |
| 转换前影响分析 | impact_analyzer.py（自动加载 sem_common） |
| Word 后处理（目录域/页眉/页码/分节/封面底色/表头跨页） | postprocess_docx.py（独立，参数化：--toc / --header-text / --page-number / --cover-no-header / --cover-color / --table-header） |
| Word 产物校验（页数/页眉/页码/目录/封面/表格） | check_word.py（独立，参数化：--expected-pages / --require-header / --require-page-number / --require-toc / --has-cover / --has-tables） |
| docx 渲染测量 PDF（§7 三连审计第 2 步，供 check_pdf 量分页） | check_word.py --render-pdf DIR（独立模式：自动探测 soffice，PATH→常见安装路径；不跑校验项直接退出，2026-11-05 固化） |
| Word 审计第 3 步验收（页数/空白页/文字量/页尾留白） | check_pdf.py（独立，参数化：--expected-pages / --min-chars / --max-tail-blank / --json） |
| HTML 生成后校验（表头拆行/标签裁剪/图表标签侵入/SVG渲染完整性/封面数据栏折行） | post_gen_check.py（独立，Playwright 几何测量，纯脚本不截图；参数化：--json） |
| 旧 HTML 一键提取结构化摘要（生成新版复用旧版结构/数据/装饰时） | extract_old.py（独立，零依赖仅需 bs4；参数化：--json） |
| SVG 图表坐标参数化计算（环形图/饼图/折线图） | calc_chart.py（独立，零依赖；参数化：donut/line 子命令） |
| 交互式浏览器查看本地 HTML（file:// 被工具层拦截时） | serve_local.py（独立，单文件服务/自动端口；参数化：--port / --ttl） |
| 修改语义识别逻辑 | sem_common.py（一处修改，三份脚本同步生效） |
| 修改 Word OXML 操作 | docx_utils.py |
| 修改封面/标题/段落/表格/图片处理 | html2docx_core.py |
| 修改指标卡/callout/时间线/代码块处理 | html2docx_enhanced.py |
| 修改卡片网格/分隔线/Tab组/折叠组/Hero处理 | html2docx_scene.py |
| 修改引用/多栏/对比卡/FAQ/标签/画廊/定价表/图标列表/尾页处理 | html2docx_advanced.py |
| 修改分发逻辑/全局样式/页面背景 | html2docx.py |

## 各模块职责

### sem_common.py — 公共语义识别层
被 html2docx / impact_analyzer 共用，消除重复维护。

**导出内容：**
- 常量：`SEMANTIC_CLASSES`（12种块级语义class + cite/source-list 2种辅助）、`GROUPABLE`（可聚合类型）
- 基础工具：`get_text_content`、`find_semantic_class`、`semantic_children`、`get_data_cols`、`is_visible_text`
- 语义识别：`classify_element`（单元素→IR类型）、`flatten_semantic_blocks`（body→语义块列表）
- 数据解析：`parse_table_data`（HTML表格→二维列表）、`parse_style_blocks`（预解析`<style>`块）

**升级收益：** impact_analyzer 升级到 sem_common 完整版后，具备对 Tab组/compare-grid/折叠组的识别（历史注：分叉前 html2md 和 impact_analyzer 曾各自维护子集版本，不识别这些结构）。

### docx_utils.py — Word OXML 工具层
Word 文档操作的底层工具，被 html2docx 的四个处理层共用。

**导出内容：**
- 字体：`DEFAULT_FONT`、`CODE_FONT`（跨平台自动适配）
- 调色板：`PALETTES`、`CALLOUT_COLORS`
- 颜色工具：`hex_to_rgb`、`is_dark_color`、`extract_bg_with_gradient_fallback`、`extract_bg_from_styles`、`extract_color_from_styles`、`extract_body_background`、`extract_img_width_px`
- OXML 操作：`set_run_font`、`add_page_break`、`inject_page_break_before`、`flush_pending_page_break`、`set_cell_margins`、`set_table_borders_nil`、`set_table_borders`、`set_cell_borders`、`set_table_width_percent`、`apply_shading`、`apply_shading_to_cell`、`set_page_background`

### html2docx_core.py — 核心层处理（6种 IR）
覆盖 90% 场景的基础内容类型。

| IR 类型 | 处理函数 | 说明 |
|---------|---------|------|
| title_page | process_title_page | 封面页（1x1表格垂直居中 + 深色底 + 白字） |
| heading | process_heading | 章节标题（Heading 1/2/3） |
| paragraph | process_paragraph | 正文段落 |
| bullet_list | process_bullet_list | 无序/有序列表 |
| table | process_table | 数据表格（全宽 + 表头shading） |
| image | process_image | 图片（data-float → 表格定位） |

被 `html2docx_scene.py` 跨层调用 `process_table`（Tab面板内嵌套表格）；
被 `html2docx_advanced.py` 跨层调用 `process_table`（对比兜底）和 `_extract_img_bytes`（画廊图片提取）。

### html2docx_enhanced.py — 增强层处理（4种 IR）

| IR 类型 | 处理函数 | 说明 |
|---------|---------|------|
| stat_block | process_stat_block | 指标卡片（无边框表格 + 顶部accent线） |
| callout | process_callout | 提示/警告/引用（底色 + 左边框段落） |
| timeline | process_timeline | 时间线（两列表格） |
| code_block | process_code_block | 代码块（等宽字体 + 浅灰底色） |

不依赖其他处理层，只依赖 docx_utils。

### html2docx_scene.py — 场景层处理（5种 IR）

| IR 类型 | 处理函数 | 说明 |
|---------|---------|------|
| card_grid | process_card_grid | 卡片网格（无边框表格 + 顶部accent线；2026-10-21 起列数读 data-cols，满列换行=data-cols 决定列数、卡片按源码顺序填入，行级 w:cantSplit 防拆分） |
| divider | process_divider | 章节饰线（── ◆ ──） |
| tab_group | process_tab_group | Tab切换组（标签→面板交替展开） |
| collapse_group | process_collapse_group | 折叠展开组（标题+正文全展开） |
| hero_banner | process_hero_banner | Hero横幅（标题段落 + 装饰横线） |

跨层依赖：`_output_tab_panel` 调 `html2docx_core.process_table` 处理面板内嵌套表格。

### html2docx_advanced.py — 高级层处理（10种 IR）

| IR 类型 | 处理函数 | 说明 |
|---------|---------|------|
| quote | process_quote | 引用语录（斜体 + 左边框 + 缩进） |
| columns | process_columns | 多栏并排（无边框表格列） |
| compare_cards | process_compare_cards | 并排对比卡片（推荐卡渐变+白字） |
| comparison | process_comparison | 左右对比（两列表格） |
| faq | process_faq | 问答对（加粗问题 + 缩进段落） |
| badge_group | process_badge_group | 标签组（顿号分隔文本） |
| gallery | process_gallery | 图片画廊（图片纵列） |
| pricing_table | process_pricing_table | 定价对比表（高亮列shading） |
| icon_list | process_icon_list | 图标列表（普通列表，图标丢失） |
| end_page | process_end_page | 尾页/致谢页（1x1表格居中 + 背景色） |

跨层依赖：`process_comparison` 兜底调 `html2docx_core.process_table`；`process_gallery` 调 `html2docx_core._extract_img_bytes`。

### html2docx.py — 主入口 + 分发器
只保留：
1. `import` 全部模块
2. `convert_html_to_docx(html_path, docx_path)` — 主转换函数（创建Document、设置全局样式、遍历语义块、分发处理）
3. `process_block(doc, element, ir, group_info, palette, ...)` — IR分发器（25种IR → 对应处理函数）
4. `__main__` 入口

### impact_analyzer.py — 转换前影响分析
从 sem_common 导入 `find_semantic_class` 和 `classify_element`，只保留影响分析逻辑；convert 入口转换前自动运行并输出降级清单。

## 运行方式

### 通过入口脚本运行
```powershell
# Windows
.\scripts\win\convert.ps1 -Format docx -InputFile report.html -OutputFile report.docx -Yes
```

```bash
# macOS / Linux / Windows Git Bash（参数映射：-Yes→--yes，-DriftYes→--drift-yes，
# -ExpectedPages→--expected-pages，-TocPlanned→--toc-planned；退出码与 win 版一致）
./scripts/unix/convert.sh --input report.html --output report.docx --yes
```

### 直接运行 Python 脚本
```bash
python scripts/html2docx.py input.html output.docx
python scripts/impact_analyzer.py input.html --format docx --json
```

> Python 运行时自动将 `scripts/` 目录加入 `sys.path`，同目录 `.py` 文件可直接 `import`，无需修改路径配置。

## 修改指南

### 添加新的 IR 类型
1. 在 `sem_common.py` 的 `classify_element` 中添加识别规则
2. 在 `sem_common.py` 的 `flatten_semantic_blocks` 中添加聚合/分块逻辑（如需要）
3. 在对应的处理层文件中添加 `process_xxx` 函数
4. 在 `html2docx.py` 的 `process_block` 分发器中添加 `elif` 分支
5. 在 `impact_analyzer.py` 的 `WORD_DEGRADATION` 中添加降级说明（如需要）

### 修改已有处理逻辑
直接修改对应层级的文件即可，无需改动其他文件。例如修改指标卡片处理 → 只改 `html2docx_enhanced.py` 中的 `process_stat_block`。

### 修改语义识别逻辑
只改 `sem_common.py` 一处，html2docx / impact_analyzer 同步生效。

### 产物盖章纪律（强制，2026-10-22 固化，防复发）

漂移检测链路：**盖章**（转换链收尾写 `docx_utils.SKILL_STAMP` → core.lastModifiedBy）→ **验章**（stamp_check.py，convert 入口覆盖同名 docx 前调用，exit 1 = [DRIFT]）→ **拦截**（漂移且未获 -DriftYes/交互 Y → exit 3）→ **备份兜底**（convert-backup/，覆盖前无条件执行，不依赖检测结果）。

规则：
1. **新增/修改任何保存 docx 的脚本，收尾必须保证 lastModifiedBy == SKILL_STAMP**：纯 python-docx 脚本在最终 save 前设置 `doc.core_properties.last_modified_by = SKILL_STAMP`（如 html2docx.py）；含 Word COM 的脚本必须在 COM 保存之后调 `docx_utils.stamp_skill_output()` 补盖（COM 的 d.Save() 会把该字段重写为编辑器用户名，漏补 = 下次重转误报 [DRIFT]）
2. convert 入口（win/convert.ps1 / unix/convert.sh）覆盖同名旧产物前必须：先无条件备份（convert-backup/，留 3 份）→ 再跑 stamp_check.py；exit 1（漂移）且未获 -DriftYes/--drift-yes/交互 Y → exit 3 中止
3. stamp_check.py 只读不改
4. 验章覆盖不了的（WPS 保存不重写字段、格式级手改）由备份层兑底：任何漂移误判都可从 convert-backup/ 找回，两层互相独立

## 脚本编写规范——重量级外部程序单会话复用（强制，2026-09-24 固化）

新增/修改 scripts/ 下脚本时，重量级外部程序（Word COM、Playwright Chromium）必须在单次脚本运行内单会话复用，禁止在函数级各自启停：一次启动打开，做完该脚本内全部工作再退出。会话存在随机崩溃风险（实测 Word COM 偶发 RPC 失败），需配套"崩溃后重开一次（仅一次，防循环）"的自愈逻辑，崩溃后无法重跑的检查项按各检查的降级路径处理并**显式输出降级原因**（禁止空括号吞异常）。

- 正面范例：postprocess_docx.update_com（一次 COM 会话完成目录更新+表头+页数+保存，2026-10-27 起含 RPC 崩溃重开一次的自愈）；check_word.py 的 _ComManager（共享会话+崩溃自愈+降级原因显式化）
- 反面教材：check_word.py 曾在三个检查函数里各自 DispatchEx，单次验收启停 3 个 Word 实例（16.2 秒）；改造后 4.2 秒，且 RPC 崩溃消失、两项降级检查恢复精确运行
- 截图会话（2026-10-27 已修）：html2docx_scene._rasterize_element 曾每图冷启动一次 Chromium（单次 2~5 秒，5 图实测 10.4s、同内容卡还会 id 互相顶替）——现改为单会话复用（一次 launch + 每文档一次 goto + 同页定位截图/恢复，5 图实测 3.0s，CSS 路径定位消灭 id 碰撞），atexit 兜底关闭。新写重量级会话脚本仍须遵守本规范。

## 入口脚本语法检查（强制，2026-10-27 固化；2026-11-09 分叉时去重并收敛为 docx-only；2026-11-10 恢复 Unix 入口后双入口同查）

修改 `win/convert.ps1` / `unix/convert.sh` 后，保存与交付前**必须跑语法检查**——编辑工具报“成功”不等于落盘文件语法完整：2026-10-27 已发生两次 multiedit 编辑成功但留下结构性残渣的事故（convert.ps1 残留 19 行孤儿代码块；convert.sh 残留游离 `fi`，属致命语法错误——bash 直接拒跑整条转换链。当时随 Unix 支持一并移除了该入口，2026-11-10 因技能需供 Unix 用户使用而恢复，恢复时即纳入本强制检查）。长文件、多处相近锚点、连续多次编辑时尤其高危。上游曾出现同章节整段重复的编辑事故，2026-11-09 分叉时已去重。

检查命令（改完即跑，计数 0 = 通过）：

```powershell
# PS 5.1 内置解析器（无需 PS7）
$errs = $null; $null = [System.Management.Automation.Language.Parser]::ParseFile("<convert.ps1 绝对路径>", [ref]$null, [ref]$errs); $errs.Count
```

```bash
# convert.sh（bash 内置语法检查；Windows 上用 Git Bash：bash -n <convert.sh 绝对路径>）
bash -n <convert.sh 绝对路径>
```

Python 脚本改动后跑 `python -m py_compile <文件>`，同属本规范。三类检查全部通过才可视为改动落盘完成。

## HTML 修订编辑规则（自 SKILL.md 迁入，2026-11-02 瘦身时归位开发者文档）

> SKILL.md 只保留 2 行摘要指针（"HTML 修订纪律（仅编辑已生成文件时）…完整细则见 scripts-guide.md"）。做 HTML 增补/修订时必须遵守以下 5 条：

1. **multiedit 的 oldString 锚点避开中文弯引号**：multiedit 对含弯引号“”‘’的 oldString 确定性失配（对照实验：multiedit 含弯引号 4/4 失败、不含 8/8 成功；edit 工具不受影响、含弯引号 2/2 成功——问题仅在 multiedit 参数处理层）。multiedit 锚点改选不含弯引号的连续文本段；避不开时改用单 edit（实测可用弯引号锚点）或先 grep 核对锚点精确形态再构造。
2. **multiedit 报错后禁止直接重发全部 edits**：工具文档声称"全成功或全不应用"，实测行为是逐个应用、失败跳过——报错时文件已处于部分应用状态。必须先 grep 逐项核对实际应用情况，只补发未生效的编辑；直接重发全部会把已应用项重复插入，造成内容重复事故。
3. **multiedit 参数名必须核对（强制）**：multiedit 的每个编辑项参数必须写 `oldString` / `newString`，**禁止写成 `oldText` 等错误字段名**——参数名写错会让工具异常执行，可能把整个文件内容替换成单条片段（事故：60KB HTML 被替换成 10 行 CSS，产物丢失）。批量编辑前逐项核对参数名与锚点；**大文件（>20KB）的修改优先用顺序 edit 而非 multiedit**，降低批量编辑风险。
4. **编辑后必须重读确认再继续（强制）**：任何 write/edit/multiedit 覆盖文件后，先 read 确认内容完整（行数合理、关键锚点存在）再继续下一步；发现异常（如行数骤减、内容残缺）立即停止并评估，不得在损坏文件上继续写或覆盖。

5. **中文文件批量改写禁用 PowerShell 管道（强制）**：Windows PowerShell 5.1 裸 `Get-Content`/`Set-Content` 处理无 BOM 的 UTF-8 中文文件会产生乱码（事故：整篇中文 HTML 改写后报废）。改中文 HTML 优先 edit/multiedit；需脚本批处理时用 Python `io.open(..., encoding="utf-8")`。改写后按第 4 条重读，确认中文锚点未乱。

## 拆分历史

- 2026-08：从单文件 `html2docx.py`（2314行/92KB）拆分为 6 个新模块 + 精简 3 个原文件，消除三份脚本间重复维护的语义识别代码。
- 2026-10-22：固化"脚本编写规范"章节（自 SKILL.md 迁入，SKILL.md 瘦身时归位开发者文档）。

- 2026-10-22：新增产物漂移拦截机制（docx_utils.SKILL_STAMP 盖章 / stamp_check.py 验章 / convert 入口备份+拦截 / convert-backup 3 份备份），防手改产物被重转静默覆盖。

- 2026-11-03：新增修订规则第 5 条（PowerShell 管道改写 UTF-8 中文文件致乱码）。

- 2026-11-06：① html2docx_enhanced callout 末段解除与后续块的 keepNext 链式绑定（多段 callout 仅段间绑定），根治"页尾放不下链尾时整块内容回推下页、前页大片留白"；② convert 入口（win/unix）docx 转换成功后自动补跑 `postprocess_docx.py --table-header` 基线防护（表头不孤悬/行 cantSplit/窄列兜底/尾部水印治理；best-effort 幂等，失败仅 WARN），`--toc`/`--page-number` 等仍按需手动后处理。

- 2026-11-06（晚）：③ html2docx_core._add_rich_text_runs 新增 flex 子项间隔还原——flex 容器（display:flex，class 定位需传 soup，process_paragraph 已传入）的相邻可见子项之间插入一个空格，还原浏览器 gap 视觉（例："REVIEW VERDICT评审结论" → "REVIEW VERDICT 评审结论"）；源码已有空白（空格文本节点/前导空白）不重复插入防双空格；非 flex 的 inline 无空格拼接保持不变（与浏览器渲染一致）。单测六例 + 端到端（分布式架构评审报告-新10）双空格 0 次、内容零回归。

- 2026-11-09：自 html-generator 分叉为 docx-generator（Word-only）。19 个转换/校验/后处理脚本与上游**同源零改动**（SKILL_STAMP 仍为 "html-generator"，共享 conda env `html-convert`）；本文件去除 Markdown/PDF 链说明并去重"入口脚本语法检查"重复章节；convert.ps1 改为 docx 专用。上游后续修复转换脚本 bug 时，从 html-generator 技能目录重拷对应脚本（html2docx* / sem_common / docx_utils / postprocess_docx / check_word / check_pdf / stamp_check / impact_analyzer）即可同步，其余文档与骨架属本技能自有改动不覆盖。

- 2026-11-10：恢复 Unix 入口 `scripts/unix/convert.sh`（2026-11-09 分叉时刻意移除；技能共享给 Unix 用户需双入口可用）。以 pdf-generator unix/convert.sh 为骨架、链路与参数对齐 win 版：影响分析（降级确认 --yes）→ 备份+验章（--drift-yes / exit 3）→ html2docx 转换 → 表格防护 → 页数闸门（--expected-pages / --toc-planned / exit 4）；退出码约定与 win 版一致（1 运行失败 / 3 漂移拦截 / 4 页数不达标）；Git Bash 下 conda 分支端到端实测通过。实现注意：影响分析清单展示走人类可读模式单次调用，不用 --json 内联解析——conda run 不支持多行 -c 参数；venv 分支兼容 Git Bash（Scripts/ 布局）与 Windows Store python3 stub。

