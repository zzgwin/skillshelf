# 常用 CSS 模板 templates

> **定位**：docx-generator 生成 Word-safe HTML 时可直接复用的 CSS 模板段。目的是让生成端从"从零写 ~2000 行 CSS"变为"复制模板 + 微调配色/尺寸"，显著提速。所有模板基于转 Word 保留的 CSS 特性（色值/边框/背景/布局），降级为预期行为。
> 色值占位符 `{primary}` `{accent}` 等必须替换为选定调色板真实色值（见 palettes.json）。生成时可整体复制到 `<style>`，按文档主题微调。
> 模板数量多少由模型按内容自主决定。

---

## 一、数据条形图模板（.chart-row）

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

## 二、表格模板（.table，转 Word 保真）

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

## 三、时间线模板（.timeline，li 内描述必须用 p）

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

## 四、功能列表模板（.feature-list，用户点名的"功能列表"元素）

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

## 五、胶囊标签模板（.badge/.tag，转 Word 为底色胶囊文本）

```css
.badge { display:inline-block; padding:2px 10px; border-radius:999px; font-size:12px;
  background:{accent_light}; color:{accent_dark}; }
.badge.done { background:{success}; color:#ffffff; }   /* 状态胶囊示例：已完成 */
```

> `.badge`/`.tag` 为注册开放类名（见 class-registry），转换器按 badge_group 降级为底色胶囊文本；status-pill（mode-status 骨架自带）同理。胶囊不可嵌进 heading/h3（见 SKILL.md 生成规则 28「标题内禁嵌胶囊标签」）。

---

## 组装说明

1. 按文档需要选择模板段，复制到 `<style>`；
2. 全部 `{color}` 占位符替换为选定调色板真实色值；
3. 不用的模板段可删除（减小体积）；
4. 所有模板基于转 Word 保留的 CSS 特性，降级为预期，不影响正文。

