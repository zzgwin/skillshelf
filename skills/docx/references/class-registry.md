# 类名注册表 class-registry

> **定位**：把散落在各 reference 文档与转换器源码里的"可识别类名"汇成一张按意图反查的表。
> 生成 HTML 时"我要放什么 → 用哪个类名"来这里查，**封面/尾页/图表区优先用注册名**（这些区域转换器有排版位置预期，自定义类名可能跑位）；正文结构自由命名不受限。
> **变更原则**：转换器每新增一个识别类名，本表同步登记一行；每发现一个反复出现的新意图（如章节眉题），登记一行。本表是高频意图的沉淀池，不求一次性穷举。

## 表 1 · 封面 / 尾页 / 图表区专用（类名影响 Word 排版位置）

| 我要放什么 | 注册类名 | 转 Word 行为 |
|---|---|---|
| 封面眉题（小胶囊标语） | `.eyebrow`（封面内 `.tag` 也认） | 标题上方居中输出 |
| 封面徽章 / 标签带 | `.badge-row` > `.status-pill` | **按 DOM 中与 h1 的相对顺序定位**（h1 前输出在标题上方，h1 后紧跟副标题；容器内无 status-pill 时兜底收集直接子 span，2026-10-21） |
| 封面数据指标行 | `.title-meta` > `.meta-item`（内含 `.value` + `.label`） | 嵌套多列表格 |
| 封面大号年份 | `.hero-year` | 标题后、装饰线前大号数字 |
| 封面机密标记 | `.confidential-watermark` | 封面左上角 |
| 尾页 CTA 按钮 | `.cta-btn` | accent 底色胶囊按钮 |
| 章节眉题 / 编号标签（如"01 · 公司介绍"） | `.sec-tag` | **吸附标题**：眉题段后 2pt + 标题段前 2pt，紧贴成组（2026-10-21 注册；仅其后紧邻 heading 时生效） |
| 数据条形图 | `.chart-row` > `.bar`（配 `.val` / `.chart-labels` / `.stat-inline` > `.item` > `.v`/`.l`） | 图表组件渲染，定义见 design-system.md「图表组件规范」 |
| 迷你图表卡片 | `.chart-card` | Playwright 截图插入 |
| 趋势/迷你图表卡（骨架件） | `.trend-card` / `.sparkline-card` / `.bar-chart-card` / `.bar-chart-container` / `.mini-chart` | Playwright 截图插入（同 `.chart-card` 通道，2026-10-27 登记） |
| 漏斗图组件 | `.funnel-wrap` > `.funnel-stage` / `.funnel-connector` | 图表组件渲染 |
| 时间线时间/标签 | `.tl-time` / `.tl-tag` / `.time` / `.date` / `.tl-year` | 精确拆入时间列/标签列 |

## 表 2 · 正文结构（标准语义类，定义见 semantic-classes.md）

`title` / `heading` / `paragraph` / `list` / `table` / `card` / `stat` / `timeline` / `callout` / `image` / `code` / `end_page` + 辅助类 `cite` / `source-list` / `src-id`

**布局容器契约**：卡片网格/多列容器必带 `data-cols`（列数）、`data-layout`（"row"）；跨列卡片带 `data-colspan`；装饰节点带 `data-decor="true"`；图片带 `data-float` / `data-caption`。**容器类名自由**，契约由 data 属性承载。

**卡片网格多行契约（2026-10-21 事故固化）**：一个卡片网格容器（`.card-grid` / `.compare-grid` / `.stat-grid`）**可以承载多行卡片**——每行卡片数 = `data-cols` 值，超过自动换行成多行。HTML 端由骨架的 `flex-wrap: wrap` + `[data-cols="2/3/4"]` 列数基数保证（flex 换行判断只按 flex-basis，光加 wrap 不会换行，必须按列数设卡基数）；Word 端由转换器按 data-cols 满列换行重建为多行表格，两端行为一致。已发生事故：2026-10-21《微服务平台技术总结》——6 张组件卡放同一个 `data-cols=3` 容器且骨架无换行防御，卡片全部挤压单行、右缘溢出容器；post_gen_check.py 已新增第 8 项「卡片网格溢出」自动拦截。

## 表 3 · 开放命名空间（带前缀即合法，自创无须逐个登记）

| 前缀/类名 | 用途与创作规则 |
|---|---|
| `.steps` / `.rail` | 编号步骤条 / 侧边强调栏，见 design-system.md「正文版式组件」；步骤周期标签用 `.cycle`（如"1~3 天"，流程步骤型时间线转 Word 列序为 [步骤名 \| 周期 \| 说明]） |
| `.task-list` | 周报任务清单（li 内 status-pill + 文本），mode-status 骨架自带（2026-10-27 登记） | 转 Word 按 ul 列表输出 |
| `.deep-dive` | details 深挖折叠块，mode-explainer 骨架自带 | 转 Word 按折叠组展开输出 |
| `.compare-grid` / `.compare-card` | 对比卡片网格，mode-compare 骨架自带 | 转 Word 为并排对比卡表格（推荐列高亮） |
| `.badge` / `.tag` | 胶囊标签（badge_group 兜底识别；转 Word 为底色胶囊文本） |
| `.bento` | 网格布局（必带 data-cols / data-colspan，转 Word 重建为合并表格） |
| `.title-split` / `.title-angle` / `.title-media` / `.ts-*` / `.tm-*` | 封面变体（装饰类叠加在语义类 `title` 上用） |

> CSS 图标（`.icon-*`）、插画（`.art-*`）、纹理（`.textured`/`.grain`）、换行符（`.deco-*`）类在 Word 中全部丢失，本技能不生成（详见 SKILL.md「Word-safe 禁用清单」）。

**附加视觉类规则**：自定义类名（如 `.p-card`、`.hero-body`）只能作为**附加类**叠加在注册类上（`class="card p-card"`）做 CSS 皮肤，不得作为内容元素的唯一类名承载结构。

## 表里没有时怎么办（降级路径）

1. **拆解到注册件**：绝大多数"新形态"是基础件组合——拆开看用什么语义类/装饰类承载（如"五步流程图" = `.timeline steps` 承载结构 + CSS 画视觉）；90% 的查表落空在这一步解决。
2. **标准标签 + 内联样式**：拆不出对应结构时用 `<p>` / `<h3>` / `<strong>` 等标准标签加内联样式表达——转换器永远认识标准标签，内容零丢失，视觉丢失属预期降级。
3. **坚持自定义类名（软性约束不禁止）**：可以写，但转换器会按未知结构兜底——正文区拍平为普通段落（内容不丢）；封面/尾页区可能跑位。生成后 post_gen_check.py 第 7 项会给 WARN 提示，逐项确认（改注册名 / 明确接受降级）后交付。注意：自定义类不得使用图标（icon-）、插画（art-）通道——本技能不生成这类装饰（见 SKILL.md「Word-safe 禁用清单」）。
4. **事后沉淀**：确认是反复出现的新意图 → 修复时顺势登记进表 1 并给转换器加识别（`.sec-tag` 即按此路径沉淀）。

