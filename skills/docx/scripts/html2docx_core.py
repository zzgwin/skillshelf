#!/usr/bin/env python3
"""
html2docx_core.py — 核心层处理（6 种 IR，覆盖 90% 场景）

IR 类型：title_page / heading / paragraph / bullet_list / table / image

被 html2docx.py 主入口 import。
被 html2docx_scene.py / html2docx_advanced.py 跨层 import（process_table / _extract_img_bytes）。
"""

import base64
import io
import re

from bs4 import Tag

from sem_common import get_text_content, parse_table_data, is_decorative_node
from docx_utils import (
    DEFAULT_FONT, CODE_FONT,
    hex_to_rgb, is_dark_color,
    extract_bg_with_gradient_fallback, extract_bg_from_styles,
    extract_color_from_styles, extract_text_align_from_styles,
    extract_font_size_from_styles,
    extract_img_width_px, get_inline_style_prop,
    set_run_font, add_page_break, inject_page_break_before, flush_pending_page_break,
    set_cell_margins, set_table_borders_nil, set_table_borders,
    apply_shading, apply_shading_to_cell, apply_shading_to_run,
    blend_rgba_with_bg, set_table_width_percent,
    add_cell_paragraph,
)
from docx.shared import Inches, Pt, Cm
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.enum.table import WD_TABLE_ALIGNMENT, WD_CELL_VERTICAL_ALIGNMENT, WD_ROW_HEIGHT_RULE
from docx.oxml import OxmlElement


