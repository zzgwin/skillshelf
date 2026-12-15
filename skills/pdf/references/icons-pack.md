# 矢量图标包 icons-pack（V3）

> **定位**：预置线性矢量图标库 + 开放自创规则。供 LLM 生成 HTML 时按内容检索取用；检索不到贴题语义时按 §4 自创规则现造。
>
> **规模**：10 大类，每类约 10 枚，总数约 100 枚（可多可少，保底 ≥60；宁可少而不凑数，每枚须语义清晰、高频可用）。
>
> **统一视觉基准**：全部图标 `viewBox="0 0 24 24"`、线宽 2、圆角端点（stroke 线性风格）。**同一页面只使用一种图标风格**（线性或填充），不得混用。

---

## 1. 实现方式（唯一安全通道）

所有图标 = **CSS 伪元素 + mask data-URI**（禁止在 DOM 流写装饰性 `<svg>`/`<canvas>`，见 SKILL 装饰铁律）。

**统一 CSS 模板**（把表格中的"片段"嵌入 `{ICON}` 位置即成完整图标类）：

```css
.icon-{名}::before {
  content:''; display:inline-block; width:18px; height:18px; margin-right:8px;
  vertical-align:-3px; background-color: {accent};
  -webkit-mask: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='%23000' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'%3E{ICON}%3C/svg%3E") center/contain no-repeat;
          mask: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='%23000' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'%3E{ICON}%3C/svg%3E") center/contain no-repeat;
}
```

**组装步骤**：
1. 从下方分类表选定语义 → 复制该行"片段"（已 URL 编码，含 `%3C` `%3E`，直接可用，**勿再二次编码**）；
2. 替换模板中两处 `{ICON}`（`-webkit-mask` 与 `mask` 都要替换）；
3. 类名 `icon-{名}` 按需改；`{accent}` 替换为调色板真实色值（占位符替换规则与骨架一致）；
4. HTML 中给目标元素加对应 class（如 `<span class="icon-doc"></span>` 或挂在 `<h3>` 上）。

**完整示例**（icon-check，展示格式，非内容示例）：

```css
.icon-check::before {
  content:''; display:inline-block; width:18px; height:18px; margin-right:8px;
  vertical-align:-3px; background-color: #2f6bff;
  -webkit-mask: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='%23000' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='M20 6 9 17l-5-5'/%3E%3C/svg%3E") center/contain no-repeat;
          mask: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='%23000' stroke-width='2' stroke-linecap='round' stroke-linejoin='round'%3E%3Cpath d='M20 6 9 17l-5-5'/%3E%3C/svg%3E") center/contain no-repeat;
}
```

**要点**：
- 填色可为纯色（`background-color`）或调色板三色渐变（`background-image: linear-gradient`，模板见 §6.1），随调色板主题色走；
- 章节/列表/卡片标题级图标默认按 §6「呈现规范」输出：芯片托底 + 渐变/双色填色，不再单色裸图标贴文字（2026-10-22 v4）；
- 尺寸通过 `width/height` 调整（常用 16/18/20px，保持正方形）；
- 图标旁必须有文字标签（图标辅助识别，不独立承载信息——见 aesthetics-guide §3）。
- **mask 语法防错（强制，2026-11-05 事故）**：`mask`/`-webkit-mask` 简写可带 `center/contain no-repeat`；若用 `mask-image`/`-webkit-mask-image`，**只接 URL**，定位/尺寸/重复必须另写 `mask-position/size/repeat`。写成 `mask-image: url("...") center/contain no-repeat` 属非法值，整条被忽略、遮罩失效，图标退化为方块。

---

## 2. 预置图标总目录

| 大类 | 覆盖场景 |
|---|---|
| ① 数据图表 | 数据报告、经营简报、指标看板 |
| ② 文档内容 | 方案、报告、合同、资料整理 |
| ③ 技术系统 | 技术方案、架构说明、安全产品 |
| ④ 业务流程 | 流程说明、项目管理、交付验收 |
| ⑤ 状态信号 | 周报、进度汇报、事故报告 |
| ⑥ 人物协作 | 团队介绍、协作机制、客服支持 |
| ⑦ 时间进度 | 排期计划、里程碑、复盘 |
| ⑧ 财务指标 | 预算、营收、投资、成本 |
| ⑨ 地点设备 | 终端分布、运维监控、物联场景 |
| ⑩ 通用 | 目标、提示、检索、权限等通用语义 |

---

## 3. 预置图标清单（按大类）

### ① 数据图表

