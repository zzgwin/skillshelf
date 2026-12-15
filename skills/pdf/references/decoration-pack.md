# 装饰组件包 decoration-pack（V1.1）

> 供 LLM 生成 HTML 时按需取用的可复用装饰片段。**所有装饰一律遵循"三条安全通道"**：
> ① CSS 背景 data-URI / ② 伪元素 `::before::after` / ③ 预渲染 PNG 走 image 语义。
> **禁止在 DOM 流写装饰性 `<svg>` / `<canvas>`**（装饰与内容混排使打印分页防护失效，且违反 html-generator 生态互通约定）。
> 确需出现在 DOM 的装饰节点（SVG 或纯文本装饰块，如封面装饰数字）**必须带 `data-decor="true"`**——它是容器提权规则 `:not([data-decor="true"])` 的排除钩子与检查器第 9 项的定位契约标记（与 body 档位属性 `data-decoration` 是两个不同属性）。
> 装饰组件不属于语义 class，不在 12 种块级语义集合内；正文结构仍按语义 class 输出。

## 0. 封面装饰文字安全规则（强制）

> 适用：封面/尾页容器伪元素（`::before`/`::after`）携带**非空文字**（`content` 非空）的装饰——大年份、数据水印、标语等。

| 规则 | 说明 |
|---|---|
| 默认不加 | 封面装饰大数字/年份/水印**默认不加**（pdf-generator-spec.md 硬约束）；用户明确要求时才加 |
| 禁止负偏移贴边 | 绝对定位**禁止** `bottom/top/right/left` 负值——封面容器常带 `overflow: hidden`，负偏移部分被硬裁切显示不全 |
| 整体落在容器内 | 文字矩形四方向 ≤ 容器边界（留安全余量，如 `bottom: 24px; right: 32px;`）；字号 ≥100px 时按容器高度预留余量 |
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

---

## 1. 封面变体（4 种，模型按场景自选）

### 1.1 居中（默认，正式/克制）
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

### 1.2 左对齐（技术/数据报告）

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
/* 注：html2pdf.py 按"计算样式"逐容器判定封面布局（2026-10-27 三桶分类）：
   ① 横向 flex 封面（title-split / title-media）打印时原样保留布局；
   ② 非横向且 text-align:center（基础 .title / .end_page）注入纵向堆叠居中；
   ③ 非横向且 text-align 非 center（title-angle 等）只注入纵向堆叠+垂直居中，水平对齐保留。
   因此本变体【不需要任何 @media print 适配】，旧版 accent-line margin:auto workaround 已废弃勿再写；
   .ts-text 的 flex:1 恢复"水平撑满"本义。 */
.title-split { display:flex; align-items:center; gap:24px;
  text-align:left; padding:44px 48px; position:relative; }
.title-split .ts-text p { max-width:400px; }  /* 副标题限宽，保持版面留白 */
@media (max-width:600px){ .title-split{flex-direction:column;align-items:flex-start;} }
```

### 1.3 对角分割（营销/专题/活力）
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

> 转 PDF：本变体走三桶分类中的"非居中保留"桶，水平左对齐按原文档保留，无需 @media print 适配。
> **模板必须带 `text-align: left`**：三桶判定只看容器自身计算值，基础 `.title` 的 `text-align: center` 会被继承——漏写时本变体落入"居中"桶被强制居中。§1.2 / §1.4 变体同理均已显式声明。

### 1.4 图文分栏（教程/指南，有配图时优先用）

> 配图由模型按内容自主决策（判定清单见 `references/aesthetics-guide.md` §1）：决定配封面图时本变体优先；不配图时退用 §1.1 居中或 §1.2 数据块变体，不要留空占位。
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

> 注：封面块内图片跟随封面打印布局适配 pass 统一处理，`data-float` 主要作用于正文图文分栏（§2.3）场景。

> **复用类隔离（强制）**：本节封面变体的专属样式（横向 flex、`::after` 装饰大字）只能挂在**变体类**（`.title-split` / `.title-angle` / `.title-media`）上，禁止写进基础 `.title`——尾页 `class="title end_page"` 会组合复用基础类。基础 `.title` 永远保持安全默认（居中、无 flex、伪元素 content 仅 `''`）。post_gen_check.py 第 6 项会自动检测。

---

## 2. 正文版式（6 种，按内容情况选用）

> 多栏/网格容器**必须**带 `data-layout` / `data-cols` 标注，（打印锁列与校验链读取）；跨列大卡须同时带 `data-colspan="N"`（与 CSS `grid-column: span N` 数字一致）。

### 2.1 bento 网格（内容多维度、权重不一）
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

### 2.2 横向卡片带（3~5 个同级要点）
```html
<div data-cols="3" data-layout="row" style="display:flex;gap:16px;">
  <div class="card" style="flex:1;">…</div>
  <div class="card" style="flex:1;">…</div>
  <div class="card" style="flex:1;">…</div>
