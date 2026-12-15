> 本文档为 docx 技能「创建新 Word 文档」主路径规范。文中相对路径均相对 docx 技能根目录解析。

**一次内容编排 · 只交付 .docx**

**核心理念**：LLM 自由设计 Word-safe HTML 的结构与视觉样式；转换端通过轻量语义 class 将自由结构归约到 IR 语义，保证 Word 转换保真度。docx-generator 自 html-generator 分叉（2026-11-09，脚本同源关系见文末「与 html-generator 的同源关系」）；所有转 Word 会丢失的东西（CSS 图标/插画/纹理/动效/交互 JS）在生成端一律不生成。

**交付物**：仅 `{主题}.docx`（用户工作目录）。HTML 是 `.temp/` 中的中间产物兼**源文件**——它是后续"改文档再重转"的唯一基准（见 docx 技能 SKILL.md「HTML 回改工作流」）。

**视觉风格**：用户未指定时，默认按大众审美生成（排版整洁、色调舒适、整体清爽）。用户提出风格偏好（如"大气""简约"）时尽量贴合。视觉丰富度来源 = 配色（8 组调色板）+ 封面变体（4 种）+ 真实配图（AI 图，Word 完整保留）+ 数据图表 + 表格/时间线/卡片样式——全部是 Word 保留通道。

**验收口径（强制）**：HTML 端与 Word 端产物验收只做脚本校验——`post_gen_check.py`（几何+结构）、`chart_validator.py`（图表数学）、`verify_consistency.py`（cite/锚点配对、指标数字一致性、SVG 文字重叠）、`check_word.py` / `check_pdf.py`（页数、页眉页脚、空白页、页尾留白）。**不截图、不做视觉模型判读，不以"看起来对不对"作为交付依据**。`serve_local.py` 与浏览器仅用于两种场景：① 用户明确要求"看看效果/预览"；② DOM 几何测量（`getBoundingClientRect` 等脚本取值）。

---

## 内容准确性约束（强制）

1. **搜索优先**：涉及时效性内容（产品发布、融资数据、行业数据、政策法规等），生成前必须先执行在线搜索，以搜索结果为准。模型记忆仅作背景补充，不得作为唯一来源。
2. **禁止编造**：所有具体数字、日期、事件、产品功能等事实性内容，必须来自搜索结果或用户提供的资料。无法搜到可靠来源的数据，用定性描述替代（如"据公开报道""据报道"），不得给出精确数字。
3. **不确定标注**：搜索结果无法确认的信息，用"据……报道""截至……""据……调查"等限定语标注时效性和不确定性，不用绝对化表述。
4. **cite + source-list（可选）**：当文档需要标注数据来源时，使用 `<a class="cite" href="#source-N">[N]</a>` 在正文中标注引用，末尾用 `source-list` 列出完整来源链接，N 一一对应（详见生成规则第 11 条）。

---

## 核心工作流

### Phase 1：意图分析（自动执行，不与用户确认）

自动完成五件事，直接进入生成阶段；用户可在消息中显式指定覆盖：

1. **确定文档模式**：从 6 种模式选最合适骨架（选择规则见「文档模式」节，骨架见 `references/skeletons/`）
2. **确定调色板**：从 8 组调色板选最合适（选择规则见「调色板选择规则」节）
3. **确定图片策略（模型自主）**：是否配 AI 真实图、配几张、配多大、放哪里，按内容判断（判定清单见 `references/aesthetics-guide.md` §1）。用户明确要求配图/提供本地图片/指定 URL 图片时按用户要求执行；模型自主配图走 ImageGen 写实质感、色相贴近选定调色板，数量按内容密度控制（用户未指定时尽量 ≤5 张）；纯数据统计/学术/合同类主体不硬配真实图（最多封面 1 张点缀）；图片一律 base64 内嵌
4. **确定封面变体**：4 种封面按场景自选（选择参考与安全规则见 `references/design-system.md`「封面变体与安全规则」）
5. **确定 Word 高级特性**：用户要求"自动目录 / 页码 / 页眉 / 封面不计页码 / 章节新起页 / 指定字体字号"时记录启用项——生成端动作（目录锚点、`break-before:page`）与后处理参数（`--toc`/`--page-number`/`--header-text`/`--cover-no-header`）分别落实（见 Phase 3）；**用户未要求的一律不加**

**决策留痕（强制）**：生成前在对话里一句话说明"本文档选了哪种封面、配图几张、为什么"；同时在 HTML `<head>` 内写注释 `<!-- cover:variant=变体, reason=理由 -->` 与 `<!-- visual:images=N, reason=理由 -->`（转换时被忽略）。

### Phase 2：生成 Word-safe HTML（自动执行，中间产物）

按模式骨架 + 语义 class 规范生成完整 HTML 文件，写入 `.temp/{主题}.html`（中文文件名，写前探测见规则 8）。

**Word-safe 禁用清单（强制）**：下列内容转 Word 后 100% 丢失或有害，一律禁止——
- CSS 图标（data-URI/mask 通道）、CSS 插画、纹理/噪点、列表换行符标识
- `hover` / `transition` / `animation` / `@keyframes` 动效
- 交互 `<script>`（Tab/搜索/折叠触发/复制按钮等）；`<details>` 原生折叠除外（由骨架组件承载，转 Word 全展开）
- `.page-header` / `.page-footer`（Word 页眉页码一律由后处理 `--header-text`/`--page-number` 生成真页眉页码，不用 HTML 模拟）
- 装饰性 `<svg>` / `<canvas>`（转 Word 整卡截图，文字变图片）。**数据图表 SVG 是唯一允许的 SVG**（走规则 15~17 校验链）
- 外部 CSS/字体/JS 引用；`overflow-x: auto/scroll`

**生成前读取清单（Manifest，强制）**：先按 A、B 判完（判定在一次思考内完成），再把要读的文件**用一批并行调用一次发出**，读完才动笔。禁止串行试读，禁止边写边补读。

**A. 必读（2 项，无条件，缺一不可开工）**——语义类写法、注册类名、封面安全、图表规范、排版上限、文案要求、首写检查清单等生成规则已全部内置于本文件（原速查卡 quick-ref.md 已于 2026-11-10 并入删除）：

| # | 文件 | 读什么 |
|---|---|---|
| 1 | `references/skeletons/mode-{模式}.html` | 该模式完整结构与 CSS，其中 `{xxx}` 占位符待替换 |
| 2 | `references/palettes.json` | **只取选定调色板 1 套**：顶层 `palettes` 为数组，按 `id` 取，得到 24 个色位用于替换占位符（整份读入约 8.2K 字符可接受，勿为省字数分次读） |

**B. 触发式必读（命中判据即读，与 A 同批发出）**

