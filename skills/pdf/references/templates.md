# 常用 CSS 模板 templates

> **定位**：pdf-generator 生成 HTML 时可直接复用的 CSS 模板段。目的是让生成端从"从零写 ~2000 行 CSS"变为"复制模板 + 微调配色/尺寸"，显著提速。模板全部走三条安全通道（CSS data-URI / 伪元素 / 预渲染 PNG），PDF 原生渲染保留。
> 色值占位符 `{primary}` `{accent}` 等必须替换为选定调色板真实色值（见 palettes.json）。生成时可整体复制到 `<style>`，按文档主题微调。
> 装饰量上限**不做硬限制**（2026-10-28 用户确认：不靠砍丰富度省时间）；模板数量多少由模型按内容自主决定。

---

## 一、动效模板（复制即用，含 reduced-motion 与 print 冻结）

```css
/* 入场渐显（配 .anim-1~N 延迟） */
.anim { opacity: 0; }
@media (prefers-reduced-motion: no-preference) {
  .anim { animation: fadeUp .7s ease-out forwards; }
  .anim-1 { animation-delay: .1s; }
  .anim-2 { animation-delay: .22s; }
  .anim-3 { animation-delay: .34s; }
  .anim-4 { animation-delay: .46s; }
  .anim-5 { animation-delay: .58s; }
  .anim-6 { animation-delay: .70s; }
  .anim-7 { animation-delay: .82s; }
  .anim-8 { animation-delay: .94s; }
  @keyframes fadeUp { from { opacity: 0; transform: translateY(14px); } to { opacity: 1; transform: none; } }

  /* 封面浮动装饰 */
  .float-ring, .float-dot { animation: floaty 6s ease-in-out infinite; }
  @keyframes floaty { 0%,100% { transform: translateY(0); } 50% { transform: translateY(-12px); } }

  /* 呼吸 */
  .pulse { animation: pulse 2.4s ease-in-out infinite; }
  @keyframes pulse { 0%,100% { opacity: .5; } 50% { opacity: 1; } }

  /* 柱条生长 */
  .chart-row .bar { animation: barGrow .9s ease-out both; transform-origin: bottom; }
  @keyframes barGrow { from { transform: scaleY(0); } to { transform: scaleY(1); } }

  /* 卡片 hover 微动 */
  .card { transition: transform .2s ease-out, box-shadow .2s ease-out; }
  .card:hover { transform: translateY(-3px); box-shadow: 0 8px 22px rgba(0,0,0,.12); }
}
@media print {
  .anim, .float-ring, .float-dot, .pulse, .chart-row .bar { animation: none !important; }
  .card { transform: none !important; box-shadow: none !important; }
}
```

> 注意：`.anim` 默认 `opacity:0` 仅在动画启用（no-preference）时生效；print 冻结 animation:none 后回到基础可见（满足"动画不承载最终视觉"）。

## 二、图标呈现模板（v4 芯片 + 双色 ic2，mask 通道）

```css
/* 芯片容器（章节/标题级图标） */
.icon-chip {
  display: inline-flex; align-items: center; justify-content: center;
  width: 38px; height: 38px; border-radius: 10px;
  background: linear-gradient(135deg, {accent_bg}, {accent_light});
  border: 1px solid {primary_light};
  box-shadow: 0 1px 3px rgba(0,0,0,.10), inset 0 1px 0 rgba(255,255,255,.85);
}
/* 双色图标（双层 mask，底层主色 + 细节辅色） */
.ic2 { position: relative; display: inline-block; width: 24px; height: 24px; }
.ic2::before, .ic2::after {
  content:''; position: absolute; inset: 0;
  -webkit-mask-position: center; -webkit-mask-repeat: no-repeat; -webkit-mask-size: contain;
  mask-position: center; mask-repeat: no-repeat; mask-size: contain;
}
.ic2::before { background: {primary}; }
.ic2::after  { background: {accent}; }
/* 具体图标：两行 mask 定义（BASE=主体轮廓 / DETAIL=点睛细节），片段查 icons-pack.md §6.2 */
.ic2-target::before { -webkit-mask-image: url("data:image/svg+xml,...{BASE}..."); mask-image: url("data:image/svg+xml,...{BASE}..."); }
.ic2-target::after  { -webkit-mask-image: url("data:image/svg+xml,...{DETAIL}..."); mask-image: url("data:image/svg+xml,...{DETAIL}..."); }

/* 单色小图标（行内 16-18px） */
.icon-check::before {
  content:''; display:inline-block; width:18px; height:18px; margin-right:8px; vertical-align:-3px;
  background-color: {accent};
  -webkit-mask: url("data:image/svg+xml,...") center/contain no-repeat;
          mask: url("data:image/svg+xml,...") center/contain no-repeat;
}
```

