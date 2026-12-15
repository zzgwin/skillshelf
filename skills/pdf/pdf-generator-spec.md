# pdf-generator-spec — PDF 生成规范（pdf 技能内置）

**一次内容编排 · 只交付 PDF**

**核心理念**：LLM 自由设计 HTML 结构与视觉样式，用 Chromium 按打印态把 HTML 整页渲染为 PDF（近乎 1:1，保真度 ~95%）。HTML 是中间产物（`.temp/`），最终只交付 `.pdf` 文件。生成端通过轻量语义 class 保证版式纪律与脚本校验链路有效；转换端零语义解析、零内容提取——HTML 里看得见的，PDF 里必然存在。

**视觉自主决策（V3）**：配图（AI 真实图）、插画、矢量图标、动效——要不要用、用哪个、用多大，均由模型按生成内容自主决策，目标是文档整体好看；决策方法论与安全边界见 `references/aesthetics-guide.md`。注意 PDF 是静态产物，动效需保证冻结态完整可读（规则见"动效冻结"）。

**视觉风格**：用户未指定时，默认按大众审美生成（排版整洁、色调舒适、整体清爽好看）。用户提出风格偏好（如"大气""炫丽""简约"）时，在保证整体美观的前提下尽量贴合。

**验收口径（强制）**：产物验收只做脚本校验——HTML 生成期：`post_gen_check.py`（几何+结构）、`chart_validator.py`（图表数学）、`verify_consistency.py`（cite/锚点配对、指标数字一致性、SVG 文字重叠）三查齐发；PDF 交付前：`check_pdf.py`（页数、空白页、页尾留白）。**不截图、不做视觉模型判读，不以"看起来对不对"作为交付依据**。`serve_local.py` 与浏览器仅用于两种场景：① 用户明确要求"看看效果/预览"；② DOM 几何测量（`getBoundingClientRect` 等脚本取值）。

**时间预算（目标 ≤10 分钟/份）**：生成 HTML（2~4 分钟）→ 三查齐发（1~2 分钟）→ 修复轮（常态 1 轮）→ 转 PDF（30~60 秒）→ check_pdf 验收（秒级）。提速来自规则分层加载与批量修复，**不来自砍校验**；任何情况下三查、check_pdf 不可跳过。

---

## 内容准确性约束（强制）

1. **搜索优先**：涉及时效性内容（产品发布、融资数据、行业数据、政策法规等），生成前必须先执行在线搜索，以搜索结果为准。模型记忆仅作背景补充，不得作为唯一来源。
2. **禁止编造**：所有具体数字、日期、事件、产品功能等事实性内容，必须来自搜索结果或用户提供的资料。无法搜到可靠来源的数据，用定性描述替代（如"据公开报道""据报道"），不得给出精确数字。
3. **不确定标注**：搜索结果无法确认的信息，用"据……报道""截至……""据……调查"等限定语标注时效性和不确定性，不用绝对化表述。
4. **cite + source-list（可选）**：当文档需要标注数据来源时，使用 `<a class="cite" href="#source-N">[N]</a>` 在正文中标注引用，末尾用 `source-list` 列出完整来源链接，N 一一对应（详见生成规则第 11 条）。

---

## 核心工作流

### Phase 1：意图分析（自动执行，不与用户确认）

自动完成四件事，直接进入生成阶段；用户可在后续消息中显式指定覆盖：

1. **确定文档模式**：从 7 种模式选最合适骨架（选择规则见「文档模式」节，骨架见 `references/skeletons/`）
2. **确定调色板**：从 8 组调色板选最合适（选择规则见「调色板选择规则」节）
3. **确定图片策略（模型自主）**：是否配图、配几张、配多大、放哪里，按内容判断（判定清单见 `references/aesthetics-guide.md` §1）。用户明确要求配图/提供本地图片/指定 URL 图片时按用户要求执行；模型自主配图走 ImageGen 写实质感、色相贴近选定调色板，数量按内容密度控制（用户未指定时尽量 ≤5 张）；纯数据统计/学术/合同类主体不硬配真实图（最多封面 1 张点缀）；图片一律 base64 内嵌
4. **确定装饰档位（三档为强度上限护栏，档内模型自主）**：**简洁**（仅色板+渐变+封面结构，无纹理/图标/动效，封面一律居中）／**标准（默认）**／**丰富**。用户显式指定优先；未指定时合同、公证、学术类自动锁定简洁档，其余默认标准档。上限内要不要插画/图标/动效、用多大，由模型按内容自主决策（方法见 `references/aesthetics-guide.md`）

### Phase 2：生成 HTML（自动执行，中间产物写 `.temp/`）

按模式骨架 + 语义 class 规范生成完整 HTML 文件。**HTML 写入 `.temp/{主题}.html`**（只交付 PDF，HTML 不落到用户工作目录）。

**生成前读取清单（Manifest，强制）**：先按 A、B 判完（判定在一次思考内完成），再把要读的文件**用一批并行调用一次发出**，读完才动笔。禁止串行试读，禁止边写边补读。

**A. 必读（2 项，无条件，缺一不可开工）**

> 生成规则（语义类/注册类名/封面装饰铁律/排版上限/文案要求/首写清单）已并入本文件——**不再单独读速查卡**；图表与装饰的细则仍按 B 表触发读取对应文件。

| # | 文件 | 读什么 |
|---|---|---|
| 1 | `references/skeletons/mode-{模式}.html` | 该模式完整结构与 CSS，其中 `{xxx}` 占位符待替换 |
| 2 | `references/palettes.json` | **只取选定调色板 1 套**：顶层 `palettes` 为数组，按 `id` 取，得到 24 个色位用于替换占位符（整份读入约 8.2K 字符可接受，勿为省字数分次读） |

**B. 触发式必读（命中判据即读，与 A 同批发出）**

| 触发条件 | 读哪个文件的哪一节 |
|---|---|
| 画 SVG 图表（饼 / 环 / 折线 / 雷达 / 散点） | `chart-guide.md` §〇 判定清单；饼/环/折线用 `scripts/calc_chart.py` 生成坐标（不读公式）；面积/雷达/散点等其他类型按几何定义程序计算坐标，§四 提供校验要求与类型声明契约 |
| 画柱状 / 条形图 | `references/design-system.md` §图表组件规范（`.chart-row`/`.bar`/`.chart-labels`/`.stat-inline` 配套 CSS） |
| 封面 / 尾页 / 图表区用注册类名（eyebrow、title-meta、sec-tag、badge-row、tl-time…） | 本文件「类名注册表」节；完整 12 行与降级路径见 `references/class-registry.md` 表 1 |
| 需要现成 CSS 模板（表格/时间线/功能列表/图标/插画/动效） | `references/templates.md` 对应节（§一~§七） |
| 配图、插画、图标、动效 | `references/aesthetics-guide.md` §1；图标另读 `references/icons-pack.md` 对应大类；动效模板见 `references/templates.md` §一 |
| 纹理、装饰组件、封面变体细节 | `references/decoration-pack.md` §1 / §3 / §7 |
| PDF 交付特性（页码/封面不计页码/页眉/指定页数自校准） | `references/conversion-guide.md` §6 / §7（含 §5 验收细则） |

**C. 生成阶段禁读（Phase 3 转换时才用；转换细则已浓缩在 pdf-generator-spec.md，conversion-guide 按节读）**

- `references/conversion-guide.md` 的其余章节——仅在触发 B 表最后一行或排查转换问题时读对应节
- 各 `scripts/*.py` 转换器实现（`scripts/scripts-guide.md`）——只在修改代码时看；`scripts/calc_chart.py`、`scripts/chart_validator.py` 是生成期工具，照常运行

**D. 执行约束**

- A、B 两档的判定一次做完，**全部读取用一批并行调用发出（1 个往返）**，读完立即动笔；禁止读完一个再判断下一个
- 默认整份读；只有单文件 >20K 且只需其中一节时才按节读（当前仅 `icons-pack.md`，30.8K；按节读时先 grep 标题定位，该场景允许 2 个往返）
- 写到一半发现要补读文件 → 说明 A、B 判定漏项，本轮补读一次，并把漏项补进清单
- 无 B 类触发时，只读 A 的 2 项即可开工
- 用户要求目录时，**首版 HTML 就必须带目录块**（锚点规则见 pdf-generator-spec.md「目录锚点规则」），不能等转换时补

