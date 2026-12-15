# 转换与验收指南 conversion-guide（本技能固定链路）

> **定位**：docx-generator 的转换→后处理→验收全流程细则。本技能只交付 .docx；HTML 是生成在 `.temp/` 的中间产物，转换是内置于交付链路的固定环节：SKILL.md Phase 3 校验通过后按本文件执行，首次执行转换前**必须通读本文件**。
>
> 章节：§1 触发与转换策略 / §2 转换保真度预期 / §3 转换降级通知 / §4 兼容性矩阵 / §5 转换日志 ERROR 处置 / §6 Word 后处理与验收（含字体规格化）/ §7 首转后一次性版式审计（三连跑）/ §8 交付止损线 / §9 渲染测量与留白判定（check_pdf）/ §10 转换兜底策略 / §11 环境兜底与排错 / §12 转换脚本说明。

## 1. 触发与转换策略（直接转换，降级事后报告）

本技能交付物只有 .docx；生成端已按 Word-safe 规范写作（不使用转 Word 丢失的装饰与交互），因此：

1. **转换不经两步确认**：HTML 三查校验通过后直接调用 convert 入口，传 `-Yes` 跳过交互确认；已知降级（timeline→两列表格、callout→带底色段落、渐变→纯色等）属预期行为，转换完成后随交付一并说明
2. **降级清单自动获取**：convert 入口内运行的 `impact_analyzer.py` 会输出降级项；交付报告据此生成对照表（见 §3）
3. **覆盖同名产物时**：入口自动备份（convert-backup/，留 3 份）+ 验章；出现 `[DRIFT]`（exit 3）按 SKILL.md「产物漂移拦截」处置，禁止无确认重试
4. 用户主动要求"看 HTML 效果"时用 `serve_local.py` 起本地服务器（后台命令模板），不要用 file:// 直开交互式浏览器

## 2. 转换保真度预期（Word）

语义保真 95% / 视觉保真 70%：内容完整；卡片/时间线/画廊等降级为表格/段落（预期行为，见 §4 矩阵）。`.temp/` 中的 HTML 是源文件、.docx 是派生产物——以 HTML 为准；后续修改一律改 HTML 再重转（SKILL.md「HTML 回改工作流」）。

## 3. 转换降级通知（强制）

**转换完成后，LLM 必须主动向用户报告降级/丢失的块和特性**，不得静默完成。

通知规则：

1. **降级对照**：根据兼容性矩阵（见 §4），逐一对照当前 HTML 中实际使用的语义 class 和 CSS 特性，列出所有会降级或丢失的项
2. **通知格式**：以简洁表格呈现，列为"HTML 效果 → Word 映射 → 涉及位置"
3. **无降级时**：如当前 HTML 仅使用基础语义 class（title/heading/paragraph/list/table/image），则告知"无降级，内容完整保留"
4. **影响分析工具**：convert 入口运行的 `impact_analyzer.py` 已输出结构化降级清单，LLM 转化为用户友好的自然语言描述即可

## 4. 兼容性矩阵（Word）

| 语义 class | 归约到 IR 语义 | Word 映射 |
|---|---|---|
| title | title_page | 居中段落 + 背景色 shading |
| heading | heading | Heading 1/2/3（样式自带 keep_with_next，仅绑定标题与下一段；表题与表格绑定由 process_table 显式设置） |
| paragraph | paragraph | Body 段落 |
| card | card_grid / comparison / columns | 无边框表格 + 卡片 shading |
| table | table / pricing_table | Word Table |
| timeline | timeline | 两列表格（时间列 accent 加粗） |
| stat | stat_block | 无边框表格 + 卡片 shading |
| code | code_block | Consolas + 浅灰底色 |
| callout | callout | 底色 + 左边框段落 |
| image | image | InlineShape |
| list | bullet_list | 列表段落 |
| cite | cite | 上标文本（链接丢失，保留 `[N]` 文本） |
| source-list | source_list | 有序列表 |
| 无 class 元素 | paragraph（兜底） | Body 段落 |
| 未知图表/图形容器（含 svg/canvas，flex/grid 布局无文本） | chart_unknown（兜底） | 三层降级：Playwright 截图插入 → 数据提取重建表格 → 跳过 |