| 触发条件 | 读哪个文件的哪一节 |
|---|---|
| 画 SVG 图表（饼 / 环 / 折线 / 雷达 / 散点） | `references/chart-guide.md` §〇 判定清单；饼/环/折线用 `scripts/calc_chart.py` 生成坐标（不读公式）；面积/雷达/散点等其他类型按几何定义程序计算坐标，§四 提供校验要求与类型声明契约 |
| 画柱状 / 条形图 | `references/design-system.md` §图表组件规范（**按节读**） |
| 封面 / 尾页 / 图表区用注册件，且本文件「注册类名速查」表未覆盖（confidential-watermark / chart-card / trend-card / funnel-wrap 等） | `references/class-registry.md` 表 1 |
| 用表格或时间线，且骨架内无对应 CSS | `references/templates.md`（表格模板 / 时间线模板） |
| 用正文版式组件（bento 网格 / 横向卡片带 / 图文分栏 / 步骤条 / 侧栏强调 / 双栏对照） | `references/design-system.md`「正文版式组件」（**按节读**） |
| 封面变体手工组装（不用骨架默认居中封面时） | `references/design-system.md`「封面变体与安全规则」（**按节读**） |
| 配 AI 真实图 | `references/aesthetics-guide.md` §1 配图决策 |
| 语义类写法细节超出本文件速查表（完整定义 / 装饰类边界 / 未覆盖结构识别） | `references/semantic-classes.md`（兜底回退） |
| 编辑既有 HTML（回改场景） | `scripts/scripts-guide.md`「HTML 修订编辑规则」 |

> **references/design-system.md（>20K）一律按节读**：先 grep 标题定位再读该节；同一文件多节触发时合并为一次读取，禁止重复整读。

**C. 生成阶段禁读**

- `references/conversion-guide.md` —— **首次执行 Phase 3 转换链前必读一遍**（含后处理参数表、三连跑审计、止损线、降级通知、排错），此后按本文件 Phase 3 桩执行即可
- `references/ir-blocks.md`、`scripts/html2docx*.py`、`scripts/sem_common.py`、`scripts/docx_utils.py`（转换器实现）、`scripts/scripts-guide.md` 其余章节 —— 只在修改代码时看；`scripts/calc_chart.py`、`scripts/chart_validator.py` 是生成期工具，照常运行

**D. 执行约束**

- A、B 两档的判定一次做完，**全部读取用一批并行调用发出（1 个往返）**，读完立即动笔；禁止读完一个再判断下一个
- 默认整份读；**design-system.md 例外（>20K，一律按节读、多节合并一次）**；其他单文件 >20K 且只需其中一节时同样按节读（先 grep 标题定位，该场景允许 2 个往返）
- 写到一半发现要补读文件 → 说明 A、B 判定漏项，本轮补读一次，并把漏项补进清单
- 无 B 类触发时，只读 A 的 2 项即可开工
- 用户要求目录时，**首版 HTML 就必须带目录块**（锚点两条见「目录锚点规则」），不能等转换时补

**兜底回退（强制）**：A、B 两档未覆盖所需规范时，**必须回退读取对应参考文件全文**，禁止仅凭记忆硬写——分级加载的目的是提速，**不是漏规则**。

> 禁止凭记忆生成 HTML 模板：规则未命中且未回退读取，会退化出缺语义 class 与模式结构，转换保真度下降。

**生成规则（强制）**：