**兜底回退（强制）**：A、B 两档未覆盖所需规范时，**必须回退读取对应参考文件全文**，禁止仅凭记忆硬写——分级加载的目的是提速，**不是漏规则**。

> 禁止凭记忆生成 HTML 模板：本文件与骨架未覆盖的规范必须回退读取，否则会退化出裸装饰图标、缺语义 class 与模式结构，视觉单调且校验链路失效。

**生成规则（强制）**：

1. **零 JS 依赖（强制）**：PDF 是静态产物，禁止使用任何 JavaScript，内容硬编码不写脚本标签。用户自带 HTML 含交互组件时由转换链自动静态化（内容不丢，见 conversion-guide）
2. **离线自包含**：不引用任何外部 CSS/JS/图片/字体，任何浏览器可直接打开
3. **轻量语义标记**：关键结构最外层元素必须加语义 class（12 种块级 + cite/source-list 2 种辅助，清单见本文件「轻量语义标记」节）。语义 class 是**校验链锚点与打印规则钩子**（post_gen_check / chart_validator 按它检查，html2pdf 的打印分页规则按它注入），HTML 也因此与 html-generator 生态互通。**视觉样式完全自由**。类名软约束：封面/尾页/图表区等打印排版有位置预期的结构件，**优先**用 `references/class-registry.md` 注册名（badge-row / sec-tag / eyebrow / title-meta…）；正文结构类名自由；自定义类名做视觉皮肤时叠加在注册类上（`class="card p-card"`）
4. **占位符替换（强制）**：骨架中所有 `{xxx}` 占位符（`{primary}`、`{bg_gradient_a}`、`{accent}`、`{card}`、`{text}` 等）**必须替换为 `palettes.json` 中选定调色板的真实色值**，绝不能保留占位符文字。范围包括 `<style>` 内全部 CSS 属性值和 `data-palette` 属性。未替换会导致浏览器无法解析 CSS、配色全部失效
5. **图片内嵌（配图是否启用由模型自主决定）**：本地图片 → base64；AI 生成图 → base64（写实质感、色相贴近调色板；失败降级 CSS 渐变不硬配）；外部 URL → 下载转 base64。**SVG 仅限数据图表**（走规则 15~17 校验）；装饰性图标一律用 CSS data-URI / mask（预置见 `references/icons-pack.md`，自创见其 §4），禁止内联装饰 SVG
6. **图片压缩**：所有图片 base64 内嵌前压缩至 200KB 以下（依赖 Pillow；缺 Pillow 保留原图并提示，不影响转换）
7. **图片布局**：通过 `data-float` 属性标注（`left|right|center|full/wrap`），打印脚本读 data 属性定位；尺寸由模型按版面决定
8. **命名规则**：交付 PDF 为 `{主题}.pdf`（中文主题名），存用户工作目录；中间 HTML 为 `.temp/{主题}.html` 同名跟踪。**写前探测（强制）**：动手写正文之前先做 PDF 目标名存在性检查（Windows `Test-Path`、macOS/Linux `test -e`，探测工作目录的 `.pdf`），被占用即按 `{主题}-新` → `-新2` → `-新3` 循环取首个双空后缀，**一次性按最终名写入，禁止先按原名试写**。HTML 与 PDF 用同一个最终名。交付时说明新文件名，旧文件保留原样
9. **div 嵌套**：不超过 5 层（正常 3-4 层够用）
10. **语义 class 必须配套样式**：body 中所有语义 class（含 `.cite`、`.source-list`、`.chart-row`、`.bar`、`.chart-labels`、`.stat-inline` 等）必须在 `<style>` 定义对应选择器（组件类须为独立通用类，禁止挂在特定容器下）。图表组件须满足"条形数 = 标签数 = 数据项数"一一对应。**生成后自查（强制）**：遍历 body 中所有 `class="xxx"`，在 `<style>` 搜索 `.xxx`，缺失则从骨架补齐
11. **cite 与 source-list 配对使用**：正文引用处 `<a class="cite" href="#source-N">[N]</a>`，末尾 `source-list` 中对应 `<li id="source-N">` 作为锚点目标，N 一一对应；禁止只写 source-list 而无正文 cite
12. **`<style>` 块**：允许，打印脚本会预解析提取样式；骨架全局 `<style>` 保留在 `<head>`
13. **表格列宽按内容比例分配**：每列 `width:X%` 按该列最长内容字符数比例分配（先扫所有单元格取每列最长，再按比例算百分比，如 4/2/20/25 字 → 8%/4%/39%/49%）。**短内容列最小宽度（强制）**：序号/编号/状态/等级/数值列百分比不得低于 8%；同时分别按「表头」和「该列最长单元格内容」估算最小宽度，与 8% 三者取最大——**只校表头、漏校列内内容是已验证犯错路径**。估宽：中文 `0.28cm/字`、英文/数字 `0.16cm/字`，再加单元格内边距（约 32px）。**nowrap 标签列宽约束（强制）**：列含 `white-space: nowrap` 的 `.tag` 标签时，列宽 ≥ 该列最长标签文字渲染宽 + 内边距（约 24px）；中文字 `14px/字`。列宽不足会被 `.table-wrap` 的 `overflow:hidden` 硬裁剪丢字。post_gen_check.py 第 1 项兜底
14. **甘特图规则**：使用 `table.table` 语义 class（禁止自定义 `.gantt-*`），时间维度按季度合并，总列数 ≤8（任务名 1 列 + 季度 ≤7）。**禁止 `overflow-x: auto/scroll`**（无滚动条概念，宽表溢出截断）。进度条用 `<td>` 内联背景色（`style="background:{accent};"`），里程碑用文字（如 ★）。符号/进度格须同时写内联 `text-align:center` 与 `vertical-align:middle`。用户坚持月度 18 列以上时才允许 `overflow-x:auto`，但转换前须经影响分析提醒可读性下降
15. **SVG 图表坐标必须程序计算（强制）**：禁止手写 path 的 `d` 坐标。① 饼图 / 环形图 / 折线图：用 `python scripts/calc_chart.py`（`donut` / `line` 子命令）生成 path 与 points，不读公式、不手算；**优先 `--out {html} --anchor {锚名}` 直接注入落盘**（HTML 预置 `<!-- chart:锚名 -->` / `<!-- /chart:锚名 -->` 锚点对，幂等可重跑，坐标零手抄；锚点契约见 `references/chart-guide.md` §一与「首写检查清单」）；② 其他类型（面积 / 雷达 / 散点等）：按几何定义用程序计算坐标——chart-guide §四 只给校验要求与类型声明契约，**无现成公式**；`large-arc-flag` 按 `sweep>180°?1:0`。③ 判定阶段只读 chart-guide §〇 判定清单，确定该处该不该配图、配哪种。颜色统一用数组管理，path `fill` 与 legend `swatch` 同源，禁止分别手写
16. **SVG 图表生成后必须运行 chart_validator.py 校验**：含 SVG 图表（饼/环/柱/折/面积/雷达/散点等）时必须运行 `python scripts/chart_validator.py {html文件}` 做数学校验——坐标连续性、角度和 360°、large-arc-flag 匹配、图形/图例/标签数量一一对应、fill 与 swatch 颜色一致、坐标在 viewBox 内等。失败修复后重跑至通过。脚本只读
17. **chart_validator.py 通过即完成（纯脚本，无视觉模型）**：数学校验通过即视为完成，不再要求截图与视觉模型——图形正确性由「规则 15 程序计算 + 规则 16 数学校验」双重保证，渲染完整性由 post_gen_check.py 第 4 项把关。未识别类型按脚本提示核对
18. **绝对定位图表标签预留上溢空间（强制，防标签侵入文字）**：柱形数值标签 `position:absolute; top:-Npx` 时，满高柱条（`height:100%`）会从容器顶边向上溢 N px，上方文字间距必须 ≥ N+5px。方案 A（推荐）容器设 `padding-top:calc(Npx+5px); height:calc(原高+Npx+5px)`；方案 B 减 top 并加大副标题 margin-bottom ≥20px；方案 C 改用非绝对定位（flex 列 + 固定高数值行）。post_gen_check.py 第 3 项拦截
19. **图表文档生成流程（纯脚本检查，全程无截图/无视觉模型）**：① 脚本链路无需服务器——chart_validator/post_gen_check 自行拉起 headless Chromium 以 file:/// 导航；**交互式浏览器（内置浏览器 / browser-cli）禁止用 file:// 打开本地 HTML**（工具层拦截 `Access to "file:" protocol is blocked`），需浏览器查看时用 `python scripts/serve_local.py "<html>"` 起本地服务器走 `http://127.0.0.1:<port>`。② **浏览器生命周期（强制）**：serve_local 是常驻服务器必须走后台命令模板启动（Prepare registry → Start），禁止前台直接运行（会被工具 120s 超时杀掉）；启动后 Poll 日志读 `SERVE_READY` 拿端口；用时才起、用完即停、最终回复前必停；浏览器用完即关，同一时刻只开一个内核（低内存防抢）。③ **三查齐发（并行校验）**：生成完成后**一次跑齐三查**——`chart_validator.py`（图表数学）、`post_gen_check.py`（版式/结构/几何）、`verify_consistency.py`（cite/锚点配对、指标数字一致性、SVG 文字重叠，与另两查检查面零重叠）——全部问题**合并同一张清单后批量修复**，禁止"修一项→验一项"的串行小往返
20. **语义结构标准写法（强制，防排版错乱）**：代码块必须 `<pre class="code"><code>…</code></pre>`；时间线 li 描述必须用 `<p>`（`<li><strong>标题</strong><p>描述</p></li>`）。post_gen_check.py 第 5 项自动检测
21. **装饰铁律（强制）**：DOM 流中**禁止写装饰性 `<svg>`/`<canvas>`**——装饰与内容混排使打印分页防护难以命中，且与 html-generator 生态的装饰通道约定不一致（该生态要求装饰走 CSS data-URI/伪元素通道，保持此约定可让 HTML 日后无缝复用主技能链路）。装饰视觉（图标/纹理/插画/封面装饰块/换行符）只走三条安全通道：① CSS 背景 data-URI；② 伪元素 `::before/::after`；③ 预渲染 PNG 走 image 语义。**真实数据图表 SVG 除外**（走规则 15~17）。确需出现在 DOM 的装饰节点（如封面装饰数字块）**必须带 `data-decor="true"`**。详述见 `references/decoration-pack.md` 开头。**封面装饰文本块优先走伪元素通道**：非横向封面（基础 `.title` / `title-angle` / `.end_page`）打印态会注入纵向堆叠，DOM 装饰会混入内容流，故横向变体内可用 DOM 节点（带 data-decor）、非横向内装饰文本走伪元素（多行用 `\A` 换行 + `white-space: pre-line`，绝对定位于封面右侧）。**封面/尾页容器内绝对定位装饰元素（光斑 `.orb`、年份 `.hero-year` 等）必须带 `data-decor="true"` 且 `position:absolute`，容器提权规则必须写 `X > *:not([data-decor="true"]){position:relative;z-index:1}`**——裸 `> *` 会把装饰压成 relative 占位、撑高封面、装饰与正文重叠。**封面/尾页伪元素装饰文字禁止负偏移贴边**（`bottom:-38px` 被 `overflow:hidden` 裁切），偏移非负、文字落容器内（如 `bottom:24px; right:32px`）。以上由 post_gen_check.py 第 6/9/10 项自动拦截
22. **装饰降级不别扭原则（强制）**：装饰是锦上添花，不是内容载体——关键信息（标题/数据/结论）只由文字与结构承载，**绝不只靠颜色/图标/动效区分**。生成后自查：剥离全部装饰（插画/图标/纹理/动效）仅留排版骨架，文档是否仍完整协调不难看；不达标则调整
23. **复用类隔离（强制）**：会被其他区块组合复用的基础语义类（尤其 `.title`——尾页写 `class="title end_page"` 复用）必须保持**安全默认**：无 `display:flex`、无非空文字装饰的 `::after/::before`（content 只能 `''`）。封面/区块专属样式只能挂变体类（`.title-split`、`.title-angle` 等），禁止写进基础类。子选择器同理（`.title p` 等专属值会污染尾页）。post_gen_check.py 第 6 项检测
24. **文案质量（强制）**：① 禁四字口号连用充当结论（"多点开花""数据驱动，持续增长"零信息量）；② 卡片结论/note = 具体数字或事实 + 含义；③ 同篇标点风格统一；④ 插画配文写具体陈述，禁口号；⑤ 交付前通读全文确认语句通顺
25. **插画造型通道（强制）**：具象主体（人物/火箭/奖杯/地球等可命名实物）必须用矢量 mask 轮廓画（与 icons-pack 图标同一 data-URI mask 通道）；几何色块只做抽象辅件（光晕/基线/星点/纹理），禁止用色块拼具象物。具象物提取不出公认外轮廓时降级为图标放大或放弃。多构件插画的衔接坐标（贴地/切圆/对中）必须程序验算（同规则 15），mask 构件贴地按「贴地公式」预置下移量（总下移量 = mask 等比留边项 + 路径底留边项，公式见 `references/decoration-pack.md` §6；禁止按元素盒底对齐地面）。≥3 构件组合插画**不做截图 + 视觉模型核验**——质量由「具象走通道 + 衔接坐标程序验算 + 贴地公式 + post_gen_check.py 第 12/13 项几何兜底」保证。**插画禁携业务数据（强制）**：装饰插画不得携带真实占比/数值——禁止 `conic-gradient` 按数据比例分段（伪图表）；数据表达一律走 SVG 图表链路（规则 15~17），插画只做纯抽象意象
26. **打印态多列容器列数校核（强制）**：A4 打印有效宽约 **703px**（比浏览器版心窄 110px+），`flex-wrap` 会静默把第 N 张卡挤到第二行（post_gen_check 按浏览器视口测，查不出 print 态换行）。生成时按 `N×flex-basis + (N−1)×gap ≤ 703px` 校核每个带 `data-cols="N"` 的 flex 容器；放不下在 `@media print` 用 `grid-template-columns:repeat(N,1fr)` 锁列并缩小字号/内距，或有意降列（留 HTML 注释如 `<!-- print-cols:2, reason=... -->`），禁止无意识换行。三个骨架（mode-dashboard/doc/status）已预置 `.stat-grid[data-cols="4"]` 锁列规则可豁免
27. **插画配文避让（强制）**：`.art-*` 插画容器内带文字配文**必须落在与全部图形主体（宽高均 ≥30px 无文字构件）矩形不相交的净空区**，交叠 ≥8px 不可接受；不透明胶囊底衬只作可读性兜底，不得盖主体。**配文禁止默认左下角贴地**（主体常规站位正是左下）。post_gen_check.py 第 12 项拦截
28. **hero/尾页容器保真（强制）**：手工组装 CSS 时，骨架模式特有规则段（如 mode-deck 的 `.slide.hero{text-align:center;align-items:center}`）**要么原样保留、要么等效替代并留注释，禁止无声丢弃**。两条硬约束：① 纵向 flex 容器内给文字子项设 `max-width` 时必须同时提供居中手段（容器 `align-items:center` 或子项 `align-self:center`，或去 max-width 交给 text-align）；② hero/尾页深色渐变底上文字必须显式反色（写 `.end_page h1`/`.end_page p` 等显式反白，scoped 到变体类，勿写基础类，同规则 23）。post_gen_check.py 第 13 项自动拦截
29. **标题内禁嵌胶囊标签（强制，防排版粘连）**：`heading`/`h3` 内**禁止内嵌 tag/badge/pill 类行内标签**（典型错误：`<h3>项目名<span class="card-tag">板块 · 投入</span></h3>`）——胶囊随标题文字流直接拼接、无分隔间隙（"项目名板块 · 投入"），视觉层次丢失。元信息（业务归属/投入金额/周期等）二选一：① 标题下第一个独立段落承载（`<p><em>数字科技板块 · 投入 1.6 亿元</em></p>`，推荐）；② 并入标题纯文本用"｜"分隔。post_gen_check.py 第 16 项 FAIL 拦截
30. **图标 mask 语法（强制，防图标退化成方块）**：mask 必须用 `mask: url("...") center/contain no-repeat` 简写，或 `mask-image: url("...")` + 独立 `mask-position/size/repeat`。**禁止** `mask-image: url("...") center/contain no-repeat`——`mask-image` 只接受 URL，带定位值即为非法值、整条被忽略，遮罩失效、图标显示为方块（2026-11-05 事故）。

