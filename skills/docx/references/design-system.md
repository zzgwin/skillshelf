# 设计系统速查

本文档是生成 HTML 时的视觉规范速查（推荐级别，非强制约束）。LLM 在保持整体美观的前提下可自由发挥，但推荐遵循以下基准保证视觉质量。

## 字体栈（跨平台）

```
正文: -apple-system, "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", "Segoe UI", "Noto Sans SC", sans-serif
代码: "Cascadia Code", "Fira Code", "SF Mono", "Source Code Pro", Consolas, monospace
```

覆盖平台：macOS（PingFang / SF Mono）、Windows（YaHei / Segoe UI）、Linux（Noto Sans SC）。

## 字号层级（mode-doc 基准）

| 层级 | 字号 |
|---|---|
| H1 | 28px |
| H2 | 22px |
| H3 | 18px |
| 正文 | 15px |
| 注释/标签 | 12px |

行高：正文 `line-height: 1.8`，标题 `line-height: 1.3`。

## 间距栅格（8px 基数）

| 空间类型 | 值 |
|---|---|
| section 间距 | 32px (8×4) |
| 块间距 | 16px (8×2) |
| 内边距 | 24px (8×3) |

## 视觉规范

| 属性 | 值 |
|---|---|
| 卡片圆角 | 12px |
| 标签圆角 | 6px（胶囊 20px） |
| 卡片阴影 | `0 2px 12px rgba(0,0,0,0.08)` |
| 页面最大宽度 | 820px（mode-doc 基准） |

## 图表组件规范（柱状图 / 条形图 / 占比图）

> **背景**：曾因图表组件类名（`.chart-row` / `.bar` 等）只在某个具体卡片容器（如 `.trend-card`）下定义了样式，导致其他卡片（如 `.sparkline-card`）复用这些类名时样式全部缺失、图表塌陷为满幅色条堆叠。本规范固定图表的**组件类命名与配套样式**，防止再犯。

### 组件类（通用，不挂在具体容器下）

| 类名 | 作用 | 必备属性 |
|---|---|---|
| `.chart-row` | 条形容器（横向排列所有条形） | `display:flex; gap; align-items:flex-end; height` |
| `.bar` | 单个条形 | `flex:1; min-height; border-radius; background` |
| `.chart-labels` | 条形下方的分类标签行 | `display:flex; gap; margin-top` |
| `.stat-inline` | 图表下方的行内数字/说明 | `display:flex; gap; margin-top; padding-top; border-top` |

**组件类必须定义为独立通用类**（选择器不挂在具体卡片容器下），任何卡片内复用都生效：

```css
/* ✅ 正确：独立通用类，任何卡片内都能用 */
.chart-row { display: flex; gap: 6px; align-items: flex-end; height: 64px; margin: 0 0 10px 0; }
.chart-row .bar { flex: 1; border-radius: 3px 3px 0 0; min-height: 4px; background: linear-gradient(180deg, #3b82f6, #e8f0fe); }
.chart-labels { display: flex; gap: 6px; margin-top: 2px; }
.chart-labels span { flex: 1; text-align: center; font-size: 10px; color: #5b6b80; }
.stat-inline { display: flex; gap: 24px; margin-top: 12px; padding-top: 12px; border-top: 1px solid #dbe4ef; }
.stat-inline .item .v { font-size: 20px; font-weight: 800; color: #0f1e33; }
.stat-inline .item .l { font-size: 11px; color: #5b6b80; margin-top: 2px; }

/* ❌ 禁止：挂在具体卡片下，换卡片就失效 */
.trend-card .chart-row { ... }
```

> 若同一页面存在多个不同风格的图表卡片，可用**复合选择器**把多个容器一并纳入（等价于通用类）：
> ```css
> .trend-card .chart-row, .sparkline-card .chart-row { display: flex; ... }
> ```

### 2. 配套选择器清单（必须成套出现）

凡使用图表组件类名，`<style>` 中**必须同时定义以下选择器**，缺一即可能导致图表塌陷：