def process_title_page(doc, section, palette, first_block, parsed_styles=None, soup=None):
    """封面页 → 深色渐变底色 + 居中白字标题 + accent 副标题 + 装饰横线，封面独占一页

    实现方式：1x1 表格承载封面内容，单元格设置垂直居中 + 水平居中，
    达到封面内容在页面"上下居中 + 左右居中"的效果。
    背景色优先级：内联 style > <style> 块 .title 选择器 > 调色板主色
    """
    if not first_block:
        add_page_break(doc)
    # 封面背景色取调色板浅色（primary_light），深色文字
    bg_color = palette.get("primary_light", "c9d6f3")
    dark_bg = is_dark_color(bg_color)
    title_color = palette.get("primary", "0f1e33")
    accent_color = palette.get("accent", "64748b")
    sub_color = palette.get("accent_dark", "2563eb")

    h1 = section.find("h1")
    ps = section.find_all("p")
    title_text = get_text_content(h1) if h1 else ""

    # 检测封面 eyebrow 标签（小字号胶囊样式）
    # 支持多个别名 class：.eyebrow / .tag（封面标题前的小标签）
    eyebrow = section.find(class_="eyebrow")
    if not eyebrow or not get_text_content(eyebrow):
        eyebrow = section.find(class_="tag")
    if not eyebrow or not get_text_content(eyebrow):
        eyebrow = None
    eyebrow_text = get_text_content(eyebrow) if eyebrow else ""

    # 检测封面标题前的裸 div（无语义 class，如"ANNUAL REVIEW"、"2026 全新一代"）
    # mode-deck 封面常在 h1 之前用裸 div 承载 eyebrow 文字（可能有 display:inline-block 胶囊，
    # 也可能无 display 属性）。此前只识别 inline-block 裸 div，导致无 display 的裸 div
    # （如"ANNUAL REVIEW"）落入末尾兜底分支、输出顺序错误（沉底）。
    # 放宽：收集 h1 之前所有含文本的裸 div（除非带语义 class），按 HTML 顺序输出为 eyebrow。
    _extra_eyebrow_items = []  # [(text, element), ...] 保持 HTML 顺序
    if not eyebrow_text and h1:
        for child in section.children:
            if not isinstance(child, Tag):
                continue
            if child.name == "h1":
                break  # 遇到 h1 停止（只看标题前的元素）
            # 装饰节点（data-decor="true"，如封面 .ts-deco 装饰数字块）不作为 eyebrow 输出
            if is_decorative_node(child):
                continue
            child_classes = child.get("class", []) or []
            # 跳过有语义 class 的元素（accent-line / title-meta / badge-row / hero-year 等）
            if any(c in child_classes for c in ("accent-line", "title-meta", "badge-row", "hero-year")):
                continue
            # 捕获 h1 之前含文本的裸 div/span（不再要求 display:inline-block）
            # 排除含 h1 的 div（如 div.hero-body）：它不是 eyebrow，而是标题容器，
            # 若误判为 eyebrow 会将整个 hero-body 内容（h1+副标题）重复输出。
            if child.name in ("div", "span"):
                if child.find("h1"):
                    continue
                from docx_utils import join_flex_children_text
                t = join_flex_children_text(child, soup) or get_text_content(child)
                if t:
                    _extra_eyebrow_items.append((t, child))
    # 检测封面 title-meta（数据指标行）
    title_meta = section.find(class_="title-meta")
    meta_items = []
    if title_meta:
        for item in title_meta.find_all(class_="meta-item"):
            val_el = item.find(class_="value")
            label_el = item.find(class_="label")
            if val_el and label_el:
                meta_items.append((get_text_content(val_el), get_text_content(label_el)))

    # 检测封面内嵌图片（.hero-img img 或直接 img）
    img = section.find("img")
    img_bytes = _extract_img_bytes(img) if img else None

    # 1x1 表格承载封面，实现垂直居中
    table = doc.add_table(rows=1, cols=1)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    set_table_borders_nil(table)
    set_table_width_percent(table, 100)
    cell = table.cell(0, 0)
    cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
    set_cell_margins(cell, top=120, start=120, bottom=120, end=120)
    # 单元格级底色（2026-10-27 补齐）：此前仅有段落级 shading，段落间距与
    # 单元格上下 120twips 内边距区域露白，深色封面出现白条、整页色打折
    if bg_color:
        apply_shading_to_cell(cell, bg_color)
    # 行高动态计算：按页面实际可用高度设置（A4 纵向 29.7cm − 上下边距 1.5cm×2 = 26.7cm），
    # 避免写死 24cm 导致封面内容偏上（未占满整页，垂直居中只在表格内部生效）。
    # AT_LEAST 规则保证内容超长时自动扩展不会被截断。
    _page_h = 29.7  # A4 纵向（默认值，docx 尚未设置 section 时用默认）
    try:
        _sec = doc.sections[0]
        _page_h = _sec.page_height / 360000.0  # EMU → cm (1cm=360000EMU)
    except Exception:
        pass
    _top_m = 1.5
    _bot_m = 1.5
    try:
        _top_m = doc.sections[0].top_margin / 360000.0
        _bot_m = doc.sections[0].bottom_margin / 360000.0
    except Exception:
        pass
    _avail_h = max(_page_h - _top_m - _bot_m - 0.4, 20.0)  # 留 0.4cm 余量，防 cover-no-header 分节段溢出产生空白页
    row = table.rows[0]
    row.height_rule = WD_ROW_HEIGHT_RULE.AT_LEAST
    row.height = Cm(_avail_h)

    # 机密水印（confidential-watermark）→ 封面左上角
    # page-header 已改由 html2docx.py 的 _inject_header_footer 统一提取注入 Word section header，
    # 不再在封面内重复输出。
    _conf_prefix_lines = []  # [(text, is_bold), ...]
    if soup:
        wm = soup.find(class_="confidential-watermark")
        if wm:
            wm_text = get_text_content(wm)
            if wm_text:
                _conf_prefix_lines.append((wm_text, True))

    if _conf_prefix_lines:
        # 机密信息占用第一个段落（左对齐），后续标题/副标题新建段落
        conf_para = cell.paragraphs[0]
        conf_para.alignment = WD_ALIGN_PARAGRAPH.LEFT
        conf_para.paragraph_format.space_before = Pt(0)
        conf_para.paragraph_format.space_after = Pt(10)
        if bg_color:
            apply_shading(conf_para, bg_color)
        for ci, (ctext, cbold) in enumerate(_conf_prefix_lines):
            if ci > 0:
                conf_para.add_run("\n")
            run_c = conf_para.add_run(ctext)
            c_color = "#ffffff" if dark_bg else palette.get("primary", "1e293b")
            set_run_font(run_c, size=Pt(10), bold=cbold, color=hex_to_rgb(c_color))
        _title_para_pool = None  # 标题段落需要新建
    else:
        _title_para_pool = cell.paragraphs[0]  # 无机密信息时，标题用第一个段落

    # ===== 封面徽章（.badge-row .status-pill）：标题上方，与 HTML 顺序一致 =====
    # HTML 中封面可能是 <div class="badge-row"><span class="status-pill danger">…</span>…
    # 转换脚本此前不认识 badge-row，会落入下方"兜底输出"分支被追加到封面末尾。
    # 这里显式识别，在标题之前按 HTML 顺序输出，视觉降级为字符底纹胶囊。
    badge_row = section.find(class_="badge-row")
    badge_pills = []
    if badge_row:
        _pill_els = list(badge_row.find_all(class_="status-pill"))
        # 兑底（2026-10-21）：badge-row 内无 .status-pill 子元素时，收集直接子 span
        # （短文本 ≤12 字）作为徽章——注册类名承载意图，子元素命名放宽，
        # 防生成端只写 badge-row 忘写 status-pill 时徽章静默丢失
        if not _pill_els:
            _pill_els = [el for el in badge_row.find_all("span", recursive=False)
                         if get_text_content(el) and len(get_text_content(el)) <= 12]
        for pill in _pill_els:
            pill_text = get_text_content(pill)
            if not pill_text:
                continue
            # 提取前景/背景色：内联 style 优先，再从 <style> 块按类选择器提取
            pill_style = pill.get("style", "") or ""
            pill_classes = pill.get("class", [])
            pill_sel = ".".join(["." + c for c in pill_classes])
            pill_bg = extract_bg_with_gradient_fallback(pill_style)
            if not pill_bg:
                pill_bg = extract_bg_from_styles(
                    parsed_styles, [pill_sel, ".title " + pill_sel], soup)
            pill_fg = extract_color_from_styles(
                parsed_styles, [pill_sel, ".title " + pill_sel], soup,
                inline_style=pill_style)
            # rgba 半透明背景（如 info 徽章 rgba(255,255,255,0.2)）与封面底色混合成不透明色
            if pill_bg and pill_bg.startswith("rgba"):
                pill_bg = blend_rgba_with_bg(pill_bg, bg_color)
            # 前景色兜底：danger → 深红；其余 → 白/主色
            if not pill_fg:
                if "danger" in pill_classes:
                    pill_fg = "c62828"
                elif "warning" in pill_classes:
                    pill_fg = "e65100"
                elif "success" in pill_classes:
                    pill_fg = "2e7d32"
                else:
                    pill_fg = "ffffff" if dark_bg else accent_color
            # 背景色兜底：danger 浅粉底；info/其余 半透明白混合后的浅色
            if not pill_bg:
                if "danger" in pill_classes:
                    pill_bg = "fce4ec"
                elif "warning" in pill_classes:
                    pill_bg = "fff3e0"
                elif "success" in pill_classes:
                    pill_bg = "e8f5e9"
                else:
                    # info / 未知徽章：深色封面上用半透明白混合出的浅色底
                    pill_bg = blend_rgba_with_bg("rgba(255,255,255,0.25)", bg_color) or "eef3f9"
            # 浅色封面背景上，若徽章文字为浅色/白色（如深色封面 HTML 的白字被 CSS 提取），
            # 适配为深色文字，避免白字浅底不可读（遵循"深底白字、浅底深字"原则）。
            # 已发生事故：封面 CSS 用 rgba(255,255,255,0.95) 白字徽章，转 Word 后
            # 封面背景降级为浅色 primary_light，白字在浅底上几乎不可见。
            if not dark_bg and pill_fg and not is_dark_color(pill_fg):
                pill_fg = title_color if is_dark_color(title_color) else accent_color
            badge_pills.append((pill_text, pill_fg, pill_bg))

    # 位置感知（2026-10-21 修复徽章跑位，事故：智能家居提案 .badges 沉到封面末尾）：
    # 徽章带在 DOM 中位于 h1 之前 → 输出在标题上方（历史行为兼容）；
    # 位于 h1 之后 → 按徽章带在副标题 p 序列中的 DOM 顺序插队输出（见 ps 循环）。
    _direct_kids = [c for c in section.children if isinstance(c, Tag)]
    badge_after_h1 = False
    if badge_row is not None and h1 is not None:
        try:
            badge_after_h1 = _direct_kids.index(badge_row) > _direct_kids.index(h1)
        except ValueError:
            badge_after_h1 = False  # 嵌套容器等拿不到直接索引时保持旧行为

    _badge_emitted = False

    def _emit_after_h1_badges():
        """h1 之后的徽章带输出（插队/兜底共用，只输出一次）"""
        nonlocal _badge_emitted
        if _badge_emitted:
            return
        _badge_emitted = True
        badge_para = cell.add_paragraph()
        badge_para.alignment = WD_ALIGN_PARAGRAPH.CENTER
        badge_para.paragraph_format.space_before = Pt(4)
        badge_para.paragraph_format.space_after = Pt(10)
        if bg_color:
            apply_shading(badge_para, bg_color)
        for bi, (btxt, bfg, bbg) in enumerate(badge_pills):
            if bi > 0:
                sep_run = badge_para.add_run("\u3000")
                sep_run.font.name = DEFAULT_FONT
                set_run_font(sep_run, size=Pt(12), color=hex_to_rgb(bfg))
            run_b = badge_para.add_run(btxt)
            set_run_font(run_b, size=Pt(12), bold=True, color=hex_to_rgb(bfg))
            if bbg:
                apply_shading_to_run(run_b, bbg)

    if badge_pills and not badge_after_h1:
        if _title_para_pool is not None:
            # 无机密信息：徽章占用第一个段落，标题/eyebrow 后续新建
            badge_para = _title_para_pool
            _title_para_pool = None
        else:
            badge_para = cell.add_paragraph()
        badge_para.alignment = WD_ALIGN_PARAGRAPH.CENTER
        badge_para.paragraph_format.space_before = Pt(0)
        badge_para.paragraph_format.space_after = Pt(12)
        if bg_color:
            apply_shading(badge_para, bg_color)
        for bi, (btxt, bfg, bbg) in enumerate(badge_pills):
            if bi > 0:
                # 徽章之间用全角空格分隔（Word 中并排效果）
                sep_run = badge_para.add_run("\u3000")
                sep_run.font.name = DEFAULT_FONT
                set_run_font(sep_run, size=Pt(12), color=hex_to_rgb(bfg))
            run_b = badge_para.add_run(btxt)
            set_run_font(run_b, size=Pt(12), bold=True, color=hex_to_rgb(bfg))
            if bbg:
                apply_shading_to_run(run_b, bbg)

    # eyebrow 标签（小字号胶囊样式，标题之前）
    # 支持多个：.eyebrow 单个 + h1 前裸 div 列表（_extra_eyebrow_items），按 HTML 顺序输出
    _eyebrow_paras = []
    if eyebrow_text:
        _eyebrow_paras.append(eyebrow_text)
    if _extra_eyebrow_items:
        _eyebrow_paras.extend([t for t, _el in _extra_eyebrow_items])

    # hero-year（.hero-year 类，如"2026"）：标题后、装饰线前输出大号年份
    # 读取内联/CSS font-size，映射 Pt；颜色用 palette accent 金色（CSS 渐变无法还原）
    hero_year_text = ""
    hero_year_size = None
    hero_year = section.find(class_="hero-year")
    if hero_year:
        _t = get_text_content(hero_year)
        if _t:
            hero_year_text = _t
            # 字号：内联 font-size 优先，再查 <style> 块 .hero-year
            inline_fs = get_inline_style_prop(hero_year.get("style", ""), "font-size")
            if inline_fs:
                hero_year_size = inline_fs
            else:
                hero_year_size = extract_font_size_from_styles(
                    parsed_styles, [".hero-year", ".title .hero-year"], soup)

    if _eyebrow_paras:
        if _title_para_pool is not None:
            # 无机密信息：eyebrow 占用第一个段落，标题新建
            eb_para = _title_para_pool
            _title_para_pool = None
        else:
            # 有机密信息：eyebrow 和标题都新建段落
            eb_para = cell.add_paragraph()
        eb_para.alignment = WD_ALIGN_PARAGRAPH.CENTER
        eb_para.paragraph_format.space_before = Pt(0)
        eb_para.paragraph_format.space_after = Pt(12)
        if bg_color:
            apply_shading(eb_para, bg_color)
        eb_color = "#ffffff" if dark_bg else accent_color
        # 多个 eyebrow 项目：同一段落内用全角空格分隔，保持视觉在同一行
        for ei, eb_text in enumerate(_eyebrow_paras):
            if ei > 0:
                sep_eb = eb_para.add_run("\u3000")
                set_run_font(sep_eb, size=Pt(11), color=hex_to_rgb(eb_color))
            run_eb = eb_para.add_run(eb_text)
            set_run_font(run_eb, size=Pt(11), bold=True, color=hex_to_rgb(eb_color))
        title_para = cell.add_paragraph()
    else:
        title_para = _title_para_pool if _title_para_pool is not None else cell.add_paragraph()

    # 标题（居中）
    title_para.alignment = WD_ALIGN_PARAGRAPH.CENTER
    title_para.paragraph_format.space_before = Pt(0)
    title_para.paragraph_format.space_after = Pt(8)
    if bg_color:
        apply_shading(title_para, bg_color)
    run = title_para.add_run(title_text)
    set_run_font(run, size=Pt(28), bold=True, color=hex_to_rgb(title_color))

    # hero-year 大号年份：标题后、装饰线前（与 HTML 顺序一致）
    if hero_year_text:
        hy_para = cell.add_paragraph()
        hy_para.alignment = WD_ALIGN_PARAGRAPH.CENTER
        hy_para.paragraph_format.space_before = Pt(0)
        hy_para.paragraph_format.space_after = Pt(8)
        if bg_color:
            apply_shading(hy_para, bg_color)
        run_hy = hy_para.add_run(hero_year_text)
        # 渐变无法还原：用金色系 #b79a4a（CSS 起始色）
        hy_color = "#b79a4a" if dark_bg else accent_color
        set_run_font(run_hy, size=Pt(hero_year_size if hero_year_size else 48), bold=True,
                     color=hex_to_rgb(hy_color))

    # 装饰横线（accent 色）
    line_para = cell.add_paragraph()
    line_para.alignment = WD_ALIGN_PARAGRAPH.CENTER
    line_para.paragraph_format.space_before = Pt(0)
    line_para.paragraph_format.space_after = Pt(8)
    if bg_color:
        apply_shading(line_para, bg_color)
    run_line = line_para.add_run("─" * 8)
    set_run_font(run_line, size=Pt(12), color=hex_to_rgb(accent_color))

    # 副标题（居中）— 用 _add_rich_text_runs 写入以保留 <br> 换行；
    # 徽章带插队（2026-10-21）：badge-row 在 DOM 中位于当前 p 之前 → 先输出徽章，
    # 严格保持 HTML 顺序（修复此前徽章排到全部 meta 行之后的问题）
    for p in ps:
        text = get_text_content(p)
        if not text:
            continue
        if badge_pills and badge_after_h1 and badge_row is not None and not _badge_emitted:
            try:
                if _direct_kids.index(p) > _direct_kids.index(badge_row):
                    _emit_after_h1_badges()
            except ValueError:
                pass  # p 非 section 直接子元素（嵌套容器）→ 无法定位，循环后兜底
        para2 = cell.add_paragraph()
        para2.alignment = WD_ALIGN_PARAGRAPH.CENTER
        para2.paragraph_format.space_before = Pt(2)
        para2.paragraph_format.space_after = Pt(2)
        if bg_color:
            apply_shading(para2, bg_color)
        _add_rich_text_runs(para2, p, default_size=Pt(14), default_color=sub_color)

    # 徽章带位于 h1 之后但未插队（在所有 p 之后 / 索引拿不到）→ 副标题序列末尾输出
    if badge_pills and badge_after_h1:
        _emit_after_h1_badges()

    # title-meta 数据指标行（嵌套在封面单元格内的多列表格）
    if meta_items:
        # 分隔线（封面单元格内）
        sep_para = cell.add_paragraph()
        sep_para.alignment = WD_ALIGN_PARAGRAPH.CENTER
        sep_para.paragraph_format.space_before = Pt(8)
        sep_para.paragraph_format.space_after = Pt(4)
        if bg_color:
            apply_shading(sep_para, bg_color)
        sep_run = sep_para.add_run("─" * 40)
        set_run_font(sep_run, size=Pt(8), color=hex_to_rgb(accent_color))

        # 嵌套在封面单元格内的多列表格（cell.add_table 避免 doc.add_table 导致 title-meta 溢出到下一页）
        meta_table = cell.add_table(rows=1, cols=len(meta_items))
        meta_table.alignment = WD_TABLE_ALIGNMENT.CENTER
        set_table_borders_nil(meta_table)
        set_table_width_percent(meta_table, 100)
        for j, (val, label) in enumerate(meta_items):
            m_cell = meta_table.cell(0, j)
            m_cell.vertical_alignment = WD_CELL_VERTICAL_ALIGNMENT.CENTER
            # 单元格级底色（apply_shading_to_cell 避免段落级 shading 干扰嵌套表格内容）
            if bg_color:
                apply_shading_to_cell(m_cell, bg_color)
            # 数值（大字号加粗）
            p_val = m_cell.paragraphs[0]
            p_val.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p_val.paragraph_format.space_before = Pt(2)
            p_val.paragraph_format.space_after = Pt(2)
            run_val = p_val.add_run(val)
            set_run_font(run_val, size=Pt(15), bold=True,
                         color=hex_to_rgb("#ffffff" if dark_bg else title_color))
            # 标签（小字号浅色）
            p_label = m_cell.add_paragraph()
            p_label.alignment = WD_ALIGN_PARAGRAPH.CENTER
            p_label.paragraph_format.space_before = Pt(0)
            p_label.paragraph_format.space_after = Pt(2)
            run_label = p_label.add_run(label)
            set_run_font(run_label, size=Pt(9), color=hex_to_rgb(sub_color))

    # 封面内嵌图片插入单元格内（副标题之后、分页之前）
    if img_bytes:
        try:
            img_para = cell.add_paragraph()
            img_para.alignment = WD_ALIGN_PARAGRAPH.CENTER
            img_para.paragraph_format.space_before = Pt(8)
            img_para.paragraph_format.space_after = Pt(4)
            if bg_color:
                apply_shading(img_para, bg_color)
            run = img_para.add_run()
            run.add_picture(io.BytesIO(img_bytes), width=Inches(3.5))
        except Exception as e:
            print(f"[WARN] 封面图片处理失败: {e}")

    # 兜底：输出封面内未被前面逻辑处理的含文本子元素（div/span 等）
    # 避免封面内非标准标签承载的内容丢失（如 .meta/.subtitle 等 div 元素）
    # 已处理的标签：h1（标题）、p（副标题）、.eyebrow、.title-meta、.accent-line、img
    handled_tags = {"h1"}
    for child in section.children:
        if not isinstance(child, Tag):
            continue
        child_classes = child.get("class", [])
        # 跳过已处理的类型
        if child.name in handled_tags:
            continue
        if child.name == "p":
            continue  # 已在副标题循环中输出
        if "eyebrow" in child_classes or "title-meta" in child_classes or "tag" in child_classes:
            continue
        if "hero-year" in child_classes:
            continue  # 大号年份已在标题后输出
        if "badge-row" in child_classes:
            continue  # 徽章已在封面标题上方输出
        if "accent-line" in child_classes:
            continue
        if child.name == "img":
            continue
        # 装饰节点（data-decor="true"，如 .ts-deco 装饰数字块）不参与兜底输出
        if is_decorative_node(child):
            continue
        # 封面内嵌 <table>（如 .info-table 单位信息表）：按行输出普通段落，
        # 每行一个段落、行内各单元格用全角空格分隔，保留行间换行。
        # 不用 get_text_content 拍平成一段文字，也不做嵌套表格。
        if child.name == "table":
            trs = child.find_all("tr")
            td_color = "#ffffff" if dark_bg else sub_color
            for tr in trs:
                tds = tr.find_all(["td", "th"])
                parts = [get_text_content(td) for td in tds if get_text_content(td)]
                if not parts:
                    continue
                row_para = cell.add_paragraph()
                row_para.alignment = WD_ALIGN_PARAGRAPH.CENTER
                row_para.paragraph_format.space_before = Pt(2)
                row_para.paragraph_format.space_after = Pt(2)
                if bg_color:
                    apply_shading(row_para, bg_color)
                run_row = row_para.add_run("\u3000".join(parts))
                set_run_font(run_row, size=Pt(12), color=hex_to_rgb(td_color))
            continue
            continue  # 空 table 也跳过
        # 跳过含 h1 的 div（如 div.hero-body）：它是标题容器，
        # 内部的 h1 和 p 已由前面逻辑处理，整体输出会导致内容重复。
        if child.name == "div" and child.find("h1"):
            continue
        # 跳过已作为 eyebrow 输出的裸 div/span（如"ANNUAL REVIEW"、"2026 全新一代"）
        if _extra_eyebrow_items and child.name in ("div", "span"):
            if any(get_text_content(child) == t for t, _el in _extra_eyebrow_items):
                continue
        # 提取文本内容：flex 容器并排子元素用全角空格分隔，非 flex 递归获取
        from docx_utils import join_flex_children_text
        text = join_flex_children_text(child, soup) or get_text_content(child)
        if not text:
            continue
        # 按副标题样式输出
        extra_para = cell.add_paragraph()
        # 读取内联 font-size，有则用，无则用副标题字号 13pt（提前读取，供 _add_rich_text_runs 使用）
        inline_fs = get_inline_style_prop(child.get("style", ""), "font-size")
        extra_size = Pt(inline_fs) if inline_fs else Pt(13)
        # 读取内联 color，有则用，无则用副标题颜色
        inline_color = get_inline_style_prop(child.get("style", ""), "color")
        extra_color = inline_color or sub_color
        # 读取 text-align：内联优先，再从 <style> 块按 class 查�找，最后降级 CENTER
        inline_align = get_inline_style_prop(child.get("style", ""), "text-align")
        if not inline_align and child_classes:
            # 构造候选 selector：.class1、.class1.class2、section.title .class1
            class_sel = ".".join(["." + c for c in child_classes])
            inner_sel = class_sel
            title_child_sel = ".title " + class_sel
            inline_align = extract_text_align_from_styles(
                parsed_styles, [inner_sel, title_child_sel], soup)
        # 检查 display: inline-block：封面 .title 设 text-align:center，
        # inline-block 子元素的 text-align 只控制其内部文字对齐，整体仍由
        # 父容器居中。Word 无 inline-block 概念，段落对齐直接决定视觉位置，
        # 因此 inline-block 元素应继承封面居中（CENTER），不用自身 text-align。
        is_inline_block = False
        raw_style = child.get("style", "") or ""
        if re.search(r'display\s*:\s*inline-block', raw_style, re.IGNORECASE):
            is_inline_block = True
        if not is_inline_block and child_classes:
            class_sel = ".".join(["." + c for c in child_classes])
            candidates = [class_sel, ".title " + class_sel]
            # 优先走 parsed_styles（cssutils 预解析）
            if parsed_styles:
                for sel in candidates:
                    props = parsed_styles.get(sel)
                    if props and props.get("display", "").strip().lower() == "inline-block":
                        is_inline_block = True
                        break
            # cssutils 不可用时正则兜底：从 <style> 块原始文本提取 display
            if not is_inline_block and soup is not None:
                for style_tag in soup.find_all("style"):
                    style_text = style_tag.string or ""
                    for sel in candidates:
                        pattern = re.escape(sel) + r'\s*\{[^}]*?display\s*:\s*inline-block'
                        if re.search(pattern, style_text, re.IGNORECASE | re.DOTALL):
                            is_inline_block = True
                            break
                    if is_inline_block:
                        break
        if is_inline_block:
            extra_para.alignment = WD_ALIGN_PARAGRAPH.CENTER
        elif inline_align == "left":
            extra_para.alignment = WD_ALIGN_PARAGRAPH.LEFT
        elif inline_align == "right":
            extra_para.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        elif inline_align == "justify":
            extra_para.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
        else:
            extra_para.alignment = WD_ALIGN_PARAGRAPH.CENTER
        extra_para.paragraph_format.space_before = Pt(2)
        extra_para.paragraph_format.space_after = Pt(2)
        if bg_color:
            apply_shading(extra_para, bg_color)
        # 用 _add_rich_text_runs 写入子节点：保留 <br> 换行、<b>/<i>/<u> 及内联样式，
        # 避免 get_text_content 把 <br> 合并成一行（如 .doc-info 四行信息挤成一行）。
        # 文本为空但存在 <br> 等空标签时，get_text_content 返回空会提前 continue，
        # 此处 text 非空才进入，行为与原先一致。
        # flex 容器（并排信息行）：用 join_flex_children_text 的空格分隔文本直接写入，
        # 不走 _add_rich_text_runs（它会按 DOM 拍平导致子元素粘连）
        from docx_utils import join_flex_children_text as _jft, _is_flex_layout as _ifl
        if _ifl(child, soup):
            run_extra = extra_para.add_run(text)
            set_run_font(run_extra, size=extra_size, color=hex_to_rgb(extra_color))
        else:
            _add_rich_text_runs(extra_para, child, default_size=extra_size, default_color=extra_color)

    # 封面后不再主动添加分页符：
    # 封面使用 1×1 表格承载（行高 ≈ 一页），Word 自然在下一页继续。
    # 主动 add_page_break 会产生 pending 标记，被后续段落 inject 后导致空白页。