> **上表的 Word 映射逻辑已全部内置在 `scripts/` 下的转换脚本中（25 种 IR），助手无需也不应自行实现这些映射。转换时必须调用内置脚本，禁止手写转换逻辑。**

## 5. 转换日志 [ERROR] 处置硬规则（强制，防交付内容缺失）

转换日志出现 `[ERROR]` 标记时（文本量比对 [ERROR] / 语义块内容核对 [ERROR]），**必须提取 docx 全文逐项核对内容存活，确认零丢失后才可交付，禁止放行**。"差异属预期降级"的判断必须经过逐块内容核对验证，不能仅凭差值百分比推断。语义块内容核对 [ERROR] 会列出具体丢失块（类型+首句 20 字），直接据此核对修复即可。

## 6. Word 后处理与验收（转 Word 且用户要求目录/页眉/页码/封面时分两步执行）

> 前置提示：①`--table-header` 基线防护（表头不孤悬/行 cantSplit/窄列兜底/尾部水印治理）已由 convert 入口在 docx 转换成功后**自动执行**（2026-11-06，幂等、失败仅 WARN），无需手动补跑；本节手动后处理仅用于 `--toc`/`--header-text`/`--page-number`/`--cover-*` 等用户显式需求，与自动防护重复运行安全。②**目录锚点规则是 HTML 生成端动作，已固化在 SKILL.md**——用户要求"自动目录"时 HTML 首版必须带目录锚点块（详见 SKILL.md「目录锚点规则」）。若转换时才发现 HTML 缺锚点，须回 HTML 补锚点重转，代价高；转换前先确认锚点在。

**第一步：后处理（`scripts/postprocess_docx.py`，参数化，用户要什么开什么）**

用户要求"自动目录""页眉""页码""封面页不算""表头跨页重复"等 Word 高级特性时，转换完成后必须运行后处理脚本：

```
python scripts/postprocess_docx.py <docx文件> [--toc] [--header-text "方案名称"] [--page-number] [--cover-no-header] [--cover-color 1E3A5F]
```

| 参数 | 作用 | 启用条件 |
|---|---|---|
| `--toc` | 插入 Word 自动目录域（TOC field），需配合 Word COM 更新域 | 用户要求"自动目录"时 |
| `--header-text "文本"` | 正文节页眉文字（居中、9号灰字、带分隔线） | 用户要求"页眉"时 |
| `--page-number` | 页脚加页码域；配合 `--cover-no-header` 实现封面页不计页码 | 用户要求"页码"时 |
| `--cover-no-header` | 封面节无页眉页码，正文节页码从 1 起；postprocess 按文档最后一节定位正文节（覆盖三节/两节，2026-11-10 修复） | 用户要求"封面不计页码"或"页码从正文开始"时（无目录同样生效） |
| `--cover-color 色值` | 封面底色兜底：HTML 自由设计，转换后统一压成指定深色底+白字 | 用户要求深色封面效果时 |
| `--table-header` | 所有表格表头跨页重复 + WPS 兼容双保险（OOXML 标记 + COM HeadingFormat） | 有跨页表格时默认启用（convert 入口已自动跑，手动后处理幂等可重跑） |
| `--cover-color-from {html源}` | 封面底色兜底：从 HTML 源提取封面主色，替代手写色值；封面已深色时自动跳过（幂等） | 常规企业报告封面统一深色效果时 |
| `--update-com` | 调 Word COM 一次完成目录域更新（TOC 实页码）+ 表头标记 + 页数统计（RPC 崩溃自动重开一次） | 与 `--toc` 搭配使用 |

脚本执行后需用 Word COM 更新目录域（`TablesOfContents.Update()`），否则目录显示"目录内容生成中"占位文字。

**字体与字号规格化（`scripts/apply_typography.py`，用户指定 Word 字体/字号时）**

触发条件：用户明确指定 Word 字体（如"仿宋"）和/或各模块字号（如"标题小二、正文三号"），且**字体名/字号可解析为具体值**才触发；模糊描述（如"商务一点"）不触发、不猜。用户说什么字体就原样写入什么（任意字体，非白名单）。

```
python scripts/apply_typography.py <docx> [--font "字体名"] [--module "模块[:字体][:字号]" ...]
```

