#!/usr/bin/env python3
"""
html2pdf.py — 将 pdf-generator 生成的 HTML 转换为 PDF (.pdf)

用法: python html2pdf.py <input.html> <output.pdf>

核心逻辑（Chromium 整页渲染，零语义解析）：
1. 使用 Playwright（无头 Chromium）打开 HTML 文件
2. 渲染前 DOM 修复 pass（封面/尾页居中 + 内容恢复 + 图表修复 + 尾部清理）
3. 调用 page.pdf() 生成 PDF
4. 渲染后空白页检测（可选 PyMuPDF，缺失自动降级）
5. PDF 保真度 ~95%（近乎 1:1 还原 HTML 渲染效果；仅动画/过渡不可静态呈现）

依赖：playwright（自动下载 Chromium 内核，首次约 100MB）
      pymupdf（可选，用于渲染后空白页检测；未安装自动降级为警告）
"""

import sys
import os
import asyncio
import html as html_mod
from urllib.parse import quote_from_bytes

# 表头跨页重复阈值（与 post_gen_check.py 的 SMALL_TABLE_MAX_ROWS 口径配套：
# 小表 ≤5 行可整块不拆，≥6 行的表可拆 → 拆开後必须重复表头）
# 消费点：长表表头重复 JS pass 的 THRESHOLD 占位符替换与日志
HEADER_REPEAT_MIN_ROWS = 6

# Windows 下 stdout/stderr 默认可能非 UTF-8（如 GBK），强制设为 UTF-8 避免中文输出乱码
if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')
if hasattr(sys.stderr, 'reconfigure'):
    sys.stderr.reconfigure(encoding='utf-8')

try:
    from playwright.async_api import async_playwright
except ImportError:
    print("[ERROR] 缺少 playwright 依赖，请先运行: pip install playwright && playwright install chromium")
    sys.exit(1)


# ===== PDF 尾页空白页检测（可选依赖 pymupdf）=====
def _detect_and_remove_trailing_blank_pages(pdf_path):
    """渲染后检测：读取 PDF，若最后一页无文本且无图像 → 删除该页另存

    修复问题：封面/尾页 min-height + 内容高度恰好凑出一页空白时，
    Chromium 分页会多生成一个空白尾页。此函数在 PDF 生成后检测并清理。

    依赖：pymupdf（fitz），缺失时降级为警告提示（不影响转换结果）。
    只读检测：绝不改动有内容的页面，仅删除"无文本且无图像"的末尾页。
    """
    try:
        import fitz  # PyMuPDF
    except ImportError:
        print("[WARN] 未安装 pymupdf，跳过 PDF 尾页空白页检测（不影响转换结果）")
        return
    try:
        doc = fitz.open(pdf_path)
        if doc.page_count <= 1:
            doc.close()
            return
        removed = 0
        # 从末尾往回检查连续空白页
        while doc.page_count > 1:
            page = doc[doc.page_count - 1]
            text = page.get_text().strip()
            images = page.get_images()
            if not text and not images:
                doc.delete_page(doc.page_count - 1)
                removed += 1
            else:
                break
        if removed > 0:
            tmp_path = pdf_path + ".tmp"
            doc.save(tmp_path)
            doc.close()
            os.replace(tmp_path, pdf_path)
            print(f"[INFO] 尾页空白页检测: 删除 {removed} 个末尾空白页")
        else:
            doc.close()
    except Exception as e:
        print(f"[WARN] PDF 尾页空白页检测失败: {e}（不影响转换结果）")