def process_heading(doc, section, palette, need_page_break=False):
    """章节标题 → Heading 1/2/3/4/5/6"""
    # 语义块自身可能是 h1-h6（class="heading" 直接挂在标题标签上）
    is_heading_tag = section.name in ("h1", "h2", "h3", "h4", "h5", "h6")
    heading_tag = section if is_heading_tag else section.find(["h1", "h2", "h3", "h4", "h5", "h6"])
    level = int(section.get("data-level", 1))
    # 从标签推断层级（h1→1，h2→2，h3→3，h4→4，h5→5，h6→6），无 data-level 时
    if not section.get("data-level"):
        tag_map = {"h1": 1, "h2": 2, "h3": 3, "h4": 4, "h5": 5, "h6": 6}
        if heading_tag and heading_tag.name in tag_map:
            level = tag_map[heading_tag.name]
    text = get_text_content(heading_tag) if heading_tag else get_text_content(section)
    # 标题颜色：优先读取 HTML 内联 color（如深色底上的白字标题），回退调色板主色
    inline_color = get_inline_style_prop(heading_tag.get("style", "") if heading_tag else "", "color")
    title_color = inline_color or palette.get("primary", "1e293b")
    if level <= 9:
        h = doc.add_heading(text, level=level)
        for run in h.runs:
            set_run_font(
                run,
                size=Pt(18 if level == 1 else (16 if level == 2 else (14 if level == 3 else 12))),
                bold=True,
                color=hex_to_rgb(title_color),
            )
        if need_page_break or flush_pending_page_break(doc):
            inject_page_break_before(h)
    else:
        para = doc.add_paragraph()
        run = para.add_run(text)
        set_run_font(run, size=Pt(14), bold=True, color=hex_to_rgb(title_color))