| 类名 | 语义 | data-URI 片段（嵌入模板 {ICON}） |
|---|---|---|
| icon-chart-bar | 柱状图/数量对比 | `%3Cpath d='M3 3v18h18'/%3E%3Cpath d='M18 17V9'/%3E%3Cpath d='M13 17V5'/%3E%3Cpath d='M8 17v-3'/%3E` |
| icon-chart-line | 折线图/趋势 | `%3Cpath d='M3 3v18h18'/%3E%3Cpath d='m19 9-5 5-4-4-3 3'/%3E` |
| icon-chart-pie | 饼图/占比 | `%3Cpath d='M21.21 15.89A10 10 0 1 1 8 2.83'/%3E%3Cpath d='M22 12A10 10 0 0 0 12 2v10z'/%3E` |
| icon-table | 表格/明细 | `%3Crect width='18' height='18' x='3' y='3' rx='2'/%3E%3Cpath d='M3 9h18'/%3E%3Cpath d='M3 15h18'/%3E%3Cpath d='M9 3v18'/%3E%3Cpath d='M15 3v18'/%3E` |
| icon-gauge | 仪表盘/指标值 | `%3Cpath d='m12 14 4-4'/%3E%3Cpath d='M3.34 19a10 10 0 1 1 17.32 0'/%3E` |
| icon-trend-up | 上升/增长趋势 | `%3Cpath d='M22 7 13.5 15.5 8.5 10.5 2 17'/%3E%3Cpath d='M16 7h6v6'/%3E` |
| icon-trend-down | 下降/回落趋势 | `%3Cpath d='M22 17 13.5 8.5 8.5 13.5 2 7'/%3E%3Cpath d='M16 17h6v-6'/%3E` |
| icon-distribution | 分布/散点 | `%3Ccircle cx='7' cy='8' r='2'/%3E%3Ccircle cx='17' cy='6' r='2'/%3E%3Ccircle cx='12' cy='16' r='2'/%3E%3Ccircle cx='6' cy='18' r='2'/%3E%3Ccircle cx='18' cy='17' r='2'/%3E` |
| icon-aggregate | 汇总/汇聚 | `%3Ccircle cx='18' cy='18' r='3'/%3E%3Ccircle cx='6' cy='6' r='3'/%3E%3Cpath d='M6 21V9a9 9 0 0 0 9 9'/%3E` |
| icon-compare | 对比/权衡 | `%3Cpath d='m16 16 3-8 3 8c-.87.65-1.92 1-3 1s-2.13-.35-3-1Z'/%3E%3Cpath d='m2 16 3-8 3 8c-.87.65-1.92 1-3 1s-2.13-.35-3-1Z'/%3E%3Cpath d='M7 21h10'/%3E%3Cpath d='M12 3v18'/%3E%3Cpath d='M3 7h2c2 0 5-1 7-2 2 1 5 2 7 2h2'/%3E` |

### ② 文档内容

| 类名 | 语义 | data-URI 片段（嵌入模板 {ICON}） |
|---|---|---|
| icon-doc | 文档/文件 | `%3Cpath d='M13 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z'/%3E%3Cpath d='M13 2v7h7'/%3E` |
| icon-report | 报告/含文字页 | `%3Cpath d='M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z'/%3E%3Cpath d='M14 2v6h6'/%3E%3Cpath d='M16 13H8'/%3E%3Cpath d='M16 17H8'/%3E%3Cpath d='M10 9H8'/%3E` |
| icon-contract | 合同/协议已签 | `%3Cpath d='M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z'/%3E%3Cpath d='M14 2v6h6'/%3E%3Cpath d='m9 15 2 2 4-4'/%3E` |
| icon-plan | 方案/计划清单 | `%3Crect width='8' height='4' x='8' y='2' rx='1'/%3E%3Cpath d='M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2'/%3E%3Cpath d='M12 11h4'/%3E%3Cpath d='M12 16h4'/%3E%3Cpath d='M8 11h.01'/%3E%3Cpath d='M8 16h.01'/%3E` |
| icon-edit | 编辑/修改 | `%3Cpath d='M12 20h9'/%3E%3Cpath d='M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4Z'/%3E` |
| icon-note | 批注/便签 | `%3Cpath d='M16 3H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h11l5-5V5a2 2 0 0 0-2-2Z'/%3E%3Cpath d='M15 3v4a2 2 0 0 0 2 2h4'/%3E%3Cpath d='M8 13h1'/%3E%3Cpath d='M8 17h5'/%3E` |
| icon-folder | 文件夹/归档目录 | `%3Cpath d='M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z'/%3E` |
| icon-book | 资料书/知识库 | `%3Cpath d='M2 3h6a4 4 0 0 1 4 4v14a3 3 0 0 0-3-3H2z'/%3E%3Cpath d='M22 3h-6a4 4 0 0 0-4 4v14a3 3 0 0 1 3-3h7z'/%3E` |
| icon-draft | 草稿/手写 | `%3Cpath d='M17 3a2.85 2.83 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5Z'/%3E%3Cpath d='m15 5 4 4'/%3E` |
| icon-archive | 归档/存储箱 | `%3Cpath d='M21 8v13H3V8'/%3E%3Crect width='18' height='5' x='3' y='3' rx='1'/%3E%3Cpath d='M10 12h4'/%3E` |

### ③ 技术系统

| 类名 | 语义 | data-URI 片段（嵌入模板 {ICON}） |
|---|---|---|
| icon-cloud | 云/云服务 | `%3Cpath d='M17.5 19H9a7 7 0 1 1 6.71-9h1.79a4.5 4.5 0 1 1 0 9Z'/%3E` |
| icon-server | 服务器/算力 | `%3Crect width='20' height='8' x='2' y='2' rx='2'/%3E%3Crect width='20' height='8' x='2' y='14' rx='2'/%3E%3Cpath d='M6 6h.01'/%3E%3Cpath d='M6 18h.01'/%3E` |
| icon-database | 数据库/数据资产 | `%3Cellipse cx='12' cy='5' rx='9' ry='3'/%3E%3Cpath d='M21 12c0 1.66-4 3-9 3s-9-1.34-9-3'/%3E%3Cpath d='M3 5v14c0 1.66 4 3 9 3s9-1.34 9-3V5'/%3E` |
| icon-code | 代码/开发 | `%3Cpath d='m16 18 6-6-6-6'/%3E%3Cpath d='m8 6-6 6 6 6'/%3E` |
| icon-api | 接口/API | `%3Cpath d='M12 22v-5'/%3E%3Cpath d='M9 8V2'/%3E%3Cpath d='M15 8V2'/%3E%3Cpath d='M18 8v5a6 6 0 0 1-12 0V8z'/%3E` |
| icon-deploy | 部署/上线 | `%3Cpath d='M4 14.9A7 7 0 1 1 15.71 8h1.79a4.5 4.5 0 0 1 2.5 8.24'/%3E%3Cpath d='M12 12v9'/%3E%3Cpath d='m16 16-4-4-4 4'/%3E` |
| icon-shield | 安全/防护 | `%3Cpath d='M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z'/%3E` |
| icon-network | 网络/节点拓扑 | `%3Ccircle cx='12' cy='5' r='2'/%3E%3Ccircle cx='5' cy='19' r='2'/%3E%3Ccircle cx='19' cy='19' r='2'/%3E%3Cpath d='M12 7v4'/%3E%3Cpath d='M11 13 6 17'/%3E%3Cpath d='m13 13 5 4'/%3E` |
| icon-chip | 芯片/算力核心 | `%3Crect width='16' height='16' x='4' y='4' rx='2'/%3E%3Crect width='6' height='6' x='9' y='9'/%3E%3Cpath d='M15 2v2'/%3E%3Cpath d='M15 20v2'/%3E%3Cpath d='M2 15h2'/%3E%3Cpath d='M2 9h2'/%3E%3Cpath d='M20 15h2'/%3E%3Cpath d='M20 9h2'/%3E%3Cpath d='M9 2v2'/%3E%3Cpath d='M9 20v2'/%3E` |
| icon-bot | 智能体/AI 机器人 | `%3Cpath d='M12 8V4H8'/%3E%3Crect width='16' height='12' x='4' y='8' rx='2'/%3E%3Cpath d='M2 14h2'/%3E%3Cpath d='M20 14h2'/%3E%3Cpath d='M15 13v2'/%3E%3Cpath d='M9 13v2'/%3E` |