| 要点 | 规则 |
|---|---|
| 执行时机 | `postprocess_docx.py` 之后、`check_word.py` 终验之前（后处理新加的页码字体也需被规格化覆盖） |
| 模块清单 | 标题一/标题二/标题三/正文/数据表格/页码/封面主标题/封面副标题；**指定哪个改哪个，未指定一律不动** |
| 字号写法 | 中文字号名（一号~八号及小X）或精确磅值（"18pt"/"18磅"/"18"）；字号走**等值替换**——只替换等于该模块当前默认值的 run，封面大字/小注/指标卡大数字等层级字号自动保护，禁止全模块统一拉平 |
| 字体写入 | 用户字体名原样写入（声明式，永不改写）；run 层 + 样式层(docDefaults/Normal/Heading) + 主题字体三层全覆盖，styleId 运行时枚举不写死 |
| 字体缺失 | 不拦截、不改写、不自动下载/安装字体；仅在 fontTable 声明 altName（近邻表→兜底宋体）控制降级显示，并打印提示告知"本机预览为替代字体，装有该字体的电脑上打开正常"；检测用 GDI InstalledFontCollection（中英文双名+包含式模糊匹配） |
| 页数复查 | 字体+字号变更可能引起页数漂移（±1~2 页正常），规格化后必须跑 `check_word.py --expected-pages` 复查；**页数校准循环必须在规格化后的最终字体状态下进行**，超范围则调整 HTML 内容后整链重跑 |
| 禁止项 | 不做字体嵌入（中文字体"预览/打印"级授权，嵌入分发有版权风险）；不自动下载/安装字体（版权+系统变更） |

> 已发生事故（2026-09-24 验证实测）：①封面主/副标题 old 值按"数量众数"排序导致主副颠倒，按 sz 数值降序修复——指定封面字号会改错对象；②模块在文档中无对应 run 时（old_sz=None）样式层被跳过——样式层是模块默认定义，用户指定了就无条件改；③"段落祖先在 tbl 内=数据表"会误伤封面表/卡片表——数据表识别必须依赖 postprocess 打的 tblHeader 标记，这也是规格化必须在 postprocess 之后执行的硬依赖。

**第二步：验收（`scripts/check_word.py`，纯脚本校验，不做视觉检查）**

后处理完成后必须运行校验脚本，全部 pass 才可交付：

```
python scripts/check_word.py <docx文件> [--expected-pages N] [--pages-tolerance N] [--require-header] [--require-page-number] [--require-toc] [--has-cover] [--has-tables]
```

校验项按用户要求启用，用户没要求的不查：

| 检查项 | 启用条件 | 校验方法 |
|---|---|---|
| 总页数是否达标 | 仅 `--expected-pages N` 时 | COM `ComputeStatistics(2)`；无 COM 会话时自动降级 soffice 转 PDF 数页数（PyMuPDF） |
| 正文节页眉文本存在 | 仅 `--require-header` 时 | 读 section header 段落文本 |
| 正文节页码存在且从 1 起 | 仅 `--require-page-number` 时 | 读 `pgNumType` 的 `start` 属性 + footer 域 |
| 目录页码与正文实际页码一致 | 仅 `--require-toc` 时 | COM 取各标题实际页码与目录域页码比对 |
| 封面底色为深色 + 文字为白色 | 仅 `--has-cover` 时 | 读首表格 cell shading + run color，算对比度 |
| 跨页表头标记存在 | 有表格时 | 读 `tblHeader` XML 标记 |
| 表题无孤行 | 有表格时 | COM 取表题段落与表格首页页码比对 |
| 无超宽表格 | 有表格时 | 读 table width pct，>5000 视为超宽 |

输出格式：每项 pass/fail + 不通过项的具体原因。全部 pass 才可交付。

## 7. 首转后一次性版式审计（三连跑，强制）——2026-11-03 运维报告事故固化

事故：7 轮"发现一处→修一处→重转"往返近 1 小时（行切断/列竖排/封面横线/空白页/表注分离逐个暴露，每轮 3~5 分钟）。固化规则：**首次转换 + 后处理完成后，交付前一次性跑完三连审计，合并问题清单一次修完，重转 ≤2 次**：

