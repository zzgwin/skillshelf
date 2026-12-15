# 语义 class 完整定义（生成时读 pdf-generator-spec.md「轻量语义标记」浓缩版，本文件作兜底回退）

本文档定义 **12 种块级语义 class + 2 种辅助 class** 的完整语义。生成 HTML 时，**只需在关键结构最外层元素加上语义 class**，视觉样式完全自由。

**为什么需要**：脚本校验链（post_gen_check / chart_validator / verify_consistency）无法"看懂"视觉样式，靠语义 class 判断"这块内容是什么"；html2pdf 的打印分页防护（break-inside avoid/auto）也只认通用类名。加 → 校验链精确检查、打印防护命中；不加 → 按普通块渲染（内容不丢，但无专项防护与检查）。

## 使用原则

1. 只在关键结构**最外层元素**加一个语义 class
2. 同一语义 class 可有完全不同的视觉呈现
3. 未加语义 class 的元素，按普通块渲染（内容不丢，无专项防护）
4. 可选 `data-*` 属性提供附加语义（heading 层级、callout 变体、布局列数等）

## 12 种块级语义 class（本技能校验链与 pdf-generator-spec.md 清单的完整版）

| class | 含义 | 典型元素 | 可选 data-* |
|---|---|---|---|
| `title` | 封面/大标题区 | `<section class="title">`（含 `<h1>`+`<p>`） | 无 |
| `heading` | 章节标题 | `<h1/h2/h3 class="heading">` | `data-level`(1/2/3，可省略由标签推断) |
| `paragraph` | 正文段落 | `<p class="paragraph">` | 无 |
| `card` | 卡片/独立区块（最灵活，可表达单卡/网格/多栏/对比） | `<div class="card">`，网格容器带 `data-cols` | `data-cols` |
| `table` | 数据表格 | `<table class="table">` | `data-caption`、`data-highlight`（定价表高亮列） |
| `timeline` | 时间线/里程碑/步骤 | `<ol/ul/div class="timeline">` | 无 |
| `stat` | 数字指标卡（大数字+小标签） | `<div class="stat">` | 无 |
| `code` | 代码块 | `<pre class="code">` | `data-lang` |
| `callout` | 提示/警告/引用 | `<aside class="callout">` | `data-variant`(tip/warning/quote) |
| `image` | 图片（可带说明） | `<figure class="image">` | `data-caption`、`data-float`(left/right/center/full/wrap) |
| `list` | 有序/无序列表 | `<ul/ol class="list">` | 无 |
| `end_page` | 尾页/结语 | `<section class="title end_page">` | 无 |

**两条强制写法（post_gen_check.py 第 5 项自动检测）**：
- `timeline` 的 `<li>` 内描述文本**必须用 `<p>` 包裹**：`<li><strong>标题</strong><p>描述</p></li>`
- `pre.code` 内**必须嵌套 `<code>` 标签**：`<pre class="code"><code>…</code></pre>`

**end_page 打印行为**：PDF 中不强制新起一页——上页剩余空间放得下就接排页尾，放不下整体推到下页（详见 pdf-generator-spec.md 分页规则表）。

## 辅助 class（2 种，非块级语义）

- `cite` 是**段落内联标签**（`<a class="cite">` 嵌在正文段落里）；若加入块级语义集合会被当独立块拆分、破坏所在段落。
- `source-list` 是**普通列表容器**，其内部 `class="list"` 的 `<ol>` 已按列表语义处理，容器本身无需独立语义。

**cite 与 source-list 配对使用**（编号 N 一一对应）：

```html
<p class="paragraph">电信业务收入 8873 亿元，同比下降 2.1%<a class="cite" href="#source-1">[1]</a>。</p>
<!-- ……文末…… -->
<div class="source-list">
  <ol class="list">
    <li id="source-1"><span class="src-id">[1]</span> <a class="source-link" href="https://…" target="_blank">机构名</a>，报告名与关键数据</li>
  </ol>
</div>
```

> `cite` 的 `href` 指向来源列表中 `id="source-N"` 的锚点；`<span class="src-id">` 显示编号；`<a class="source-link">` 可选外链。

## 未覆盖的结构如何处理

未加语义 class 的元素，按普通块渲染（内容不丢，无专项防护）。以下结构虽然没有语义 class，但校验链与检查器也能按结构特征识别处理：

| 结构特征 | 按…处理 |
|---|---|
| `<blockquote>` | 引用块 |
| `Q:` 开头段落 / `<details>` | 问答（details 转换时自动展开，内容不丢） |
| 含 badge/tag 类名的元素 | 标签组 |
| 多个 `<img>` 网格 | 画廊 |
| icon + 文字行 | 图标列表 |
| 短线 + 菱形 + 短线 span | 章节饰线 |
| 三个圆点 span（旧样式，兼容） | 分隔线 |
| 底部居中 + 致谢 | 尾页 |

**最佳实践**：以上结构同样建议加语义 class（如 `<blockquote class="callout" data-variant="quote">`），校验与打印防护更精确。

## 装饰类与边界（V2）

decoration-pack.md 提供的装饰类**不属于语义 class**，也不受"语义 class 必须配套样式"规则约束——它们只表达视觉；但装饰类中的关键类名（`-arrow` 子串等）会命中打印规则，命名需遵守装饰包的约定。

| 装饰类 | 作用 | 打印/校验行为 |
|---|---|---|
| `.title-split` / `.title-angle` / `.title-media` | 封面变体（配合语义类 `title` 使用） | PDF 原生保留（html2pdf 三桶分类按计算样式适配打印布局） |
| `.ts-text` / `.ts-deco` / `.tm-text` | 封面内布局容器 / 装饰数据块 / 文字区 | 原生渲染；`.ts-deco` 等装饰节点带 `data-decor` 时仅被定位契约豁免 |
| `.bento` | 网格布局容器 | 原生保留；`data-cols`/`data-colspan` 供锁列与校验读取 |
| `.art-*` | CSS 装饰插画 | 原生保留 |
| `.icon-*` | CSS data-URI 图标（`::before` + mask） | 原生保留 |
| `.textured` / `.grain` | 局部/背景纹理 | 原生保留 |
| `.deco-*` | 列表换行符符号（命名避开 `-arrow` 子串，见 decoration-pack §5） | 原生保留（命名含 `-arrow` 子串会被打印态隐藏规则误伤，故约定避开） |
| `.badge` / `.tag` | 胶囊标签 | 原生保留 |

**关键约定**：
- 装饰类**必须叠加在语义类上**才有结构：封面 `class="title title-split"`、卡片 `class="card textured"`——语义类负责"这块是什么"，装饰类负责"长什么样"。
- **装饰节点若必须出现在 DOM**（SVG 或纯文本装饰容器）**必须带 `data-decor="true"`**——定位契约与检查器据此区分装饰（见 pdf-generator-spec.md 规则 21）。
- **横向/网格布局容器**：用 `data-cols` 标注列数；跨列卡片用 `data-colspan` 标注合并列数（数字与 CSS `grid-column: span N` 一致）。未标注则打印锁列与校验链读不到列数。
- 装饰类不强制配套样式，但未给 CSS 时视觉失效——应随用随样式（post_gen_check 第 17 项会对用了但未定义的装饰类报 WARN）。

> AI生成