| 若使用了 | 必须同时有 |
|---|---|
| `.bar` | `.chart-row`（flex 布局） |
| `.chart-row` | `.chart-row .bar`（条形外观） |
| `.chart-labels` | `.chart-labels span`（标签 flex） |
| `.stat-inline` | `.stat-inline .item .v` 和 `.stat-inline .item .l` |

**硬性检查**：生成完成后自查一遍——凡是 HTML 里出现上述类名，`<style>` 里必须能匹配到对应选择器；查不到就补上。

### 3. 标准 HTML 结构模板（可直接复制）

```html
<div class="sparkline-card">  <!-- 或任意卡片容器 -->
  <h3>各维度平均得分对比</h3>
  <!-- 条形图：条形数 = 标签数 = 数字行 item 数，三者一一对应 -->
  <div class="chart-row">
    <div class="bar" style="height:85%;background:linear-gradient(180deg,#3b82f6,#e8f0fe);"></div>
    <div class="bar" style="height:82%;background:linear-gradient(180deg,#2563eb,#dbe7f6);"></div>
    <div class="bar" style="height:88%;background:linear-gradient(180deg,#3b82f6,#e8f0fe);"></div>
  </div>
  <div class="chart-labels">
    <span>准确性</span><span>完整性</span><span>一致性</span>
  </div>
  <div class="stat-inline">
    <div class="item"><div class="v">84.9</div><div class="l">准确性均分</div></div>
    <div class="item"><div class="v">81.8</div><div class="l">完整性均分</div></div>
    <div class="item"><div class="v">86.4</div><div class="l">一致性均分</div></div>
  </div>
</div>
```

**一致性要求**：条形数量 = 标签数量 = 数据项数量，三者必须一一对应（HTML 结构层面可直接核对）。

### 4. 柱条数值标签上溢空间（强制，防标签侵入上方文字）

使用 `position: absolute; top: -Npx` 定位柱条数值标签时，对于满高柱条（`height: 100%`），标签从 `.chart-row` 容器顶边向上溢出 N px。必须确保上方文字（`.sub` 副标题、`h3` 标题）与 `.chart-row` 之间的间距 ≥ N + 5px（安全余量），否则标签侵入上方文字区域。

**正确写法**（方案 A，推荐）：

```css
/* 给 chart-row 预留标签上溢空间，标签在 padding 内溢出不侵入外部 */
.chart-row {
  display: flex; gap: 8px; align-items: flex-end;
  height: 175px;          /* 原 150px + 25px 标签空间 */
  padding-top: 25px;       /* ≥ 标签 top 绝对值(20px) + 5px 安全余量 */
  margin: 0 6px 10px 6px;
}
.bar-val .val {
  position: absolute;
  top: -20px; left: 50%;
  transform: translateX(-50%);
  /* 标签在 padding-top 区域内上溢，不侵入外部 */
}
```

**替代方案**：改用非绝对定位——flex 列布局，柱条上方放一个固定高度的数值行，标签在行内正常占位，不存在溢出问题。

**已发生事故**：标签 `top: -20px`，副标题 margin-bottom 仅 16px，标签多伸出 4px 侵入副标题文字区域。此问题在 2026-09-21 周报和 2026-09-22 验收报告中重复出现，根因相同：生成时未计算标签上溢量与上方间距的差值。

### 5. 内联样式兜底（可选加固）

若担心类名缺失，可在 `.bar` 的内联 `style` 中带上关键布局属性（`flex:1;border-radius:3px 3px 0 0;`），即使 `<style>` 中该选择器漏定义，条形也不会满幅撑开。

## 语义色位（24 个）

每套调色板提供 **24 个语义色位 = 16 个自有色位（随主色相变）+ 8 个共享色位（全库同值）**。模板和转换脚本统一引用语义名而非具体色值；共享值已重复写入每套 palette，`palette[key]` 读取兼容，零脚本改动。