def _add_rich_text_runs(para, element, default_size=None, default_color=None, default_bold=False, soup=None):
    """将元素内的文本按子节点写入段落，保留 <b>/<strong> 加粗、<em>/<i> 斜体、
    <u> 下划线、<br> 换行与 <span style="color/font-size"> 内联样式。

    递归遍历：文本节点 → 普通 run；<b>/<strong> → 加粗 run；<em>/<i> → 斜体 run；
    <u> → 下划线 run；<br> → 段内换行；<span> 读取内联 color/font-size。
    其他标签（a/span 等）递归其子节点，尽量不丢失文本。
    default_size/default_color/default_bold：未命中任何内联样式时的兑底值。
    soup：可选，传入后可识别 class 定义的 flex 容器（内联 style flex 无需 soup）。

    空白处理：只压缩连续空白为单空格（保留跨节点文本中的单个空格，
    避免中文语境下"和 落地"被合并为"和落地"）。

    flex 子项间隔还原（2026-11-06）：浏览器中 display:flex + gap 的子项视觉有间隙，
    转 Word 拍平后文本直接粘连（如"REVIEW VERDICT评审结论"）。flex 容器的相邻
    可见子项之间插入一个空格；源码已有空白（空格文本节点/前导空白）时不重复
    插入，避免双空格。
    """
    from bs4 import NavigableString, Comment
    from docx_utils import get_inline_style_prop, set_run_font, add_hyperlink, add_internal_hyperlink

    def append_text(text, bold=False, italic=False, underline=False, size=None, color=None):
        text = re.sub(r"\s+", " ", text)
        if not text:
            return
        run = para.add_run(text)
        final_color = color if color is not None else default_color
        set_run_font(
            run,
            size=size if size is not None else default_size,
            bold=bold if bold is not None else default_bold,
            color=None if final_color is None else hex_to_rgb(final_color),
        )
        if italic:
            run.italic = True
        if underline:
            run.underline = True
        return run

    def walk(node, bold=False, italic=False, underline=False, size=None, color=None):
        if isinstance(node, NavigableString):
            append_text(str(node), bold, italic, underline, size, color)
            return
        if not isinstance(node, Tag):
            return
        if node.name == "br":
            run = para.add_run()
            run.add_break()
            return
        node_bold = bold or node.name in ("b", "strong")
        node_italic = italic or node.name in ("em", "i")
        node_underline = underline or node.name == "u"
        node_size = size
        node_color = color
        # <a href> 超链接：提取链接文本并插入可点击超链接，不再递归子节点
        if node.name == "a" and node.get("href"):
            href = node.get("href", "").strip()
            # cite 引用标识（锚点跳转）：#source-N → 内部超链接 + 上标
            if href.startswith("#source-") or ("cite" in (node.get("class") or [])):
                link_text = get_text_content(node) or href
                link_text = re.sub(r"\s+", " ", link_text).strip()
                if link_text:
                    # 锚点名：#source-1 → source_1（横杠换下划线，符合 Word 书签命名规范）
                    anchor = href.lstrip("#").replace("-", "_")
                    add_internal_hyperlink(
                        para, anchor, link_text,
                        size=size if size is not None else default_size,
                        color=node_color if node_color is not None else None,
                        superscript=True,
                    )
                    return
            # 过滤锚点/纯 JS 链接（无外部跳转价值）
            if href and not href.startswith(("#", "javascript:", "mailto:")):
                link_text = get_text_content(node) or href
                link_text = re.sub(r"\s+", " ", link_text).strip()
                if link_text:
                    add_hyperlink(para, href, text=link_text,
                                  size=size if size is not None else default_size,
                                  color=node_color if node_color is not None else "0563c1")
                    return
        # span 内联样式：读取 color / font-size（就近覆盖）
        if node.name in ("span", "font", "a"):
            style_str = node.get("style", "")
            if style_str:
                c = get_inline_style_prop(style_str, "color")
                if c:
                    node_color = c
                fs = get_inline_style_prop(style_str, "font-size")
                if fs:
                    node_size = fs
                if get_inline_style_prop(style_str, "bold"):
                    node_bold = True
        # ===== flex 子项间隔还原（2026-11-06）=====
        # 快速预筛：≥2 个含可见文本的子项才可能需要间隔（避免每个节点都跑 flex 检测）
        children = list(node.children)
        _need_gap = False
        if len(children) >= 2:
            _vis = 0
            for _c in children:
                if isinstance(_c, NavigableString) and not isinstance(_c, Comment):
                    if re.sub(r"\s+", " ", str(_c)).strip():
                        _vis += 1
                elif isinstance(_c, Tag) and get_text_content(_c):
                    _vis += 1
                if _vis >= 2:
                    _need_gap = True
                    break
        if _need_gap:
            from docx_utils import _is_flex_layout
            if _is_flex_layout(node, soup):
                _prev_item = False
                _ws_seen = False
                for child in children:
                    _is_text = isinstance(child, NavigableString) and not isinstance(child, Comment)
                    if _is_text:
                        _raw = str(child)
                        _ws_only = not re.sub(r"\s+", " ", _raw).strip()
                        _lead_ws = bool(_raw) and _raw[:1].isspace()
                        # 先标记已有间隔再判断插入，防双空格
                        if _lead_ws or _ws_only:
                            _ws_seen = True
                        _visible = not _ws_only
                    else:
                        _ws_only = False
                        _lead_ws = False
                        _visible = isinstance(child, Tag) and bool(get_text_content(child))
                    if _visible and _prev_item and not _ws_seen:
                        append_text(" ")
                    if _visible:
                        _prev_item = True
                        _ws_seen = False
                    elif _ws_only or _lead_ws:
                        _ws_seen = True
                    walk(child, node_bold, node_italic, node_underline, node_size, node_color)
                return
        for child in children:
            walk(child, node_bold, node_italic, node_underline, node_size, node_color)

    walk(element)


def process_paragraph(doc, section, palette=None, soup=None):
    """正文段落 → Body 段落（保留加粗/斜体/下划线/局部字号颜色 + <br> 换行）

    段落默认字号/颜色优先读取 HTML 内联 style，回退调色板 text 色。
    支持传入 NavigableString（bare text 兜底为 paragraph 时的场景）。
    """
    from docx_utils import get_inline_style_prop
    from bs4 import NavigableString
    # NavigableString 兜底：直接作为纯文本段落输出
    if isinstance(section, NavigableString):
        text = re.sub(r"\s+", " ", str(section)).strip()
        if not text:
            flush_pending_page_break(doc)
            return
        para = doc.add_paragraph()
        default_color = (palette or {}).get("text") or "1f2d3d"
        run = para.add_run(text)
        set_run_font(run, color=hex_to_rgb(default_color))
        para.paragraph_format.space_before = Pt(2)
        para.paragraph_format.space_after = Pt(4)
        if flush_pending_page_break(doc):
            inject_page_break_before(para)
        return
    p = section.find("p")
    if p is None:
        p = section
    if not get_text_content(p):
        flush_pending_page_break(doc)
        return
    para = doc.add_paragraph()
    # 内联样式：font-size（px→pt 换算）与 color（hex）
    inline_size = get_inline_style_prop(p.get("style", ""), "font-size") or get_inline_style_prop(section.get("style", ""), "font-size")
    inline_color = get_inline_style_prop(p.get("style", ""), "color") or get_inline_style_prop(section.get("style", ""), "color")
    default_size = Pt(inline_size) if inline_size else None  # None → 继承 Normal 11pt
    default_color = inline_color or ((palette or {}).get("text") or "1f2d3d")
    _add_rich_text_runs(para, p, default_size=default_size, default_color=default_color, soup=soup)
    if flush_pending_page_break(doc):
        inject_page_break_before(para)
    para.paragraph_format.space_before = Pt(2)
    para.paragraph_format.space_after = Pt(4)
    # 首行缩进：读取 text-indent（内联 style 优先，再查 <style> 块 CSS 类）
    text_indent = get_inline_style_prop(p.get("style", ""), "text-indent") or \
                  get_inline_style_prop(section.get("style", ""), "text-indent")
    if not text_indent and soup is not None:
        # 查 <style> 块中 p / section class 的 text-indent（如 .paragraph { text-indent: 2em }）
        from bs4 import Tag as _Tag_p
        for elem_to_check in (section, p):
            if not isinstance(elem_to_check, _Tag_p):
                continue
            elem_classes = elem_to_check.get("class", []) or []
            for cls in elem_classes:
                sel = "." + cls
                for style_tag in soup.find_all("style"):
                    style_text = style_tag.string or ""
                    m = re.search(re.escape(sel) + r'\s*\{[^}]*text-indent\s*:\s*([0-9.]+)\s*(em|px|pt|rem)', style_text, re.IGNORECASE | re.DOTALL)
                    if m:
                        text_indent = (float(m.group(1)), m.group(2).lower())
                        break
                if text_indent:
                    break
            if text_indent:
                break
    if text_indent:
        val, unit = text_indent
        if unit == "em" or unit == "rem":
            # em/rem → Word 首行缩进字符数（2em = 2 字符）
            from docx.oxml.ns import qn as _qn_indent
            _pPr = para.paragraph_format.element.get_or_add_pPr()
            _ind = _pPr.find(_qn_indent("w:ind"))
            if _ind is None:
                _ind = OxmlElement("w:ind")
                _pPr.append(_ind)
            _ind.set(_qn_indent("w:firstLineChars"), str(int(val * 100)))
        elif unit == "px":
            # px → pt → cm（1px=0.75pt，1pt≈0.0353cm）
            _cm = val * 0.75 * 0.0353
            para.paragraph_format.first_line_indent = Cm(_cm)
        elif unit == "pt":
            _cm = val * 0.0353
            para.paragraph_format.first_line_indent = Cm(_cm)