async def convert_html_to_pdf(html_path, pdf_path):
    """主转换函数：使用 Playwright 无头 Chromium 生成 PDF"""
    html_path = os.path.abspath(html_path)
    if not os.path.exists(html_path):
        print(f"[ERROR] 输入文件不存在: {html_path}")
        sys.exit(1)

    # 将路径分段 URL 编码，避免空格/中文/特殊字符导致 Playwright 无法打开
    path_parts = html_path.replace(os.sep, "/").split("/")
    encoded_parts = []
    for part in path_parts:
        if part:
            encoded_parts.append(quote_from_bytes(part.encode("utf-8"), safe=""))
    html_url = "file:///" + "/".join(encoded_parts)

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()

        # 打开 HTML 文件
        await page.goto(html_url, wait_until="load")

        # ---- PDF 打印优化（三步法，确保覆盖内联样式）----
        # 步骤 1：切换到 print 媒体模式，激活 @media print 规则
        await page.emulate_media(media="print")

        # 步骤 2：直接操作 DOM，移除 body 的内联 padding/margin
        await page.evaluate("""() => {
            const body = document.body;
            if (body) {
                body.style.padding = '0';
                body.style.margin = '0';
                body.style.setProperty('-webkit-print-color-adjust', 'exact', 'important');
                body.style.setProperty('print-color-adjust', 'exact', 'important');
            }
        }""")

        # 步骤 3：注入打印优化 CSS
        #   - 背景色覆盖整个页面
        #   - 封面/尾页满页高度（min-height）与分页控制
        #   - margin:0 抵消 HTML 中 .title{margin-bottom}/.end_page{margin-top}，
        #     否则封面 273mm + margin 超出单页可用高度，Chromium 分页时会把
        #     封面后的首个标题（如"一、项目概述及必要性"）挤到封面页底部。
        #   - 交互组件静态化：Tab 全部面板展开、折叠全部展开、
        #     搜索框/复制按钮/返回顶部按钮隐藏（交互丢失，内容不丢）
        #   注意：此处【不再】强制 .title/.end_page 的 display:flex + column +
        #   子元素 text-align:center——曾因一刀切把 title-split/title-media 等
        #   横向封面变体拍平成纵向堆叠（左文右数双栏散架、border 竖线被
        #   stretch 拉满孤悬、短横线与标题错位，2026-10-24 effect-html case1
        #   封面事故）。布局模式改由后续"封面/尾页布局适配 pass"按计算样式
        #   逐容器判定：横向 flex 保留原布局，非横向注入旧的堆叠居中行为。
        await page.add_style_tag(content="""
            @media print {
                body {
                    padding: 0 !important;
                    margin: 0 !important;
                    -webkit-print-color-adjust: exact !important;
                    print-color-adjust: exact !important;
                }
                .title, .end_page {
                    /* 只放两种布局模式（横向保留 / 堆叠居中）共需的规则；
                       display/flex-direction/justify/align 与子元素 text-align
                       由"封面/尾页布局适配 pass"按计算样式逐容器注入 */
                    min-height: calc(297mm - 26mm) !important;
                    box-sizing: border-box !important;
                    margin: 0 !important;
                    -webkit-print-color-adjust: exact !important;
                    print-color-adjust: exact !important;
                }
                /* 图表 SVG 响应式：有 viewBox 的 SVG 自动适配父容器宽度，防 PDF 裁切。
                   不带 !important：内联 max-width（如环形图 max-width:230px）优先级更高，
                   避免小尺寸图表被强制撑满容器；无内联尺寸的 SVG 由 max-width:100% 兜底 */
                svg[viewBox] {
                    max-width: 100%;
                    height: auto;
                }
                /* ===== 分页策略：仅封面强制分页，其余 section 自然流动 =====
                   mode-deck 等模式骨架在 @media print 中对 .slide 设了
                   page-break-after: always，导致内容短的 section 底部留出大片空白。
                   此处统一覆盖：所有 .slide 的 page-break-after 置为 auto，
                   仅 .title 封面保留强制分页。
                   .end_page 尾页不再强制分页：尾页 min-height 已接近整页高度，
                   放在文档末尾自然分页即可；若保留 page-break-after: always，
                   会在尾页之后额外生成一个空白页（此前依赖 pymupdf 事后清理，
                   pymupdf 缺失时该空白页残留）。覆盖所有文档，不限于某个 HTML。 */
                .slide {
                    page-break-after: auto !important;
                    break-after: auto !important;
                }
                .title {
                    page-break-after: always !important;
                    break-after: page !important;
                }
                .end_page {
                    page-break-after: auto !important;
                    break-after: auto !important;
                }
                section, div, table, figure {
                    break-inside: auto !important;
                }
                .title, .end_page, .stat {
                    break-inside: avoid !important;
                }
                .card {
                    break-inside: avoid !important;
                }
                .callout {
                    break-inside: avoid !important;
                }
                .timeline {
                    break-inside: auto !important;
                }
                .timeline li {
                    break-inside: avoid !important;
                }
                .sign-area {
                    break-inside: avoid !important;
                }
                .table-wrap {
                    break-inside: auto !important;
                }
                .table-caption {
                    break-after: avoid !important;
                }
                /* 行级防折断（2026-11-10 表格默认可拆后补强）：表格允许跨页，
                   但单行不得被拦腰截断；行级 avoid 对所有表生效，不再只给高表。 */
                tbody tr {
                    break-inside: avoid !important;
                }
                /* ===== 标题防孤悬页尾：标题不能成为页尾最后一个元素 =====
                   避免"章/节标题留在上页尾、内容在下页"的割裂观感
                   （2026-09-24 研发年度总结报告曾出现 1.2 节标题孤悬页尾）。
                   软保护：Chromium 对 break-after:avoid 支持不稳，
                   失败时仅不生效、无副作用，不可作唯一依赖。
                   全局 h1/h2/h3 覆盖所有标题（含卡片内标题，无论有无 .heading 类）。 */
                h1, h2, h3 {
                    break-after: avoid !important;
                }
                /* 表头不换行：表头是短标签（序号/等级/结论等），换行会拆成单字竖排，
                    表头是短标签（序号/等级/结论等），换行会拆成单字竖排，
                    页面观感差且难读 */
                table th {
                    white-space: nowrap !important;
                }
                /* 含图表的卡片允许跨页拆分（图卡高常超半页，avoid 会整块推页留白）；
                   图表本身由 .chart-row / svg[viewBox] 级 avoid 保护完整性。
                   纯文字卡片保持 avoid（内容≤半页，安全）。 */
                .card:has(.chart-row), .card:has(svg) {
                    break-inside: auto !important;
                }
                /* ===== 线性条目（.entry）：默认可拆顺延，只有头部不可拆 =====
                   适用：新闻条目、条款、FAQ、操作步骤等单列线性内容。
                   背景：.card 默认 avoid（并排网格需要），拿 .card 承载线性列表时，
                   一条约 250px 的条目在页底差几像素就会整块推到下一页，前页留白
                   25%~90%（2026-11-11 行业周报实测第 2 页 33%、第 5 页 21%、
                   第 7 页 91%）。.entry 改按行拆分顺延，页尾只留零头。
                   保护：.entry-head（编号 + 标题 + 首句要点，约 80~100px）保持
                   不可拆，保证翻页后第一眼能看到"这条在讲什么"。
                   写法约束：.entry 不得用整块底色/圆角/阴影——跨页会在页边露出
                   "半张卡"，分组改用左边框或上分隔线（见 pdf-generator-spec.md
                   「线性条目结构」节）。 */
                .entry, .entry-list > li {
                    break-inside: auto !important;
                    -webkit-column-break-inside: auto !important;
                    page-break-inside: auto !important;
                }
                .entry-head {
                    break-inside: avoid !important;
                    -webkit-column-break-inside: avoid !important;
                    page-break-inside: avoid !important;
                }
                .chart-row {
                    break-inside: avoid !important;
                }
                svg[viewBox] {
                    break-inside: avoid !important;
                }
                /* ===== 跨页表头重复策略：小表关闭、可拆表恢复 =====
                    默认将 thead 改为 table-row-group（关闭 Chromium 原生的跨页表头重复），
                    避免极短表跨 1~2 行时新页顶部多一行重复表头。
                    数据行 ≥ HEADER_REPEAT_MIN_ROWS（当前 6）的表由后续 JS pass 恢复
                    为 table-header-group，使跨页时每页顶部自动重复表头。
                    阈值来源：≤5 行属“小表可整块不拆”区间，≥6 行才可能被拆开。 */
                thead {
                    display: table-row-group !important;
                }
                /* ===== 页眉隐藏（改由 Playwright header_template 注入每页页眉） ===== */
                .page-header {
                    display: none !important;
                }
                /* ===== 页脚回到文档流末尾（position:fixed 会在每页重复，盖住正文） =====
                   页脚文本改由 Playwright footer_template 注入每页页脚 */
                .page-footer {
                    display: none !important;
                }
                /* ===== 交互组件静态化（用户自带 HTML 的遗留组件降级；
                    本技能生成端不产交互组件——PDF 是静态产物，禁止 JS） =====
                    Tab 面板全部展开；Tab 按钮容器整体隐藏（按钮文字由
                    下方 Tab 篇章标题 pass 提取后插入各面板开头作为标题，内容零丢失） */
                .tab-panel {
                    display: block !important;
                }
                .tab-nav {
                    display: none !important;
                }
                /* Tab 篇章标题：由 pass 提取按钮文字插入面板开头 */
                .tab-section-title {
                    font-size: 22px !important;
                    font-weight: 700 !important;
                    margin: 28px 0 12px 0 !important;
                    padding-left: 16px !important;
                    border-left: 4px solid #3b82f6 !important;
                    color: #0f1e33 !important;
                    -webkit-print-color-adjust: exact !important;
                    print-color-adjust: exact !important;
                }
                .collapse-body {
                    max-height: none !important;
                    overflow: visible !important;
                }
                .collapse-arrow {
                    display: none !important;
                }
                /* 自定义折叠箭头（如 .bid-arrow）—— 非标准折叠箭头类，
                    用户自带 HTML 中常含自定义箭头元素，转 PDF 时一律隐藏（内容不丢）。
                    豁免 .deco-* 装饰命名空间：deco-arrow 列表换行符含 -arrow 子串
                    曾被误隐藏致整个 <ul> 静默消失（2026-10-26 丰富版列表丢失事故），
                    官方模板已更名为 deco-caret，此处豁免双保险 */
                [class*="-arrow"]:not(.collapse-arrow):not([class*="deco-"]) {
                    display: none !important;
                }
                /* 自定义折叠体（如 .bid-card-body）—— 与 .collapse-body 同理展开 */
                [class*="-body"][style*="max-height"] {
                    max-height: none !important;
                    overflow: visible !important;
                }
                .table-search-wrap,
                .table-no-result,
                .code-copy-btn,
                .back-to-top {
                    display: none !important;
                }
            }
        """)

        # ---- Tab 篇章标题提取 pass ----
        # 问题：Tab 按钮文字（如"基础篇""进阶篇"）在打印 CSS 中随 .tab-nav 整体隐藏，
        #   导致 PDF 中各面板内容连续铺开，缺少篇章分隔标题。
        #   方案：遍历每组 .tab-nav + .tab-panel，读取按钮文字，在对应面板开头插入
        #   一个 h2 标题元素（带 tab-section-title 类），使篇章标签进入正文流。
        #   说明：本技能生成端不产交互组件，但用户自带的 HTML 可能含 Tab 结构，
        #   此 pass 保证其按钮标签文字不随按钮容器隐藏而丢失。
        tab_title_result = await page.evaluate("""() => {
            const stats = { titles_inserted: 0 };
            document.querySelectorAll('.tab-nav').forEach(nav => {
                const btns = nav.querySelectorAll('.tab-btn');
                if (!btns.length) return;
                // 取 tab-nav 之后连续的兄弟 .tab-panel
                const panels = [];
                let sib = nav.nextElementSibling;
                while (sib) {
                    if (sib.classList.contains('tab-panel')) {
                        panels.push(sib);
                        sib = sib.nextElementSibling;
                    } else {
                        break;
                    }
                }
                btns.forEach((btn, i) => {
                    const text = (btn.textContent || '').trim();
                    if (!text || i >= panels.length) return;
                    // 面板开头已存在 .tab-section-title 则跳过（防重复）
                    const existing = panels[i].querySelector(':scope > .tab-section-title');
                    if (existing) return;
                    const h2 = document.createElement('h2');
                    h2.className = 'tab-section-title';
                    h2.textContent = text;
                    panels[i].insertBefore(h2, panels[i].firstChild);
                    stats.titles_inserted++;
                });
            });
            return stats;
        }""")
        if tab_title_result and tab_title_result['titles_inserted']:
            print(f"[INFO] Tab 篇章标题 pass: 提取 {tab_title_result['titles_inserted']} 个按钮文字为面板标题")

        # ---- 问题2：内容恢复 pass ----
        # 折叠卡片、Tab、<details>、自定义折叠体等在打印时可能保持隐藏状态，
        # 导致内容丢失。此 pass 在渲染前强制展开所有含内容的隐藏元素。
        # 注意：仅恢复"有内容价值的隐藏元素"，排除交互控件（按钮/搜索框/返回顶部等）。
        recovery_result = await page.evaluate("""() => {
            const stats = { details_opened: 0, display_restored: 0, maxheight_expanded: 0, visibility_restored: 0 };
            const SKIP_TAGS = new Set(['SCRIPT','STYLE','LINK','META','HEAD','NOSCRIPT','TEMPLATE']);
            const INTERACTIVE = new Set(['tab-btn','tab-nav','collapse-arrow','code-copy-btn','back-to-top',
                'table-search-wrap','table-search-input','table-no-result',
                'toc-sidebar','toc-toggle']);
            // 打印时隐藏、由 Playwright header/footer template 替代的页眉页脚元素：
            // 内容恢复 pass 必须跳过。否则 .page-header 会被恢复成 block 出现在正文流中，
            // 导致页眉文字在正文区（如目录上方）重复显示。
            const PRINT_INJECTED = new Set(['page-header','page-footer']);
            function isInteractive(el) {
                const cls = el.classList || [];
                for (const c of cls) {
                    if (INTERACTIVE.has(c) || PRINT_INJECTED.has(c) ||
                        (c.includes('-arrow') && !c.startsWith('deco-'))) return true;
                }
                const tag = el.tagName;
                if (tag === 'BUTTON' && !el.querySelector('img,svg,p,div,table')) return true;
                if (tag === 'INPUT' || tag === 'SELECT') return true;
                return false;
            }
            function hasContent(el) {
                if (SKIP_TAGS.has(el.tagName)) return false;
                if (el.querySelector('img,svg,canvas,video,table')) return true;
                return (el.textContent || '').trim().length > 0;
            }

            // 1) <details> 全部展开（语义化折叠内容必须全量呈现）
            document.querySelectorAll('details').forEach(d => {
                if (!d.open) { d.open = true; stats.details_opened++; }
            });

            // 2) display:none 但含内容的元素 → 恢复显示（排除交互控件）
            document.querySelectorAll('*').forEach(el => {
                if (el === document.body || SKIP_TAGS.has(el.tagName)) return;
                const style = getComputedStyle(el);
                if (style.display === 'none' && hasContent(el) && !isInteractive(el)) {
                    let restoreDisplay = 'block';
                    // JS 运行时以内联样式隐藏的元素（如倒计时结束 set display:none）：
                    // 临时移除内联样式，读回样式表中的原始布局值（flex/grid/block 等），
                    // 避免一律恢复为 block 导致 flex/grid 容器子元素纵向堆叠（倒计时竖排问题）。
                    // 仅当移除后仍为 none（元素本身在样式表中即隐藏，如 Tab 面板）时回退 block。
                    if (el.style && el.style.display === 'none') {
                        el.style.removeProperty('display');
                        const original = getComputedStyle(el).display;
                        if (original && original !== 'none') restoreDisplay = original;
                    }
                    // <tr> 恢复为 table-row，避免脱离表格布局导致内容竖排
                    if (el.tagName === 'TR') restoreDisplay = 'table-row';
                    el.style.setProperty('display', restoreDisplay, 'important');
                    stats.display_restored++;
                }
            });

            // 3) max-height 折叠体 → 全部展开（不限于 -body 结尾类名）
            document.querySelectorAll('*').forEach(el => {
                if (el === document.body || SKIP_TAGS.has(el.tagName)) return;
                const style = getComputedStyle(el);
                const mh = style.maxHeight;
                if (mh && mh !== 'none') {
                    const mhNum = parseFloat(mh);
                    if (!isNaN(mhNum) && mhNum < el.scrollHeight && hasContent(el)) {
                        el.style.setProperty('max-height', 'none', 'important');
                        el.style.setProperty('overflow', 'visible', 'important');
                        stats.maxheight_expanded++;
                    }
                }
            });

            // 4) visibility:hidden / opacity:0 含内容元素恢复
            document.querySelectorAll('*').forEach(el => {
                if (el === document.body || SKIP_TAGS.has(el.tagName)) return;
                const style = getComputedStyle(el);
                if ((style.visibility === 'hidden' || parseFloat(style.opacity) === 0) &&
                    hasContent(el) && !isInteractive(el)) {
                    el.style.setProperty('visibility', 'visible', 'important');
                    el.style.setProperty('opacity', '1', 'important');
                    stats.visibility_restored++;
                }
            });
            return stats;
        }""")
        if recovery_result and (recovery_result['details_opened'] or recovery_result['display_restored'] or
                recovery_result['maxheight_expanded'] or recovery_result['visibility_restored']):
            parts = []
            if recovery_result['details_opened']: parts.append(f"展开 {recovery_result['details_opened']} 个 <details>")
            if recovery_result['display_restored']: parts.append(f"恢复 {recovery_result['display_restored']} 个 display:none 元素")
            if recovery_result['maxheight_expanded']: parts.append(f"展开 {recovery_result['maxheight_expanded']} 个 max-height 折叠体")
            if recovery_result['visibility_restored']: parts.append(f"恢复 {recovery_result['visibility_restored']} 个 visibility/opacity 隐藏元素")
            print(f"[INFO] 内容恢复 pass: {'，'.join(parts)}")

        # ---- 封面/尾页布局适配 pass（2026-10-27 重构：模式感知 → 三桶分类）----
        # 二次事故（2026-10-27 用户反馈）：两桶分类下 title-angle 等非 flex 的左对齐
        #   封面掉进"非横向"桶被强制居中（子元素全体 text-align:center + flex 子元素
        #   拉满宽），PDF 封面与浏览器预览不再同构（整体居中，或标题居中+信息行左排
        #   的"部分居中部分左对齐"）。
        # 背景（2026-10-24 effect-html case1 封面事故）：旧版静态注入把 .title/.end_page
        #   一律设为 display:flex + column + 居中（基础封面垂直居中用），副作用是
        #   title-split/title-media 等横向变体被拍平：左文右数双栏散架成纵向堆叠、
        #   旧 stretch 修复把带 border 的子列拉满致竖线孤悬、accent-line 与标题错位。
        # 方案：布局模式按"计算样式"逐容器判定，不依赖类名（未来新增变体自动覆盖）：
        #   ① 横向封面（display 为 flex/inline-flex 且 flex-direction 为 row 向）——
        #      原样保留布局，配合已注入的 min-height 满页即可整页垂直居中（容器自带
        #      align-items:center），PDF 与浏览器预览同构；
        #   ② 非横向 + 容器自身 text-align:center（基础 .title / .end_page）——注入与
        #      旧版完全一致的堆叠行为：column + 垂直居中 + align-items:center + 子元素
        #      text-align:center + flex 子元素 align-self:stretch 占满宽（防 .meta-top
        #      等信息行文字粘连，旧版 pass 原逻辑）；
        #   ③ 非横向 + text-align 非 center（title-angle 等左右对齐封面/尾页，2026-10-27
        #      新增）——只注入 column + 垂直居中，水平对齐按原文档保留：align-items:
        #      flex-start（子元素按内容宽排布，等价浏览器块流；inline-block 胶囊不再
        #      被拉伸），flex 子元素 align-self:stretch 拉满宽（还原块级满宽、保
        #      space-between 信息行），子元素 text-align 一律不碰。只认计算值
        #      center/-webkit-center 为居中——新版 Chromium 对左对齐返回 'start' 而非
        #      'left'，白名单判断不受影响。
        # 判定时机在 print 媒体模拟后（emulate_media(print) 已生效），文档自身的
        #   @media print 规则与响应式规则均已参与计算，所见即 PDF 所得。
        cover_layout_result = await page.evaluate("""() => {
            const stats = { horizontal_preserved: 0, stacked_fixed: 0, aligned_preserved: 0, flex_children_stretched: 0 };
            document.querySelectorAll('.title, .end_page').forEach(container => {
                const style = getComputedStyle(container);
                const isFlex = style.display === 'flex' || style.display === 'inline-flex';
                const dir = (style.flexDirection || 'row').toLowerCase();
                if (isFlex && (dir === 'row' || dir === 'row-reverse')) {
                    stats.horizontal_preserved++;
                    return;
                }
                // 水平对齐意图：按容器自身计算 text-align 判定（只认 center 为居中，
                // 其余 left/right/start/end 一律按原文档对齐保留）
                const ta = (style.textAlign || '').toLowerCase();
                const isCentered = ta === 'center' || ta === '-webkit-center';
                // 纵向堆叠 + 垂直居中：两种非横向封面共需（封面满页时垂直居中的本职）
                container.style.setProperty('display', 'flex', 'important');
                container.style.setProperty('flex-direction', 'column', 'important');
                container.style.setProperty('justify-content', 'center', 'important');
                if (isCentered) {
                    container.style.setProperty('align-items', 'center', 'important');
                    stats.stacked_fixed++;
                    Array.from(container.children).forEach(child => {
                        if (child.nodeType !== 1) return;
                        // 子元素强制水平居中（防多行标题/副标题内部左对齐，旧版全局规则）
                        child.style.setProperty('text-align', 'center', 'important');
                        // flex 子元素拉伸占满容器宽（旧版 pass：防信息行 justify-content:
                        // space-between 因无剩余空间而文字粘连）
                        const cd = getComputedStyle(child).display;
                        if (cd === 'flex' || cd === 'inline-flex') {
                            child.style.setProperty('align-self', 'stretch', 'important');
                            stats.flex_children_stretched++;
                        }
                    });
                } else {
                    // 非居中封面（title-angle 等左右对齐变体）：水平对齐按原文档保留。
                    // align-items:flex-start 让子元素按内容宽靠原文档方向排布（等价
                    // 浏览器块流，inline-block 胶囊不被拉满）；flex 子元素 stretch 还原
                    // 块级满宽（保 space-between 信息行从左排布 = 浏览器原样）；
                    // 子元素 text-align 一律不碰。
                    stats.aligned_preserved++;
                    container.style.setProperty('align-items', 'flex-start', 'important');
                    Array.from(container.children).forEach(child => {
                        if (child.nodeType !== 1) return;
                        const cd = getComputedStyle(child).display;
                        if (cd === 'flex' || cd === 'inline-flex') {
                            child.style.setProperty('align-self', 'stretch', 'important');
                            stats.flex_children_stretched++;
                        }
                    });
                }
            });
            return stats;
        }""")
        if cover_layout_result:
            if cover_layout_result['horizontal_preserved']:
                print(f"[INFO] 封面布局保留 pass: {cover_layout_result['horizontal_preserved']} 个横向封面变体保留原布局（PDF 与浏览器同构）")
            if cover_layout_result.get('aligned_preserved'):
                print(f"[INFO] 封面布局保留 pass: {cover_layout_result['aligned_preserved']} 个非居中封面/尾页按原水平对齐保留（仅纵向堆叠居中）")
            if cover_layout_result['stacked_fixed']:
                parts = [f"{cover_layout_result['stacked_fixed']} 个基础封面/尾页注入纵向堆叠居中"]
                if cover_layout_result['flex_children_stretched']:
                    parts.append(f"{cover_layout_result['flex_children_stretched']} 个 flex 子元素设为 stretch")
                print(f"[INFO] 封面 flex 修复 pass: {'，'.join(parts)}")

        # ---- 问题4：图表 DOM 修复 pass ----
        # 未知图表（SVG / CSS 条形图 / 绝对定位图表等）在打印时可能：
        #   宽度溢出裁切（SVG 宽度已由 CSS svg[viewBox] 规则处理）、
        #   position:absolute 偏移出页、overflow:hidden 裁掉图例/标签。
        # 此 pass 按结构特征修复，不依赖 class 名。
        chart_fix_result = await page.evaluate("""() => {
            const stats = { scrollable_chart_fixed: 0, abs_position_fixed: 0, overflow_hidden_fixed: 0 };

            // 1) 可滚动图表容器缩放（扩展表格缩放逻辑到所有可滚动 div）
            const usablePx = (210 - 24) * 96 / 25.4;
            document.querySelectorAll('div').forEach(div => {
                if (!div.querySelector('svg,canvas,.chart-row,.bar,.legend')) return;
                const style = getComputedStyle(div);
                const isScrollable = style.overflowX === 'auto' || style.overflowX === 'scroll' ||
                    style.overflow === 'auto' || style.overflow === 'scroll';
                if (isScrollable && div.scrollWidth > div.clientWidth) {
                    div.style.overflow = 'visible';
                    let fontSize = parseFloat(style.fontSize);
                    let iters = 0;
                    while (div.scrollWidth > usablePx && fontSize > 4 && iters < 15) {
                        fontSize *= 0.9;
                        div.style.fontSize = fontSize.toFixed(1) + 'px';
                        void div.scrollWidth;
                        iters++;
                    }
                    stats.scrollable_chart_fixed++;
                }
            });

            // 2) position:absolute 修复：图表容器的祖先无定位上下文 → 加 position:relative
            document.querySelectorAll('svg,canvas,.chart-row,.bar').forEach(el => {
                let parent = el.parentElement;
                while (parent && parent !== document.body) {
                    const pStyle = getComputedStyle(parent);
                    if (pStyle.position === 'absolute' || pStyle.position === 'fixed') {
                        let ancestor = parent.parentElement;
                        let hasContext = false;
                        while (ancestor && ancestor !== document.body) {
                            const aStyle = getComputedStyle(ancestor);
                            if (['relative','absolute','fixed','sticky'].includes(aStyle.position)) {
                                hasContext = true; break;
                            }
                            ancestor = ancestor.parentElement;
                        }
                        if (!hasContext && parent.parentElement) {
                            parent.parentElement.style.setProperty('position', 'relative', 'important');
                            stats.abs_position_fixed++;
                        }
                        break;
                    }
                    parent = parent.parentElement;
                }
            });

            // 3) overflow:hidden 含图表内容 → overflow:visible（防图例/标签被裁）
            document.querySelectorAll('div').forEach(div => {
                const style = getComputedStyle(div);
                if ((style.overflow === 'hidden' || style.overflowX === 'hidden') &&
                    div.querySelector('svg,canvas,.chart-labels,.legend')) {
                    if (div.scrollHeight > div.clientHeight || div.scrollWidth > div.clientWidth) {
                        div.style.setProperty('overflow', 'visible', 'important');
                        stats.overflow_hidden_fixed++;
                    }
                }
            });
            return stats;
        }""")
        if chart_fix_result and (chart_fix_result['scrollable_chart_fixed'] or chart_fix_result['abs_position_fixed'] or
                chart_fix_result['overflow_hidden_fixed']):
            parts = []
            if chart_fix_result['scrollable_chart_fixed']: parts.append(f"缩放 {chart_fix_result['scrollable_chart_fixed']} 个可滚动图表容器")
            if chart_fix_result['abs_position_fixed']: parts.append(f"修复 {chart_fix_result['abs_position_fixed']} 个绝对定位偏移")
            if chart_fix_result['overflow_hidden_fixed']: parts.append(f"展开 {chart_fix_result['overflow_hidden_fixed']} 个 overflow:hidden 容器")
            print(f"[INFO] 图表 DOM 修复 pass: {'，'.join(parts)}")

        # ---- 问题3（渲染前）：尾部空容器清理 ----
        # 移除 body 末尾连续的空容器（无文本、无图片、无显式高度），防止 Chromium 产生多余空白页。
        trailing_cleanup_count = await page.evaluate("""() => {
            const SKIP_TAGS = new Set(['SCRIPT','STYLE','LINK','META','HEAD','NOSCRIPT','TEMPLATE']);
            let removed = 0;
            const body = document.body;
            const children = Array.from(body.children);
            for (let i = children.length - 1; i >= 0; i--) {
                const el = children[i];
                if (SKIP_TAGS.has(el.tagName)) continue;
                // 跳过 .title / .end_page（封面/尾页即使内容少也不能删）
                if (el.classList.contains('title') || el.classList.contains('end_page')) break;
                const hasText = (el.textContent || '').trim().length > 0;
                const hasMedia = el.querySelector('img,svg,canvas,video,table');
                // 只删除真正空的容器（无内容且高度极小）
                if (!hasText && !hasMedia && el.offsetHeight < 5) {
                    body.removeChild(el);
                    removed++;
                } else {
                    break;
                }
            }
            return removed;
        }""")
        if trailing_cleanup_count:
            print(f"[INFO] 尾部清理: 移除 {trailing_cleanup_count} 个空容器（防多余空白页）")

        # ---- 可滚动超宽表格自动缩放（如 .gantt-wrap{overflow-x:auto}） ----
        # 仅处理 HTML 中"可横向滑动"的表格（父容器有 overflow-x: auto/scroll）。
        # 这类表格在浏览器中靠滚动条查看完整内容，但转 PDF 时滚动区会被裁切，
        # 因此需缩小 font-size 使其自然排布到页宽内。普通表格不处理。
        # A4 纵向可用宽度 = 210mm - 左右 12mm×2 = 186mm ≈ 703px (96dpi)。
        # 注意：跳过 .gantt-chart（甘特图）。甘特图已设 width:100% 自适应页宽，
        # 不超宽；若强行走缩放，white-space:nowrap + font-size 缩小会改变其
        # 单元格排版，进而影响整页分页（实测会导致封面后首个 h1 被挤到封面页）。
        # 甘特图列多时可自行收缩内容或减少列数，不应依赖此缩放逻辑。
        adjust_count = await page.evaluate("""() => {
            const tables = document.querySelectorAll('table');
            const usablePx = (210 - 24) * 96 / 25.4;
            let n = 0;
            tables.forEach((t) => {
                // 0) 跳过甘特图：gantt-chart 已 width:100% 自适应，不走缩放
                if (t.classList.contains('gantt-chart')) return;
                // 1) 仅处理"可横向滚动"的表格：直接父容器有 overflow-x: auto/scroll
                const parent = t.parentElement;
                if (!parent) return;
                const pStyle = getComputedStyle(parent);
                const isScrollable =
                    pStyle.overflowX === 'auto' || pStyle.overflowX === 'scroll' ||
                    pStyle.overflow === 'auto' || pStyle.overflow === 'scroll';
                if (!isScrollable) return;  // 普通表格跳过

                // 2) 只清除直接父容器的 overflow（解除滚动裁切），保留所有祖先容器 padding
                //    表格仍待在卡片容器内，左右有自然留白，与文档其他内容对齐
                parent.style.overflow = 'visible';

                // 3) 清除单元格 min-width（Chromium 中 min-width 阻止缩放收缩）
                t.querySelectorAll('th, td').forEach((c) => {
                    c.style.minWidth = '0';
                    c.style.whiteSpace = 'nowrap';
                });
                // 4) 用父容器实际内容宽度作为缩放目标（精确值，不用估算）
                //    parent.clientWidth 已包含自身 padding，减去左右 padding 即为表格可用宽度
                const pPadL = parseFloat(pStyle.paddingLeft);
                const pPadR = parseFloat(pStyle.paddingRight);
                const targetWidth = parent.clientWidth - pPadL - pPadR;
                // 5) 先设 width:auto 让表格按内容自然撑开（否则 width:100% 会让 offsetWidth
                //    恒等于容器宽度，缩放循环不触发，但打印时 nowrap 内容仍会溢出）
                const origWidth = t.style.width;
                t.style.width = 'auto';
                // 6) 递归缩小 font-size + padding，直到宽度 <= targetWidth
                let fontSize = parseFloat(getComputedStyle(t).fontSize);
                let iterations = 0;
                while (t.offsetWidth > targetWidth && fontSize > 4 && iterations < 20) {
                    fontSize *= 0.9;
                    t.style.fontSize = fontSize.toFixed(1) + 'px';
                    t.querySelectorAll('th, td').forEach((c) => {
                        c.style.padding = Math.max(1, fontSize * 0.3).toFixed(0) + 'px ' + Math.max(1, fontSize * 0.2).toFixed(0) + 'px';
                    });
                    void t.offsetWidth;
                    iterations++;
                }
                // 7) 缩放完成后设 width:100% 确保表格填满容器，左右边距对称
                t.style.width = '100%';
                if (iterations > 0) n += 1;
            });
            return n;
        }""")
        if adjust_count:
            print(f"[INFO] 已自动缩放 {adjust_count} 个可滚动超宽表格至页面宽度内（内容等比缩小，不裁切）")

        # ---- 窄列内容自适应最小列宽保护 pass ----
        # 窄列内容自适应最小列宽逻辑（源自 html-generator 转换链的估宽经验）：
        # 扫描每列最长内容估算不换行所需最小宽度，若 colgroup 分配的宽度不足则
        # 自动提升该列宽度，多出部分从最宽列按比例扣除。仅保护短内容列（< 25%）。
        # 解决序号/编号/状态等短列表头因列宽不足被 word-break 拆成多行的问题。
        narrow_col_result = await page.evaluate("""() => {
            let adjusted_count = 0;
            // PDF 可用宽度（A4 纵向 210mm - 左右边距各 12mm = 186mm → 约 703px @96dpi）
            const usablePx = (210 - 24) * 96 / 25.4;
            const paddingPx = 32; // 左右内边距各 16px
            function estimateMinPx(text) {
                if (!text) return paddingPx;
                // 取最长一行（按 <br> 分割）
                const lines = text.split(/<br\\s*\\/?>/i);
                let maxLen = 0;
                for (const line of lines) {
                    if (line.length > maxLen) maxLen = line.length;
                }
                if (maxLen === 0) return paddingPx;
                // 统计 CJK 与非 CJK 字符
                let cjk = 0, other = 0;
                for (let i = 0; i < maxLen && i < text.length; i++) {
                    if (text.charCodeAt(i) > 0x2E80) cjk++;
                    else other++;
                }
                // CJK 14px/字，非 CJK 8px/字，加 padding
                return cjk * 14 + other * 8 + paddingPx;
            }
            document.querySelectorAll('table').forEach(table => {
                const colgroup = table.querySelector('colgroup');
                if (!colgroup) return;
                const cols = colgroup.querySelectorAll('col');
                if (!cols.length) return;
                // 提取 colgroup 宽度百分比
                let colPcts = [];
                for (const col of cols) {
                    const style = col.getAttribute('style') || '';
                    const m = style.match(/width\\s*:\\s*([0-9.]+)\\s*%/);
                    colPcts.push(m ? parseFloat(m[1]) : 0);
                }
                const numCols = colPcts.length;
                if (numCols === 0) return;
                // 收集每列最长内容（th + td）
                let colMinPcts = [];
                const rows = table.querySelectorAll('tr');
                for (let ci = 0; ci < numCols; ci++) {
                    let maxText = '';
                    rows.forEach(tr => {
                        const cells = tr.querySelectorAll('th, td');
                        if (ci < cells.length) {
                            const t = (cells[ci].textContent || '').trim();
                            if (t.length > maxText.length) maxText = t;
                        }
                    });
                    const minPx = estimateMinPx(maxText);
                    const minPct = minPx / usablePx * 100;
                    // 仅保护短内容列（< 25%），长文本列允许换行
                    colMinPcts.push(minPct < 25 ? minPct : 0);
                }
                // 提升窄列，从最宽列扣除
                let adjusted = [...colPcts];
                let deficit = 0;
                for (let i = 0; i < numCols; i++) {
                    if (colMinPcts[i] > 0 && adjusted[i] < colMinPcts[i]) {
                        deficit += colMinPcts[i] - adjusted[i];
                        adjusted[i] = colMinPcts[i];
                    }
                }
                if (deficit > 0) {
                    // 从未被提升的列中按宽度比例扣除
                    let shrinkable = [];
                    for (let i = 0; i < numCols; i++) {
                        if (colMinPcts[i] === 0 && adjusted[i] > 5) shrinkable.push([i, adjusted[i]]);
                    }
                    let totalShrinkable = shrinkable.reduce((s, x) => s + x[1], 0);
                    if (totalShrinkable > 0) {
                        for (const [i, v] of shrinkable) {
                            adjusted[i] = v - deficit * (v / totalShrinkable);
                        }
                    }
                    // 归一化到 100%
                    let total = adjusted.reduce((s, x) => s + x, 0);
                    if (total > 0) {
                        adjusted = adjusted.map(x => x / total * 100);
                    }
                    // 写回 colgroup
                    for (let i = 0; i < numCols; i++) {
                        cols[i].setAttribute('style', 'width:' + adjusted[i].toFixed(1) + '%;');
                    }
                    adjusted_count++;
                }
            });
            return { tables_adjusted: adjusted_count };
        }""")
        if narrow_col_result and narrow_col_result['tables_adjusted']:
            print(f"[INFO] 窄列保护 pass: {narrow_col_result['tables_adjusted']} 张表格自动提升窄列宽度")

        # ---- 可拆表表头跨页重复 pass ----
        # CSS 默认把 thead 设为 table-row-group（关闭跨页表头重复，防极短表多余）。
        # 此 pass 对 tbody 行数 ≥ HEADER_REPEAT_MIN_ROWS（当前 6）的表恢复
        # table-header-group，使 Chromium 打印时在新页顶部自动重复表头。
        # 阈值口径：≤5 行属“小表可整块不拆”区间，≥6 行才可能被拆开，拆开就必须有表头。
        header_repeat_result = await page.evaluate("""() => {
            let restored = 0;
            const THRESHOLD = __HEADER_REPEAT_MIN_ROWS__;
            document.querySelectorAll('table').forEach(t => {
                const tbody = t.querySelector('tbody');
                if (!tbody) return;
                const rowCount = tbody.querySelectorAll('tr').length;
                if (rowCount >= THRESHOLD) {
                    const thead = t.querySelector('thead');
                    if (thead) {
                        thead.style.setProperty('display', 'table-header-group', 'important');
                        restored++;
                    }
                }
            });
            return { tables_restored: restored };
        }""".replace("__HEADER_REPEAT_MIN_ROWS__", str(HEADER_REPEAT_MIN_ROWS)))
        if header_repeat_result and header_repeat_result['tables_restored']:
            print(f"[INFO] 表头重复 pass: {header_repeat_result['tables_restored']} 张可拆表（≥{HEADER_REPEAT_MIN_ROWS} 行）恢复跨页表头重复")

        # ---- 大块分页兜底 pass（防整块推页留白，2026-11-04/2026-11-10 事故固化） ----
        # 根因：生成端可能对大块写 `.table-wrap table{break-inside:avoid}`（或 .card 同义），
        #   类选择器特异性高于本脚本注入的 `table{break-inside:auto}`（元素选择器），
        #   avoid 生效后整块被推到下一页 → 前页留白 39%~47%（2026-11-10 验收报告实测）。
        # 兜底：切到 **703px 真实打印宽度**（不再用 800px 近似，近似会低估表高）实测：
        #   ① 表格 ≥300px：内联强制 auto + 行级 avoid + 表头重复；
        #   ② 纯文字卡片 ≥300px：内联强制 auto（内部段落可自然折行拆分）。
        #   内联 !important 优先级最高，必定覆盖生成端任何 CSS；<300px 的小块保持原行为。
        await page.set_viewport_size({"width": 703, "height": 1100})
        tall_table_result = await page.evaluate("""() => {
            const HEIGHT_THRESHOLD = 300;  // 703px 打印视口下约 A4 正文区 3/10 页
            const result = { tall_tables: 0, short_tables: 0, tall_cards: 0 };
            document.querySelectorAll('table').forEach(t => {
                const h = t.getBoundingClientRect().height;
                if (h >= HEIGHT_THRESHOLD) {
                    t.style.setProperty('break-inside', 'auto', 'important');
                    t.style.setProperty('-webkit-column-break-inside', 'auto', 'important');
                    t.style.setProperty('page-break-inside', 'auto', 'important');
                    t.querySelectorAll('tbody tr').forEach(tr => {
                        tr.style.setProperty('break-inside', 'avoid', 'important');
                    });
                    const thead = t.querySelector('thead');
                    if (thead) thead.style.setProperty('display', 'table-header-group', 'important');
                    result.tall_tables++;
                } else {
                    result.short_tables++;
                }
            });
            document.querySelectorAll('.card').forEach(c => {
                if (c.getBoundingClientRect().height < HEIGHT_THRESHOLD) return;
                c.style.setProperty('break-inside', 'auto', 'important');
                c.style.setProperty('-webkit-column-break-inside', 'auto', 'important');
                c.style.setProperty('page-break-inside', 'auto', 'important');
                result.tall_cards++;
            });
            return result;
        }""")
        if tall_table_result and (tall_table_result['tall_tables'] or tall_table_result.get('tall_cards')):
            print(f"[INFO] 大块分页兜底 pass: {tall_table_result['tall_tables']} 张表（≥300px）强制可拆+表头重复，"
                  f"{tall_table_result.get('tall_cards', 0)} 张大卡（≥300px）改为可拆，"
                  f"{tall_table_result['short_tables']} 张小表保持原行为")

        # ---- 页眉页脚提取 pass ----
        # 从 DOM 提取 .page-header / .page-footer 的文本内容，
        # 构造为 Playwright header_template / footer_template 注入每页页眉页脚。
        # HTML 中的 .page-header / .page-footer 已被 @media print display:none 隐藏，
        # 由 header_template / footer_template 替代实现每页重复显示。
        header_footer = await page.evaluate("""() => {
            const result = { header_text: '', footer_text: '' };
            // flex 并排子元素用全角空格分隔，避免 textContent 拍平导致文字粘连
            function extractText(el) {
                if (!el) return '';
                // 判断是否为 flex 布局：内联 style 优先，
                // 再查 <style> 块中该元素 class 的 display 属性
                // （@media print 可能将元素 display 设为 none，getComputedStyle
                //  读到的是 none 而非样式表中的 flex，需直接查原始 CSS 规则）
                let isFlex = false;
                const inlineStyle = el.getAttribute('style') || '';
                if (/display\\s*:\\s*(inline-)?flex/i.test(inlineStyle)) {
                    isFlex = true;
                }
                if (!isFlex) {
                    const classes = el.classList || [];
                    for (const cls of classes) {
                        const sel = '.' + cls;
                        for (const styleTag of document.querySelectorAll('style')) {
                            const text = styleTag.textContent || '';
                            const re = new RegExp(sel.replace(/[.*+?^${}()|[\\]\\\\]/g, '\\\\$&') + '\\\\s*\\\\{[^}]*display\\\\s*:\\\\s*(inline-)?flex', 'i');
                            if (re.test(text)) { isFlex = true; break; }
                        }
                        if (isFlex) break;
                    }
                }
                if (isFlex) {
                    const parts = [];
                    el.childNodes.forEach(child => {
                        if (child.nodeType === 1) {
                            const t = (child.textContent || '').trim();
                            if (t) parts.push(t);
                        }
                    });
                    if (parts.length >= 2) return parts.join('\u3000');
                }
                return (el.textContent || '').trim();
            }
            const hdr = document.querySelector('.page-header');
            if (hdr) result.header_text = extractText(hdr);
            const ftr = document.querySelector('.page-footer');
            if (ftr) result.footer_text = extractText(ftr);
            return result;
        }""")

        has_header = bool(header_footer and header_footer.get('header_text'))
        has_footer = bool(header_footer and header_footer.get('footer_text'))

        # 构造 header_template / footer_template
        # Playwright 的 header/footer template 是独立 HTML 片段，运行在独立上下文中，
        # 不继承页面 CSS，需内联样式。margin 区域高度约 12mm，字号需较小。
        header_template = ""
        footer_template = ""
        pdf_margin = {"top": "12mm", "bottom": "12mm", "left": "12mm", "right": "12mm"}

        if has_header:
            hdr_text = html_mod.escape(header_footer['header_text'])
            header_template = (
                '<div style="width:100%;font-size:9px;color:#5b6b80;'
                'padding:0 12mm;display:flex;justify-content:center;'
                'border-bottom:1px solid #8FA3BC;padding-bottom:3px;box-sizing:border-box;">'
                f'<span>{hdr_text}</span>'
                '</div>'
            )
            pdf_margin["top"] = "18mm"  # 扩大顶部边距给页眉留空间

        if has_footer:
            ftr_text = html_mod.escape(header_footer['footer_text'])
            footer_template = (
                '<div style="width:100%;font-size:9px;color:#5b6b80;'
                'padding:0 12mm;display:flex;justify-content:space-between;'
                'border-top:1px solid #8FA3BC;padding-top:3px;box-sizing:border-box;">'
                f'<span>{ftr_text}</span>'
                '<span>第 <span class="pageNumber"></span> 页 / 共 <span class="totalPages"></span> 页</span>'
                '</div>'
            )
            pdf_margin["bottom"] = "18mm"  # 扩大底部边距给页脚留空间

        if has_header or has_footer:
            print(f"[INFO] 页眉页脚 pass: 注入页眉={'是' if has_header else '否'}, 注入页脚={'是' if has_footer else '否'}")

        # ---- 封面/尾页 min-height 按实际边距动态修正 ----
        # 步骤3 注入的硬编码 min-height: calc(297mm - 26mm) 假设上下边距各 12mm
        # （297-12-12-2mm 留白 = 271mm）。启用页眉/页脚后边距变化
        # （top 12→18mm、bottom 12→18mm），内容区缩小：有页眉时内容区仅
        # 297-18-12 = 267mm < 271mm，封面溢出 4mm 产生空白第 2 页。
        # 此处按最终 pdf_margin 重新注入 min-height（同特异性 + !important，
        # add_style_tag 后注入优先于先前硬编码值），修复空白页。
        if has_header or has_footer:
            min_h_css = (
                '@media print { '
                '.title, .end_page { '
                f'min-height: calc(297mm - 2mm - {pdf_margin["top"]} - {pdf_margin["bottom"]}) !important; '
                '} '
                '}'
            )
            await page.add_style_tag(content=min_h_css)
            print(f"[INFO] 封面/尾页 min-height 按实际边距修正: top={pdf_margin['top']} bottom={pdf_margin['bottom']}")

        # Chromium 在 display_header_footer=True 且对应 template 传空字符串时，
        # 会渲染浏览器默认页眉/页脚（本地文件路径 + 页码 N/M），客户文档中不应出现。
        # 无自定义页眉/页脚时注入空 div 模板抑制默认渲染。
        await page.pdf(
            path=pdf_path,
            format="A4",
            margin=pdf_margin,
            print_background=True,  # 保留背景色/渐变
            display_header_footer=bool(has_header or has_footer),
            header_template=header_template if has_header else '<div></div>',
            footer_template=footer_template if has_footer else '<div></div>',
            prefer_css_page_size=False,
        )

        await browser.close()

    # ---- 问题3（渲染后）：PDF 尾页空白页检测 ----
    _detect_and_remove_trailing_blank_pages(pdf_path)

    print(f"[OK] PDF 文件已生成: {pdf_path}")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        print("用法: python html2pdf.py <input.html> <output.pdf>")
        sys.exit(1)

    input_path = sys.argv[1]
    output_path = sys.argv[2]

    if not os.path.exists(input_path):
        print(f"[ERROR] 输入文件不存在: {input_path}")
        sys.exit(1)

    asyncio.run(convert_html_to_pdf(input_path, output_path))