**首写检查清单（落笔前对照，防已知坑）**：

| # | 检查项 | 铁律 |
|---|---|---|
| 1 | 图表类型声明 | `data-chart-type` 只用校验器认得的 `pie/donut/line/area/radar/scatter`；自定义造型按结构本质声明（定位矩阵/成熟度曲线＝散点结构 → `scatter`），不要自造类型名（会被"尚未实现"卡住不算通过） |
| 2 | `.chart-labels` 配对 | 折线/散点 SVG 外必须同步写 `.chart-labels`（可 clip 隐藏），span 数 = 数据点/散点数；折线经 `calc_chart line --out` 注入时代码自带隐藏 `.chart-labels`，勿再手写（2026-11-19 双写险情固化：双份共存 chart_validator 仍 PASS——find 只取首节点，危害仅为重复节点与歧义）；散点等手排坐标类型仍按前半条手写 |
| 3 | 封面变体类名 | 专属样式只挂变体类（`.title-split`）；**禁止** `.title.title-split` 复合选择器（基础 `.title` 被尾页复用，flex/非空伪元素会污染尾页） |
| 4 | cite ↔ source 配对 | 每个 `<a class="cite" href="#source-N">` 必须有 `<li id="source-N">`，且每个来源至少被引用一次（verify_consistency 兜底）；引用锚须用于一切位置——表格单元格/卡片/时间线 li/列表内的引用同样必须用 `<a class="cite">`，禁止裸写 [N] 文本（校验按 href 计数，裸文本会被判“来源未被引用”WARN；2026-11-19 白皮书事故固化：43 处裸引用集中在表格/卡片/时间线，白耗 1 修复轮） |
| 5 | 封面数据栏 | `.title-meta` 各列 `flex:1 1 0; min-width:0` 撑满、`.value` 单行 nowrap，防三栏压窄 |
| 6 | SVG 内文字间距 | 环形图中心多行文字 y 间距 ≥26px（主字号 25px 时），防 4px 级交叠 |
| 7 | 数字先核算再落笔 | 同一数字在指标卡/正文/图表/表格必须一致；派生数（增量/复合增速）写前用一行 Python 算，禁止心算 |
| 8 | 目录锚点 | `href="#sX"` 与章节 `id="sX"` 一一对应（verify_consistency 兜底） |
| 9 | 双轴组合图标签 | 柱值标签置柱内顶部、线值标签置点上方，两排间距 ≥15px 防交叠 |
| 10 | 坐标零手抄 | 一切图表坐标走 `calc_chart.py --out` 注入或 `.temp` 脚本按锚点契约写盘，禁止读脚本输出后手抄进 HTML |
| 11 | 模式选型（阅读型文档） | 提案/报告/方案/手册/周报/总结等供阅读存档的文档一律 mode-doc；即使篇幅长也不用 mode-deck（其 90vh 整屏会把页面撑长）。deck 仅限明确要"整屏翻页演示" |
| 12 | 高度单位 | 除 deck 演示外，封面/尾页/区块/卡片高度用固定 px 或 auto，**禁止 vh**（`min-height:XXvh` 随窗口/缩放变化→缩小窗口"被拉长"；封面推荐 420px） |
| 13 | 图标 mask 语法 | 用 `mask: url(...) center/contain no-repeat` 简写，或 `mask-image:url(...)` + 独立 mask-position/size/repeat；**禁止** `mask-image: url(...) center/contain no-repeat`（非法值→图标变方块） |
| 14 | 线性内容载体 | 新闻 / 条款 / FAQ / 步骤用 `.entry` + `.entry-head`；`.card` 只用于并排网格与短内容（`.card` 默认 avoid，列表用它会产生 25%~90% 推页留白） |