> 图标 data-URI 片段统一在 `references/icons-pack.md` 取（10 大类约 100 枚线性 + §6.2 双色表）。同一页面只用一种图标风格。

## 三、插画框架模板（.art-* 装饰插画）

```css
/* 具象主体用 mask 剪影（人物走姿态剪影库，viewBox 96），几何色块只做抽象辅件 */
.art-growth {
  position: relative; width: 300px; height: 200px;
  background: linear-gradient(135deg, {accent_bg}, {bg_gradient_c});
  border-radius: 16px; overflow: hidden;
}
.art-growth::before {  /* 光晕（抽象辅件） */
  content:''; position: absolute; left:40%; top:14%;
  width: 120px; height: 120px;
  background: radial-gradient(circle, rgba(183,154,74,.20), transparent 70%);
}
/* 具象主体：mask 剪影 + 调色板渐变填色 */
.art-growth .hero {
  position: absolute; bottom: 12px; left: 120px;
  width: 110px; height: 150px;
  background: linear-gradient(180deg, {gradient_mid}, {primary_dark});
  -webkit-mask: url("data:image/svg+xml,...剪影轮廓...") center/contain no-repeat;
          mask: url("data:image/svg+xml,...剪影轮廓...") center/contain no-repeat;
}
/* 贴地公式：mask 墨迹底 = 路径底 y + 线宽/2；元素 bottom 需扣除下移量
   下移量 = 构件尺寸 × (viewBox − (路径底y + 线宽/2)) / viewBox
   例：人物高 150，viewBox 96，腿底 y=88 + 线宽 7.5/2 → 下移量 ≈ 150×4.25/96 ≈ 6.6px */
```

> 插画不预制完整图形，模型按内容现拼（见 decoration-pack §6 造型两分法 + 姿态剪影库）。**插画禁携业务数据**（禁止 conic-gradient 分段）。

## 四、数据条形图模板（.chart-row）

```css
.chart-row { display: flex; gap: 8px; align-items: flex-end; height: 120px; margin: 8px 0 6px 0; }
.chart-row .bar { flex: 1; border-radius: 4px 4px 0 0; min-height: 6px;
  background: linear-gradient(180deg, {primary}, {primary_light}); }
.chart-row .bar.bar-hot { background: linear-gradient(180deg, {accent}, {accent_light}); }
.chart-labels { display: flex; gap: 8px; margin-top: 2px; }
.chart-labels span { flex: 1; text-align: center; font-size: 12px; color: {text_secondary}; }
.stat-inline { display: flex; gap: 24px; margin-top: 12px; padding-top: 12px; border-top: 1px solid {border}; }
.stat-inline .item { flex: 1; text-align: center; }
.stat-inline .item .v { font-size: 18px; font-weight: 800; color: {primary}; }
.stat-inline .item .l { font-size: 12px; color: {text_secondary}; margin-top: 2px; }
```

> **硬要求**：条形数 = 标签数 = 数据项数一一对应；每个条形 height% = 数值/最大值 × 100%。

## 五、表格模板（.table，打印态稳定分页）

