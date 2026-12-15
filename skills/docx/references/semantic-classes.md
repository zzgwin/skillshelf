# 语义 class 完整定义（生成时读 SKILL.md「轻量语义标记」速查表，本文件作兜底回退）

本文档定义 **12 种块级语义 class + 2 种辅助 class** 的完整语义。生成 HTML 时，**只需在关键结构最外层元素加上语义 class**，视觉样式完全自由。

**为什么需要**：转换器无法"看懂"视觉样式，靠语义 class 判断"这块内容是什么"。加 → 按 IR 语义精确映射；不加 → 兜底处理为普通段落（内容不丢，结构语义丢失）。

## 使用原则

1. 只在关键结构**最外层元素**加一个语义 class
2. 同一语义 class 可有完全不同的视觉呈现
3. 未加语义 class 的元素，转换器兜底处理为普通段落
4. 可选 `data-*` 属性提供附加语义（heading 层级、callout 变体、布局列数等）

## 12 种块级语义 class（对应 `sem_common.py` 的 `SEMANTIC_CLASSES` 集合）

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

**end_page 转换行为**：Word 中不强制新起一页——上页剩余空间放得下就接排页尾，放不下整体推到下页（详见 SKILL.md 分页规则表）。

## 辅助 class（2 种，不进 SEMANTIC_CLASSES）

- `cite` 是**段落内联标签**（`<a class="cite">` 嵌在正文段落里），由段落处理流程内联转换（Word 中转为上标文本 + 内部书签链接）；若加入 `SEMANTIC_CLASSES` 会被当独立块切分、破坏所在段落。
- `source-list` 是**普通列表容器**，其内部 `class="list"` 的 `<ol>` 已按列表语义处理，容器本身无需独立 IR。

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

未加语义 class 的元素，转换器兜底处理为普通段落。以下结构虽然没有语义 class，但转换器也能识别：

| 结构特征 | 识别为 |
|---|---|
| `<blockquote>` | quote（引用） |
| `Q:` 开头段落 / `<details>` | faq（问答） |
| 含 badge/tag 类名的元素 | badge_group（标签组） |
| 多个 `<img>` 网格 | gallery（画廊） |
| icon + 文字行 | icon_list（图标列表） |
| 短线 + 菱形 + 短线 span | divider（章节饰线） |
| 三个圆点 span（旧样式，兼容） | divider（分隔线） |
| 底部居中 + 致谢 | end_page（尾页） |

**最佳实践**：以上结构同样建议加语义 class（如 `<blockquote class="callout" data-variant="quote">`），转换更精确；不加也能被兜底识别。

## 装饰类与边界

装饰类**不属于语义 class、不进 `SEMANTIC_CLASSES`**，也不受"语义 class 必须配套样式"规则约束——它们只表达视觉，转 Word 时装饰丢失（内容不丢）属预期。本技能不主动生成下表装饰类（Word 全丢，见 SKILL.md Phase 2「Word-safe 禁用清单」）；编辑含这些类的既有 HTML 时，转换器行为如下表：

| 装饰类 | 作用 | 转 Word 行为 |
|---|---|---|
| `.title-split` / `.title-angle` / `.title-media` | 封面变体（配合语义类 `title` 使用） | 封面语义保留，布局/装饰拍平或跳过 |
| `.ts-text` / `.ts-deco` / `.tm-text` | 封面内布局容器 / 装饰数据块 / 文字区 | `.ts-deco` 等装饰节点带 `data-decor` 时静默跳过 |
| `.bento` | 网格布局容器 | 靠 `data-cols` / `data-colspan` 重建为合并表格 |
| `.art-*` | CSS 装饰插画 | 丢失（纯 CSS 形状） |
| `.icon-*` | CSS data-URI 图标（`::before` + mask） | 丢失 |
| `.textured` / `.grain` | 局部/背景纹理 | 丢失 |
| `.deco-*` | 列表换行符符号（命名避开 `-arrow` 子串） | 丢失（降级为普通项目符号） |
| `.badge` / `.tag` | 胶囊标签（有语义，`badge_group` 兜底识别） | badge_group 降级为底色胶囊文本；卡片内 badge 并入所在文本行 |

**关键约定**：
- 装饰类**必须叠加在语义类上**才有结构：封面 `class="title title-split"`、卡片 `class="card textured"`——语义类负责"这块是什么"，装饰类负责"长什么样"。
- **装饰节点若必须出现在 DOM**（SVG 或纯文本装饰容器）**必须带 `data-decor="true"`**——转换器据此静默跳过（见 SKILL.md 规则 21）。
- **横向/网格布局容器**：用 `data-cols` 标注列数；跨列卡片用 `data-colspan` 标注合并列数（数字与 CSS `grid-column: span N` 一致）。未标注会被拍平。
- 装饰类不强制配套样式，但未给 CSS 时视觉失效——应随用随样式。