| 色位 | CSS 变量 | 类别 | 用途 |
|---|---|---|---|
| primary | `--c-primary` | 自有 | 主色：标题、强调文字 |
| accent | `--c-accent` | 自有 | 辅色：数值、标签、装饰线 |
| primary_light | `--c-primary_light` | 自有 | 主色浅色版（浅底高亮） |
| accent_light | `--c-accent_light` | 自有 | 辅色浅色版（浅底标签） |
| primary_dark | `--c-primary_dark` | 自有 | 主色深色版 |
| accent_dark | `--c-accent_dark` | 自有 | 辅色深色版 |
| accent_bg | `--c-accent_bg` | 自有 | 辅色倾向浅色背景 |
| bg_deep | `--c-bg_deep` | 自有 | 深一档背景（章节交替底色） |
| bg_gradient_a | `--c-bg_gradient_a` | 自有 | 页面背景渐变起始色（浅色系） |
| bg_gradient_b | `--c-bg_gradient_b` | 自有 | 页面背景渐变结束色（浅色系） |
| bg_gradient_c | `--c-bg_gradient_c` | 自有(新) | 页面底部渐变过渡色（底部过渡带） |
| gradient_start | `--c-gradient_start` | 自有 | 渐变起始色（封面/hero 深色端） |
| gradient_mid | `--c-gradient_mid` | 自有 | 渐变中间色（封面/hero 过渡色） |
| gradient_end | `--c-gradient_end` | 自有 | 渐变结束色（封面/hero 浅色端） |
| header_grad_a | `--c-header_grad_a` | 自有(新) | 表头渐变左端 |
| header_grad_b | `--c-header_grad_b` | 自有(新) | 表头渐变右端 |
| bg | `--c-bg` | 共享 | 页面基础背景色（纯色降级时使用） |
| card | `--c-card` | 共享 | 卡片背景色 |
| text | `--c-text` | 共享 | 正文文字色 |
| text_secondary | `--c-text_secondary` | 共享 | 次要文字色 |
| border | `--c-border` | 共享 | 边框色 |
| success | `--c-success` | 共享 | 成功/推荐色 |
| warning | `--c-warning` | 共享 | 警告/注意色 |
| danger | `--c-danger` | 共享(新) | 错误/危险色 |

**完整色值见 `references/palettes.json`**。

## 背景层次规范（五层体系）

生成 HTML 时按以下 5 层构建背景，营造丰富层次（骨架已内置，LLM 生成时保持）：

| 层级 | 实现 | 说明 |
|---|---|---|
| ① 页面底 | `body { background: linear-gradient(160deg, {bg_gradient_a} 0%, {card} 45%, {bg_gradient_b} 100%); }` | 整页浅色三色渐变（a→白→带色相 b），替代死白纯色；三色让过渡层次更丰富、方向感更强 |
| ② 全局光斑 | `body::before` 叠加两个 `radial-gradient` 白色光晕（`position:fixed; z-index:0; pointer-events:none`） | 页面呼吸感、柔和 |
| ③ 封面 Hero | `section.title` 用深色三色渐变 `linear-gradient(135deg, {gradient_start} 0%, {gradient_mid} 50%, {gradient_end} 100%)` + `::before` 白色光斑 + 白字 + 半透明徽章 | 视觉锚点；三色过渡让同色相渐变层次更分明 |
| ④ 正文区 | 章节容器白底圆角卡片 `{card}`，或交替 `{bg_deep}` 浅色区块；表格表头 `{header_grad_a}→{header_grad_b}` 渐变 | 深浅交替、区块分明 |
| ⑤ 尾页 | `end_page` 用 `{primary_light}→{accent_light}` 渐变（或深色渐变呼应封面） | 首尾呼应 |

**注意**：
- body 背景渐变转 Word 时由 body 底色（`bg` 色位）接管；封面/尾页渐变转 Word 时降级为纯色（脚本 `extract_bg_with_gradient_fallback` 已支持）。
- `body::before` 光斑需 `position: fixed` 且 `pointer-events: none`，避免影响页面交互与内容布局。
- **渐变可见性要求**：`bg_gradient_b` 必须比 `bg_gradient_a` 深 25+ 亮度且带明确色相；`primary_light`/`accent_light` 渐变两端亮度差 15+ 且色相尽量不同（如蓝→紫、金→橙）；Hero 深色渐变两端亮度差 50+ 且**相邻色段需亮度差、中间色与两端同色相但过渡明显**（三色方案缓解同色相过渡的人眼感知弱问题）。调色板色值已按该要求设计，生成时勿把渐变色位替换成过于接近的浅色。
- **底部过渡带**：可用 `bg_gradient_c` 在页面底部叠一层低对比、低饱和的过渡带，避免页面头重脚轻（纯装饰，Word 忽略）。