```css
.table-wrap { width: 100%; overflow: hidden; border-radius: 12px; border: 1px solid {border}; margin-top: 8px; }
table.table { width: 100%; border-collapse: collapse; font-size: 14px; }
table.table thead th {
  background: linear-gradient(135deg, {header_grad_a}, {header_grad_b});
  color: {text}; border-bottom: 2px solid {accent}; padding: 12px 14px; text-align: left; font-weight: 700;
  white-space: nowrap;
}
table.table tbody td { padding: 11px 14px; border-bottom: 1px solid {border}; vertical-align: middle; }
table.table tbody tr:nth-child(even) { background: {bg}; }
table.table tbody tr:last-child td { border-bottom: none; }
table.table .tag {
  display: inline-block; padding: 2px 10px; border-radius: 999px; font-size: 12px;
  background: {success_bg}; color: {success_text}; white-space: nowrap;
}
```

> **必须写 `<colgroup>` 指定列宽**（≤8 列）；短内容列 ≥8%；标签列宽 ≥ 标签文字宽度 + 内边距。

## 六、时间线模板（.timeline，li 内描述必须用 p）

```css
.timeline { list-style: none; padding: 0; width: 100%; }
.timeline li {
  position: relative; padding-left: 30px; padding-bottom: 22px;
  border-left: 3px solid {accent_light}; margin-left: 6px;
}
.timeline li:last-child { border-left-color: transparent; padding-bottom: 0; }
.timeline li::before {
  content:''; position: absolute; left: -10px; top: 6px;
  width: 17px; height: 17px; border-radius: 50%;
  background: {accent}; border: 3px solid #fff; box-shadow: 0 0 0 2px {accent};
}
.timeline .tl-time {
  display: inline-block; font-size: 12px; font-weight: 700;
  color: {accent_dark}; background: {accent_light}; padding: 2px 10px; border-radius: 999px;
}
.timeline strong { font-size: 17px; color: {primary}; display: block; margin: 4px 0 2px 0; }
.timeline p { font-size: 14px; color: {text_secondary}; margin: 0; line-height: 1.7; }
```

> **HTML 结构硬要求**：`<li><span class="tl-time">…</span><strong>标题</strong><p>描述</p></li>`（描述必须有 `<p>`）。

## 七、功能列表模板（.feature-list，用户点名的"功能列表"元素）

```css
.feature-list { list-style: none; padding: 0; width: 100%; }
.feature-list li {
  display: flex; gap: 16px; align-items: flex-start;
  padding: 16px 18px; margin-bottom: 12px;
  background: {bg_gradient_a}; border-radius: 12px; border: 1px solid {border};
}
.feature-list li strong { color: {primary}; font-size: 15px; display: block; margin-bottom: 2px; }
.feature-list li p { font-size: 13px; color: {text_secondary}; margin: 0; line-height: 1.6; }
```

---

## 漏斗图组件模板（.funnel-wrap 已注册，防重新发明）

> 流量/转化漏斗用注册类 `.funnel-wrap > .funnel-stage / .funnel-connector`，配内部 `.fs-name` / `.fs-track` / `.fs-bar` / `.fs-val`。逐级条宽按**量级对数映射**（同级内归一），不严格线性——线性会让下层几乎不可见；条宽仅为示意，环节量值与转化率**以标注数值为准**（图注写明）。

```css
.funnel-wrap { margin: 14px 0 4px 0; }
.funnel-stage { display: flex; align-items: center; gap: 12px; }
.funnel-stage .fs-name { flex: 0 0 88px; font-size: 13px; font-weight: 700; color: {text}; text-align: right; }
.funnel-stage .fs-track { flex: 1 1 0; min-width: 0; height: 46px; background: {accent_bg}; border-radius: 8px; }
.funnel-stage .fs-bar {
  height: 46px; margin: 0 auto; border-radius: 8px;
  background: linear-gradient(90deg, {accent_dark}, {accent}, {primary});
  display: flex; align-items: center; justify-content: flex-end; padding-right: 14px;
}
.funnel-stage .fs-bar .fs-val { font-size: 14px; font-weight: 800; color: #ffffff; white-space: nowrap; }
.funnel-connector { display: flex; align-items: center; justify-content: center; gap: 8px; height: 26px; }
.funnel-connector::before { content: ''; width: 1px; height: 100%; background: {accent_dark}; opacity: 0.35; }
.funnel-connector::after  { content: ''; width: 1px; height: 100%; background: {accent_dark}; opacity: 0.35; }
.funnel-connector span { font-size: 12px; font-weight: 700; color: {accent_dark}; background: {accent_light}; padding: 2px 10px; border-radius: 999px; }
```