**排版与截断预防（强制）**：生成时必须预判转 PDF 后的排版，避免截断和溢出。

| 约束项 | 上限 | 原因 |
|---|---|---|
| 表格列数 | ≤ 8 列，超过拆分多张或合并维度 | 页面宽固定，列太多每列过窄疯狂换行 |
| 表格行数 | ≤ 30 行，超过拆小表 | 长表跨页处理不一致 |
| 单元格文本 | ≤ 50 字/格，超长拆为正文+摘要表 | 单元格不支持自动换页，超长撑高或截断 |
| colgroup | ≤8 列必须写 `<colgroup>` 指定列宽 | 不写则按内容分配易某列挤死 |
| 卡片内容 | ≤ 半页（约 15 行正文），超长拆多卡 | 卡片成表格单元格不支持跨页 |
| callout 提示框 | ≤ 5 行内容 | 过长改正文段落 |
| 时间线节点 | ≤ 8 节点/段，超过拆分 | 时间线打印为竖列结构，节点过多跨页断裂 |

**版式节奏（强制，防整篇单调）**：同一篇文档内，各区块按内容性质用不同呈现方式——正文段落、标题层级、表格、时间线、图表、呼出提示框、分栏等交替使用，避免全篇同一种版式平铺到底（如整篇全是堆叠卡片、整篇全是表格、或只有"标题+正文"一条线）。张弛有度、以可读性为先；不得为求变化而违反本文件其它防事故/保真规则。

**阅读型文档高度禁用 vh（强制，防打印高度漂移）**：除 mode-deck 的整屏翻页演示外，封面/尾页/区块/卡片高度一律用**固定 px 或 auto**，禁止 `min-height:XXvh`/`height:XXvh`——打印渲染窗口固定但 vh 行为随打印缩放不可控，且浏览器预览态与打印态不一致会让高度校验失效。封面/尾页推荐固定 420px。

**PDF 分页留白规则（强制，防大块整推到下页致前页留白）**：转换器默认让内容**可拆顺延跨页**（`table{break-inside:auto}` + `tbody tr{break-inside:avoid}` + 跨页表头重复均已内置）；生成端**只在“整块很小、拆开反而难看”时才写 avoid**。大块写 avoid 会被整块推到下页，造成前页大片空白（2026-11-10 验收报告第 2 页 47%、第 7 页 39% 即此因）。

| 容器类型 | break-inside 策略 | 原因 |
|---|---|---|
| `.timeline`（整体） | `auto` | 8 节点高度近整页，avoid 整体推页留白 |
| `.timeline li`（单节点） | `avoid` | 单节点跨页截断影响阅读 |
| `.sign-area`（签字区） | `avoid` | 高度≤1/3 页，整体呈现 |
| `.entry` / `.entry-list > li`（线性条目） | `auto`（转换端注入） | 条目按行拆分顺延跨页，页尾只留零头；头部由 `.entry-head` 级 avoid 保护（详见下节「线性条目结构」） |
| `.card`（纯文字，实测高 <300px） | `avoid` | 小卡整块呈现更好 |
| `.card`（实测高 ≥300px） | `auto`（转换端自动解禁） | 大卡整块 avoid 推页留白（转换端实测后改 auto） |
| `.card:has(svg)` / `:has(.chart-row)`（图卡） | `auto` | 图卡高度常超半页，整卡 avoid 推页留白；图表完整性由图表级 avoid 保护 |
| `.chart-row` / `svg[viewBox]`（图表本身） | `avoid` | 图表不可拦腰截断 |
| `.callout`（提示框） | `avoid` | ≤5 行不会留白 |
| `.stat`（指标块） | `avoid` | 体积小不会留白 |

**判断标准**：容器高度可能≥半页用 `auto` + 子元素 `avoid`；始终<半页用 `avoid`。

### 线性条目结构（`.entry` / `.entry-head`，线性内容强制）

新闻条目、条款、FAQ、操作步骤、清单式结论等**单列线性内容**，一律用 `.entry-list` > `.entry` 承载，**不要用 `.card`**：

| 对象 | 分页行为 | 说明 |
|---|---|---|
| `.card`（默认） | `avoid` | 整卡不拆。一条约 250px 的卡在页底差几像素就整块推到下页，前页留白 25%~90%（2026-11-11 行业周报第 2 页 33%、第 5 页 21%、第 7 页 91%） |
| `.entry` | `auto` | 按行拆分、顺延跨页，页尾只留零头 |
| `.entry-head` | `avoid` | 编号 + 标题 + 首句要点（约 80~100px）不拆，保证翻页后第一眼知道在讲哪条 |

结构示例：

```html
<div class="entry-list">
  <article class="entry">
    <div class="entry-head">
      <span class="tag">01 大模型</span>
      <h3>条目标题</h3>
      <p>核心要点（一句话，约 40~80 字）</p>
    </div>
    <p>背景说明与细节（允许跨页续排）。</p>
    <p>来源：xxx</p>
  </article>
</div>
```