1. **零 JS 依赖**：一律不使用任何 JavaScript，内容硬编码。`<details>` 原生折叠由骨架组件承载（转 Word 全展开，内容零丢失）
2. **离线自包含**：不引用任何外部 CSS/JS/图片/字体，任何浏览器可直接打开
3. **轻量语义标记**：关键结构最外层元素必须加语义 class（12 种块级 + cite/source-list 2 种辅助，清单见「轻量语义标记」节速查表），转换器靠它识别内容。**视觉样式完全自由**。类名软约束：封面/尾页/图表区等转换器有排版位置预期的结构件，**优先**用 `references/class-registry.md` 注册名（badge-row / sec-tag / eyebrow / title-meta…）；正文结构类名自由；自定义类名做视觉皮肤时叠加在注册类上（`class="card p-card"`）
4. **占位符替换（强制）**：骨架中所有 `{xxx}` 占位符（`{primary}`、`{bg_gradient_a}`、`{accent}`、`{card}`、`{text}` 等）**必须替换为 `palettes.json` 中选定调色板的真实色值**，绝不能保留占位符文字。范围包括 `<style>` 内全部 CSS 属性值和 `data-palette` 属性
5. **图片内嵌**：本地图片 → base64；AI 生成图 → base64（写实质感、色相贴近调色板；失败降级 CSS 渐变不硬配）；外部 URL → 下载转 base64。**SVG 仅限数据图表**（走规则 15~17 校验），禁止装饰性 SVG
6. **图片压缩**：所有图片 base64 内嵌前压缩至 200KB 以下（依赖 Pillow；缺 Pillow 保留原图并提示，不影响转换）
7. **图片布局**：通过 `data-float` 属性标注（`left|right|center|full/wrap`），转换脚本读 data 属性而非 CSS float；Word 映射为表格定位；尺寸由模型按版面决定
8. **命名与写前探测（强制）**：产出 `{主题}.docx`（中文主题名）存用户工作目录，HTML 源 `.temp/{主题}.html`。**动手写正文之前**先做文件存在性检查（Windows `Test-Path`）：探测工作目录同名 `.docx` 与 `.temp` 同名 `.html`；任一名被占用即按 `{主题}-新` → `-新2` → `-新3` 循环取首个双空后缀，**一次性按最终名写入，禁止先按原名试写**。**仅限新建文档**：修改既有文档走「HTML 回改工作流」，不另起 `-新`。交付时说明新文件名，旧文件保留原样
9. **div 嵌套**：不超过 5 层（正常 3-4 层够用）
10. **语义 class 必须配套样式**：body 中所有语义 class（含 `.cite`、`.source-list`、`.chart-row`、`.bar`、`.chart-labels`、`.stat-inline` 等）必须在 `<style>` 定义对应选择器（组件类须为独立通用类，禁止挂在特定容器下）。图表组件须满足"条形数 = 标签数 = 数据项数"一一对应。**生成后自查（强制）**：遍历 body 中所有 `class="xxx"`，在 `<style>` 搜索 `.xxx`，缺失则从骨架补齐
11. **cite 与 source-list 配对使用**：正文引用处 `<a class="cite" href="#source-N">[N]</a>`，末尾 `source-list` 中对应 `<li id="source-N">` 作为跳转目标，N 一一对应；禁止只写 source-list 而无正文 cite
12. **`<style>` 块**：允许，转换脚本会预解析提取样式；骨架全局 `<style>` 保留在 `<head>`
13. **表格列宽按内容比例分配**：每列 `width:X%` 按该列最长内容字符数比例分配（先扫所有单元格取每列最长，再按比例算百分比，如 4/2/20/25 字 → 8%/4%/39%/49%）。**短内容列最小宽度（强制）**：序号/编号/状态/等级/数值列百分比不得低于 8%；同时分别按「表头」和「该列最长单元格内容」估算最小宽度，与 8% 三者取最大——**只校表头、漏校列内内容是已验证犯错路径**。估宽：中文 `0.28cm/字`、英文/数字 `0.16cm/字`，再加单元格内边距（约 32px）。**nowrap 标签列宽约束（强制）**：列含 `white-space: nowrap` 的 `.tag` 标签时，列宽 ≥ 该列最长标签文字渲染宽 + 内边距（约 24px）；中文字 `14px/字`。列宽不足会被 `.table-wrap` 的 `overflow:hidden` 硬裁剪丢字。post_gen_check.py 第 1 项兜底
14. **甘特图规则**：使用 `table.table` 语义 class（禁止自定义 `.gantt-*`），时间维度按季度合并，总列数 ≤8（任务名 1 列 + 季度 ≤7）。**禁止 `overflow-x: auto/scroll`**。进度条用 `<td>` 内联背景色（`style="background:{accent};"`），里程碑用文字（如 ★）。符号/进度格须同时写内联 `text-align:center` 与 `vertical-align:middle`——漏写 text-align 致 Word 中符号左贴边，漏写 vertical-align 致顶对齐。用户坚持月度 18 列以上时如实说明列过宽的排版后果再执行
15. **SVG 图表坐标必须程序计算（强制）**：禁止手写 path 的 `d` 坐标。① 饼图 / 环形图 / 折线图：用 `python scripts/calc_chart.py`（`donut` / `line` 子命令）生成 path 与 points，不读公式、不手算（环形图 `max-width` ≥160px，防转 Word 截图后细节不可辨识）；**优先 `--out {html} --anchor {锚名}` 直接注入落盘**（HTML 预置 `<!-- chart:锚名 -->` / `<!-- /chart:锚名 -->` 锚点对，幂等可重跑，坐标零手抄；卡片/标题/图例/说明文字写在锚点区间外；折线注入自动带隐藏 `.chart-labels`；自定义图表（组合/矩阵/成熟度曲线等）用 `.temp` 一次性脚本算坐标、按同一锚点契约写盘）；② 其他类型（面积 / 雷达 / 散点等）：按几何定义用程序计算坐标——chart-guide §四 只给校验要求与类型声明契约，**无现成公式**；`large-arc-flag` 按 `sweep>180°?1:0`。③ 判定阶段只读 chart-guide §〇 判定清单。颜色统一用数组管理，path `fill` 与 legend `swatch` 同源，禁止分别手写
16. **SVG 图表生成后必须运行 chart_validator.py 校验**：含 SVG 图表时必须运行 `python scripts/chart_validator.py {html文件}` 做数学校验——坐标连续性、角度和 360°、large-arc-flag 匹配、图形/图例/标签数量一一对应、fill 与 swatch 颜色一致、坐标在 viewBox 内等。失败修复后重跑至通过。脚本只读
17. **chart_validator.py 通过即完成（纯脚本，无视觉模型）**：数学校验通过即视为完成，不再要求截图与视觉模型——图形正确性由「规则 15 程序计算 + 规则 16 数学校验」双重保证，渲染完整性由 post_gen_check.py 第 4 项把关。未识别类型按脚本提示核对
18. **绝对定位图表标签预留上溢空间（强制，防标签侵入文字）**：柱形数值标签 `position:absolute; top:-Npx` 时，满高柱条（`height:100%`）会从容器顶边向上溢 N px，上方文字间距必须 ≥ N+5px。方案 A（推荐）容器设 `padding-top:calc(Npx+5px); height:calc(原高+Npx+5px)`；方案 B 减 top 并加大副标题 margin-bottom ≥20px；方案 C 改用非绝对定位（flex 列 + 固定高数值行）。post_gen_check.py 第 3 项拦截
19. **图表文档生成流程（纯脚本检查，全程无截图/无视觉模型）**：① 脚本链路无需服务器——chart_validator/post_gen_check 自行拉起 headless Chromium 以 file:/// 导航；**交互式浏览器（内置浏览器 / browser-cli）禁止用 file:// 打开本地 HTML**（工具层拦截），需浏览器查看时用 `python scripts/serve_local.py "<html>"` 起本地服务器走 `http://127.0.0.1:<port>`。② **浏览器生命周期（强制）**：serve_local 是常驻服务器必须走后台命令模板启动，禁止前台直接运行；启动后 Poll 日志读 `SERVE_READY` 拿端口；用时才起、用完即停、最终回复前必停；同一时刻只开一个内核（低内存防抢）。③ **三查齐发（并行校验）**：生成完成后**一次跑齐三查**——`chart_validator.py`（图表数学）、`post_gen_check.py`（版式/结构/几何）、`verify_consistency.py`（cite/锚点配对、指标数字一致性、SVG 文字重叠，与另两查检查面零重叠）——全部问题**合并同一张清单后批量修复**，禁止"修一项→验一项"的串行小往返
20. **语义结构标准写法（强制，防转换静默丢失）**：代码块必须 `<pre class="code"><code>…</code></pre>`；时间线 li 描述必须用 `<p>`（`<li><strong>标题</strong><p>描述</p></li>`）。post_gen_check.py 第 5 项自动检测
21. **装饰禁用（Word-only，强制）**：DOM 流中禁止写装饰性 `<svg>`/`<canvas>`（转 Word 整卡截图）。装饰视觉见 Phase 2「Word-safe 禁用清单」，一律不生成。确需出现在 DOM 的装饰节点（如封面大数字块）**必须带 `data-decor="true"`**（转换器静默跳过）。**封面/尾页容器内绝对定位装饰必须带 `data-decor="true"` 且 `position:absolute`，容器提权规则写 `X > *:not([data-decor="true"]){position:relative;z-index:1}`**——裸 `> *` 会把装饰压成 relative 占位、撑高封面、装饰与正文重叠。封面/尾页伪元素装饰文字禁止负偏移贴边（`bottom:-38px` 被 `overflow:hidden` 裁切），偏移非负、文字落容器内。以上由 post_gen_check.py 第 6/9/10 项自动拦截
22. **装饰降级不别扭原则（强制）**：装饰是锦上添花，不是内容载体——关键信息（标题/数据/结论）只由文字与结构承载，**绝不只靠颜色区分**。生成后素颜自查：剥离全部装饰仅留排版骨架，文档是否仍完整协调不难看；不达标则调整
23. **复用类隔离（强制）**：会被其他区块组合复用的基础语义类（尤其 `.title`——尾页写 `class="title end_page"` 复用）必须保持**安全默认**：无 `display:flex`、无非空文字装饰的 `::after/::before`（content 只能 `''`）。封面/区块专属样式只能挂变体类（`.title-split`、`.title-angle` 等），禁止写进基础类。子选择器同理（`.title p` 等专属值会污染尾页）。post_gen_check.py 第 6 项检测
24. **文案质量（强制）**：① 禁四字口号连用充当结论（"多点开花""数据驱动，持续增长"零信息量）；② 卡片结论/note = 具体数字或事实 + 含义；③ 同篇标点风格统一；④ 交付前通读全文确认语句通顺
25. **打印态多列容器列数校核（强制）**：A4 打印有效宽约 **703px**，`flex-wrap` 会静默把第 N 张卡挤到第二行。生成时按 `N×flex-basis + (N−1)×gap ≤ 703px` 校核每个带 `data-cols="N"` 的 flex 容器；放不下在 `@media print` 用 `grid-template-columns:repeat(N,1fr)` 锁列并缩小字号/内距，或有意降列（留 HTML 注释如 `<!-- print-cols:2, reason=... -->`），禁止无意识换行。mode-doc 的大表骨架（stat-grid data-cols=4 锁列规则）可参照
26. **IR 白名单容器内容契约（强制）**：白名单式 IR 容器（登记于 `scripts/sem_common.py` 的 `IR_TEXT_CONTRACTS`，当前为 compare_cards）只提取白名单子元素，其余带文本子元素**转 Word 被静默丢弃**。因此 compare-card 内正文信息只能由 `.tagline` / `h3` / `p`（含 span/strong）承载；禁止自创裸 span/div 写价格胶囊、亮点标签、图例行、数值标注、推荐角标。需行内小件时：① 并入 `<p>` 文字流（如"参考价 4233 元起（国补口径）"）；② 改用受支持的注册结构并放对上下文。post_gen_check.py 第 11 项（FAIL）自动拦截
27. **hero/尾页容器保真（强制）**：手工组装 CSS 时，骨架模式特有规则段**要么原样保留、要么等效替代并留注释，禁止无声丢弃**。两条硬约束：① 纵向 flex 容器内给文字子项设 `max-width` 时必须同时提供居中手段（容器 `align-items:center` 或子项 `align-self:center`，或去 max-width 交给 text-align）；② 尾页深色渐变底上文字必须显式反色（写 `.end_page h1`/`.end_page p` 等显式样式，scoped 到变体类，勿写基础类，同规则 23）。post_gen_check.py 第 13 项自动拦截
28. **标题内禁嵌胶囊标签（强制，防转 Word 标题粘连）**：`heading`/`h3` 内**禁止内嵌 tag/badge/pill 类行内标签**。转 Word 时标题文本被 `get_text_content` 拍平为单 run，标签与标题会无分隔粘连（"项目名板块 · 投入"）、字号层次丢失。元信息二选一：① 标题下第一个独立段落承载（`<p><em>数字科技板块 · 投入 1.6 亿元</em></p>`，推荐）；② 并入标题纯文本用"｜"分隔。post_gen_check.py 第 16 项 FAIL 拦截
29. **分层架构图/层级堆叠必须用语义表格承载（强制，2026-11-06 固化）**：「层名 + 组件结构」必须用 `table.table` 语义 class 承载（转换器按表格输出，Word 自动保真），**禁止自由 div / `.arch-*` 自定义类**（转 Word 被兜底拍平，丢失层级与字体层次；2026-11-06 分布式系统架构评审报告事故）。写法铁律：`<table class="table arch-table">` + `<colgroup>`（层名列 12~18%，组件列余下）+ `<tbody>`（**禁止 thead / th / data-caption**，避免被当数据表加表头样式与跨页表头重复）；每层一行 `<td class="arch-layer"><strong>层名</strong></td>` + `<td class="arch-cells">…</td>`；三级字体差异靠 `<strong>`（层名/组件名加粗）与普通文本/`<em>`（规格后缀 `×12`）紧凑拼接（`<strong>订单</strong><em>×24</em>`，防拆行）；组件间空格或顿号分隔；视觉类（`.arch-table` 等）只作叠加皮肤在 `<style>` 定义，不承载语义。