### ④ 业务流程

| 类名 | 语义 | data-URI 片段（嵌入模板 {ICON}） |
|---|---|---|
| icon-flow | 流程/分支流转 | `%3Ccircle cx='12' cy='18' r='3'/%3E%3Ccircle cx='6' cy='6' r='3'/%3E%3Ccircle cx='18' cy='6' r='3'/%3E%3Cpath d='M18 9v2a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2V9'/%3E%3Cpath d='M12 12v3'/%3E` |
| icon-step | 步骤/推进 | `%3Cpath d='m6 17 5-5-5-5'/%3E%3Cpath d='m13 17 5-5-5-5'/%3E` |
| icon-approve | 审批/通过 | `%3Ccircle cx='12' cy='12' r='9'/%3E%3Cpath d='m8 12 3 3 5-6'/%3E` |
| icon-merge | 协同/汇入 | `%3Ccircle cx='18' cy='18' r='3'/%3E%3Ccircle cx='6' cy='6' r='3'/%3E%3Cpath d='M6 21V9a9 9 0 0 0 9 9'/%3E` |
| icon-handover | 交付/包裹 | `%3Cpath d='M21 8a2 2 0 0 0-1-1.73l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.73l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16Z'/%3E%3Cpath d='m3.3 7 8.7 5 8.7-5'/%3E%3Cpath d='M12 22V12'/%3E` |
| icon-checklist | 清单/验收项 | `%3Cpath d='m9 11 2 2 4-4'/%3E%3Cpath d='M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11'/%3E` |
| icon-integrate | 集成/拼接 | `%3Cpath d='M8 3H5a2 2 0 0 0-2 2v3'/%3E%3Cpath d='M16 3h3a2 2 0 0 1 2 2v3'/%3E%3Cpath d='M8 21H5a2 2 0 0 1-2-2v-3'/%3E%3Cpath d='M16 21h3a2 2 0 0 0 2-2v-3'/%3E%3Crect width='8' height='8' x='8' y='8' rx='1'/%3E` |
| icon-optimize | 优化/调优 | `%3Cpath d='M4 21v-7'/%3E%3Cpath d='M4 10V3'/%3E%3Cpath d='M12 21v-9'/%3E%3Cpath d='M12 8V3'/%3E%3Cpath d='M20 21v-5'/%3E%3Cpath d='M20 12V3'/%3E%3Cpath d='M2 14h4'/%3E%3Cpath d='M10 8h4'/%3E%3Cpath d='M18 16h4'/%3E` |
| icon-iterate | 迭代/循环 | `%3Cpath d='M17 1l4 4-4 4'/%3E%3Cpath d='M3 11V9a4 4 0 0 1 4-4h14'/%3E%3Cpath d='m7 23-4-4 4-4'/%3E%3Cpath d='M21 13v2a4 4 0 0 1-4 4H3'/%3E` |
| icon-workflow | 工作流/衔接 | `%3Crect width='8' height='8' x='3' y='3' rx='2'/%3E%3Cpath d='M7 11v4a2 2 0 0 0 2 2h4'/%3E%3Crect width='8' height='8' x='13' y='13' rx='2'/%3E` |

### ⑤ 状态信号

| 类名 | 语义 | data-URI 片段（嵌入模板 {ICON}） |
|---|---|---|
| icon-check | 完成/勾选 | `%3Cpath d='M20 6 9 17l-5-5'/%3E` |
| icon-progress | 进行中 | `%3Ccircle cx='12' cy='12' r='9'/%3E%3Cpath d='M12 3a9 9 0 0 1 9 9'/%3E` |
| icon-risk | 风险/警示三角 | `%3Cpath d='m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3Z'/%3E%3Cpath d='M12 9v4'/%3E%3Cpath d='M12 17h.01'/%3E` |
| icon-warning | 警告/注意 | `%3Ccircle cx='12' cy='12' r='10'/%3E%3Cpath d='M12 8v4'/%3E%3Cpath d='M12 16h.01'/%3E` |
| icon-success | 成功达成 | `%3Ccircle cx='12' cy='12' r='10'/%3E%3Cpath d='m8 12 3 3 5-6'/%3E` |
| icon-blocked | 阻塞/未通过 | `%3Ccircle cx='12' cy='12' r='10'/%3E%3Cpath d='m15 9-6 6'/%3E%3Cpath d='m9 9 6 6'/%3E` |
| icon-pending | 待办/等待 | `%3Cpath d='M5 22h14'/%3E%3Cpath d='M5 2h14'/%3E%3Cpath d='M17 22v-4.17a2 2 0 0 0-.59-1.42L12 12l-4.41 4.41A2 2 0 0 0 7 17.83V22'/%3E%3Cpath d='M7 2v4.17a2 2 0 0 0 .59 1.42L12 12l4.41-4.41A2 2 0 0 0 17 6.17V2'/%3E` |
| icon-todo | 待办清单 | `%3Cpath d='m3 7 2 2 4-4'/%3E%3Cpath d='m3 17 2 2 4-4'/%3E%3Cpath d='M13 6h8'/%3E%3Cpath d='M13 12h8'/%3E%3Cpath d='M13 18h8'/%3E` |
| icon-reminder | 提醒/通知 | `%3Cpath d='M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9'/%3E%3Cpath d='M10.3 21a1.94 1.94 0 0 0 3.4 0'/%3E` |
| icon-done | 已完成双勾 | `%3Cpath d='M18 6 7 17l-5-5'/%3E%3Cpath d='m22 10-7.5 7.5L13 16'/%3E` |