写法约束（强制）：

1. **`.entry` 不得用整块底色 / 圆角 / 阴影**——跨页会在页边露出"半张卡"。分组改用左侧竖线（`border-left`）或上分隔线。
2. **`.entry-head` 只放编号 + 标题 + 首句要点**，高度控制在 100px 内；把长段落塞进 head 会让不可拆部分变大，留白又回来。
3. **`.entry` 只用于单列**，不得放进 `.card-grid` / `.compare-grid`（并排网格内仍用 `.card`）。
4. 内容预计超过 1.5 页的整章长文，改用 `h1/h2 + p` 顺排，不必包 `.entry`。
5. 线性内容误用卡片时，`post_gen_check.py` 第 18 项会给 WARN（网格外独立 `.card` ≥4 个）。图卡必须 `auto` 靠图表级 `avoid`。

**自定义容器与表格的分页防护（生成端强制）**：`html2pdf.py` 注入规则只认通用类名（.card/.callout/.stat/.timeline 等），**不认识生成端自由发明的自定义类名**。生成时必须按下列口径处理：

| 对象 | 生成端写法 | 限定条件 |
|---|---|---|
| 表格 | **默认不写任何 `break-inside`**（不写 avoid、也不写 auto） | 跟随转换器 `auto` 自然跨页顺延；行级 avoid 与表头重复由转换器统一加 |
| 表格（仅例外） | `.table-wrap table { break-inside: avoid !important; }` | 仅当 **数据行 ≤5 且整表实测高 <300px**（拆开只剩一两行反而难看），或**用户明确要求“表格不得跨页”** |
| 自定义内容容器 | `.xxx { break-inside: avoid !important; }` | 仅限内容 ≤300px；≥300px 用 auto + 子元素 avoid |
| 章节标题 / 封面 / 尾页 | 无需手写——转换脚本已内置（`h1,h2,h3{break-after:avoid}` 与封面铺满） | 生成端另写 min-height 会被注入 !important 压制失效 |

**表格分页铁律**：① 写 avoid 前必须实测高度（headless 703px 视口 `getBoundingClientRect`）；估不准就不写，交给转换器。② 写了不满足例外条件的整表 avoid，被 `post_gen_check.py` 第 14 项 FAIL 拦截。③ 转换端另有实测兜底（见下），但生成端不得依赖兜底。

**必须带 !important**：转换脚本注入的 `section,div,table,figure{break-inside:auto !important}` 会覆盖无 `!important` 的同类规则；只有带 `!important` 的类选择器才可能改变分页行为，因此例外场景必须显式写 `!important`，其余场景一律不写。

**表格分页兜底（转换端）**：`html2pdf.py` 渲染前按 **703px 打印视口**实测表高，**≥300px 的表用内联 `style` 强制 `break-inside:auto` + 行级 avoid + 表头跨页重复**（内联 `!important` 压过生成端任何选择器，根除“整块推页留白”）；**≥300px 的纯文字 `.card` 同样自动解禁**；表头跨页重复阈值同步降到 **6 行**（保证 6 行以上的表拆开后续表有表头）。机制细节见 conversion-guide §3。

**换位思考原则**：生成每个区块时，预想它打印在 PDF 里的样子（分页位置、跨页行为、页宽占用），在生成阶段就控制内容量。

**页数预算（仅用户指定页数时启用）**：用户要求“要 N 页”时启用；未提及不启用，按内容自然长度。

**首版排量（强制）**：首版 HTML 就按目标期望页数排内容量，禁止“先写大再靠压缩回正”——每轮压缩都是“编辑+重转+复检”完整循环，是指定页数任务的最大耗时源（2026-11-09 实测：首版 11 页压回 9 页两轮 12.5 分钟，返工 6.5 分钟）。排量方法为**块高预算**：预算页数 = round( Σ块高 ÷ 1050 × 1.06 )——1050px 为每页可用高（print 态 PDF 内容框实测 788pt），1.06 为 avoid 跨页损耗（单样本实测 6%）；**字/页系数已废弃**（图表与尾页不产字却占版高；同一文档实测 138~902 字/页、波动 6.7 倍，跨文档不可迁移）。块高常数（print 态实测，改骨架 CSS 后必须复测；测量法：headless print 态 703px 视口逐类 getBoundingClientRect 取中位）：

| 块 | 高度 |
|---|---|
| h1 / h2（含下间距） | 60 / 55px |
| 文字行（段落/卡片/列表） | 每行 25px（版心 703px 每行 ≈48 字） |
| 表格 | 题 43 + 表头 65 + 每行 52px |
| stat 行 4 卡（print 锁 2×2） | 205px |
| 对比卡行（2 卡并排） | 450px/行（含换行增量） |
| 图表卡（雷达含图例） | 500px |
| `.entry`（编号 + 标题 + 要点 + 2~3 行说明） | 220px/条 |
| timeline 节点 / callout / 引用条目 | 86 / 165 / 22px |

边界：文字承载块按“行数×25px”估，不硬套块常数；mode-deck（整屏 vh）不适用；mode-auto 无固定骨架，按时自然长度；预算偏差在**内容清单层调平**（增删块/行）后再动笔，禁止动笔后压缩回正。自验锚：本组常数复算 2026-11-09 样例 Σ≈7059px → 7.02 → round 7，与实际 7 个正文页吻合。

**最终裁决不变（现行条款）**：页数仍以**转换后实测自校准**为唯一最终裁决——任何固定“字/页”系数在表格/图表/卡片占比不同时都会失准；块高预算只用于首版排量起点，禁止当作硬配额、也禁止以“参考值已写在 SKILL”为由跳过校准。流程详见 `references/conversion-guide.md` §7。

**页数预演 estimate_pages.py（仅用户指定页数时必跑）**：三查通过后、正式转换前运行 `python scripts/estimate_pages.py <html> --expected-pages N [--direction center|max|min]`——按打印态（703px 版心）实测顶层块高 + 转换链同款分页策略模拟分页，约 8 秒输出预演页数、逐页填充率与**推页断点**（删/并内容的首选位置）。

- **收敛纪律（强制，不设页数上下限）**：用户给的页数即期望值，**N±2 内一律放行**——预演/实测落在 N±2 直接交付，**禁止因口头区间（如「大概 8~10 页」）的上/下限差 1 页触发压页返工**。仅当超出容差（<N−2 或 >N+2）才按断点**删减或补充内容块/文字行**（禁改字号、禁收紧间距），一次调到容差内即止。`--direction max|min` 仅在与用户明确约定精确页数时使用。
- **对账**：转换后用实际页数回对预演值；check_pdf 实测仍为最终裁决。细则与实战锚见 conversion-guide §7。

**章节分页控制（生成端）**：默认章节顺延不分页。`break-before:page` 由浏览器原生渲染直接生效。

| 需求 | 生成端做法 | 使用条件（全部满足才用） |
|---|---|---|
| 章节新起页 | 在新页 `h1.heading` 前紧邻加 `<div style="break-before:page;"></div>`（空 div） | ① 有 3+ 个一级章节；② **用户本次会话明确要求"章节新起页"**（记忆偏好只能待确认，不得直接执行）；③ 每章预估内容量 ≥0.8 页 |
| 章节顺延不分页 | 不加任何分页标记 | **默认行为**，适合短章节多的文档 |

禁止在转换层全局加 `h1.heading{break-before:page}`——短章节多的文档产生大量留白（12 章报告可多出 4~6 页空白）。

**页眉页脚规范（可选，仅用户明确要求时生成）**：仅用户明确要求"要页眉/页脚"时才生成。页眉用 `.page-header`、页脚用 `.page-footer`（body 直接子元素）。只放简短文字（标题/日期/机构/版权/密级），不放图片/交互元素/页码（HTML 无法算总页数——页码走 Chromium 模板或后处理）。HTML 用 `position:fixed` 预览，转换脚本负责提取注入到每页。

**动效冻结（强制）**：PDF 是静态产物，动效一律满足两个条件：① 包在 `@media (prefers-reduced-motion: no-preference)` 内；② `@media print { animation:none; transition:none }` 冻结；③ 冻结后的基础样式必须完整承载最终视觉（透明度/位移/颜色不得只存在于关键帧中——基础态 `opacity:0` 再靠动画补回的写法，冻结后整块消失）。闪烁 ≤3 次/秒；hover 微动只动 transform/opacity。

**CSS 写法约束**：