## 封面变体与安全规则（4 种，模型按场景自选）

提供 4 种封面变体（居中 / 左对齐 / 对角分割 / 图文分栏），**由模型按文档场景自行选择，不设强制默认**。软性选择参考（防止风格漂移，非硬性映射）：

- 正式/商务（提案、年报、合同、学术）→ 居中 或 左对齐
- 理性/信息（技术、数据报告）→ 左对齐
- 活力/专题 → 对角分割
- 教程/指南 → 图文分栏（有真实配图时）
- 学术/合同/公文等正式文体 → 一律居中

生成时模型需自述"本文档用哪种封面、为什么"（对话留痕，便于抽查），并在 HTML `<head>` 写一行注释 `<!-- cover:variant=…, reason=… -->`（源码留痕，转 Word 时被忽略）。

### 封面装饰文字安全规则（强制）

| 规则 | 说明 |
|---|---|
| 默认不加 | 封面装饰大数字/年份/水印**默认不加**——伪元素装饰转 Word 不保留；用户明确要求时才加 |
| 禁止负偏移贴边 | 绝对定位**禁止** `bottom/top/right/left` 负值——封面容器常带 `overflow: hidden`，负偏移部分被硬裁切显示不全 |
| 整体落在容器内 | 文字矩形四方向 ≤ 容器边界（留安全余量，如 `bottom: 24px; right: 32px`；字号 ≥100px 时按容器高度预留余量） |
| 检查器把关 | 生成后必须过 post_gen_check.py 第 10 项（伪元素装饰文字越界检测）；不通过即修复定位或移除装饰 |

**安全示例（用户要求加大年份时）**：
```css
.hc-deco-year::after {
  content: '2026';
  position: absolute;
  right: 40px; bottom: 24px;          /* 非负偏移，留安全余量 */
  font-size: 96px; font-weight: 900;   /* 字号按容器高度控制，避免超高 */
  line-height: 1;
  color: rgba(255,255,255,0.07);
  pointer-events: none;
  letter-spacing: -4px;
}
```

### 变体模板（4 种，可直接复制）

#### 1. 居中（默认，正式/克制）
```html
<section class="title">
  <h1>{标题}</h1>
  <div class="accent-line"></div>
  <p>{副标题}</p>
</section>
```
```css
.title { padding: 56px 40px; text-align: center;
  background: linear-gradient(135deg, {gradient_start} 0%, {gradient_mid} 50%, {gradient_end} 100%);
  color: #fff; border-radius: 16px; overflow: hidden; position: relative; }
.title::before { content:''; position:absolute; inset:0;
  background: radial-gradient(ellipse 70% 55% at 18% 82%, rgba(255,255,255,.12), transparent 60%),
              radial-gradient(ellipse 55% 40% at 82% 18%, rgba(255,255,255,.10), transparent 55%);
  pointer-events:none; }
.title > *:not([data-decor="true"]) { position: relative; z-index: 1; }
```

#### 2. 左对齐（技术/数据报告）

```html
<section class="title title-split">
  <div class="ts-text">
    <div class="eyebrow">{小标}</div>
    <h1>{标题}</h1>
    <div class="accent-line" style="margin:0 0 16px;"></div>
    <p>{副标题}</p>
  </div>
</section>
```
```css
/* 注：专属样式只挂变体类 .title-split（复用类隔离见本节末）；
   .ts-text p 限宽保持版面留白 */
.title-split { display:flex; align-items:center; gap:24px;
  text-align:left; padding:44px 48px; position:relative; }
.title-split .ts-text p { max-width:400px; }
@media (max-width:600px){ .title-split{flex-direction:column;align-items:flex-start;} }
```