### ⑥ 人物协作

| 类名 | 语义 | data-URI 片段（嵌入模板 {ICON}） |
|---|---|---|
| icon-user | 用户/个人 | `%3Cpath d='M19 21v-2a4 4 0 0 0-4-4H9a4 4 0 0 0-4 4v2'/%3E%3Ccircle cx='12' cy='7' r='4'/%3E` |
| icon-team | 团队/多人 | `%3Cpath d='M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2'/%3E%3Ccircle cx='9' cy='7' r='4'/%3E%3Cpath d='M22 21v-2a4 4 0 0 0-3-3.87'/%3E%3Cpath d='M16 3.13a4 4 0 0 1 0 7.75'/%3E` |
| icon-user-plus | 新增成员/扩编 | `%3Cpath d='M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2'/%3E%3Ccircle cx='9' cy='7' r='4'/%3E%3Cpath d='M19 8v6'/%3E%3Cpath d='M22 11h-6'/%3E` |
| icon-user-check | 已认证/实名 | `%3Cpath d='M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2'/%3E%3Ccircle cx='9' cy='7' r='4'/%3E%3Cpath d='m16 11 2 2 4-4'/%3E` |
| icon-contact | 沟通/会话 | `%3Cpath d='M21 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.38 8.38 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8v.5z'/%3E` |
| icon-feedback | 反馈/好评 | `%3Cpath d='M7 10v12'/%3E%3Cpath d='M15 5.88 14 10h5.83a2 2 0 0 1 1.92 2.56l-2.33 8A2 2 0 0 1 17.5 22H4a2 2 0 0 1-2-2v-8a2 2 0 0 1 2-2h2.76a2 2 0 0 0 1.79-1.11L12 2h0a3.13 3.13 0 0 1 3 3.88Z'/%3E` |
| icon-profile | 档案/名片 | `%3Crect width='18' height='18' x='3' y='3' rx='2'/%3E%3Ccircle cx='12' cy='10' r='2.5'/%3E%3Cpath d='M8 18c.8-2.2 2.3-3.5 4-3.5s3.2 1.3 4 3.5'/%3E` |
| icon-support | 客服/支持 | `%3Cpath d='M3 14v-3a9 9 0 0 1 18 0v3'/%3E%3Crect width='4' height='6' x='3' y='14' rx='2'/%3E%3Crect width='4' height='6' x='17' y='14' rx='2'/%3E` |
| icon-role | 角色/岗位/职务 | `%3Crect width='20' height='14' x='2' y='7' rx='2'/%3E%3Cpath d='M16 21V5a2 2 0 0 0-2-2h-4a2 2 0 0 0-2 2v16'/%3E` |
| icon-audience | 受众/群体 | `%3Ccircle cx='8' cy='9' r='3'/%3E%3Ccircle cx='16' cy='9' r='3'/%3E%3Cpath d='M2 20c0-2.8 2.7-4.5 6-4.5S14 17.2 14 20'/%3E%3Cpath d='M14 20c0-2.8 2.7-4.5 6-4.5'/%3E` |

### ⑦ 时间进度

| 类名 | 语义 | data-URI 片段（嵌入模板 {ICON}） |
|---|---|---|
| icon-clock | 时间/时刻 | `%3Ccircle cx='12' cy='12' r='10'/%3E%3Cpath d='M12 6v6l4 2'/%3E` |
| icon-calendar | 日历/日期 | `%3Crect width='18' height='18' x='3' y='4' rx='2'/%3E%3Cpath d='M16 2v4'/%3E%3Cpath d='M8 2v4'/%3E%3Cpath d='M3 10h18'/%3E` |
| icon-milestone | 里程碑/旗帜 | `%3Cpath d='M4 15s1-1 4-1 5 2 8 2 4-1 4-1V3s-1 1-4 1-5-2-8-2-4 1-4 1z'/%3E%3Cpath d='M4 22v-7'/%3E` |
| icon-cycle | 周期/循环往复 | `%3Ccircle cx='12' cy='12' r='9'/%3E%3Cpath d='M15.5 8.5A5 5 0 1 0 17 12'/%3E%3Cpath d='M17 4v4h-4'/%3E` |
| icon-deadline | 截止/限期 | `%3Crect width='16' height='16' x='3' y='4' rx='2'/%3E%3Cpath d='M14 2v4'/%3E%3Cpath d='M8 2v4'/%3E%3Cpath d='M3 10h16'/%3E%3Cpath d='M12 13v2l1.5 1'/%3E` |
| icon-schedule | 排程/计划表 | `%3Crect width='18' height='18' x='3' y='3' rx='2'/%3E%3Cpath d='M3 9h18'/%3E%3Cpath d='M9 3v18'/%3E%3Cpath d='M13 13h4'/%3E%3Cpath d='M13 17h3'/%3E` |
| icon-history | 历史/回溯 | `%3Cpath d='M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8'/%3E%3Cpath d='M3 3v5h5'/%3E%3Cpath d='M12 7v5l3 3'/%3E` |
| icon-period | 阶段/分层周期 | `%3Cpath d='M3 5h18v6H3z'/%3E%3Cpath d='M3 13h12v6H3z'/%3E` |
| icon-timer | 计时/耗时 | `%3Cpath d='M10 2h4'/%3E%3Cpath d='m12 14 3-3'/%3E%3Ccircle cx='12' cy='14' r='8'/%3E` |
| icon-alarm | 闹钟/预警时间 | `%3Ccircle cx='12' cy='13' r='8'/%3E%3Cpath d='M12 9v4l2 2'/%3E%3Cpath d='M5 3 4 5'/%3E%3Cpath d='m19 3 1 2'/%3E` |