**首写检查清单（落笔前逐条对照，2026-11-05 低空白皮书事故固化）**：

| # | 检查项 | 铁律 |
|---|---|---|
| 1 | 图表类型声明 | `data-chart-type` 只用校验器认得的 `pie/donut/line/area/radar/scatter`；自定义造型按结构本质声明（定位矩阵/成熟度曲线＝散点结构 → `scatter`），不要自造类型名（会被"尚未实现"卡住不算通过） |
| 2 | `.chart-labels` 配对 | 折线/散点 SVG 外必须同步写 `.chart-labels`（可 clip 隐藏），span 数 = 数据点/散点数 |
| 3 | 封面变体类名 | 专属样式只挂变体类（`.title-split`）；**禁止** `.title.title-split` 复合选择器（基础 `.title` 被尾页复用，flex/非空伪元素会污染尾页） |
| 4 | cite ↔ source 配对 | 每个 `<a class="cite" href="#source-N">` 必须有 `<li id="source-N">`，且每个来源至少被引用一次（verify_consistency 兜底） |
| 5 | 封面数据栏 | `.title-meta` 各列 `flex:1 1 0; min-width:0` 撑满、`.value` 单行 nowrap，防三栏压窄 |
| 6 | SVG 内文字间距 | 环形图中心多行文字 y 间距 ≥26px（主字号 25px 时），防 4px 级交叠 |
| 7 | 数字先核算再落笔 | 同一数字在指标卡/正文/图表/表格必须一致；派生数（增量/复合增速）写前用一行 Python 算，禁止心算 |
| 8 | 目录锚点 | `href="#sX"` 与章节 `id="sX"` 一一对应（verify_consistency 兜底） |
| 9 | 双轴组合图标签 | 柱值标签置柱内顶部、线值标签置点上方，两排间距 ≥15px 防交叠 |
| 10 | 坐标零手抄 | 一切图表坐标走 `calc_chart.py --out` 注入或 `.temp` 脚本按锚点契约写盘，禁止读脚本输出后手抄进 HTML |
| 11 | 高度单位 | 封面/尾页/区块/卡片高度用固定 px 或 auto，**禁止 vh**（`min-height:XXvh` 随窗口/缩放变化，页面高度不稳定；封面推荐 420px） |

**CSS 写法约束（Word 分档策略）**：

| 等级 | CSS 特性 | HTML 生成 | 转 Word |
|---|---|---|---|
| 自由使用 | 内联 style、margin/padding/font/color/border、width/height 百分比 | 允许 | 保留结构性属性 |
| 允许（装饰降级） | background、border-radius、box-shadow | 允许 | 纯色保留 shading；渐变降级为纯色（取主色端）；圆角/阴影丢 |
| 允许（降级标注） | Flexbox、Grid | 允许（必须带 data-* 标注） | 按 data-* 重建表格 |
| 允许（丢失标注） | position、float、transform | 允许 | 丢失，列影响清单 |
| 允许（特殊处理） | `<style>`、CSS var/calc/clamp | 允许 | 脚本预解析 |
| 禁止 | 外部 CSS/字体/JS、`overflow-x:auto/scroll`、hover/transition/animation、CSS mask 图标 | 禁止 | — |