1. **静态扫描（秒级）**：`check_word.py`（按需参数）+ `postprocess_docx.py` 运行时已输出的窄列 WARN / cantSplit 汇总——文件内 XML 属性即可判定，无需渲染；
2. **渲染测量（约 15~25 秒）**：`python scripts/check_word.py <docx> --render-pdf .temp`（内置 soffice 自动探测：PATH → 常见安装路径，输出 `[OK] 渲染完成: <pdf路径>`；**禁止裸调 `soffice`**——Windows 默认装机不入 PATH，2026-11-05 事故固化）——docx 本身无"页"概念，分页结果（空白页/近空页/留白）只能渲染后测量；产物 PDF 仅供测量，量完可删，**不是交付物**；
3. **套 check_pdf**：`python scripts/check_pdf.py <临时pdf> --max-tail-blank 40`——空白页/近空白残页 FAIL 必须修；**含真实内容自然收尾、仅尾部留白大的页视为正常分页，不再判 FAIL**（2026-11-05 修订，见 §9 页尾留白行）。

硬性要求：
- 三步问题**合并成一份清单、一次改 HTML、一次重转**；重转后只复检"变化项 + 空白页"，禁止逐轮往返式返工；
- LibreOffice 口径说明：soffice 分页与真实 Word/WPS 有 ±1~2 行偏差。行切断/列竖排不靠渲染修（源头 `cantSplit` / 窄列兜底已并入 postprocess_docx.py `--table-header`），渲染审计只负责空白页/留白这类"分页累积效应"缺陷。

## 8. 交付止损线（强制）——同上事故固化

与 SKILL.md Phase 3「交付止损线」同一条规则（全链超 15 分钟或重转满 3 轮 → 停止返工、交付当前最优版并逐项列出残留问题），此处不再重复维护；事故背景见 §7。

## 9. 渲染测量与留白判定（check_pdf，Word 审计第 2/3 步）

Word 审计三连跑（§7）的第 2 步 `check_word.py --render-pdf` 产出**测量用 PDF（非交付物，仅供测量，量完可删）**，第 3 步用 check_pdf 验收该测量件：

```
python scripts/check_pdf.py <渲染测量pdf> [--expected-pages N] [--pages-tolerance N] [--min-chars N] --max-tail-blank 40
```

（`--expected-pages N` 仅在用户指定页数场景启用）

| 检查项 | 启用条件 | 校验方法 |
|---|---|---|
| 文件可打开、页数 >0 | 总是 | PyMuPDF 读取页数 |
| 总页数达标 | 仅 `--expected-pages N` 时（±2 接受，`--pages-tolerance N` 可调收紧/放宽） | PyMuPDF 逐页统计 |
| 无空白页 | 总是 | 每页必须有文本或图片，中间空白页报 FAIL |
| 单页文字量正常 | 总是（`--min-chars N` 可调阈值，默认 2） | 纯文本页字符数低于阈值报 FAIL（纯图片页跳过） |
| 页尾留白 | 仅 `--max-tail-blank N` 时（默认传 40） | 逐页测正文页内容底部（文字块 + 含描边矢量；排除右下角页码与纯色背景矩形）；封面/尾页豁免。**2026-11-05 修订：不再按留白百分比一刀切判级**——含真实内容自然收尾、仅尾部留白大的页视为**正常分页**（PASS，不判 FAIL/WARN）；**仅"页面有效字符 <40（近空白/残句）且留白 >N%"的真残页/残部独占页才 FAIL**（真缺陷，兜住"一页只剩一行残句"情形，2026-09-24 事故根因） |

> 本脚本覆盖结构类缺陷（空白页/页数偏差/渲染异常/页尾留白）。若 HTML 生成时已通过 `post_gen_check.py`，源端视觉缺陷已被拦截；soffice 渲染与真实 Word/WPS 有 ±1~2 行偏差，行切断/列竖排不靠渲染修（见 §7 口径说明）。旧版"空白页"检测只查整页无文字，抓不住"一页只剩一行残句 + 90% 留白"的近空页——已由 `--max-tail-blank` 补上，Word 审计交付前必须带上该参数。

## 10. 转换兜底策略（内置）

转换脚本内置以下兜底机制，助手无需手动处理，脚本自动执行：