### ⑧ 财务指标

| 类名 | 语义 | data-URI 片段（嵌入模板 {ICON}） |
|---|---|---|
| icon-money | 金额/资金 | `%3Cpath d='M12 2v20'/%3E%3Cpath d='M17 5H9.5a3.5 3.5 0 0 0 0 7h5a3.5 3.5 0 0 1 0 7H6'/%3E` |
| icon-percent | 百分比/费率 | `%3Cpath d='M19 5 5 19'/%3E%3Ccircle cx='6.5' cy='6.5' r='2.5'/%3E%3Ccircle cx='17.5' cy='17.5' r='2.5'/%3E` |
| icon-cost | 成本/开支 | `%3Ccircle cx='12' cy='12' r='9'/%3E%3Cpath d='M8 12h8'/%3E` |
| icon-revenue | 营收/流水 | `%3Ccircle cx='9' cy='9' r='6'/%3E%3Ccircle cx='15' cy='15' r='6'/%3E` |
| icon-growth | 增长/爬坡 | `%3Cpath d='M4 20h4v-6h4v-4h4V6h4'/%3E` |
| icon-budget | 预算/钱包 | `%3Cpath d='M21 12V7H5a2 2 0 0 1 0-4h14v4'/%3E%3Cpath d='M3 5v14a2 2 0 0 0 2 2h16v-5'/%3E%3Cpath d='M18 12a2 2 0 0 0 0 4h4v-4Z'/%3E` |
| icon-profit | 利润/增益 | `%3Ccircle cx='12' cy='12' r='9'/%3E%3Cpath d='M12 8v8'/%3E%3Cpath d='M8 12h8'/%3E` |
| icon-invest | 投资/培育成长 | `%3Cpath d='M12 22v-8'/%3E%3Cpath d='M12 14c-4 0-6-3-6-7 4 0 6 3 6 7z'/%3E%3Cpath d='M12 14c4 0 6-3 6-7-4 0-6 3-6 7z'/%3E` |
| icon-price | 价格/标签 | `%3Cpath d='M12 2H2v10l9.29 9.29a1 1 0 0 0 1.42 0l8.58-8.58a1 1 0 0 0 0-1.42z'/%3E%3Ccircle cx='7' cy='7' r='1.5'/%3E` |
| icon-wallet | 账户/卡 | `%3Crect width='20' height='14' x='2' y='5' rx='2'/%3E%3Cpath d='M2 10h20'/%3E` |

### ⑨ 地点设备

| 类名 | 语义 | data-URI 片段（嵌入模板 {ICON}） |
|---|---|---|
| icon-location | 位置/地域 | `%3Cpath d='M21 10c0 7-9 13-9 13s-9-6-9-13a9 9 0 0 1 18 0z'/%3E%3Ccircle cx='12' cy='10' r='3'/%3E` |
| icon-device | 终端/显示器 | `%3Crect width='20' height='14' x='2' y='3' rx='2'/%3E%3Cpath d='M8 21h8'/%3E%3Cpath d='M12 17v4'/%3E` |
| icon-terminal | 命令行/操作台 | `%3Cpath d='m4 17 6-6-6-6'/%3E%3Cpath d='M12 19h8'/%3E` |
| icon-signal | 信号/无线波 | `%3Cpath d='M4.9 19.1C1 15.2 1 8.8 4.9 4.9'/%3E%3Cpath d='M7.8 16.2c-2.3-2.3-2.3-6.1 0-8.5'/%3E%3Ccircle cx='12' cy='12' r='2'/%3E%3Cpath d='M16.2 7.8c2.3 2.3 2.3 6.1 0 8.5'/%3E%3Cpath d='M19.1 4.9C23 8.8 23 15.2 19.1 19.1'/%3E` |
| icon-smart | 手机/移动端 | `%3Crect width='14' height='20' x='5' y='2' rx='2'/%3E%3Cpath d='M12 18h.01'/%3E` |
| icon-iot | 物联/设备组网 | `%3Ccircle cx='12' cy='12' r='2'/%3E%3Ccircle cx='4' cy='6' r='1.5'/%3E%3Ccircle cx='20' cy='6' r='1.5'/%3E%3Ccircle cx='4' cy='18' r='1.5'/%3E%3Ccircle cx='20' cy='18' r='1.5'/%3E%3Cpath d='M5.3 6.8 10.5 11M18.7 6.8 13.5 11M5.3 17.2 10.5 13M18.7 17.2 13.5 13'/%3E` |
| icon-site | 站点/楼宇 | `%3Crect width='16' height='20' x='4' y='2' rx='1'/%3E%3Cpath d='M9 22v-4h6v4'/%3E%3Cpath d='M8 6h2'/%3E%3Cpath d='M14 6h2'/%3E%3Cpath d='M8 10h2'/%3E%3Cpath d='M14 10h2'/%3E%3Cpath d='M8 14h2'/%3E%3Cpath d='M14 14h2'/%3E` |
| icon-gateway | 网关/路由 | `%3Crect width='20' height='8' x='2' y='14' rx='2'/%3E%3Cpath d='M6 10c1-1.5 3-2.5 6-2.5s5 1 6 2.5'/%3E%3Cpath d='M8.5 6.5C9.5 5.5 10.7 5 12 5s2.5.5 3.5 1.5'/%3E%3Ccircle cx='12' cy='18' r='1'/%3E` |
| icon-eye | 监控/观测 | `%3Cpath d='M1 12s4-8 11-8 11 8 11 8-4 8-11 8-11-8-11-8z'/%3E%3Ccircle cx='12' cy='12' r='3'/%3E` |
| icon-sensor | 传感/雷达探测 | `%3Cpath d='M12 12 5 19'/%3E%3Ccircle cx='12' cy='12' r='2'/%3E%3Cpath d='M8 8a6 6 0 0 1 8 0'/%3E%3Cpath d='M5.5 5.5a10 10 0 0 1 13 0'/%3E` |