**Flexbox/Grid 约定**：用 Flexbox/Grid 布局时必须带 `data-*` 标注布局意图（`data-layout="row"`、`data-cols="3"`），转换脚本读 data- 而非 CSS 计算布局。

**排版与截断预防（强制）**：生成时必须预判转 Word 后的排版，避免截断和溢出。

| 约束项 | 上限 | 原因 |
|---|---|---|
| 表格列数 | ≤ 8 列，超过拆分多张或合并维度 | Word 页面宽固定，列太多每列过窄疯狂换行 |
| 表格行数 | ≤ 30 行，超过拆小表 | 长表跨页处理不一致 |
| 单元格文本 | ≤ 50 字/格，超长拆为正文+摘要表 | 单元格不支持自动换页，超长撑高或截断 |
| colgroup | ≤8 列必须写 `<colgroup>` 指定列宽 | 不写则 Word 按内容分配易某列挤死 |
| 卡片内容 | ≤ 半页（约 15 行正文），超长拆多卡 | Word 卡片成表格单元格不支持跨页 |
| callout 提示框 | ≤ 5 行内容 | 过长改正文段落 |
| 时间线节点 | ≤ 8 节点/段，超过拆分 | 时间线转两列表格，节点过多跨页断裂 |

**表格跨页写法（强制）**：整表 `break-inside: avoid` 仅限数据行 ≤14（`sem_common.LONG_TABLE_MIN_ROWS`−1，阈值 15=半页经验线，与转换链路共源）；≥15 行长表必须 `table{break-inside:auto}` + `tr{break-inside:avoid}` + 跨页表头自动重复（Word tblHeader）。误加整表 avoid 会整块推页、前页留白近半（2026-10-28 事故：第 2 页 53.3%），post_gen_check 第 14 项 FAIL 拦截。自定义内容容器（≤半页）可写 `break-inside: avoid !important`。Word 侧由 convert 入口自动补跑 `postprocess_docx.py --table-header`（行级 cantSplit + 表头跨页重复）双保险。

**版式节奏（强制，防整篇单调）**：同一篇文档内，各区块按内容性质用不同呈现方式——正文段落、标题层级、表格、时间线、图表、呼出提示框、分栏等交替使用，避免全篇同一种版式平铺到底。张弛有度、以可读性为先；不得为求变化而违反其它防事故/保真规则。

**阅读型文档高度禁用 vh（强制）**：封面/尾页/区块/卡片高度一律用**固定 px 或 auto**，禁止 `min-height:XXvh`/`height:XXvh`——vh 随浏览器窗口与缩放变化，页面高度不稳定。封面/尾页推荐固定 420px。

**换位思考原则**：生成每个区块时，预想它转 Word 后是什么样（卡片→表格、时间线→两列表格）、会不会被跨页截断，在生成阶段就控制内容量。

**页数预算（仅用户指定页数时启用）**：页数不靠写前估算，靠**转换后实测自校准**——任何固定"字/页"系数在表格/图表/卡片占比不同时都会失准，禁止写死配额。

**页数容差（2026-11-10 用户拍板）**：用户指定页数时，接受带 = 目标 ±2 页（区间请求取中值 ±2），带内视为满足要求、直接交付，**禁止为凑页数主动改 HTML 重转**（积分与时长优先）；N+ 形式请求（至少 N 页）不放松下限，闸门仍 ±1；用户明确要求“必须正好 N 页”时按 --pages-tolerance 0 精确匹配（check_word / check_pdf / convert 闸门三处同参数）。估页、转后闸门、终审三处口径一致，均为 ±2。

| 步骤 | 说明 |
|---|---|
| 写前 | 按目标页数粗略分配内容量（一页正文约 600~750 字仅作体感参考，不作硬配额），初稿一次写够 |
| 类型参考（实测） | 表格/卡片/指标卡密集的商务方案与报告书（3~6 张表、2~3 组卡片、1 组指标、时间线）：正文约 **560 字/页**；纯文字文档约 650~750 字/页。2026-11-09《智能客服平台建设方案书》实测：全文 5272 字（含封面/目录/11 结构块）→ 转换前 9 页、加目录分节后 10 页。按类型参考一次写足，减少“不足→补→重转”循环（参考值，不作硬配额） |
| 转换后立即查页数 | 转 Word 后**先跑** `check_word.py <docx> --expected-pages N`（仅页数单项，轻量），**不要先做后处理** |
| 一次补足 | ±2 页内 → 直接后处理，禁止再碰 HTML；≥3 页 → 按缺口字数 ≈ 缺口页数 × (当前字数÷当前页数) 用实测密度一次性增补略超目标，重转再查，禁止挤牙膏多轮小幅增补 |
| 后处理只跑一次 | 页数收敛后才跑 postprocess_docx.py（含 COM 约 1 分钟，链路最贵固定开销，放页数循环之外） |

**章节分页控制（生成端）**：默认章节顺延不分页。Word 由转换器把 `break-before:page` 转分页符。

| 需求 | 生成端做法 | 使用条件（全部满足才用） |
|---|---|---|
| 章节新起页 | 在新页 `h1.heading` 前紧邻加 `<div style="break-before:page;"></div>`（空 div） | ① 有 3+ 个一级章节；② **用户本次会话明确要求"章节新起页"**（记忆偏好只能待确认，不得直接执行）；③ 每章预估内容量 ≥0.8 页 |
| 章节顺延不分页 | 不加任何分页标记 | **默认行为** |

禁止在转换层全局加 `h1.heading{break-before:page}`——短章节多的文档产生大量留白（12 章报告可多出 4~6 页空白）。

**写后自检（强制）**：write 写入 HTML 后检查 filePath 文件名是否为中文；若为拼音/英文，立即用中文名重新写入并删除错误文件。

**HTML 修订纪律（仅编辑已生成文件时）**：① multiedit 锚点避开中文弯引号、编辑项参数必写 `oldString`/`newString`、大文件(>20KB)优先顺序 edit、报错先 grep 定位再只补未生效项；② 任何 write/edit 覆盖后必须重读确认内容完整再继续；③ 中文 HTML 批量改写禁用 PowerShell 管道。完整细则见 `scripts/scripts-guide.md`「HTML 修订编辑规则」。

**生成后强制脚本校验（强制，三查齐发）**：

生成完成后**必须一次跑齐三查**：`python scripts/post_gen_check.py {html文件}`（几何+结构，检查项判定逻辑见其文件头注释）、`python scripts/chart_validator.py`（含 SVG 图表时）、`python scripts/verify_consistency.py {html文件}`（cite↔source 配对、内部锚点配对、指标数字一致性、SVG 文字重叠）。全部问题**合并同一张清单批量修复**，三查全部通过方可进入 Phase 3。

**修复轮次纪律（强制，≤3 轮硬止损，2026-11-05 低空白皮书 30 分钟事故固化）**：