```html
<div class="funnel-wrap">
  <div class="funnel-stage"><div class="fs-name">曝光 PV</div><div class="fs-track"><div class="fs-bar" style="width:100%;"><span class="fs-val">3.20 亿</span></div></div></div>
  <div class="funnel-connector"><span>点击率 15.0%</span></div>
  <div class="funnel-stage"><div class="fs-name">点击 UV</div><div class="fs-track"><div class="fs-bar" style="width:71.5%;"><span class="fs-val">4,800 万</span></div></div></div>
  <!-- 依此逐级递减，connector 放相邻环节转化率 -->
</div>
```

> 打印防护：`@media print { .funnel-wrap { break-inside: avoid !important; } }`（图表不可跨页腰斩）。

## 九、问题-根因-改进卡模板（复盘/改进场景）

> 附加在语义类 `.card` 上（`class="card problem-card"`），三段式「问题 / 根因 / 改进」，标签配色走共享状态色（warning/danger/success 的 _bg/_text）。2 列网格用 `card-grid[data-cols="2"]`。

```css
.problem-card .pc-head { display: flex; align-items: center; gap: 10px; padding-bottom: 10px; margin-bottom: 12px; border-bottom: 1px dashed {border}; }
.problem-card .pc-no { flex: 0 0 auto; width: 34px; height: 34px; border-radius: 9px; background: linear-gradient(135deg, {primary_dark}, {primary}); color: #ffffff; font-weight: 800; font-size: 14px; display: flex; align-items: center; justify-content: center; }
.problem-card .pc-head strong { flex: 1 1 0; min-width: 0; font-size: 15px; color: {text}; font-weight: 700; line-height: 1.4; }
.problem-card .pc-row { display: flex; gap: 10px; margin-bottom: 10px; font-size: 13px; line-height: 1.7; color: {text}; }
.problem-card .pc-row:last-child { margin-bottom: 0; }
.problem-card .pc-k { flex: 0 0 42px; font-style: normal; font-size: 11px; font-weight: 700; padding: 2px 0; text-align: center; border-radius: 5px; margin-top: 3px; height: fit-content; }
.problem-card .pc-k.lab-q { background: {warning_bg}; color: {warning_text}; }
.problem-card .pc-k.lab-r { background: {danger_bg}; color: {danger_text}; }
.problem-card .pc-k.lab-a { background: {success_bg}; color: {success_text}; }
```

```html
<div class="card problem-card">
  <div class="pc-head"><span class="pc-no">P1</span><strong>问题标题</strong><span class="badge">优先级</span></div>
  <p class="pc-row"><em class="pc-k lab-q">问题</em><span>现象与影响…</span></p>
  <p class="pc-row"><em class="pc-k lab-r">根因</em><span>…</span></p>
  <p class="pc-row"><em class="pc-k lab-a">改进</em><span>…</span></p>
</div>
```

> 打印防护：`@media print { .problem-card { break-inside: avoid !important; } }`（卡内容 ≤半页）。

## 组装说明

1. 按文档需要选择模板段，复制到 `<style>`；
2. 全部 `{color}` 占位符替换为选定调色板真实色值；
3. 不用的模板段可删除（减小体积）；
4. 图标/插画/动效数量按内容自主决定，**不做数量上限**；
5. 所有模板遵守三条安全通道，PDF 原生渲染；装饰在打印态冻结规则下保持完整。

> AI生成