</div>
```

### 2.3 图文左右分栏（有真实配图时）
```html
<div class="figure-row" data-layout="row" data-cols="2">
  <figure class="image" data-float="left" style="flex:1;">…</figure>
  <div class="paragraph" style="flex:1;">…</div>
</div>
```

### 2.4 编号步骤条（流程/步骤/路线）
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

> **步骤标题必须自带序号**（如"第一步：需求确认"）——CSS ::before 圆点编号是打印态装饰（冻结/降级场景不保证保留），序号必须由标题文字承载。

### 2.5 侧边强调栏（引言/摘要）
```html
<aside class="callout rail" data-variant="tip"><p>{核心摘要}</p></aside>
```
```css
.rail { border-left:4px solid {accent}; padding:16px 24px; background:{accent_light};
  border-radius:0 8px 8px 0; }
```

### 2.6 双栏对照（对比/优劣）
```html
<table class="table" data-caption="方案对比">
  <thead><tr><th></th><th>方案 A</th><th>方案 B</th></tr></thead>
  <tbody><tr><td>维度</td><td>…</td><td>…</td></tr></tbody>
</table>
```

---

## 3. 纹理（CSS 背景，透明度低）

### 3.1 卡片/区块局部细网格
```css
.card.textured::before { content:''; position:absolute; inset:0; border-radius:inherit;
  background-image: linear-gradient(rgba(0,0,0,.03) 1px, transparent 1px),
                    linear-gradient(90deg, rgba(0,0,0,.03) 1px, transparent 1px);
  background-size: 16px 16px; pointer-events:none; }