- **轮次定义**：1 轮 = 1 次完整校验（三查齐发）+ 1 次批量修复提交；常态 1 轮收敛，上限 2 轮修复
- **标准流**：首发 → 三查齐发 → **修复轮 1**（全部已知问题一次 `multiedit` 批量清零，禁止逐项串行小往返）→ 复验 → 仍有残留 → **修复轮 2** → 终验
- **止损线**：第 2 轮复验仍 FAIL → **禁止零碎补丁**，对问题区块**整段重写**一次到位；重写后必须复验，≤3 轮硬封顶
- **超限交付**：触到 3 轮仍不清零 → 停下交付当前最优版并列出残留项，禁止无限小补丁循环
- **轮次源头减一**：落笔前先过本文件「首写检查清单」逐条对照，已知坑消灭在写前

### Phase 3：转换 → 后处理 → 审计 → 交付（固定链，自动执行）

**首次使用本技能执行转换前，必须通读 `references/conversion-guide.md`**（后处理参数表、三连跑细则、降级通知、排错）。执行桩：

1. **转换**（Windows 用 win 入口，macOS/Linux/Git Bash 用 unix 入口，链路与退出码一致；用户指定页数时先过「页数预算与估页门槛」的转前估页，达标才转）：
   ```powershell
   powershell -File "<本技能目录>\scripts\win\convert.ps1" -Format docx -InputFile ".temp\{主题}.html" -OutputFile "{主题}.docx" -Yes [-ExpectedPages "10-12" -TocPlanned]
   ```
   ```bash
   # Unix 入口参数映射：-Yes→--yes -DriftYes→--drift-yes -ExpectedPages→--expected-pages -TocPlanned→--toc-planned
   bash <本技能目录>/scripts/unix/convert.sh --input ".temp/{主题}.html" --output "{主题}.docx" --yes [--expected-pages "10-12" --toc-planned]
   ```
   - 转换**不经降级事前确认**（HTML 已 Word-safe，已知降级属预期）；`-DriftYes` 仅在按「产物漂移拦截」处置后允许传
   - 用户指定页数时带 `-ExpectedPages "目标"`（将启用 --toc 时加 `-TocPlanned`，闸门按“原始页数=最终−目录页”校验）：转后自动验页数（接受带 ±2，N+ 形式请求为 ±1 不放松下限），**exit 4 = 距目标超接受带**，回 HTML 按保底公式一次性补足→估页达标→再重转，禁止继续后处理
   - convert 入口内自动完成：影响分析（降级清单）→ 备份（convert-backup/ 留 3 份）→ 验章（[DRIFT] → exit 3 中止）→ html2docx 转换 → **自动补跑表格防护**（postprocess_docx.py --table-header）
   - **转换日志出现 `[ERROR]` 必须逐项核对内容存活**，确认零丢失才可继续（处置细则见 conversion-guide §5）
2. **后处理（单次全参数，禁止二次补跑）**：
   ```powershell
   $env:PYTHONUTF8="1"; python scripts/postprocess_docx.py {docx} [参数]
   ```
   - 常规"封面+自动目录+正文页码+表格"企业报告默认全套：`--toc --page-number --cover-no-header --table-header --cover-color-from .temp/{主题}.html --update-com`
   - 无目录不传 `--toc`，但用户要求"封面不计页码/正文页码从1起"时**仍传** `--cover-no-header`（postprocess 按文档最后一节定位正文节，两节/三节均覆盖，2026-11-10 修复）；封面已深色时 `--cover-color-from` 幂等跳过；全部参数表见 conversion-guide §6
   - **禁止漏参数后补跑第二次**（2026-11-04 事故固化：每轮补跑多花 Word COM 启动约 1 分钟 + 审计复检往返）
3. **字体规格化（仅用户指定字体/字号时）**：用户明确指定可解析的字体/字号才触发（模糊描述不触发不猜），在后处理之后、验收之前运行 `python scripts/apply_typography.py <docx> [--font "字体名"] [--module "模块[:字体][:字号]" ...]`；等值替换、缺字体声明式降级等细则见 conversion-guide §6；规格化后必须 `check_word.py --expected-pages` 复查页数
4. **三连跑版式审计（强制，交付前一次跑完，2026-11-03 运维报告事故固化）**：
   1. 静态扫描（秒级）：`python scripts/check_word.py {docx}`（**凡配置了页码的文档必带 `--require-page-number` 验**——用户既定格式"正文页码从1起"；明确无页码需求的文档不传；按需再加 `--expected-pages N`/`--pages-tolerance N`/`--require-header`/`--require-toc`/`--has-cover`/`--has-tables`）+ 转换时已输出的窄列 WARN / cantSplit 汇总
   2. 渲染测量（约 15~25 秒）：`python scripts/check_word.py {docx} --render-pdf .temp`（**禁止裸调 soffice**，内置自动探测）；产物 PDF 仅供测量，量完可删，不是交付物
   3. 留白验收：`python scripts/check_pdf.py <测量pdf> --max-tail-blank 40`——空白页/近空白残页 FAIL 必须修；含真实内容自然收尾的留白视为正常分页；WARN（留白 40%~60%）放行前必须读该页文字块分布实证断点（典型根因是长表/图卡被整块 avoid 推页），不得只凭百分比
   - 三步问题**合并一份清单、一次改 HTML、一次重转**，重转 ≤2 次，禁止逐轮往返
5. **交付**：只交付 `{主题}.docx`；交付说明包含降级清单（据 impact_analyzer 输出生成"HTML 效果 → Word 映射 → 涉及位置"对照表，conversion-guide §3）与审计结论。HTML 源留在 `.temp/`（后续回改的基准，**不得删除**）

**交付止损线（强制）**：全链路（从首次 convert 起算）**超 15 分钟**或**重转满 3 轮**仍不达标 → 停止返工，交付当前最优版本，并在交付说明中逐项列出残留问题与影响面。禁止"再修一轮就好"无限续时。

**产物漂移拦截（强制）**：docx 验章值为 `html-generator`（与分叉源同源，stamp_check.py 验此值）。convert 退出码 3 或输出含 `[DRIFT]` 时**禁止原样重试**，处置：
   1. **对拍消误报（先做）**：提取现 docx 全文与当前 HTML 转出的临时件（`.temp/`）文本对拍——**零差异 = 纯保存痕迹**，视为干净重转（传 `-Yes -DriftYes`），交付时提一句即可；有差异才下一步
   2. **用户三选一（question）**：A 回填（推荐）把人工改动回填 HTML 再重转（`-Yes -DriftYes`）；B 就地改——不推荐，就地改出的内容会在下次重转时被 HTML 静默覆盖（须声明）；C 放弃手改确认后重转（`-Yes -DriftYes`）
   3. `-DriftYes` 唯一合法来源是用户明确处置决定（或对拍零差异）；无确认禁止传；日志含 `[DRIFT]` 且已完成转换时交付须披露"已覆盖人工修改版本，备份在 convert-backup/"

### 时间预算（设计目标，用户关注耗时时不牺牲质量凑数）