#### 3. 对角分割（营销/专题/活力）
```html
<section class="title title-angle">
  <h1>{标题}</h1>
  <div class="accent-line"></div>
  <p>{副标题}</p>
</section>
```
```css
.title-angle { text-align: left; background:
  linear-gradient(135deg, {gradient_start} 0%, {gradient_mid} 55%, {gradient_end} 100%); }
.title-angle::after { content:''; position:absolute; right:-40px; top:-40px; width:220px; height:220px;
  background: rgba(255,255,255,.08); transform: rotate(45deg); pointer-events:none; }
```

> **模板必须带 `text-align: left`**：基础 `.title` 的 `text-align: center` 会被继承，漏写时对角分割封面被当居中处理；变体 2 / 变体 4 同理均已显式声明。

#### 4. 图文分栏（教程/指南，有配图时优先用）

> 配图由模型按内容自主决策（判定清单见 `references/aesthetics-guide.md` §1）：决定配封面图时本变体优先；不配图时退用变体 1 居中或变体 2 左对齐，不要留空占位。
```html
<section class="title title-media">
  <div class="tm-text"><h1>{标题}</h1><p>{副标题}</p></div>
  <figure class="image" data-caption="{图注}" data-float="right" style="flex:1;">
    <img src="data:image/png;base64,{base64}" alt="{说明}">
  </figure>
</section>
```
```css
.title-media { display:flex; align-items:center; gap:28px; text-align:left; }
.title-media .tm-text { flex:1; }
.title-media img { width:100%; max-width:260px; border-radius:10px; }
@media (max-width:600px){ .title-media{flex-direction:column;} }
```

> 注：封面块内图片转 Word 时由封面逻辑统一接管（标题下方**居中**显示），`data-float` 主要作用于正文图文分栏（见「正文版式组件」变体 3）场景。

> **复用类隔离（强制）**：本节封面变体的专属样式（横向 flex、`::after` 装饰大字）只能挂在**变体类**（`.title-split` / `.title-angle` / `.title-media`）上，禁止写进基础 `.title`——尾页 `class="title end_page"` 会组合复用基础类。基础 `.title` 永远保持安全默认（居中、无 flex、伪元素 content 仅 `''`）。post_gen_check.py 第 6 项会自动检测。

## 正文版式组件（6 种，按内容情况选用）

> 多栏/网格容器**必须**带 `data-layout` / `data-cols` 标注，否则转 Word 会被拍平；跨列大卡须同时带 `data-colspan="N"`（与 CSS `grid-column: span N` 数字一致），转换器据此重建 Word 合并单元格。

### 组件 1 · bento 网格（内容多维度、权重不一）
```html
<div class="bento" data-layout="row" data-cols="4">
  <div class="card" data-colspan="2" style="grid-column:span 2;">…</div>
  <div class="card">…</div>
  <div class="card">…</div>
  <div class="card" data-colspan="2" style="grid-column:span 2;">…</div>
</div>
```
```css
.bento { display:grid; grid-template-columns:repeat(4,1fr); gap:16px; margin:0 0 16px; }
.bento .card { margin:0; }
@media (max-width:600px){ .bento{grid-template-columns:1fr 1fr;} .bento .card{grid-column:auto!important;} }
```

### 组件 2 · 横向卡片带（3~5 个同级要点）
```html
<div data-cols="3" data-layout="row" style="display:flex;gap:16px;">
  <div class="card" style="flex:1;">…</div>
  <div class="card" style="flex:1;">…</div>
  <div class="card" style="flex:1;">…</div>
</div>
```

### 组件 3 · 图文左右分栏（有真实配图时）
```html
<div class="figure-row" data-layout="row" data-cols="2">
  <figure class="image" data-float="left" style="flex:1;">…</figure>
  <div class="paragraph" style="flex:1;">…</div>
</div>
```

### 组件 4 · 编号步骤条（流程/步骤/路线）
```html
<ol class="timeline steps">
  <li><strong>第一步：需求确认</strong><p>…</p></li>
  <li><strong>第二步：方案设计</strong><p>…</p></li>
</ol>
```
```css
.steps { list-style:none; padding:0; counter-reset: step; }
.steps li { position:relative; padding-left:34px; margin-bottom:18px; border-left:2px solid {accent_light}; }
.steps li::before { content:counter(step); counter-increment:step; position:absolute; left:-13px; top:0;
  width:24px; height:24px; border-radius:50%; background:{accent}; color:#fff; font-size:12px;
  display:flex; align-items:center; justify-content:center; font-weight:700; }
```