| 等级 | CSS 特性 | HTML 生成 | PDF 输出 |
|---|---|---|---|
| 自由使用 | 内联 style、margin/padding/font/color/border、width/height 百分比 | 允许 | 几乎 1:1 |
| 允许（原生保留） | background（渐变）、border-radius、box-shadow、Flexbox、Grid、position、transform、animation（须满足动效冻结）、CSS var/calc/clamp、`<style>` 块 | 允许 | 保留（动画定格为静帧；浮动定位分页处可能偏移） |
| 建议 | Flexbox/Grid 布局带 `data-*` 标注（`data-layout="row"`、`data-cols="3"`） | 强烈建议 | 打印态锁列与校验链读取 data-* |
| 禁止 | 外部 CSS/字体/JS、`overflow-x:auto/scroll`、内联 `<script>` | 禁止 | — |

**Flexbox/Grid 约定**：用 Flexbox/Grid 布局时必须带 `data-*` 标注布局意图（`data-layout="row"`、`data-cols="3"`），校验链与打印锁列规则读 data- 而非 CSS 计算布局。

**写后自检（强制）**：write 写入 HTML 后检查 filePath 文件名是否为中文；若为拼音/英文，立即用中文名重新写入并删除错误文件。

**HTML 修订纪律（仅编辑已生成文件时）**：完整 5 条细则见 `scripts/scripts-guide.md`「HTML 修订编辑规则」。核心三条：① 大文件（>20KB）优先顺序 edit，multiedit 锚点避开中文弯引号、参数必写 `oldString`/`newString`；② 任何 write/edit 覆盖后必须重读确认内容完整再继续；③ 中文批量改写禁用 PowerShell 管道，走 edit/multiedit 或一次性 Python 脚本（`.temp/`，短锚正则 + HIT/MISS 输出 + 残留探针）。

**生成后强制脚本校验（强制，防表格/图表排版缺陷）——纯脚本几何测量**：

生成完成后**必须运行** `python scripts/post_gen_check.py {html文件}`，第 1-4、8、10、12-13、15 项为几何检查（Playwright 对 DOM 做 `getBoundingClientRect` 测量，未装时 SKIP）；第 5~7、9、14、16-17 项为结构检查（纯 bs4，零依赖始终运行）。编号 11 已移除（原 Word 转换器白名单防线，PDF 链路无内容丢弃路径，不适用）。检查不通过修复后重跑，全部通过方可进入转换。**各项判定逻辑与关注缺陷明细见 `scripts/post_gen_check.py` 文件头注释**（本文件不再重复）。其中第 17 项为装饰类样式完整性（WARN 级，2026-11-06 图标空白事故固化）：HTML 中出现的 `icon-/art-/deco-/ic2-` 装饰类若在 `<style>` 无对应样式（含 `::before/::after`）即报 WARN，防"类名用了但样式缺失→图标/插画空白"。

同批齐发 `python scripts/verify_consistency.py {html文件}`（三查之三：cite↔source 配对、内部锚点配对、指标数字一致性、SVG 文字重叠；FAIL 必须修，WARN 逐项人工确认后放行，与另两查检查面零重叠）。

**修复轮次纪律（强制，≤3 轮硬止损，2026-11-05 低空白皮书 30 分钟事故固化）**：

- **轮次定义**：1 轮 = 1 次完整校验（三查齐发）+ 1 次批量修复提交；常态 1 轮收敛，上限 2 轮修复
- **标准流**：首发 → 三查齐发 → **修复轮 1**（全部已知问题一次 `multiedit` 批量清零，禁止逐项串行小往返）→ 复验 → 仍有残留 → **修复轮 2** → 终验
- **止损线**：第 2 轮复验仍 FAIL → **禁止零碎补丁**，对问题区块**整段重写**一次到位；**重写后必须复验**（该复验即第 3 轮终验），≤3 轮硬封顶
- **超限交付**：触到 3 轮仍不清零 → 停下交付当前最优版并列出残留项，禁止无限小补丁循环
- **轮次源头减一**：落笔前先过本文件「首写检查清单」，已知坑消灭在写前；修复轮里只允许出现真正未预见过的新问题

**用户自带 HTML 入口（可选路径）**：用户提供已有 HTML 要求转 PDF 时——① 先读该 HTML 结构（判模式/调色板/是否含交互组件/表格图表）；② 跑三查（post_gen_check + verify_consistency；含 SVG 图表时加 chart_validator）；③ FAIL 项按上述修复轮纪律修 HTML（`.temp/` 中留副本改，原件不动，除非用户要求就地改动）；④ 走 Phase 3。含交互组件的 HTML 无需先拆交互——转换链自动静态化，内容不丢。

### Phase 3：转换 PDF + 验收 + 交付（三查通过后自动执行）

三查全部通过（FAIL 清零、WARN 逐项确认）后**自动连续执行**，不经用户确认（2026-11-09 定稿：PDF 转换近乎 1:1、无内容丢失路径，已确认的已知限制为告知级）：

1. **转换**：调用内置入口脚本，产物 PDF 落用户工作目录：

   ```powershell
   # Windows
   powershell -File scripts/win/convert.ps1 -InputFile ".temp/{主题}.html" -OutputFile "{主题}.pdf"
   ```
   ```bash
   # macOS / Linux
   bash scripts/unix/convert.sh --input ".temp/{主题}.html" --output "{主题}.pdf"
   ```

   **硬性禁令**：必须用内置入口脚本（自动做依赖管理、备份守护、影响分析记录），**严禁自行编写转换脚本**——`html2pdf.py` 内置十余个渲染前修复 pass（封面布局适配、内容恢复、图表 DOM 修复、窄列保护、长表表头重复、高表分页兜底等），手写会丢这些防护；脚本报错时排查调用（conda 损坏可用 venv python 绕过，见 conversion-guide §8）。

2. **影响分析自动记录**：convert 入口在转换前自动运行 `impact_analyzer.py`，输出的已知限制清单（动画定格、浮动定位偏移、页眉页脚行为等，全部告知级）记录在案，**交付说明中列出**，不弹确认。

3. **验收（强制）**：

   ```bash
   python scripts/check_pdf.py {pdf文件} --max-tail-blank 40 --diagnose
   ```

   `--diagnose` 输出逐页断点定位（第几页尾部留白多少、断点在哪个文字块之后、段内最大空白多少），排查留白直接看这一行，不再靠翻页找。

   全部 pass 才可交付：文件可打开、页数 >0、无空白页、每页文字量正常、页尾留白（封面/尾页豁免；"含真实内容自然收尾、仅尾部留白大"视为正常分页，仅"内容极少且留白 >40%"的真残页 FAIL；**留白 WARN 40%~60% 放行前须读该页文字块分布实证断点**，见 conversion-guide §5）。常见 FAIL 处置见 conversion-guide §5。

   check_pdf 判 PASS 即达到交付标准。`--diagnose` 输出的断点诊断为排查线索，不构成缺陷清单。PASS 之后不再因留白、分页形态等观感原因主动重转返工——此类优化默认不做，用户明确要求才做；做之前先向用户展示问题页并确认。

4. **页数自校准（仅用户指定页数时）**：转出后先跑 `check_pdf.py --expected-pages N`；偏差类型判断（分页浪费型 vs 内容量型）与修复流程见 conversion-guide §7。**后处理放页数收敛之后，禁止在页数循环中跑**。

5. **PDF 后处理（条件触发）**：仅当用户要求页码/封面不计页码/页眉时执行（HTML 端是否写 `.page-footer` 在 Phase 2 已决定，见下表）：

   | 用户需求 | HTML 侧 | 转换侧 | 后处理 |
   |---|---|---|---|
   | 要页码（封面也统一编号，全局页脚） | 加 `.page-footer`（页脚文本） | html2pdf 自动注入 Chromium 全局页脚（含"第 N 页/共 M 页"） | **不跑** postprocess_pdf.py |
   | 页码 + 封面不计 / 正文从 1 起 | **不加** `.page-footer` | 无 .page-footer → 不注入 footer | **跑** `python scripts/postprocess_pdf.py {input} {output} --cover-skip --page-number` |

   **关键约束**：要"封面不计页码"时 HTML **不能写** `.page-footer`，否则两套页码冲突。postprocess_pdf 全参数表见 conversion-guide §6。

6. **交付**：说明 PDF 文件名与位置、页数、check_pdf 验收结果、影响分析记录的已知限制清单（无则说明"无已知限制"）、（若有）残留 WARN 项。