### ⑩ 通用

| 类名 | 语义 | data-URI 片段（嵌入模板 {ICON}） |
|---|---|---|
| icon-target | 目标/靶心 | `%3Ccircle cx='12' cy='12' r='10'/%3E%3Ccircle cx='12' cy='12' r='6'/%3E%3Ccircle cx='12' cy='12' r='2'/%3E` |
| icon-bulb | 想法/洞察 | `%3Cpath d='M9 18h6'/%3E%3Cpath d='M10 22h4'/%3E%3Cpath d='M12 2a7 7 0 0 0-4 12.7c.6.5 1 1.4 1 2.3h6c0-.9.4-1.8 1-2.3A7 7 0 0 0 12 2z'/%3E` |
| icon-search | 搜索/检索 | `%3Ccircle cx='11' cy='11' r='8'/%3E%3Cpath d='m21 21-4.35-4.35'/%3E` |
| icon-star | 重点/推荐 | `%3Cpath d='M12 2l3.09 6.26L22 9.27l-5 4.87L18.18 21 12 17.77 5.82 21 7 14.14 2 9.27l6.91-1.01z'/%3E` |
| icon-lock | 权限/锁定 | `%3Crect width='18' height='11' x='3' y='11' rx='2'/%3E%3Cpath d='M7 11V7a5 5 0 0 1 10 0v4'/%3E` |
| icon-alert | 警示/告警块 | `%3Crect width='18' height='18' x='3' y='3' rx='2'/%3E%3Cpath d='M12 8v5'/%3E%3Cpath d='M12 16.5h.01'/%3E` |
| icon-info | 信息/说明 | `%3Ccircle cx='12' cy='12' r='10'/%3E%3Cpath d='M12 11v5'/%3E%3Cpath d='M12 8h.01'/%3E` |
| icon-help | 帮助/疑问 | `%3Ccircle cx='12' cy='12' r='10'/%3E%3Cpath d='M9.09 9a3 3 0 0 1 5.83 1c0 2-3 3-3 3'/%3E%3Cpath d='M12 17h.01'/%3E` |
| icon-link | 关联/链接 | `%3Cpath d='M10 13a5 5 0 0 0 7.54.54l3-3a5 5 0 0 0-7.07-7.07l-1.72 1.71'/%3E%3Cpath d='M14 11a5 5 0 0 0-7.54-.54l-3 3a5 5 0 0 0 7.07 7.07l1.71-1.71'/%3E` |
| icon-setting | 设置/配置 | `%3Ccircle cx='12' cy='12' r='3'/%3E%3Cpath d='M12 2v3'/%3E%3Cpath d='M12 19v3'/%3E%3Cpath d='M2 12h3'/%3E%3Cpath d='M19 12h3'/%3E%3Cpath d='m4.9 4.9 2.1 2.1'/%3E%3Cpath d='m17 17 2.1 2.1'/%3E%3Cpath d='m19.1 4.9-2.1 2.1'/%3E%3Cpath d='m7 17-2.1 2.1'/%3E` |

---

## 4. 自创图标规则（开放）

预置包语义不贴题时（近义硬凑不如现造），按以下规则自创：

### 4.1 设计基准（必须遵守，保证与预置风格统一）

| 项 | 基准 |
|---|---|
| 画布 | `viewBox="0 0 24 24"`，图形元素控制在 2~10 个坐标区间内 |
| 线宽 | `stroke-width="2"`，`fill="none"`（线性风格，不用实心填充） |
| 端点 | `stroke-linecap="round"` + `stroke-linejoin="round"` |
| 构图 | 简洁可辨——闭眼 0.5 秒能认出语义；单图标 2~8 个子元素为宜 |
| 命名 | `icon-<英文语义>`（小写连字符，全库唯一） |

### 4.2 编码规则（data-URI 转换）

自创轮廓写好后，按下表编码再嵌模板（与预置片段同格式）：

| 原字符 | 编码 |
|---|---|
| `<` | `%3C` |
| `>` | `%3E` |
| `#` | `%23` |
| `"` | 改用单引号 `'`（data-URI 内统一单引号） |
| 空格 | 保留原样即可 |

示例：`<path d="M4 12h16"/>` → `%3Cpath d='M4 12h16'/%3E`

### 4.3 铁律（违反会破坏打印防护与生态互通约定）

1. 自创图标**只允许**进 CSS `mask` / 背景属性（data-URI 字符串），**禁止**把 `<svg>` 元素写进 DOM 流；
2. 图标旁必须配文字标签（不独立承载信息）；
3. 自创后自查：`<style>` 中能搜到 `.icon-{名}` 选择器、HTML 中使用的 class 与之一致（SKILL 生成规则第 10 条）。

### 4.4 回流沉淀