| 环节 | 预估 | 说明 |
|---|---|---|
| 规范加载（A/B 批读） | 0.3~0.7 min | 并行读取（速查卡已并入 SKILL.md，A 类 2 项；design-system 按节读） |
| 生成 HTML | 2.5~4 min | 无装饰/动效/交互 CSS，输出减约 25% |
| 三查齐发 | 0.5~1 min | 并行脚本校验（Playwright 几何测量为大头） |
| 估页门槛 | ~15s | estimate_pages 块高装箱（转前）+ convert 页数闸门（转后，含闸门数页 20~30s） |
| 转换 + 后处理 | 1.5~2.5 min | 图表光栅化 + Word COM 约 1 min 物理开销（质量保障，不砍） |
| 三连跑审计 | ~1 min | soffice 渲染 20s + 校验 |
| **合计** | **6.5~9.5 min** | 常规 6~12 页报告（页数收敛于转前，无校准循环；2026-11-10 瘦身后预算）；20+ 页/图表密集文档按量如实报耗时 |

---

## HTML 回改工作流（指针）

编辑本链路产出的 docx 一律走 docx 技能 SKILL.md 的「HTML 回改工作流」（含来源判定、漂移检测、SIM 阈值与 A/B 处置细则），本节不重复维护。

---

## 目录锚点规则（仅用户要求目录时，生成端动作）

用户要求"自动目录"或"目录与正文分节"时，HTML **首版**就必须带目录块（置于封面之后），否则 `--toc` 缺锚点会插入跳过、整链返工。两个锚点：① 文本精确为"目录"的标题段（用普通段落 `<p class="toc-title">目录</p>`，**禁止**加 heading class）；② 含"自动生成目录"文字的占位段。用户未要求目录时不放目录块、不传 `--toc`。
③ 分节定位机制（2026-11-10 固化）：目录与正文分节按 **Heading 1 段落样式**自动定位正文第一章，与标题编号体例无关（「一、」「第一章」「01」眉题均可）；前提是章节标题必须带 `heading` 语义 class——转换器把 `h1.heading` 稳定映射为 Heading 1 样式（这也是目录域的取条源头），未带 class 的标题既进不了目录也影响分节定位。

---

## 文档模式（6 种）

| 模式 | 适用场景 | 骨架文件 |
|---|---|---|
| **mode-doc** | 技术方案、调研报告、通用文档 | `references/skeletons/mode-doc.html` |
| **mode-compare** | 方案对比、产品选型 | `references/skeletons/mode-compare.html` |
| **mode-status** | 项目周报、进度汇报、事故报告 | `references/skeletons/mode-status.html` |
| **mode-explainer** | 教程、使用指南、概念讲解 | `references/skeletons/mode-explainer.html` |
| **mode-dashboard** | 数据概览、经营简报 | `references/skeletons/mode-dashboard.html` |
| **mode-auto** | 自定义 / 自由发挥（无匹配时） | `references/skeletons/mode-auto.html` |

**模式选择规则（LLM 自动判断，用户可显式覆盖）**：含"对比/选型"→mode-compare；含"周报/进度/状态"→mode-status；含"教程/指南/讲解"→mode-explainer；含"数据/指标/简报"且多数字→mode-dashboard；无法判断→mode-doc（最通用）。Word 是线性排版文档，无"整屏翻页演示"模式。

---

## 轻量语义标记（12 种块级 + 2 种辅助）

生成端唯一硬性要求：**关键结构加上语义 class**，让转换器知道"这是什么"。视觉样式完全自由。

| 语义 class | 含义 | 关键写法 |
|---|---|---|
| `title` | 封面/大标题区 | `<section class="title">` 含 `<h1>`+`<p>` |
| `heading` | 章节标题 | `<h2 class="heading">`，可带 `data-level` |
| `paragraph` | 正文段落 | `<p class="paragraph">` |
| `card` | 卡片/独立区块 | `<div class="card">`，网格容器带 `data-cols` |
| `table` | 数据表格 | `<table class="table">` 必带 `data-caption` |
| `timeline` | 时间线/里程碑 | `<ol class="timeline">`；**li 描述必须用 `<p>` 包裹**（规则 20） |
| `stat` | 数字指标卡 | `<div class="stat">` 含大数字 `.num` |
| `code` | 代码块 | `<pre class="code"><code>…</code></pre>` **必须嵌套 code**（规则 20） |
| `callout` | 提示/引用 | `<aside class="callout" data-variant="tip/warning/quote">` |
| `image` | 图片 | `<figure class="image">` 带 `data-float`/`data-caption` |
| `list` | 列表 | `<ul class="list">` |
| `end_page` | 尾页/结语 | `<section class="title end_page">` |

**辅助类**：`cite`（正文上标引用 `<a class="cite" href="#source-N">[N]</a>`）+ `source-list`（文末来源列表 `<ol class="list">` 内 `<li id="source-N">`），配对使用（规则 11）。

**可选 `data-*` 属性**：`data-level`(1/2/3)、`data-variant`(tip/warning/quote)、`data-cols`(2/3/4)、`data-lang`、`data-caption`、`data-float`(left/right/center/full/wrap)。

**使用原则**：只需在关键结构最外层加一个语义 class；同一 class 可有完全不同的视觉呈现；未加语义 class 的元素转换器兜底处理为普通段落。完整定义、装饰类边界与未覆盖结构识别见 `references/semantic-classes.md`（兜底回退）。

## 注册类名速查（封面/尾页/图表区优先用注册名）

这些区域转换器有排版位置预期，自定义类名可能跑位；正文结构自由命名不受限。

| 意图 | 注册类名 | 说明 |
|---|---|---|
| 封面眉题 | `.eyebrow` | 标题上方小胶囊 |
| 封面徽章带 | `.badge-row` > `.status-pill` | 按 DOM 与 h1 相对顺序定位 |
| 封面数据指标行 | `.title-meta` > `.meta-item`（内含 `.value`+`.label`） | 嵌套多列表格 |
| 封面大年份 | `.hero-year` | 标题后装饰线前 |
| 尾页 CTA 按钮 | `.cta-btn` | accent 底色胶囊 |
| 章节眉题/编号 | `.sec-tag` | 吸附标题成组（仅其后紧邻 heading 时生效） |
| 数据条形图 | `.chart-row` > `.bar`（配 `.val`/`.chart-labels`/`.stat-inline` > `.item` > `.v`/`.l`） | 条形数=标签数=数据项数（规则 10） |
| 时间线时间/标签 | `.tl-time`/`.tl-tag`/`.time`/`.date`/`.tl-year` | 精确拆入时间列 |

**封面数据栏预算（2026-11-02 固化）**：`.title-meta` 三列等宽（容器 `width:100%`、列 `flex:1 1 0; min-width:0`），`.value` 必须单行（`white-space:nowrap`）。703px 打印宽度下三列各约 190px：**数值字符数 × 字号 × 0.55 ≤ 列宽**（17px 约 20 字符、21px 约 16 字符），超限降为 `.value.sm`（15px）或把长句移到 `.label`。