def process_bullet_list(doc, section, soup=None, _list_style_none=None, _indent_level=0):
    """列表 → Word 列表段落

    检测 list-style:none（内联 style 或 <style> 块 CSS 类）：命中则不用
    List Bullet/Number 样式（无圆点/序号），改用普通段落 + 缩进。
    li 的 padding-left → Word 段落缩进，实现二级标题缩进效果。

    嵌套列表支持：li 含直接子 ol/ul 时，先写入非列表内容到当前段落，
    再递归处理子列表（每级递增缩进），避免子列表文本被拍平到父段落。
    _list_style_none: 父列表递归传递，跳过重复检测
    _indent_level: 嵌套层级（0=顶层），用于默认缩进回退
    """
    from bs4 import Tag as _Tag
    is_list_tag = section.name in ("ul", "ol")
    ul = section if is_list_tag else (section.find("ul") or section.find("ol"))
    if ul is None:
        ul = section
    if ul.name not in ("ul", "ol"):
        ul = None
    if not ul:
        # 直接遍历 li
        lis = section.find_all("li", recursive=False)
        is_ordered = False
    else:
        lis = ul.find_all("li", recursive=False)
        is_ordered = ul.name == "ol"
    if not lis:
        flush_pending_page_break(doc)
        return

    # 检测 list-style:none：内联优先，再查 <style> 块中 ul/ol 及其 class 的样式
    # _list_style_none 由父列表递归传递时直接使用，跳过重复检测
    if _list_style_none is not None:
        list_style_none = _list_style_none
    else:
        list_style_none = False
        # 1) 内联 style
        if ul and get_inline_style_prop(ul.get("style", ""), "list-style") == "none":
            list_style_none = True
        if ul and get_inline_style_prop(ul.get("style", ""), "list-style-type") == "none":
            list_style_none = True
        # 2) <style> 块 CSS 类：ul 的 class（如 .toc ul）
        if not list_style_none and ul is not None and soup is not None:
            ul_classes = ul.get("class", []) or []
            # 构造候选 selector：.class1、ul.class1、.parent .class1（如 .toc ul）
            candidates = []
            if ul_classes:
                candidates.append(".".join(["." + c for c in ul_classes]))
                candidates.append("ul." + ".".join(ul_classes))
            # 父容器的 class + ul 标签（如 .toc ul）
            parent = ul.parent
            if parent:
                parent_classes = parent.get("class", []) or []
                if parent_classes:
                    p_sel = ".".join(["." + c for c in parent_classes])
                    candidates.append(p_sel + " ul")
                    candidates.append(p_sel + " li")
            # 也查 section 本身的 class
            section_classes = section.get("class", []) or []
            if section_classes:
                s_sel = ".".join(["." + c for c in section_classes])
                candidates.append(s_sel + " ul")
                candidates.append(s_sel)
            for style_tag in soup.find_all("style"):
                style_text = style_tag.string or ""
                for sel in candidates:
                    sel_esc = re.escape(sel)
                    if re.search(sel_esc + r'\s*\{[^}]*list-style(?:-type)?\s*:\s*none', style_text, re.IGNORECASE | re.DOTALL):
                        list_style_none = True
                        break
                if list_style_none:
                    break

    from docx_utils import add_bookmark
    first_li = True
    for li in lis:
        if not get_text_content(li):
            continue
        if list_style_none:
            # 无符号列表：普通段落，不加项目符号
            para = doc.add_paragraph()
        elif is_ordered:
            para = doc.add_paragraph(style="List Number")
        else:
            para = doc.add_paragraph(style="List Bullet")
        # 为带 id 属性的 li 插入书签（支持 cite 引用标识跳转）
        li_id = li.get("id")
        if li_id:
            bookmark_name = li_id.replace("-", "_")
            add_bookmark(para, bookmark_name)
        # li 的 padding-left → Word 段落缩进（支持二级缩进，如目录 .lv2）
        li_padding_left = get_inline_style_prop(li.get("style", ""), "padding-left")
        if not li_padding_left and soup is not None:
            # 查 <style> 块中 li class 的 padding-left（如 .toc li.lv2）
            li_classes = li.get("class", []) or []
            if li_classes:
                li_sel = ".".join(["." + c for c in li_classes])
                # 加上父级 class 前缀（如 .toc li.lv2）
                parent = li.parent.parent if li.parent else None
                prefixed_sels = []
                if parent:
                    p_classes = parent.get("class", []) or []
                    if p_classes:
                        prefixed_sels.append(".".join(["." + c for c in p_classes]) + " li." + ".".join(li_classes))
                prefixed_sels.append(li_sel)
                for style_tag in soup.find_all("style"):
                    style_text = style_tag.string or ""
                    for sel in prefixed_sels:
                        sel_esc = re.escape(sel)
                        m = re.search(sel_esc + r'\s*\{[^}]*padding-left\s*:\s*([0-9.]+)\s*(px|em|rem|pt)', style_text, re.IGNORECASE | re.DOTALL)
                        if m:
                            li_padding_left = (float(m.group(1)), m.group(2).lower())
                            break
                    if li_padding_left:
                        break
        if li_padding_left:
            val, unit = li_padding_left
            if unit in ("px", "pt"):
                _cm = val * (0.0353 if unit == "pt" else 0.0265)  # px→cm(96dpi), pt→cm
                para.paragraph_format.left_indent = Cm(_cm)
            elif unit in ("em", "rem"):
                para.paragraph_format.left_indent = Cm(val * 0.53)  # 1em≈0.53cm(15px)
        elif _indent_level > 0:
            # 嵌套列表默认缩进：优先读取父 ol/ul 的 padding-left，回退按层级递增
            _parent_pl = get_inline_style_prop(ul.get("style", ""), "padding-left") if ul else None
            if _parent_pl:
                _pv, _pu = _parent_pl
                if _pu in ("px", "pt"):
                    para.paragraph_format.left_indent = Cm(_pv * (0.0353 if _pu == "pt" else 0.0265))
                elif _pu in ("em", "rem"):
                    para.paragraph_format.left_indent = Cm(_pv * 0.53)
            else:
                para.paragraph_format.left_indent = Cm(0.53 * _indent_level)
        # 检查 li 是否含直接子 ol/ul（嵌套列表）
        _nested = [c for c in li.children if isinstance(c, _Tag) and c.name in ("ol", "ul")]
        if _nested:
            # 有嵌套列表：只写入非列表内容到当前段落，再递归处理子列表
            for _child in li.children:
                if isinstance(_child, _Tag) and _child.name in ("ol", "ul"):
                    continue
                _add_rich_text_runs(para, _child)
            for _sub in _nested:
                process_bullet_list(doc, _sub, soup, _list_style_none=list_style_none, _indent_level=_indent_level + 1)
        else:
            # 无嵌套列表：原逻辑
            _add_rich_text_runs(para, li)
        if first_li:
            if flush_pending_page_break(doc):
                inject_page_break_before(para)
            first_li = False