自创图标若语义通用（其他文档也用得上），在生成 HTML 的同时可建议把它补充进本文件对应大类（对话中说明即可，由用户确认后固化），逐步把高频自创沉淀为预置。

---

## 5. 使用密度提醒

- 图标是"辅助识别"，不是"装饰填空"——每个图标必须挂在一个有文字语义的元素上（标题/标签项）；
- 同屏图标风格与尺寸统一（同一字号层级用同一尺寸）；
- 密度克制：装饰档位为"简洁"时不使用图标；"标准"仅关键节点使用；"丰富"可逐节使用——具体取舍按 `aesthetics-guide.md` §3 判定问题执行。
- **选图语义必须精确匹配（强制，2026-10-21 事故固化）**：图标必须能**直接指代**其旁文字的核心语义（如"超长待机"→时钟/计时器、"里程碑/阶段"→旗帜）；预选不到贴题图标时按 §4 自创，**禁止用近义或大意象图标硬顶**（曾以"里程碑"旗帜配"超长待机 60 天"，语义错贴误导阅读）。只有图标没有文字兜底时，错贴图标直接误导阅读。
- **呈现规范（v4，2026-10-22）**：章节/列表级图标默认走 §6（芯片托底 + 渐变/双色）；行内 16~18px 小图标可保留纯色；同组并列图标同档同填色，不混用。

---

## 6. 图标呈现规范（v4，2026-10-22）

> 背景：用户反馈「单色平涂图标丑」。mask 通道只能一种 `background-color` 纯色填色是最观的根源。本章三板斧（渐变/双色/芯片）全部仍走 mask 伪元素安全通道，PDF 原生渲染保留。

### 6.1 渐变填色（成本最低，先上这招）

mask 通道裁剪的是 background，把纯色换成三色渐变即可，全部取调色板色位：

```css
.icon-x::before {
  background-image: linear-gradient(150deg, {primary} 15%, {primary_dark} 55%, {accent} 100%);
}
```

- 并列图标必须用同一条渐变（aesthetics §5-1 配色一致）；
- 渐变角度 150deg 起步（左上→右下），深色端在上；
- 可与 §1 统一 CSS 模板直接叠加，无结构改动。

### 6.2 双色分层（叠两层 mask，点睛质感）

一枚图标两层皮：`::before` 底层轮廓（主色/中调）+ `::after` 细节点睛（辅色金色）。结构与模板：

```css
.ic2 { position: relative; display: inline-block; width: 26px; height: 26px; }
.ic2::before, .ic2::after { content: ''; position: absolute; inset: 0;
  -webkit-mask-position: center; -webkit-mask-repeat: no-repeat; -webkit-mask-size: contain;
  mask-position: center; mask-repeat: no-repeat; mask-size: contain; }
.ic2::before { background: {primary}; }   /* 底层：主色/中调 */
.ic2::after  { background: {accent}; }    /* 细节：辅色点睛 */
/* 每枚两行 mask 定义，片段查下表，替换模板两处 {BASE}/{DETAIL}（同 §1 组装） */
.ic2-user::before { -webkit-mask-image: url("data:image/svg+xml,...{BASE}..."); mask-image: url("data:image/svg+xml,...{BASE}..."); }
.ic2-user::after  { -webkit-mask-image: url("data:image/svg+xml,...{DETAIL}..."); mask-image: url("data:image/svg+xml,...{DETAIL}..."); }
```

**双色片段表（20 枚高频，data-URI 片段，嵌入 §1 同款 svg 根模板）**：

