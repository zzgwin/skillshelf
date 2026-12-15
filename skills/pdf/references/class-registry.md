# 类名注册表 class-registry

> **定位**：把散落在各 reference 文档与脚本源码里的"可识别类名"汇成一张按意图反查的表。
> 生成 HTML 时"我要放什么 → 用哪个类名"来这里查，**封面/尾页/图表区优先用注册名**（这些区域校验链与打印规则有排版位置预期，自定义类名校验会 WARN 且排版不受防护）；正文结构自由命名不受限。
> **变更原则**：校验链/打印规则每新增一个识别类名，本表同步登记一行；每发现一个反复出现的新意图（如章节眉题），登记一行。本表是高频意图的沉淀池，不求一次性穷举。

## 表 1 · 封面 / 尾页 / 图表区专用（注册名＝校验链认可名 + 结构约定）

| 我要放什么 | 注册类名 | 作用与约定 |
|---|---|---|
| 封面眉题（小胶囊标语） | `.eyebrow`（封面内 `.tag` 也认） | 结构约定：标题上方小胶囊；校验链认可 |
| 封面徽章 / 标签带 | `.badge-row` > `.status-pill` | 结构约定：徽章带与 h1 的 DOM 相对顺序决定显示位置（h1 前＝标题上方）；post_gen_check 第 15 项按容器测量 |
| 封面数据指标行 | `.title-meta` > `.meta-item`（内含 `.value` + `.label`） | 结构约定：等宽三列数据行；post_gen_check 第 15 项检查折行/压窄/溢出 |
| 封面大号年份 | `.hero-year` | 结构约定：标题后、装饰线前的装饰大数字（须 data-decor） |
| 封面机密标记 | `.confidential-watermark` | 结构约定：封面左上角 |
| 尾页 CTA 按钮 | `.cta-btn` | 结构约定：accent 底色胶囊按钮 |
| 章节眉题 / 编号标签（如"01 · 公司介绍"） | `.sec-tag` | 结构约定：紧贴其后 heading 成组（不紧邻 heading 时无意义，2026-10-21 注册）；校验链认可 |
| 数据条形图 | `.chart-row` > `.bar`（配 `.val` / `.chart-labels` / `.stat-inline` > `.item` > `.v`/`.l`） | 打印规则：`.chart-row` 级 break-inside:avoid（图表不可跨页腰斩）；定义见 design-system.md「图表组件规范」 |
| 迷你图表卡片 | `.chart-card` | 打印规则：含图表/卡片容器统一防护 |
| 趋势/迷你图表卡（骨架件） | `.trend-card` / `.sparkline-card` / `.bar-chart-card` / `.bar-chart-container` / `.mini-chart` | 历史注册名（原 Word 链路截图通道；PDF 原生渲染，保留命名以保证互操作与校验链认可，2026-10-27 登记） |
| 漏斗图组件 | `.funnel-wrap` > `.funnel-stage` / `.funnel-connector` | 图表组件约定 |
| 时间线时间/标签 | `.tl-time` / `.tl-tag` / `.time` / `.date` / `.tl-year` | 结构约定的时间标记类，校验链认可 |

## 表 2 · 正文结构（标准语义类，定义见 semantic-classes.md）

`title` / `heading` / `paragraph` / `list` / `table` / `card` / `stat` / `timeline` / `callout` / `image` / `code` / `end_page` + 辅助类 `cite` / `source-list` / `src-id` + 线性条目类 `entry-list` / `entry` / `entry-head`

**布局容器契约**：卡片网格/多列容器必带 `data-cols`（列数）、`data-layout`（"row"）；跨列卡片带 `data-colspan`；装饰节点带 `data-decor="true"`；图片带 `data-float` / `data-caption`。**容器类名自由**，契约由 data 属性承载。