> **步骤标题必须自带序号**（如"第一步：需求确认"）——CSS ::before 圆点编号转 Word 丢失（Word 端为"标题|描述"两列表格），序号靠标题文字承载。

### 组件 5 · 侧边强调栏（引言/摘要）
```html
<aside class="callout rail" data-variant="tip"><p>{核心摘要}</p></aside>
```
```css
.rail { border-left:4px solid {accent}; padding:16px 24px; background:{accent_light};
  border-radius:0 8px 8px 0; }
```

### 组件 6 · 双栏对照（对比/优劣）
```html
<table class="table" data-caption="方案对比">
  <thead><tr><th></th><th>方案 A</th><th>方案 B</th></tr></thead>
  <tbody><tr><td>维度</td><td>…</td><td>…</td></tr></tbody>
</table>
```

### 多色文字 / 表头（Word 保留项）

- 多色文字：标题/正文/配文用不同色位，纯 `color`，正文对比度 ≥4.5:1
- 表头：`header_grad_a→b` 渐变底 + 强调下边线；Word 降级为纯色底（取 `header_grad_a`）

## 视觉增强建议（自由发挥方向）

生成 HTML 时可综合运用以下视觉增强手段提升质感（均为推荐，不强制）：

1. **卡片层次**：卡片用 `box-shadow` + `border-radius` + `overflow:hidden` 营造立体感
2. **标题装饰**：章节标题用 `border-left` 强调线 + `padding-left` 缩进；卡片标题用 `border-bottom` 分隔线
3. **渐变装饰**：封面/横幅用渐变背景增强视觉冲击
4. **伪元素装饰**：时间线用 `::before` 绘制圆点和连线；Hero 用 `::before` 绘制光斑
5. **色彩层次**：每个区块使用调色板 5+ 个色位营造深浅层次（primary → primary_light → bg → card → border）
6. **状态胶囊**：周报/状态类文档用圆角胶囊标签表示"进行中/已完成/风险"等状态
7. **深浅交替**：相邻章节可交替使用 `{card}` 与 `{bg_deep}` 底色，避免页面全白

## 标签系统（推荐色值）

| 标签类型 | 背景色 | 文字色 | 用途 |
|---|---|---|---|
| 推荐/成功 | `#E8F5E9` | `#2E7D32` | 推荐内容 |
| 预约/警告 | `#FFF3E0` | `#E65100` | 需预约 |
| 信息 | `#E3F2FD` | `#1565C0` | 免费内容 |
| 危险 | `#FCE4EC` | `#C62828` | 需注意 |

## callout 变体

| variant | 背景色 | 左边框色 | 用途 |
|---|---|---|---|
| tip | `#E8F5E9` | `#2E7D32` | 提示/建议 |
| warning | `#FFF3E0` | `#E65100` | 警告/注意 |
| quote | `#f0fdfa` | `#14b8a6` | 引用/摘录 |

> 生成时可用调色板的 `success`/`warning` 对应色位替代以上固定色值，保持文档色彩统一。

## 图片布局（data-float）

| data-float 值 | HTML 效果 | Word 映射 |
|---|---|---|
| center（默认） | 居中 | 居中 InlineShape |
| left | 左浮动 | 表格定位左列 |
| right | 右浮动 | 表格定位右列 |
| full | 全宽 | 宽度 100% InlineShape |
| wrap | 图文环绕 | 表格模拟环绕 |

## 响应式 + 打印优化

模式骨架 HTML 的全局 `<style>` 块已包含响应式和打印优化规则（`@media print`），生成 HTML 时应在 `<head>` 中保留骨架的 `<style>` 块。

## 排版安全速查表

内容量上限（表格列数 ≤8/行数 ≤30、单元格 ≤50 字、卡片 ≤半页、callout ≤5 行、时间线节点 ≤8 个/段、colgroup 规则）与换位思考原则**统一见 SKILL.md「排版与截断预防」**，此处不重复维护（2026-10-22 收敛，防两处漂移）。