**交付止损线（强制）**：全链路（从首次转换起算）**超 15 分钟**，或**重转满 3 轮**仍不达标 → 停止返工，交付当前最优版本，并在交付说明中逐项列出残留问题与影响面。禁止"再修一轮就好"无限续时。

**产物漂移与备份**：convert 入口覆盖同名旧 PDF 前自动备份到 `convert-backup/`（每文件留 3 份）。PDF 无元数据可验章，仅备份兜底——用户手改过的 PDF 重转会被覆盖，交付时如备份已产生须提醒一句"旧版已备份至 convert-backup/"。

**目录锚点规则（仅用户要求目录时，生成端动作）**：用户要求"目录"时，HTML **首版**就必须带目录块（置于封面之后）——PDF 中的目录是 HTML 原生锚点跳转（无需任何后处理），必须生成端保证。两个锚点：① 文本精确为"目录"的标题段（用普通段落 `<p class="toc-title">目录</p>`，**禁止**加 heading class）；② 目录项 `href="#sX"` 与章节 `id="sX"` 一一对应（verify_consistency 兜底）。用户未要求目录时不放目录块。

**字体与字号（用户指定时）**：PDF 的字体由 HTML 的 `font-family` 直接决定，Chromium 按系统已装字体渲染。用户明确指定字体/字号（如"正文用仿宋、标题黑体"）时，在生成端直接写入对应元素的 CSS（生成端即可完全控制，无后处理环节）；跨平台无指定的字体自动按字体栈降级。缺字体不拦截、不自动安装——回退字体栈渲染并在交付说明中提示"本机装了该字体的电脑上打开效果最佳"。

**PermissionError 三步处置（转换写目标文件被占用时）**：禁止原样重试——按 conversion-guide §8 三步处置：① 诊断占用类型（独占打开测试；被锁=阅读器占用，换名报错=并行会话撞车/杀软）；② 单文件占用按命名规则换名输出（`{主题}-新` / `-新2` / `-修复版`），原文件不动；③ 报错但目标文件已存在 → 先抽查内容归属（首页标题与关键数据点比对）再使用。

---

## 文档模式（7 种）

| 模式 | 适用场景 | 骨架文件 |
|---|---|---|
| **mode-doc** | 技术方案、调研报告、通用文档 | `skeletons/mode-doc.html` |
| **mode-compare** | 方案对比、产品选型 | `skeletons/mode-compare.html` |
| **mode-status** | 项目周报、进度汇报、事故报告 | `skeletons/mode-status.html` |
| **mode-explainer** | 教程、使用指南、概念讲解 | `skeletons/mode-explainer.html` |
| **mode-dashboard** | 数据概览、经营简报 | `skeletons/mode-dashboard.html` |
| **mode-deck** | 整屏翻页演示 / 路演、品牌故事、活动专题、年度回顾 | `skeletons/mode-deck.html` |
| **mode-auto** | 自定义 / 自由发挥（无匹配时） | `skeletons/mode-auto.html` |

**模式选择规则（LLM 自动判断，用户可显式覆盖）**：含"对比/选型"→mode-compare；含"周报/进度/状态"→mode-status；含"教程/指南/讲解"→mode-explainer；含"数据/指标/简报"且多数字→mode-dashboard；含"整屏翻页演示/路演/品牌专题/年度回顾"→mode-deck；无法判断→mode-doc（最通用）。

**阅读型文档禁用 deck 整屏（强制，2026-11-05 事故固化）**：提案、报告、方案、手册、周报、总结等供阅读/存档的文档，即使篇幅长（即用户口中的"长页"）也用 **mode-doc**（或 status/dashboard），**不得用 mode-deck**——其 `min-height:90vh` 会把每屏撑满一屏，页面被"拉长"且打印态高度不稳定。mode-deck 仅限用户明确要求"整屏翻页演示"的场景。

---

## 轻量语义标记（12 种块级 + 2 种辅助）

生成端唯一硬性要求：**关键结构加上语义 class**。它有三重作用：**校验链锚点**（post_gen_check / chart_validator / verify_consistency 按类名检查各规则）、**打印规则钩子**（html2pdf 的分页防护按类名注入）、**生态互通**（HTML 结构与 html-generator 生态兼容，日后如需转 Word/Markdown 可无缝走原链路）。视觉样式完全自由。

| 类名 | 含义 | 关键写法 |
|---|---|---|
| `title` | 封面/大标题区 | `<section class="title">` 含 `<h1>`+`<p>` |
| `heading` | 章节标题 | `<h2 class="heading">`，可带 `data-level` |
| `paragraph` | 正文段落 | `<p class="paragraph">` |
| `card` | 卡片/独立区块 | `<div class="card">`，网格容器带 `data-cols` |
| `table` | 数据表格 | `<table class="table">` 必带 `data-caption` |
| `timeline` | 时间线/里程碑 | `<ol class="timeline">`；**li 描述必须用 `<p>` 包裹** |
| `stat` | 数字指标卡 | `<div class="stat">` 含大数字 `.num` |
| `code` | 代码块 | `<pre class="code"><code>…</code></pre>` **必须嵌套 code** |
| `callout` | 提示/引用 | `<aside class="callout" data-variant="tip/warning/quote">` |
| `image` | 图片 | `<figure class="image">` 带 `data-float`/`data-caption` |
| `list` | 列表 | `<ul class="list">` |
| `end_page` | 尾页/结语 | `<section class="title end_page">` |

**辅助类**：`cite`（正文上标引用 `<a class="cite" href="#source-N">[N]</a>`）+ `source-list`（文末来源列表 `<ol class="list">` 内 `<li id="source-N">`）。cite 与 source-list 必须配对。

**可选 `data-*` 属性**：`data-level`(1/2/3)、`data-variant`(tip/warning/quote)、`data-cols`(2/3/4)、`data-lang`、`data-caption`、`data-float`(left/right/center/full/wrap)、`data-decor`("true" 标记装饰节点)、`data-layout`("row")、`data-colspan`。

**使用原则**：只需在关键结构最外层加一个语义 class；同一 class 可有完全不同的视觉呈现；未加语义 class 的元素按普通块渲染（内容不丢）。完整定义见 `references/semantic-classes.md`。

### 类名注册表（封面 / 尾页 / 图表区优先用注册名）

> 封面/尾页/图表区等打印排版有位置预期的结构件**优先用注册名**（校验链认可 + 打印规则有预期）；正文结构类名自由。完整表与降级路径见 `references/class-registry.md`。

| 意图 | 注册类名 | 说明 |
|---|---|---|
| 封面眉题 | `.eyebrow`（封面内 `.tag` 也认） | 标题上方小胶囊 |
| 封面徽章带 | `.badge-row` > `.status-pill` | 按 DOM 与 h1 相对顺序定位 |
| 封面数据指标行 | `.title-meta` > `.meta-item`（内含 `.value`+`.label`） | 嵌套多列表格 |
| 封面大年份 | `.hero-year` | 标题后装饰线前（须 data-decor） |
| 尾页 CTA 按钮 | `.cta-btn` | accent 底色胶囊 |
| 章节眉题/编号 | `.sec-tag` | 吸附标题成组 |
| 数据条形图 | `.chart-row` > `.bar`（配 `.val`/`.chart-labels`/`.stat-inline` > `.item` > `.v`/`.l`） | 条形数=标签数=数据项数 |
| 线性条目（新闻 / 条款 / FAQ / 步骤） | `.entry-list` > `.entry` > `.entry-head` | 默认可拆顺延、头部不可拆；见「线性条目结构」节，**不要用 `.card` 承载线性列表** |
| 时间线时间/标签 | `.tl-time`/`.tl-tag`/`.time`/`.date`/`.tl-year` | 精确拆入时间列 |

**封面数据栏预算**：`.title-meta` 三列等宽（容器 `width:100%`、列 `flex:1 1 0; min-width:0`），`.value` 必须单行（`white-space:nowrap`）。703px 打印宽度下三列各约 190px：**数值字符数 × 字号 × 0.55 ≤ 列宽**（17px 约 20 字符、21px 约 16 字符），超限降为 `.value.sm`（15px）或把长句移到 `.label`。