def process_table(doc, section, palette=None, parsed_styles=None, soup=None):
    """数据表格 → Word Table（全宽 + 表标题行 + 统一淡边框 + 表头 shading）

    Args:
        parsed_styles: cssutils 预解析的 <style> 块样式字典（用于提取 th class 宽度）
        soup: 可选，BS4 文档对象（cssutils 不可用时正则兜底提取 class 宽度）
    """
    table_elem = section.find("table") if section.name != "table" else section
    if not table_elem:
        flush_pending_page_break(doc)
        return
    rows, merges, detail_map = parse_table_data(table_elem)
    if not rows:
        flush_pending_page_break(doc)
        return
    thead = table_elem.find("thead")
    has_header = thead is not None
    if not has_header:
        # 无 <thead> 时兜底（2026-11-04 新增）：首行多数单元格为 <th> 也视为表头。
        # 与 postprocess 的"表头只补不改"配套——真实表头必须由转换端打 tblHeader
        # 标记（末尾 shading/tblHeader 逻辑只认 has_header），否则无 thead 但带 <th>
        # 的规范表格会在后处理环节失去跨页表头重复（功能退化）。
        _scope = table_elem.find("tbody")
        if _scope is None:
            _scope = table_elem
        _first_tr = _scope.find("tr")
        if _first_tr is not None:
            _cell_tags = [c.name for c in _first_tr.children
                          if isinstance(c, Tag) and c.name in ("th", "td")]
            if _cell_tags and _cell_tags.count("th") * 2 >= len(_cell_tags):
                has_header = True
    num_cols = max(len(r) for r in rows)
    num_data_rows = len(rows)
    # detail_map: [(after_row_idx, detail_text)] — 每个 detail 在对应数据行下方插入一行
    num_detail_rows = len(detail_map)
    total_rows = num_data_rows + num_detail_rows
    # 表标题（优先 .table-caption 父级容器 > data-caption 属性 > figcaption）
    # .table-caption 可能含更完整文本（如"表1："前缀），优先查找父级 .table-wrap 中的 .table-caption
    caption = ""
    # 先从父级 .table-wrap（或最近的含 .table-caption 的祖先）查找
    parent_wrap = section.find_parent(class_="table-wrap")
    if parent_wrap:
        cap_div = parent_wrap.find(class_="table-caption")
        if cap_div:
            caption = get_text_content(cap_div)
    if not caption:
        caption = section.get("data-caption", "")
    if not caption:
        figcaption = table_elem.find("figcaption")
        if figcaption:
            caption = get_text_content(figcaption)
    if not caption:
        cap_div = section.find(class_="table-caption")
        if cap_div:
            caption = get_text_content(cap_div)
    if caption:
        cap_para = doc.add_paragraph()
        cap_para.alignment = WD_ALIGN_PARAGRAPH.CENTER
        cap_para.paragraph_format.space_before = Pt(6)
        cap_para.paragraph_format.space_after = Pt(4)
        # 表题与表格绑定（防"表题孤悬页尾、表格在下页"）：
        # 标题样式已自带 keepNext，但表题是普通段落，必须在此显式打上
        cap_para.paragraph_format.keep_with_next = True
        run_cap = cap_para.add_run(caption)
        run_cap.font.size = Pt(11)
        run_cap.bold = True
        run_cap.font.color.rgb = hex_to_rgb((palette or {}).get("primary", "1e293b"))

    table = doc.add_table(rows=total_rows, cols=num_cols)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER

    # 判断是否为"可横向滚动"的宽表（父容器有 overflow-x: auto/scroll）
    # 这类表格列多，均分列宽会导致每列过窄、文字密集换行
    # 宽表改用 autofit（按内容自动分配列宽）+ 减小 padding；普通表格保持全宽 100%
    # 检测方式：父容器内联 style 含 overflow-x:auto/scroll，或 class 名含滚动特征
    parent_elem = table_elem.parent
    is_scrollable = False
    if parent_elem and hasattr(parent_elem, 'get'):
        inline_style = parent_elem.get("style", "")
        import re as _re
        if _re.search(r'overflow[_-]x\s*:\s*(auto|scroll)', inline_style, _re.I) or \
           _re.search(r'overflow\s*:\s*(auto|scroll)', inline_style, _re.I):
            is_scrollable = True
    # 内联没找到，检查 class 名是否含滚动容器特征
    if not is_scrollable and parent_elem:
        parent_classes = parent_elem.get("class", []) or []
        scroll_keywords = ('gantt', 'scroll', 'overflow', 'horizontal-scroll')
        for cls in parent_classes:
            if any(kw in cls.lower() for kw in scroll_keywords):
                is_scrollable = True
                break

    if is_scrollable and num_cols > 5:
        # 宽表：autofit + 减小 padding（不缩字号）
        table.autofit = True
        # 设 tblLayout=autofit（让 Word 按内容自动分配列宽）
        from docx.oxml.ns import qn as _qn
        _tbl = table._tbl
        _tblPr = _tbl.tblPr
        if _tblPr is None:
            _tblPr = OxmlElement("w:tblPr")
            _tbl.insert(0, _tblPr)
        _existing = _tblPr.find(_qn("w:tblLayout"))
        if _existing is not None:
            _tblPr.remove(_existing)
        _layout = OxmlElement("w:tblLayout")
        _layout.set(_qn("w:type"), "autofit")
        _tblPr.append(_layout)
        # 删除 tblW（避免锁死表格总宽度）
        _existing_w = _tblPr.find(_qn("w:tblW"))
        if _existing_w is not None:
            _tblPr.remove(_existing_w)
        # 删除 tblGrid 中固定列宽值，让 Word 根据内容重新分配
        _grid = _tbl.find(_qn("w:tblGrid"))
        if _grid is not None:
            for _gc in _grid.findall(_qn("w:gridCol")):
                _gc.set(_qn("w:w"), "0")
        # 清除各单元格固定宽度（删除 tcW 元素）
        for _row in table.rows:
            for _cell in _row.cells:
                _tcPr = _cell._tc.get_or_add_tcPr()
                _tcW = _tcPr.find(_qn("w:tcW"))
                if _tcW is not None:
                    _tcPr.remove(_tcW)
    else:
        set_table_width_percent(table, 100)
        # 普通表格：三级提取各列宽度（colgroup > th 内联 > th class 样式），
        # 避免 Word 默认均分列宽（序号列和主要内容列一样宽）
        from docx.oxml.ns import qn as _qn
        import re as _re2
        # 1) <colgroup> 内 <col> 的 width（百分比或 px）
        colgroup_widths = []
        colgroup = table_elem.find("colgroup")
        if colgroup is not None:
            for col in colgroup.find_all("col"):
                col_style = col.get("style", "")
                m_pct = _re2.search(r'width\s*:\s*(\d+(?:\.\d+)?)\s*%', col_style, _re2.I)
                m_px = _re2.search(r'width\s*:\s*(\d+(?:\.\d+)?)\s*px', col_style, _re2.I)
                if m_pct:
                    colgroup_widths.append(("pct", float(m_pct.group(1))))
                elif m_px:
                    colgroup_widths.append(("px", float(m_px.group(1))))
                else:
                    colgroup_widths.append(None)
        # 2) th 内联 width（X% 或 Npx）
        th_tags = table_elem.find_all("th")
        if not th_tags:
            first_tr = table_elem.find("tr")
            if first_tr:
                th_tags = first_tr.find_all("th")
        # 3) th 的 class 在 <style> 块中的宽度（如 .swot-axis { width:60px }）
        th_inline_widths = []
        for th in th_tags:
            style_str = th.get("style", "")
            m_pct = _re2.search(r'width\s*:\s*(\d+(?:\.\d+)?)\s*%', style_str, _re2.I)
            m_px = _re2.search(r'width\s*:\s*(\d+(?:\.\d+)?)\s*px', style_str, _re2.I)
            if m_pct:
                th_inline_widths.append(("pct", float(m_pct.group(1))))
            elif m_px:
                th_inline_widths.append(("px", float(m_px.group(1))))
            else:
                # class 样式兜底：.cls { width: X% | Xpx }
                th_cls = th.get("class") or []
                cls_width = None
                for cls in th_cls:
                    cls_style = None
                    if parsed_styles:
                        for selector, props in parsed_styles.items():
                            if selector.strip() == "." + cls and "width" in props:
                                cls_style = props["width"]
                                break
                    if cls_style is None and soup is not None:
                        for style_tag in soup.find_all("style"):
                            style_text = style_tag.string or ""
                            m_cls = _re2.search(
                                r'\.' + _re2.escape(cls) + r'\s*\{[^}]*?width\s*:\s*([0-9.]+)\s*(%|px)',
                                style_text, _re2.I | _re2.DOTALL)
                            if m_cls:
                                cls_style = m_cls.group(1) + m_cls.group(2)
                                break
                    if cls_style:
                        m_cls_pct = _re2.match(r'([0-9.]+)\s*%', cls_style.strip())
                        m_cls_px = _re2.match(r'([0-9.]+)\s*px', cls_style.strip())
                        if m_cls_pct:
                            cls_width = ("pct", float(m_cls_pct.group(1)))
                        elif m_cls_px:
                            cls_width = ("px", float(m_cls_px.group(1)))
                        break
                th_inline_widths.append(cls_width)
        # 4) 合并：colgroup 优先，缺列用 th 值补充
        col_widths = []
        for i in range(num_cols):
            cg = colgroup_widths[i] if i < len(colgroup_widths) else None
            th_w = th_inline_widths[i] if i < len(th_inline_widths) else None
            col_widths.append(cg if cg is not None else th_w)
        # 5) px 归一化为百分比（相对页面可用宽度 17.4cm≈986px）
        #    同时统计已知百分比总和与未知列数
        container_width_px = 986.0  # A4 纵向 21cm − 左右边距 1.8cm×2 = 17.4cm
        known_sum = 0.0
        unknown_count = 0
        for w in col_widths:
            if w is None:
                unknown_count += 1
            elif w[0] == "px":
                known_sum += w[1] / container_width_px * 100
            else:
                known_sum += w[1]
        # 未知列均分剩余宽度
        if unknown_count > 0:
            avg = (100 - known_sum) / unknown_count if unknown_count else 0
            col_widths = [w if w is not None else ("pct", avg) for w in col_widths]
        # 全部列均为 None（无任何宽度信息）→ 放弃应用，走均分
        col_widths_pct = []
        for w in col_widths:
            if w[0] == "px":
                col_widths_pct.append(w[1] / container_width_px * 100)
            else:
                col_widths_pct.append(w[1])

        # ---- 窄列内容自适应最小列宽保护 ----
        # 扫描每列实际内容，按字符类型估算不换行所需最小宽度；
        # 若 colgroup 分配的宽度 < 最小需求，提升到最小需求，多出宽度从最宽列扣除。
        # 仅保护短内容列（最小需求 < 可用宽度 25%），长文本列允许换行不强行提升。
        if col_widths_pct and num_cols == len(col_widths_pct):
            available_cm = container_width_px / 56.7  # 1cm ≈ 56.7px (96dpi)
            cell_padding_cm = 0.56  # 左右内边距各约 0.28cm
            def _estimate_min_cm(text):
                """估算文本不换行所需最小宽度（cm）"""
                if not text:
                    return cell_padding_cm
                max_line = max((len(line) for line in text.split("\n")), default=0)
                if max_line == 0:
                    return cell_padding_cm
                cjk = sum(1 for c in text[:max_line] if ord(c) > 0x2E80)
                other = max_line - cjk
                return cjk * 0.28 + other * 0.16 + cell_padding_cm
            # 收集每列最长内容
            col_min_pct = []
            for col_idx in range(num_cols):
                max_text = ""
                for row_data in rows:
                    if col_idx < len(row_data):
                        cell_text = str(row_data[col_idx]).strip()
                        # 取单元格内最长一行（按 <br> 分割）
                        lines = cell_text.split("<br>")
                        longest = max(lines, key=len) if lines else cell_text
                        if len(longest) > len(max_text):
                            max_text = longest
                min_cm = _estimate_min_cm(max_text)
                # 转 pct：短内容列（< 25% 可用宽度）才保护
                min_pct = min_cm / available_cm * 100
                if min_pct < 25:
                    col_min_pct.append(min_pct)
                else:
                    col_min_pct.append(0)  # 长文本列不保护
            # 检查并提升窄列
            adjusted = list(col_widths_pct)
            deficit = 0.0
            for i in range(num_cols):
                if col_min_pct[i] > 0 and adjusted[i] < col_min_pct[i]:
                    deficit += col_min_pct[i] - adjusted[i]
                    adjusted[i] = col_min_pct[i]
            if deficit > 0:
                # 从未被提升的列中按宽度比例扣除
                shrinkable = [(i, adjusted[i]) for i in range(num_cols)
                              if col_min_pct[i] == 0 and adjusted[i] > 5]
                total_shrinkable = sum(v for _, v in shrinkable)
                if total_shrinkable > 0:
                    for i, v in shrinkable:
                        ratio = v / total_shrinkable
                        adjusted[i] = v - deficit * ratio
            # 归一化到总和 100%
            total_adj = sum(adjusted)
            if total_adj > 0:
                col_widths_pct = [w / total_adj * 100 for w in adjusted]

        # 只在全部列都有有效宽度（>0）时应用，避免全部 None 导致除零
        if col_widths_pct and num_cols == len(col_widths_pct) and all(w > 0 for w in col_widths_pct):
            # A4 纵向可用宽度从 docx section 实际读取（twips）
            try:
                sec = doc.sections[0]
                page_w_twips = int(sec.page_width.twips) - int(sec.left_margin.twips) - int(sec.right_margin.twips)
            except Exception:
                page_width_twips = 10524
            else:
                page_width_twips = page_w_twips
            # 按百分比重算（确保总和=100%）
            total = sum(col_widths_pct)
            if total > 0 and not (is_scrollable and num_cols > 5):
                _tbl = table._tbl
                # 设置 tblLayout=fixed，让 Word 严格按 tblGrid 列宽渲染
                # （不设 fixed 时 Word 走 autofit，会忽略 tblGrid 折中计算列宽）
                _tblPr = _tbl.tblPr
                if _tblPr is not None:
                    _existing_layout = _tblPr.find(_qn("w:tblLayout"))
                    if _existing_layout is not None:
                        _tblPr.remove(_existing_layout)
                    _layout = OxmlElement("w:tblLayout")
                    _layout.set(_qn("w:type"), "fixed")
                    _tblPr.append(_layout)
                _grid = _tbl.find(_qn("w:tblGrid"))
                if _grid is not None:
                    grid_cols = _grid.findall(_qn("w:gridCol"))
                    for j, gc in enumerate(grid_cols):
                        if j < len(col_widths_pct):
                            w_twips = int(col_widths_pct[j] / total * page_width_twips)
                            gc.set(_qn("w:w"), str(w_twips))
                # 同步设置所有行单元格宽度（不只是第一行）
                # （只设 tblGrid 不够，Word 优先看各行 tcW，未设的行会退回均分）
                for row in table.rows:
                    for j, cell in enumerate(row.cells):
                        if j < len(col_widths_pct):
                            w_twips = int(col_widths_pct[j] / total * page_width_twips)
                            _tcPr = cell._tc.get_or_add_tcPr()
                            _tcW = _tcPr.find(_qn("w:tcW"))
                            if _tcW is None:
                                _tcW = OxmlElement("w:tcW")
                                _tcPr.append(_tcW)
                            _tcW.set(_qn("w:type"), "dxa")
                            _tcW.set(_qn("w:w"), str(w_twips))
    border_color = (palette or {}).get("border", "dbe4ef")
    set_table_borders(table, color="D2D2D2", sz="4")
    # 表格承载待分页标记
    if flush_pending_page_break(doc):
        first_cell = table.cell(0, 0)
        if first_cell.paragraphs:
            inject_page_break_before(first_cell.paragraphs[0])
    # 获取 HTML 行元素（用于富文本写入，保留 <b>/<strong> 加粗等格式）
    # 跳过 .row-detail 行：parse_table_data 已将 row-detail 从 rows 中排除，
    # 此处必须同步过滤，否则 html_cells 与 rows 行数不一致，按下标写入时错位
    tr_tags = [tr for tr in table_elem.find_all("tr")
               if "row-detail" not in (tr.get("class") or [])]
    html_cells = []
    for tr in tr_tags:
        cells_in_row = tr.find_all(["td", "th"], recursive=False)
        html_cells.append(cells_in_row)

    # 构建 逻辑行→物理行 映射：每个 detail 占一行，插入到对应数据行后面
    # after_row 表示 detail 应紧跟在 rows[after_row] 之后
    # 例：detail_map = [(0, 'detail_0'), (1, 'detail_1')]
    #   row 0 → physical 0, detail_0 → physical 1, row 1 → physical 2, detail_1 → physical 3, ...
    logical_to_physical = {}
    phys = 0
    detail_after_rows = {}  # after_row_idx -> list of physical row indices for details
    detail_idx = 0
    for i in range(num_data_rows):
        logical_to_physical[i] = phys
        phys += 1
        # 插入属于当前行后的 detail 行
        while detail_idx < len(detail_map) and detail_map[detail_idx][0] == i:
            detail_after_rows.setdefault(i, []).append(phys)
            phys += 1
            detail_idx += 1
    # 处理 after_row == -1（表头前）的 detail
    pre_details = []
    for di in range(len(detail_map)):
        if detail_map[di][0] == -1:
            pre_details.append(di)

    for i, row_data in enumerate(rows):
        phys_row = logical_to_physical[i]
        for j, cell_text in enumerate(row_data):
            if j < num_cols:
                cell = table.cell(phys_row, j)
                # 富文本写入：优先遍历 HTML td/th 子节点，保留 <b> 加粗与 <br> 换行；
                # 取不到 HTML 元素时回退纯文本
                td_el = None
                if i < len(html_cells) and j < len(html_cells[i]):
                    td_el = html_cells[i][j]
                if td_el is not None:
                    # 读取 td/th 内联样式：font-size / color 优先，回退默认
                    td_inline_size = get_inline_style_prop(td_el.get("style", ""), "font-size")
                    td_inline_color = get_inline_style_prop(td_el.get("style", ""), "color")
                    # 单元格内联背景色（通用机制，2026-10-20 新增）：
                    # 渐变取中间色降级，rgba 忽略透明度。此前该路径不解析 td 背景，
                    # 导致甘特图进度块/状态色块在 Word 中全部丢失、白字★白底不可见
                    td_inline_bg = (extract_bg_with_gradient_fallback(td_el.get("style", ""))
                                    or get_inline_style_prop(td_el.get("style", ""), "background"))
                    # 单元格内联水平对齐（通用机制，2026-10-21 新增）：
                    # 甘特图 ★/· 符号格靠 text-align:center 居中，此前该路径不解析
                    # text-align，符号在 Word 中左贴边不居中
                    td_inline_align = get_inline_style_prop(td_el.get("style", ""), "text-align")
                    # 单元格内联垂直对齐（通用机制，2026-10-21 新增）：HTML td 默认垂直居中但
                    # Word 单元格默认顶对齐，行高被高行撑起时符号贴顶不居中；显式声明才转
                    td_inline_valign = get_inline_style_prop(td_el.get("style", ""), "vertical-align")
                    if has_header and phys_row == 0:
                        d_size = Pt(td_inline_size) if td_inline_size else Pt(10.5)
                        d_color = td_inline_color or "000000"
                    else:
                        d_size = Pt(td_inline_size) if td_inline_size else Pt(11)
                        d_color = td_inline_color or ((palette or {}).get("text") or "1f2d3d")
                    # 检测 td 直接子元素中是否含 ≥2 个块级元素（p/div）：
                    # 有则每个块级元素独立成段（如签字区多行内容），无则原逻辑拍平写入
                    _block_children = [c for c in td_el.children
                                       if isinstance(c, Tag) and c.name in ("p", "div")]
                    if len(_block_children) >= 2:
                        _first_block = True
                        for _bc in _block_children:
                            if _first_block:
                                para = cell.paragraphs[0]
                                _first_block = False
                            else:
                                para = add_cell_paragraph(cell)
                            _add_rich_text_runs(para, _bc, default_size=d_size, default_color=d_color)
                        if has_header and phys_row == 0:
                            for _p in cell.paragraphs:
                                for run in _p.runs:
                                    run.bold = True
                    else:
                        para = cell.paragraphs[0]
                        _add_rich_text_runs(para, td_el, default_size=d_size, default_color=d_color)
                        if has_header and phys_row == 0:
                            # 表头行：HTML 未加粗时也保持加粗（表头语义）
                            for run in para.runs:
                                run.bold = True
                    # 单元格内联背景 → w:shd 底纹；表头行除外（表头统一走 header_grad_a，
                    # 避免逐格底色打乱表头风格，也避免与末尾表头 shading 逻辑重复 append）
                    if td_inline_bg and not (has_header and phys_row == 0):
                        apply_shading_to_cell(cell, td_inline_bg)
                    # 单元格内联对齐 → Word 段落对齐（作用到单元格全部段落，
                    # 覆盖多块分支）；left/未写不处理，保持 Word 默认左对齐
                    if td_inline_align:
                        _align_map = {"center": WD_ALIGN_PARAGRAPH.CENTER,
                                      "right": WD_ALIGN_PARAGRAPH.RIGHT,
                                      "justify": WD_ALIGN_PARAGRAPH.JUSTIFY}
                        _align = _align_map.get(td_inline_align)
                        if _align is not None:
                            for _p in cell.paragraphs:
                                _p.alignment = _align
                    # 单元格内联垂直对齐 → Word 单元格 vAlign
                    if td_inline_valign:
                        _va_map = {"top": WD_CELL_VERTICAL_ALIGNMENT.TOP,
                                   "middle": WD_CELL_VERTICAL_ALIGNMENT.CENTER,
                                   "bottom": WD_CELL_VERTICAL_ALIGNMENT.BOTTOM}
                        _va = _va_map.get(td_inline_valign)
                        if _va is not None:
                            cell.vertical_alignment = _va
                else:
                    cell.text = cell_text
                    if has_header and phys_row == 0:
                        for paragraph in cell.paragraphs:
                            for run in paragraph.runs:
                                run.bold = True
                                run.font.size = Pt(10.5)
                                set_run_font(run)
                    else:
                        for paragraph in cell.paragraphs:
                            for run in paragraph.runs:
                                run.font.size = Pt(11)
                                set_run_font(run)
                # 宽表减小 padding 挤出更多空间（不缩字号）
                if is_scrollable and num_cols > 5:
                    set_cell_margins(cell, top=20, start=30, bottom=20, end=30)
                else:
                    set_cell_margins(cell, top=80, start=120, bottom=80, end=120)

    # 填充 row-detail 行：合并所有列，写入详情文本，浅灰背景
    # detail_map: [(after_row, detail_text), ...] — after_row 是逻辑行索引
    # detail_after_rows: {after_row: [phys_row1, phys_row2, ...]}
    # 需要按顺序将 detail_map 中的文本分配到 detail_after_rows 的物理行
    for after_row, phys_rows in sorted(detail_after_rows.items()):
        # 找到所有属于此 after_row 的 detail 文本
        texts = [t for ar, t in detail_map if ar == after_row]
        for idx, pr in enumerate(phys_rows):
            if idx >= len(texts):
                break
            detail_text = texts[idx]
            # 合并整行所有列
            try:
                merged_cell = table.cell(pr, 0)
                for j in range(1, num_cols):
                    merged_cell = merged_cell.merge(table.cell(pr, j))
            except Exception:
                merged_cell = table.cell(pr, 0)
            # 合并后清除可能残留的默认空段落文本，写入详情
            para = merged_cell.paragraphs[0]
            # 清除默认空 run（python-docx 创建时可能有空段落）
            para.paragraph_format.space_before = Pt(2)
            para.paragraph_format.space_after = Pt(2)
            para.paragraph_format.left_indent = Cm(0.3)
            run = para.add_run(detail_text)
            set_run_font(run, size=Pt(9), color=hex_to_rgb("64748b"))
            # 浅灰背景
            apply_shading_to_cell(merged_cell, "f8fafc")
            set_cell_margins(merged_cell, top=20, start=60, bottom=20, end=60)

    # 表头行 shading：取调色板表头渐变左端（header_grad_a），无调色板时回退浅蓝
    header_bg = (palette or {}).get("header_grad_a") or "D6E4F0"
    if has_header and rows:
        for j in range(num_cols):
            apply_shading_to_cell(table.cell(0, j), header_bg)

    # 表头行跨页重复：带 <thead> 的表格，首行标记 w:tblHeader，
    # Word 渲染跨页表格时自动在新页顶部重复表头（与 HTML 打印/PDF 的 thead 重复行为对齐）
    if has_header and rows and len(table.rows) > 0:
        _tr_h = table.rows[0]._tr
        _trPr_h = _tr_h.get_or_add_trPr()
        if _trPr_h.find(_qn("w:tblHeader")) is None:
            _tblHeader = OxmlElement("w:tblHeader")
            _tblHeader.set(_qn("w:val"), "true")
            _trPr_h.append(_tblHeader)

    # 重建合并单元格（colspan/rowspan）—— 使用物理行索引
    # merges 中的 r 是逻辑行索引，需转换为物理行索引
    for m in sorted(merges, key=lambda x: (-x["r"], -x["c"])):
        r_logical, c, rs, cs = m["r"], m["c"], m["rs"], m["cs"]
        # 转换起始行为物理行
        r = logical_to_physical.get(r_logical, r_logical)
        # rowspan 跨度：逻辑行 r_logical..r_logical+rs-1 对应的物理行可能不连续
        # 简化处理：取逻辑范围内最后行的物理行 + 1 作为结束
        r_end_logical = min(r_logical + rs - 1, num_data_rows - 1)
        r_end = logical_to_physical.get(r_end_logical, r_end_logical)
        if r >= total_rows or c >= num_cols:
            continue
        c_end = min(c + cs - 1, num_cols - 1)
        if r_end == r and c_end == c:
            continue
        try:
            merged = table.cell(r, c).merge(table.cell(r_end, c_end))
            if merged is not None:
                pass
        except Exception:
            pass