**线性条目契约（2026-11-11 固化）**：新闻条目、条款、FAQ、操作步骤等**单列线性内容用 `.entry-list` > `.entry`，每条内部用 `.entry-head`（编号 + 标题 + 首句要点）**。转换器注入：`.entry` / `.entry-list > li` 允许 `break-inside:auto`（可拆顺延跨页），`.entry-head` 为 `break-inside:avoid`（头部不可拆，保证翻页后可读）。**不要用 `.card` 承载线性列表**——`.card` 默认 `avoid`，一条约 250px 的卡在页底差几像素就整块推到下页，造成 25%~90% 前页留白（2026-11-11 行业周报实测 33% / 21% / 91%）；`.card` 只用于并排网格与短内容。`.entry` 不得用整块底色/圆角/阴影（跨页会露出半张卡），分组用左边框或上分隔线。post_gen_check 第 18 项对"网格外独立 `.card` ≥4 个"给 WARN。完整写法见 pdf-generator-spec.md「线性条目结构」节。

**卡片网格多行契约（2026-10-21 事故固化）**：一个卡片网格容器（`.card-grid` / `.compare-grid` / `.stat-grid`）**可以承载多行卡片**——每行卡片数 = `data-cols` 值，超过自动换行成多行。由骨架的 `flex-wrap: wrap` + `[data-cols="2/3/4"]` 列数基数保证（flex 换行判断只按 flex-basis，光加 wrap 不会换行，必须按列数设卡基数）。已发生事故：2026-10-21《微服务平台技术总结》——6 张组件卡放同一个 `data-cols=3` 容器且骨架无换行防御，卡片全部挤压单行、右缘溢出容器；post_gen_check.py 已新增第 8 项「卡片网格溢出」自动拦截。

## 表 3 · 开放命名空间（带前缀即合法，自创无须逐个登记）

| 前缀/类名 | 用途与创作规则 |
|---|---|
| `.icon-*` | 矢量图标，创作基准见 icons-pack.md §4（viewBox 24 / 线宽 2 / 圆端点 / CSS mask 通道） |
| `.art-*` | CSS 装饰插画，见 decoration-pack.md §6 |
| `.deco-*` | 列表换行符符号，见 decoration-pack.md §5；**命名避开 `-arrow` 子串**（用 `deco-caret` 等，转 PDF 打印隐藏规则已豁免 `deco-` 前缀双保险，2026-10-26 事故固化） |
| `.steps` / `.rail` | 编号步骤条 / 侧边强调栏，见 decoration-pack.md §2；步骤周期标签用 `.cycle`（如"1~3 天"，与说明文本同层级呈现） |
| `.task-list` | 周报任务清单（li 内 status-pill + 文本），mode-status 骨架自带（2026-10-27 登记） |
| `.deep-dive` | details 深挖折叠块，mode-explainer 骨架自带；打印态自动展开（内容不丢） |
| `.compare-grid` / `.compare-card` | 对比卡片网格，mode-compare 骨架自带（推荐列高亮） |
| `.badge` / `.tag` | 胶囊标签（状态/徽章结构，校验链识别） |
| `.bento` / `.textured` / `.grain` | 网格布局 / 局部纹理 / 噪点 |
| `.title-split` / `.title-angle` / `.title-media` / `.ts-*` / `.tm-*` | 封面变体（装饰类叠加在语义类 `title` 上用） |

**附加视觉类规则**：自定义类名（如 `.p-card`、`.hero-body`）只能作为**附加类**叠加在注册类上（`class="card p-card"`）做 CSS 皮肤，不得作为内容元素的唯一类名承载结构。

## 表里没有时怎么办（降级路径）

1. **拆解到注册件**：绝大多数"新形态"是基础件组合——拆开看用什么语义类/装饰类承载（如"五步流程图" = `.timeline steps` 承载结构 + CSS 画视觉）；90% 的查表落空在这一步解决。
2. **标准标签 + 内联样式**：拆不出对应结构时用 `<p>` / `<h3>` / `<strong>` 等标准标签加内联样式表达——标准标签的排版行为最稳定，校验链全部认识，内容零丢失。
3. **坚持自定义类名（软性约束不禁止）**：可以写，但风险自负——正文区按普通块渲染（内容不丢，无专项防护）；封面/尾页区排版不可控（校验链不认，样式预期之外）。生成后 post_gen_check.py 第 7 项会给 WARN 提示，逐项确认（改注册名 / 明确接受）后交付。
4. **事后沉淀**：确认是反复出现的新意图 → 修复时顺势登记进表 1 并给校验链加认可（`.sec-tag` 即按此路径沉淀）。

> AI生成