```

### 3.2 噪点（feTurbulence data-URI，透明度 3~6%）
```css
.grain::after { content:''; position:fixed; inset:0; z-index:0; opacity:.04; pointer-events:none;
  background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg'%3E%3Cfilter id='n'%3E%3CfeTurbulence type='fractalNoise' baseFrequency='.8'/%3E%3C/filter%3E%3Crect width='100%25' height='100%25' filter='url(%23n)'/%3E%3C/svg%3E"); }
```

### 3.3 页面顶部两侧 + 底部低透明几何
```css
body::after { content:''; position:fixed; left:0; right:0; bottom:0; height:160px; z-index:0;
  background: linear-gradient(0deg, {bg_gradient_c} 0%, transparent 100%); pointer-events:none; }
```

---

## 4. 图标（已升级 → references/icons-pack.md）

> 预置图标库 **10 大类约 100 枚**统一线性风格（`viewBox 24`、线宽 2、圆角端点）+ 自创规则。统一 CSS 模板、分类检索表见 `references/icons-pack.md`。
> 使用要点：① 优先检索预置，不贴题按其 §4 自创；② 填色随调色板，章节/列表级默认走其 §6 芯片托底 + 渐变/双色；③ 图标旁必须有文字标签；④ 同页只用一种图标风格；⑤ 装饰图标必须走 CSS mask / data-URI（禁止内联装饰 `<svg>`）。

---

## 5. 换行符标识（可填色）

> 通过 `::marker` 或 `::before` + 背景图实现，颜色随主题，PDF 原生保留。
> **命名注意（事故固化）**：换行符类一律用 `deco-caret` / `deco-diamond` / `deco-step` / `deco-wave` 等**不含 `-arrow` 子串**的名字——html2pdf.py 打印态按 `[class*="-arrow"]` 子串隐藏自定义折叠箭头，含该子串的类连同整个 `<ul>` 会被误隐藏；转换链已豁免 `deco-` 前缀双保险，但生成端应直接避开。
```css
ul.deco-caret li::marker { color: {accent}; content: '▸ '; }
ul.deco-diamond li::marker { color: {accent}; content: '◆ '; }
ol.deco-step li::marker { color: {accent}; content: counter(list-item) '．'; }
ul.deco-wave li::before { content:''; display:inline-block; width:14px; height:14px; margin-right:8px;
  background: currentColor; -webkit-mask: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24'%3E%3Cpath d='M3 12c2-3 4 3 6 0s4 3 6 0 4 3 6 0' stroke='%23000' stroke-width='2' fill='none'/%3E%3C/svg%3E") center/contain no-repeat; mask:url(…); }
```

---

## 6. CSS 装饰插画（模型按内容现拼，不预制）

> 插画**不做预制库**——要不要插画、长什么样、多大尺寸，由模型按内容与排版自主决定（构件与组合原则见 `references/aesthetics-guide.md` §2）。铁律不变：只走三条安全通道，禁止 DOM 装饰 `<svg>`；写实画面交给配图，抽象意象交给插画。
```css
/* 数据流插画（装饰用，随主题色） */
.art-flow { width:120px; height:60px; position:relative; opacity:.9;
  background: linear-gradient(135deg, {accent_light}, {accent_bg}); border-radius:14px; }
.art-flow::before { content:''; position:absolute; left:18px; top:24px;
  width:70px; height:4px; border-radius:2px; background:{accent}; }
.art-flow::after { content:''; position:absolute; right:16px; top:8px; width:10px; height:10px;
  border-radius:50%; background:{accent_dark}; }
```
> 插画板块：可用 3~4 个 `.art-*` 元素 + 标题组成"插画板块"，随档位与场景取舍。

**核心规则（全部强制）**：

- **插画禁携业务数据**：装饰插画不得携带真实占比/数值——禁止 `conic-gradient` 按数据比例分段（伪图表：无图例、不走 chart_validator，数据一改即静默失真）。数据表达一律走 SVG 图表链路；插画只做纯抽象意象。（post_gen_check 第 6 项 S4 WARN）
- **造型通道两分法**：具象主体（人物/火箭/奖杯/地球等可命名实物）必须走矢量 mask 轮廓（与 icons-pack 图标同一 data-URI mask 通道，轮廓自带结构特征：箭尖/尾翼/舷窗/经纬线/双耳杯身）；几何色块（矩形/圆/胶囊/渐变）只做抽象辅件（光晕/基线/地面线/星点/纹理）——色块没有结构信息，拼具象物只能得到"图钉/空圈"式不可辨图形；具象物提取不出公认外轮廓时降级为图标放大或放弃。**同源原则**：同页插画与图标表达同一语义时（如时间线"上线"图标 ↔ 季度卡"产品上线"插画），复用同一条轮廓 data-URI 放大——语义贴合、风格统一，4 枚插画 + 4 枚图标只需 4 条轮廓而非 8 条。
- **多构件衔接坐标必须程序验算**（同 SKILL 规则 15 做法，禁止目测拍脑袋——目测曾产出"连线半截/点柱脱节/航线悬空"的草稿感缺陷）。示例（地球 + 航线）：
  ```python
  import math
  cx, cy, r = 78, 78, 54                               # 地球圆心（left+width/2, top+height/2）与半径
  print(math.hypot(127-cx, 56-cy))         # 53.7 ≈ 54 → 航线起点贴合地球圆周
  print(math.hypot(193-200, 30-30))      # 7.0 = 航点半径 → 线端与航点圆相切
  ```
- **mask 贴地公式（2026-10-22 固化；2026-10-28 补留边项）**：构件要落地时，`总下移量 = ① mask 留边项 + ② 路径底留边项`：
  - ① mask 留边项 = `(盒高 − 渲染高) ÷ 2` —— mask 按 contain 等比缩放，宽高比不匹配的盒子上下各留一段透明空带（渲染高 = min(盒宽, 盒高 × viewBox宽 ÷ viewBox高)；方形 viewBox 即 min(盒宽, 盒高)）；
  - ② 路径底留边项 = `渲染高 × (viewBox − (路径底 y + 线宽/2)) ÷ viewBox`（mask 墨迹底边 = 路径底 y + 线宽/2，圆头端点向外伸线宽一半）。
  - 旧公式只算②漏掉①，导致"盒底对齐 ≠ 脚落地"（96×96 姿态剪影放进 110×168 细长盒，墨迹悬空 29px）。**负 bottom 是合法补偿手段**（盒子超出容器的空带被 overflow:hidden 裁掉，墨迹不受影响）。**禁止按元素盒底对齐地面**。常见②取值（viewBox 24、stroke 2、方形）：人形/星形（路径底 21）→ 8.3%；旗帜杆（路径底 22）→ 4.2%；stroke 2.5 版（路径底 21）→ 7.3%。两种目标态：**贴面**（墨迹底 = 地面顶，如人站基线）与**插入**（再加深 2~3px，如旗帜插在台阶/领奖台顶上更自然）。
- **姿态剪影库（具象人物主体强制用）**：具象**人物**禁止用 UI 图标放大，改用插画级姿态剪影——viewBox 96，构件 = 头部 fill 圆 + 躯干/四肢粗圆头线段（stroke 16 / 6.5 / 7.5 三档线宽），姿态由线段端点决定；组装同 icons-pack §1 模板（根元素 viewBox 换 96，`stroke-linecap='round'`，各 path 自带 `stroke-width`）。已验证 4 姿态：

  | 姿态 | 构件线段（viewBox 96 坐标） | 语义 |
  |---|---|---|
  | CELEBRATE | 头 c(48,15) r8.5 fill；躯干 M48 26 L48 58 w16；臂 M41 33 L28 20 / M55 33 L68 20 w6.5；腿 M44 57 L43 88 / M52 57 L53 88 w7.5 | 欢呼庆祝 / 积极响应 |
  | REACH | 头 c(48,15) r8.5；躯干同上；垂臂 M42 33 L36 51；前伸臂 M55 35 L75 40（均 w6.5）；腿同上 | 引导 / 讲解 / 迎宾 |
  | STAND | 头 c(48,15) r8.5；躯干同上；垂臂 M41 33 L39 52 / M55 33 L57 52 w6.5；腿同上 | 站立 / 聆听 / 配角 |
  | RUN | 头 c(64,18) r8.5；躯干 M59 24 L47 53 w16（22° 前倾）；前摆臂 M52 31 L72 24 / 后上摆臂 M54 36 L34 26（均 w6.5）；前跨腿 M45 53 L68 76 / 后收腿 M45 53 L30 62（均 w7.5） | 冲刺 / 奋进 |

  结构：元素本层作主体（mask=剪影，background=调色板渐变），主角人物加 `::after` 金头层（同位置小圆 fill mask 96）；贴地按上节公式（腿线终点 + 线宽/2）；四肢与躯干衔接须程序验算「肢起点到躯干线距离 < 躯干线宽/2」。场景→主体映射见 aesthetics-guide §2.6。
- **高动态素材规则**：RUN 级以下（含 RUN）可用线段拼装；**高动态人体（跳跃/翻腾/多人交互）入库时必须放整段闭合轮廓 path（一次性画好全身剪影），禁止现场多线段拼装**——按目测微调会在临界值附近来回摆动，收敛成本远高于一次画好。
- **组合插画不做截图 + 视觉模型核验（2026-10-28 用户确认固化）**：原四步法（起服务器 → 冻结样式 → 逐枚截图 → 视觉模型判读）耗时过长且纯抽象几何装饰无可判读需求，整体移除不再触发。质量由**生成期强制规则 + 几何实测**兜底：① 具象走通道（见"造型通道两分法"）；② 衔接坐标程序验算（贴地、同心贴合、肢体端点相切全按公式）；③ 必要时用 `getBoundingClientRect()` 验贴合偏差 ≤2px；渲染完整性由 post_gen_check.py 第 4 项把关；复用差异化（aesthetics-guide §5）与素颜自查（§6.2）照常执行。若日后出现观感缺陷（错位/悬空/不自然），按"补强生成期规则 + 检查器拦截"处理，不恢复事后视觉核验。

---

## 7. 动效（必须配 @media print 冻结）

```css
@media (prefers-reduced-motion: no-preference) {
  .card { transition: transform .2s ease-out, box-shadow .2s ease-out; }
  .card:hover { transform: translateY(-3px); box-shadow: 0 8px 22px rgba(0,0,0,.12); }
  .pulse { animation: pulse 2.4s ease-in-out infinite; }
  @keyframes pulse { 0%,100%{opacity:.5} 50%{opacity:1} }
}
@media print { .card{transform:none!important;box-shadow:none!important} .pulse{animation:none!important} }
```

> **动画不得承载最终视觉状态（强制）**：元素的基础样式（`animation:none` 冻结后呈现的形态）必须完整可读——透明度、位移、颜色不得只存在于关键帧中，否则 PDF 定格后视觉塌陷。

---

## 8. 表头与列表

```css
table.table thead th { background: linear-gradient(135deg, {header_grad_a}, {header_grad_b});
  color: {text}; border-bottom: 2px solid {border}; }
/* 列表：加行距 + 标签 */
.list li { margin-bottom: 10px; }
.badge { display:inline-block; padding:2px 10px; border-radius:999px; font-size:12px;
  background:{accent_light}; color:{accent_dark}; }
```

> AI生成