def _add_picture_to_cell(cell, doc, img_stream, width=Inches(2.5)):
    """在单元格段落中插入图片（python-docx 正确方式）"""
    from copy import deepcopy
    from docx.oxml import OxmlElement
    img_stream.seek(0)
    inline_shape = doc.add_picture(img_stream, width=width)
    last_para = doc.paragraphs[-1]
    shape_elem = deepcopy(inline_shape._inline)
    last_para._element.getparent().remove(last_para._element)
    run = cell.paragraphs[0].add_run()
    # OOXML 规范：run 内图片必须 w:r > w:drawing > wp:inline 三层嵌套。
    # 直接 append wp:inline 缺 w:drawing 包裹层：schema 非法（打开可能被
    # Word 要求修复），且格式健康 pass 按 w:drawing 探不到图、纯图浮动
    # 表格会被误判空表删除。与 html2docx_scene._insert_chart_png_in_cell
    # 同口径（2026-10-22 事故修复同步，2026-10-27 补齐本处）
    _drawing = OxmlElement('w:drawing')
    _drawing.append(shape_elem)
    run._element.append(_drawing)


def _extract_img_bytes(img):
    """从 img 标签提取 base64 图片字节；失败返回 None"""
    src = img.get("src", "")
    if not src.startswith("data:image/"):
        return None
    # 2026-10-27：正则放宽为 [\w.+-]+ 以匹配 svg+xml 等 MIME 子类型；
    # SVG 仍不进 Word（python-docx 不支持），但由“静默丢”变为显式 WARN
    match = re.match(r"data:image/([\w.+-]+);base64,(.+)", src)
    if not match:
        return None
    if "svg" in match.group(1).lower():
        _alt = (img.get("alt") or "")[:20]
        print(f"[WARN] SVG <img>（data:image/svg+xml）Word 不支持已跳过；"
              f"数据图请改用 SVG 图表卡结构（card 内置 svg，走截图通道），"
              f"装饰图请用 CSS mask 通道。alt={_alt!r}")
        return None
    try:
        return base64.b64decode(match.group(2))
    except Exception:
        return None