**开放命名空间**（带前缀即合法，自创不须登记）：`.steps`/`.rail`（步骤条/侧栏）、`.cycle`（步骤周期标签）、`.badge`/`.tag`（胶囊）、`.bento`（网格，必带 data-cols）、`.title-split`/`.title-angle`/`.title-media`（封面变体）。**禁止生成** `.icon-*`/`.art-*`/`.deco-*`/`.textured`/`.grain`（图标/插画/换行符/纹理/噪点类，转 Word 全部丢失，见 Word-safe 禁用清单）。

**布局容器契约**：卡片网格/多列容器必带 `data-cols`（列数）+ `data-layout="row"`；跨列卡带 `data-colspan`（与 CSS `grid-column: span N` 一致）；装饰节点带 `data-decor="true"`；图片带 `data-float`/`data-caption`。一个卡片网格容器可承载多行卡片——每行卡片数=data-cols，超出自动换行成多行。完整注册表（chart-card / trend-card / funnel 等）与降级路径见 `references/class-registry.md`（B 类触发读）。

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

**完整色值读取 `references/palettes.json`（整份读入、按 `id` 取选定调色板，见读取清单 A 类）**，每套 24 个语义色位（16 自有 + 8 共享），生成时用所选调色板精确色值。

---

## 封面变体（4 种，模型按场景自选）

居中（正式/克制）、左对齐（技术/数据）、对角分割（营销/活力）、图文分栏（教程/指南需真实配图）。选择参考表、安全规则与完整 CSS 片段见 `references/design-system.md`「封面变体与安全规则」；正式文体（合同/公证/学术）封面一律居中。

**封面装饰大数字默认不加（强制）**：封面装饰伪元素大字年份、数据水印**禁止生成端主动添加**（仅用户明确要求时才可加）。若加了，必须遵守规则 21「伪元素装饰文字定位安全」（禁止负偏移、整体落容器内），并由 post_gen_check.py 第 10 项验证。

---

## HTML 结构规范

骨架文件（`references/skeletons/mode-{模式}.html`）即结构模板：整份照抄其 `<head>`（含全局 `<style>` + 响应式 + 打印优化）与结构骨架；`<body>` 上的 `class="mode-{模式}"` 与 `data-palette="{调色板ID}"` 是转换脚本识别模式与调色板的唯一依据，必须保留。字号层级（H1 28px / H2 22px / H3 18px / 正文 15px / 注释 12px）、间距栅格（8px 基数）、版心宽度（820px）等视觉基准详见 `references/design-system.md`。

---

## 图片策略

**配图由模型按内容自主决策**（判定清单见 `references/aesthetics-guide.md` §1）：是否配、配几张（未指定时尽量 ≤5）、配多大、放哪里。AI 配图写实质感、色相贴近调色板；纯数据统计/学术/合同类不硬配真实图（最多封面 1 张点缀）；找不到贴题画面不硬配。图片一律 base64 内嵌（本地图/AI 图/URL 图均转 base64，规则 5），压缩至 200KB 以下（规则 6），布局用 `data-float` 标注、转 Word 映射为表格定位（规则 7）；SVG 仅限数据图表（规则 15~17 校验链）；ImageGen 失败降级 CSS 渐变不硬配。

---

## 文件输出

| 产出 | 命名规则 | 保存位置 |
|---|---|---|
| **Word（唯一交付物）** | `{主题}.docx`（中文；同名冲突按规则 8 加 `-新` 后缀不覆盖） | 用户工作目录 |
| HTML 源 | `.temp/{主题}.html`（与 docx 同名，含 `-新` 后缀） | `.temp/`（中间产物兼回改基准） |
| convert-backup/ | convert 入口覆盖前的自动备份，每文件留 3 份 | 输出目录子目录 |
| 渲染测量 PDF | 审计中间件，量完可删 | `.temp/` |

---

## 词汇转换速查（分页规则）

| 格式 | 分页规则 |
|---|---|
| Word | title → 封面独占一页；end_page 自适应接续（**不强制分页**）；heading 不强制分页；`break-before:page` 元素 → 分页符；其余顺延 |

---

## 与 html-generator 的同源关系（维护说明）

- docx-generator 于 2026-11-09 从 TeleAgent 内置技能 html-generator 分叉；`scripts/` 下 19 个转换/校验/后处理脚本中 **17 个与上游零字节改动**，`check_word.py` 与 `check_pdf.py` 带页数容差补丁（见下条；docx 产物盖章值保持 `html-generator`，conda 环境复用上游的 `html-convert`，不重复安装 Playwright Chromium）
- **上游修 bug 时同步法**：从 html-generator 技能目录重拷下列脚本即可——`html2docx.py` / `html2docx_core.py` / `html2docx_enhanced.py` / `html2docx_scene.py` / `html2docx_advanced.py` / `sem_common.py` / `docx_utils.py` / `postprocess_docx.py` / `check_word.py` / `check_pdf.py`（此二者有页数容差自有补丁，重拷后必须重打，见下条） / `stamp_check.py` / `impact_analyzer.py` / `post_gen_check.py` / `verify_consistency.py` / `apply_typography.py` / `calc_chart.py` / `chart_validator.py`
- **docx-generator 自有改动（勿被上游覆盖；现随本文档并入 docx 技能）**：本文档全文、`references/`（Word-only 精简版，含估页校准 `estimate_calibration.json`）、6 个骨架的交互死代码清洗、`scripts/win/convert.ps1`（docx 专用，含页数闸门）、`scripts/unix/convert.sh`（Unix 入口，2026-11-10 恢复，链路与退出码对齐 win 版）、`scripts/scripts-guide.md`、`scripts/requirements.txt` 注释、`scripts/estimate_pages.py`（自有估页器）、`scripts/check_word.py` 与 `scripts/check_pdf.py`（页数容差补丁，2026-11-10：判定默认 ±1→±2 + 新增 `--pages-tolerance` 参数，涉及 check_page_count/check_pdf 判定边界、argparse、文案；从上游重拷这两个文件后需重打此补丁）、`scripts/check_facts.py`（2026-11-10 新增内容抽查脚本，docx 独有，上游无此文件）；`scripts/postprocess_docx.py` 有页码/页眉补丁（2026-11-10：正文节改取 `sections[-1]`、防御阈值 <3→<2，覆盖两节/三节结构；从上游重拷后必须重打此补丁）
- **2026-11-10 瘦身**：quick-ref.md 并入 SKILL.md 后删除（生成规则 1~29、语义类写法表、注册类名速查、首写检查清单均内置于 SKILL.md）；conversion-guide §2/§8/§12 压缩为指针；design-system 改按节读；class-registry 触发收窄。calc_chart.py / sem_common.py 注释中残留的 quick-ref 字样属同源脚本注释不改，无害。