| 类名 | 底层片段 BASE（主色） | 细节片段 DETAIL（辅色） |
|---|---|---|
| ic2-user | `%3Cpath d='M19 21v-2a4 4 0 0 0-4-4H9a4 4 0 0 0-4 4v2'/%3E%3Ccircle cx='12' cy='7' r='4'/%3E` | `%3Ccircle cx='12' cy='7' r='3' fill='%23000' stroke='none'/%3E` |
| ic2-target | `%3Ccircle cx='12' cy='12' r='10'/%3E%3Ccircle cx='12' cy='12' r='6'/%3E` | `%3Ccircle cx='12' cy='12' r='2.5' fill='%23000' stroke='none'/%3E` |
| ic2-milestone | `%3Cpath d='M4 15s1-1 4-1 5 2 8 2 4-1 4-1V3s-1 1-4 1-5-2-8-2-4 1-4 1z'/%3E` | `%3Cpath d='M4 22v-7' stroke-width='2.4'/%3E` |
| ic2-checklist | `%3Cpath d='M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11'/%3E` | `%3Cpath d='m9 11 2 2 4-4' stroke-width='2.6'/%3E` |
| ic2-gauge | `%3Cpath d='M3.34 19a10 10 0 1 1 17.32 0'/%3E` | `%3Cpath d='m12 14 4-4' stroke-width='2.6'/%3E` |
| ic2-chart-bar | `%3Cpath d='M3 3v18h18'/%3E` | `%3Cpath d='M18 17V9'/%3E%3Cpath d='M13 17V5'/%3E%3Cpath d='M8 17v-3'/%3E` |
| ic2-chart-pie | `%3Cpath d='M21.21 15.89A10 10 0 1 1 8 2.83'/%3E` | `%3Cpath d='M22 12A10 10 0 0 0 12 2v10z'/%3E` |
| ic2-revenue | `%3Ccircle cx='9' cy='9' r='6'/%3E` | `%3Ccircle cx='15' cy='15' r='6'/%3E` |
| ic2-money | `%3Cpath d='M17 5H9.5a3.5 3.5 0 0 0 0 7h5a3.5 3.5 0 0 1 0 7H6'/%3E` | `%3Cpath d='M12 2v20' stroke-width='2.6'/%3E` |
| ic2-percent | `%3Cpath d='M19 5 5 19'/%3E` | `%3Ccircle cx='6.5' cy='6.5' r='2.5'/%3E%3Ccircle cx='17.5' cy='17.5' r='2.5'/%3E` |
| ic2-progress | `%3Ccircle cx='12' cy='12' r='9'/%3E` | `%3Cpath d='M12 3a9 9 0 0 1 9 9' stroke-width='2.6'/%3E` |
| ic2-success | `%3Ccircle cx='12' cy='12' r='10'/%3E` | `%3Cpath d='m8 12 3 3 5-6' stroke-width='2.6'/%3E` |
| ic2-risk | `%3Cpath d='m21.73 18-8-14a2 2 0 0 0-3.48 0l-8 14A2 2 0 0 0 4 21h16a2 2 0 0 0 1.73-3Z'/%3E` | `%3Cpath d='M12 9v4' stroke-width='2.6'/%3E%3Cpath d='M12 17h.01' stroke-width='2.8'/%3E` |
| ic2-bulb | `%3Cpath d='M12 2a7 7 0 0 0-4 12.7c.6.5 1 1.4 1 2.3h6c0-.9.4-1.8 1-2.3A7 7 0 0 0 12 2z'/%3E` | `%3Cpath d='M9 18h6' stroke-width='2.6'/%3E%3Cpath d='M10 22h4' stroke-width='2.6'/%3E` |
| ic2-calendar | `%3Crect width='18' height='18' x='3' y='4' rx='2'/%3E%3Cpath d='M16 2v4'/%3E%3Cpath d='M8 2v4'/%3E%3Cpath d='M3 10h18'/%3E` | `%3Cpath d='M13 13h4' stroke-width='2.6'/%3E%3Cpath d='M13 17h3' stroke-width='2.6'/%3E` |
| ic2-team | `%3Cpath d='M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2'/%3E%3Ccircle cx='9' cy='7' r='4'/%3E` | `%3Cpath d='M22 21v-2a4 4 0 0 0-3-3.87' stroke-width='2.2'/%3E%3Cpath d='M16 3.13a4 4 0 0 1 0 7.75' stroke-width='2.2'/%3E` |
| ic2-deploy | `%3Cpath d='M4 14.9A7 7 0 1 1 15.71 8h1.79a4.5 4.5 0 0 1 2.5 8.24'/%3E` | `%3Cpath d='M12 12v9' stroke-width='2.4'/%3E%3Cpath d='m16 16-4-4-4 4' stroke-width='2.4'/%3E` |
| ic2-doc | `%3Cpath d='M13 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z'/%3E%3Cpath d='M13 2v7h7'/%3E` | `%3Cpath d='M16 13H8' stroke-width='2.4'/%3E%3Cpath d='M16 17H8' stroke-width='2.4'/%3E` |
| ic2-network | `%3Ccircle cx='12' cy='5' r='2'/%3E%3Ccircle cx='5' cy='19' r='2'/%3E%3Ccircle cx='19' cy='19' r='2'/%3E` | `%3Cpath d='M12 7v4' stroke-width='2.2'/%3E%3Cpath d='M11 13 6 17' stroke-width='2.2'/%3E%3Cpath d='m13 13 5 4' stroke-width='2.2'/%3E` |
| ic2-flow | `%3Ccircle cx='6' cy='6' r='3'/%3E%3Ccircle cx='18' cy='6' r='3'/%3E%3Cpath d='M18 9v2a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2V9'/%3E` | `%3Ccircle cx='12' cy='18' r='3'/%3E%3Cpath d='M12 12v3' stroke-width='2.2'/%3E` |

拆分规则：底层 = 主体轮廓/容器形；细节 = 点睛小元素（勾/点/指针/次级形），细节层可自定 `stroke-width`（2.2~2.8，略粗于底层以在辅色下保持可见）。新图标双色化照此拆。

### 6.3 图标芯片规范（章节/标题级默认容器）

```css
.icon-chip {
  display: inline-flex; align-items: center; justify-content: center;
  width: 38px; height: 38px; border-radius: 10px;
  background: linear-gradient(135deg, {accent_bg} 0%, {accent_light} 100%);
  border: 1px solid {primary_light};
  box-shadow: 0 1px 3px rgba(0,0,0,.10), inset 0 1px 0 rgba(255,255,255,.85);
}
.icon-chip.navy { background: linear-gradient(135deg, {bg_deep}, {primary_light}); border-color: {primary_light}; }
```

- 用法：`<span class="icon-chip"><span class="ic2 ic2-checklist"></span></span>`，芯片内双色图标 20~22px；
- 标题行用法：芯片 + 标题 flex 垂直居中，gap 10~12px；
- 同一行多个芯片可交替 navy/金调制造节奏，但芯片内图标填色风格全篇统一；
- 尺寸变体： 34px（紧凑行）/ 38px（标准标题）/ 44px（强调位），圆角 = 尺寸×26% 左右。

### 6.4 场景映射速查表（章节类型 → 图标 + 呈现档）

| 章节类型 | 推荐图标 | 呈现档 |
|---|---|---|
| 概览/核心指标 | gauge / chart-bar | 芯片+双色 |
| 任务清单/完成情况 | checklist / success | 芯片+双色 |
| 里程碑/大事记 | milestone / calendar | 芯片+双色 |
| 数据表现/趋势/构成 | chart-pie / revenue / percent | 芯片+双色 |
| 问题与风险 | risk（细节色可换 warning） | 芯片+双色 |
| 计划/规划 | progress / target | 芯片+双色 |
| 团队/协作/客户 | team / user-plus / ic2-user | 芯片+双色 |
| 上线/部署/网络 | deploy / network / flow | 芯片+双色 |

> 表中未覆盖的场景优先在 §3 十大类检索；仍不贴题按 §4 自创（自创图标也可按 §6.2 规则双色化）。

> AI生成