def process_image(doc, section):
    """图片 → InlineShape（data-float → 表格定位；宽度按 HTML 映射）"""
    img = section.find("img") if section.name != "img" else section
    if not img:
        flush_pending_page_break(doc)
        return
    float_attr = section.get("data-float", "center")
    img_bytes = _extract_img_bytes(img)
    # 从 HTML 提取宽度：百分比 → 按页面可用宽换算；像素 → 直接换算英寸
    page_content_width = 21.0 - 1.8 - 1.8  # A4 21cm - 左右边距(1.8cm*2，与 html2docx.py 一致)
    width_px = extract_img_width_px(img)
    if width_px is None:
        width_in = 5.0  # 默认 center 宽度
        if float_attr == "full":
            width_in = 6.5
        elif float_attr in ("left", "right", "wrap"):
            width_in = 2.5
    elif width_px <= 1.0:
        # 百分比（0.5 = 50%）
        width_in = page_content_width * width_px / 2.54
    else:
        # 像素值：按 96dpi 换算英寸
        width_in = width_px / 96.0
        width_in = max(1.0, min(width_in, 6.5))
    if img_bytes:
        try:
            img_stream = io.BytesIO(img_bytes)
            if float_attr in ("left", "right", "wrap"):
                # 使用双列表格定位实现浮动
                tbl = doc.add_table(rows=1, cols=2)
                set_table_borders_nil(tbl)
                if flush_pending_page_break(doc):
                    first_cell = tbl.cell(0, 0)
                    if first_cell.paragraphs:
                        inject_page_break_before(first_cell.paragraphs[0])
                if float_attr == "left":
                    cell_img = tbl.cell(0, 0)
                    cell_text = tbl.cell(0, 1)
                else:
                    cell_img = tbl.cell(0, 1)
                    cell_text = tbl.cell(0, 0)
                _add_picture_to_cell(cell_img, doc, io.BytesIO(img_bytes), width=Inches(width_in))
                cell_text.paragraphs[0].text = ""
            elif float_attr == "full":
                if flush_pending_page_break(doc):
                    pb_para = doc.add_paragraph()
                    inject_page_break_before(pb_para)
                    pb_para.paragraph_format.space_before = Pt(0)
                    pb_para.paragraph_format.space_after = Pt(0)
                    pb_para.paragraph_format.line_spacing = Pt(1)
                doc.add_picture(io.BytesIO(img_bytes), width=Inches(width_in))
                # 图片所在段落居中
                doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
            else:
                # center（默认）
                if flush_pending_page_break(doc):
                    pb_para = doc.add_paragraph()
                    inject_page_break_before(pb_para)
                    pb_para.paragraph_format.space_before = Pt(0)
                    pb_para.paragraph_format.space_after = Pt(0)
                    pb_para.paragraph_format.line_spacing = Pt(1)
                doc.add_picture(io.BytesIO(img_bytes), width=Inches(width_in))
                # 图片所在段落居中
                doc.paragraphs[-1].alignment = WD_ALIGN_PARAGRAPH.CENTER
        except Exception as e:
            print(f"[WARN] 图片处理失败: {e}")
    # 图注
    caption = section.get("data-caption", "")
    if not caption:
        figcaption = section.find("figcaption")
        if figcaption:
            caption = get_text_content(figcaption)
    if caption:
        para = doc.add_paragraph(caption)
        para.alignment = WD_ALIGN_PARAGRAPH.CENTER
        para.paragraph_format.space_before = Pt(2)
        for run in para.runs:
            run.font.size = Pt(10)
            run.font.color.rgb = hex_to_rgb("64748b")