| 场景 | 兜底逻辑 | 涉及脚本 |
|---|---|---|
| 封面/尾页行高不匹配 | 行高动态计算：从 docx section 页面高度减去上下边距，兜底 20cm，确保垂直居中生效 | html2docx_core.py / html2docx_advanced.py |
| 无文本容器（纯图片/SVG）被跳过 | flatten_semantic_blocks 增加媒体子元素检测（img/svg/figure/canvas/video），含媒体的容器不跳过 | sem_common.py |
| 未知图表/图形容器 | chart_unknown IR：三层降级——① Playwright 光栅化截图插入 PNG；② 递归提取 SVG 文本/数据属性重建表格；③ 零文本零数据装饰元素直接跳过 | sem_common.py + html2docx_scene.py |
| 尾部空白页 | 清理孤立空段落、压缩表格后必需段落到 1pt | html2docx.py |
| 格式健康 | 修正超宽表格（pct>5000→5000）、缩小超大图片、删除全空表格 | html2docx.py |

**chart_unknown 识别特征**（结构特征，不依赖 class 名）：含 `<svg>`/`<canvas>` 元素，或 flex/grid 布局且子元素无文本且 height 比例异常。识别后由 `process_chart_unknown` 执行三层降级。

## 11. 环境兜底与排错

- **硬性禁令的原因**（禁令本体见 SKILL.md Phase 3 桩）：内置脚本（`html2docx_scene.py` 的 `process_collapse_group`、`html2docx_enhanced.py` 的 `process_stat_block` 等）针对折叠卡片、指标卡、时间线等 25 种 IR 语义结构有专门处理逻辑，手写脚本无法覆盖，会导致大量数据丢失。已发生过助手绕过内置脚本手写转换脚本、导致折叠卡片内 12 条招标项目详情全部丢失的事故。如内置脚本报错，应排查报错原因并修复调用方式（如安装缺失依赖、检查文件路径），而非自行编写替代脚本。
- **conda 环境故障时的 venv 兜底**：如 `convert.ps1` 因 conda 环境损坏（`python.exe` 缺失或依赖包缺失）而失败，可直接用 venv 的 python.exe（`$env:USERPROFILE\.html-convert-env\Scripts\python.exe`）调用转换脚本绕过 conda 层。
- 转换脚本自动管理 Python 虚拟环境（venv/conda），首次运行自动安装依赖（含 Playwright Chromium 下载）。

### PermissionError（目标文件被占用）三步处置（2026-10-22 事故固化）

转换写目标文件报 `PermissionError: [Errno 13]` 时，禁止原样重试，按三步处置：

1. **诊断占用类型**（PowerShell 独占打开测试）：
   `try { $fs=[System.IO.File]::Open("目标文件",'Open','ReadWrite','None'); $fs.Close(); "未被锁定" } catch { "被锁定" }`
   - 目标文件被锁定 → 用户阅读器 / WPS 正打开着（本机最常见）；
   - 换一个新文件名仍报错 → 多为并行会话向同名文件写入（多会话在同一工作目录转换同名主题会撞车，如双方都按"-新"递增命名）或杀软拦截，**不要反复重试**，改用带语义的独立名（如"-修复版"）；
   - 文件不存在仍报错 → 检查目录 ACL / 杀软。
2. **单文件占用**：按用户同名规则换名输出（{主题}-新 / -新2 递增，或语义化如 -修复版），交付时说明新文件名与原名未被覆盖的原因；用户打开中的原文件保持不动。
3. **报错但目标文件已存在时，必须抽查内容归属后才可使用**：用 PyMuPDF 抽取该文件首页文本，与源 HTML 的标题特征、关键数据点（3~5 项）比对。已发生事故：并行会话恰好也写同名文件，落盘的是另一套数据体系的报告，差点被当成本任务交付物；归属不符的文件不是本任务产物，不得交付，也不得当作"转换失败"的排查对象重复折腾。

## 12. 转换脚本说明

模块四层拆分架构（sem_common → docx_utils → core/enhanced/scene/advanced → html2docx 分发器）、依赖关系、运行环境管理（conda env `html-convert` / venv 兜底）、依赖清单详见 `scripts/scripts-guide.md`，此处不再重复维护。