**开放命名空间**（带前缀即合法，自创不须登记）：`.icon-*`（图标）、`.art-*`（插画）、`.deco-*`（换行符，**命名避开 `-arrow` 子串**）、`.steps`/`.rail`（步骤条/侧栏）、`.badge`/`.tag`（胶囊）、`.bento`/`.textured`/`.grain`（网格/纹理/噪点）、`.title-split`/`.title-angle`/`.title-media`（封面变体）。

**布局容器契约**：卡片网格/多列容器必带 `data-cols`（列数）+ `data-layout="row"`；跨列卡带 `data-colspan`（与 CSS `grid-column: span N` 一致）；装饰节点带 `data-decor="true"`；图片带 `data-float`/`data-caption`。**一个卡片网格容器可承载多行卡片**——每行卡片数=data-cols，超过自动换行成多行。

**compare-card 写法建议（排版习惯，非强制）**：compare-card 正文信息推荐由 `.tagline`/`h3`/`p`（含富文本）承载；行内小件（价格胶囊、亮点标签等）优先并入 `<p>` 文字流——排版层次最清晰；PDF 零内容丢失，独立小件也能呈现，但会弱化卡片版式对齐。

### 分层架构图 / 层级堆叠结构规范

> 分层架构图、层级堆叠等「层名 + 组件结构」必须用**语义表格 `table.table` 承载**（表格在打印态按行稳定分页、跨页表头自动重复），**禁止用自由 div / `.arch-*` 自定义类**——自由类不受打印分页防护，跨页断裂风险高。

写法铁律：

1. **表格形态**：`<table class="table arch-table">` + `<colgroup>`（层名列 12~18%，组件列余下）+ `<tbody>`；**禁止 thead / th / data-caption**（避免被当数据表加表头样式、跨页表头重复与表题）。
2. **每层一行**：`<td class="arch-layer"><strong>层名</strong></td>` + `<td class="arch-cells">…</td>`。
3. **三级字体差异**：层名 `<strong>` 加粗深色；组件名 `<strong>` 加粗；规格后缀（`×12` 等）用普通文本或 `<em>`，与组件名形成「加粗 / 非加粗」差异。
4. **组件间**用空格或顿号分隔；**组件名与规格不加空格**（`<strong>订单</strong><em>×24</em>` 紧凑拼接，防「订单 ×24 被拆成两行」）。
5. **视觉类**（`.arch-table` 等）只作叠加皮肤在 `<style>` 定义（浅底、行分隔线），不承载语义。

---

## 调色板选择规则（8 组）

根据内容类型自动匹配，用户可显式覆盖（"用暖金色""用紫韵色"）：

| 调色板 | 适用场景关键词 |
|---|---|
| **墨蓝** ink-blue | 技术、数据、项目、系统、架构 |
| **暖金** warm-gold | 活动、旅行、生活、人文、社区 |
| **青绿** teal | 教育、健康、环保、可持续 |
| **玫红** rose | 营销、创意、社交、活动 |
| **深蓝金** navy-gold | 简历、年报、商务、提案、合同 |
| **紫韵** violet | 设计、艺术、时尚、文化 |
| **橙韵** orange | 运动、餐饮、社群、活力 |
| **灰调** mono | 简历、学术、技术文档、极简 |

**完整色值读取 `references/palettes.json`（只读选定调色板那一段）**，每套 24 个语义色位（16 自有 + 8 共享），生成时用所选调色板精确色值。

---

## 封面变体与装饰档位（V2）

**装饰档位三档（V3：档位=强度上限护栏，档内模型自主）**：简洁 / 标准（默认）/ 丰富。简洁=仅色板+渐变+封面结构、封面一律居中；标准=+局部纹理、标题图标、换行符标识、表头渐变；丰富=+背景纹理、动态插画、独立插画板块、更多布局变体。判定清单见 `references/aesthetics-guide.md`，上限细则见 `references/design-system.md`。

> 插画**不做预制库**——由模型按内容用 CSS 现拼（方法见 `references/aesthetics-guide.md` §2）；矢量图标预置包见 `references/icons-pack.md`（10 大类约 100 枚 + 自创规则）。

**封面变体由模型按场景自选 4 种，不设强制默认**——居中（`title`，正式/克制）、左对齐（`title title-split` + `.ts-text`，技术/数据）、对角分割（`title title-angle`，**必须 `text-align:left`**，营销/活力）、图文分栏（`title title-media` + `.tm-text`+`figure`，教程/指南需真实配图）。选择参考表见 `references/design-system.md`；模板片段见 `references/decoration-pack.md` §1。**装饰档位为简洁时封面一律居中。**

**封面装饰大数字默认不加（强制）**：封面装饰伪元素大字年份、数据水印**禁止生成端主动添加**（仅用户明确要求时才可加）。若加了，必须遵守规则 21「伪元素装饰文字定位安全」（禁止负偏移、整体落容器内），并由 post_gen_check.py 第 10 项验证。

**封面选型留痕（强制，防风格漂移）**：生成前在对话里一句话说明"本文档选了哪种封面、为什么"；同时 HTML `<head>` 内加注释 `<!-- cover:variant=变体, reason=理由 -->`（示例 `<!-- cover:title-split, 数据报告需信息量 -->`），转换时忽略。

**视觉决策留痕（强制）**：配图/插画/图标/动效决策与封面一并留痕——生成前对话一句话说明配图数量与装饰取舍理由；`<head>` 追加 `<!-- visual:images=N, art=..., icons=..., motion=..., reason=... -->`。详见 `references/aesthetics-guide.md` §7。

---

## HTML 结构规范

### 基本骨架

```html
<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="UTF-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{文档标题}</title>
  <style>{模式骨架中的全局样式 + 响应式 + 打印优化}</style>
</head>
<body class="{mode-xxx}" data-palette="{调色板ID}">
  <!-- 自由设计的 HTML 内容 + 轻量语义 class -->
</body>
</html>
```

`<body>` 上的 `class="mode-{模式}"` 与 `data-palette="{调色板ID}"` 必须保留。

### 文档模式参数（mode-doc 基准）

字号层级（H1 28px / H2 22px / H3 18px / 正文 15px / 注释 12px）、间距栅格（8px 基数）、版心宽度（820px）与视觉规范详见 `references/design-system.md`。

---

## 图片策略

**配图由模型按内容自主决策**（判定清单见 `references/aesthetics-guide.md` §1）：是否配、配几张（未指定时尽量 ≤5）、配多大、放哪里。AI 配图写实质感、色相贴近调色板；纯数据统计/学术/合同类不硬配真实图（最多封面 1 张点缀）；找不到贴题画面不硬配，改用 CSS 装饰补位。

| 策略 | 说明 | 离线自包含 | PDF 表现 |
|---|---|---|---|
| CSS 渐变/几何模拟 | 无图降级方案 | 是 | 原生保留 |
| 用户本地图 → base64 | 读取后转 base64 | 是 | 完全支持 |
| AI 生成图 → base64 | ImageGen 生成自动 base64，失败降级 CSS 渐变 | 是 | 完全支持 |
| 外部 URL 图 → 下载 base64 | 生成时自动下载转 base64 | 是（生成后） | 完全支持 |
| SVG 仅限数据图表 | 走 chart_validator 校验链路，禁止用于装饰 | 是 | 原生渲染保留 |
| CSS 装饰图标（data-URI/mask） | 图标/Logo 一律此方式，禁止内联装饰 SVG | 是 | 原生保留 |
| 图片布局 | `data-float` 标注（left/right/center/full/wrap） | 是 | 打印端读 data-* 定位 |

图片压缩：所有图片 base64 嵌入前压缩至 200KB 以下（依赖 Pillow；缺 Pillow 保留原图并提示，转换脚本不依赖 Pillow）。

---

## 文件输出

| 产出 | 命名规则 | 保存位置 |
|---|---|---|
| **PDF（唯一交付物）** | `{主题}.pdf`（中文；同名冲突按规则 8 加 `-新` 后缀不覆盖） | 用户工作目录 |
| HTML（中间产物） | 与 PDF 同名的 `.html` | `.temp/`（不交付；后续修订继续在此文件上改） |
| convert-backup/ | convert 入口覆盖前的自动备份，每文件留 3 份 | 输出目录的 convert-backup/ 子目录 |

---

## 分页规则（转换端分页行为速查）

| 格式 | 分页规则 |
|---|---|
| PDF | title → 封面强制分页；end_page → 不强制（min-height 接近整页自然流动）；heading 不强制；`break-before:page` → 浏览器原生分页；其余顺延 |

> AI生成