#!/usr/bin/env python3
"""
postprocess_docx.py — Word 文档后处理（参数化，按需启用）

在 html2docx.py 转换完成后运行，补充转换器不覆盖的 Word 高级特性：
- 自动目录域（TOC field）
- 目录/正文分节（封面节无页眉页码、正文节从 1 起）
- 页眉文字
- 页脚页码
- 封面底色兜底（深色底+白字；支持从 HTML 自动提取渐变深色端）
- 表头跨页重复 + WPS 兼容双保险 + 行不跨页 cantSplit + 窄列兜底
- 表题与表格绑定（防孤行）

2026-11-03 C1 固化（运维报告事故：行切断/列竖排/封面渐变丢失浅底白字 7 轮返工近 1 小时）：
  --table-header 现在默认一并处理：①所有表格行 cantSplit（防行被跨页拦腰切断）；
  ②gridCol 窄列兜底——列宽 < 720 twips 时补齐，缺量由本表最宽列让出，防两字内容竖排；
  --cover-color-from <html>：从 HTML 源提取封面 linear-gradient 最深色作为兜底深色端，
  仅当检测到封面为浅底+浅字（不可读组合）时才压色；已是深色或浅底深字（合法设计）则跳过。

用法:
  python postprocess_docx.py <docx文件> [选项]

选项:
  --toc                  插入自动目录域（并设置打开时自动更新域，页码随本机分页刷新）
  --header-text "文本"   正文节页眉文字
  --page-number          页脚加页码
  --cover-no-header      封面/目录节与正文分节（封面无页眉页码，正文从 1 起）
  --cover-color 色值     封面底色兜底（如 1E3A5F），同时文字改白色（显式指定时无条件应用）
  --cover-color-from HTML 从 HTML 提取封面渐变深色端作兜底；浅底+浅字才压色，
                         已深色/浅底深字自动跳过。与 --cover-color 同时提供时后者优先
  --table-header         真表头跨页重复（只补不改，按转换端 tblHeader 标记）+ WPS 兼容
                         + 表题防孤行 + 行 cantSplit + 窄列兜底
  --update-com           用 Word COM 更新目录域和表头（需要已安装 Word/WPS）
"""

import argparse
import copy
import io
import os
import re
import sys

from docx import Document
from docx.shared import Pt, RGBColor
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.oxml import OxmlElement

from docx_utils import stamp_skill_output


# ========== C1 常量与辅助（2026-11-03 运维报告事故固化） ==========

MIN_COL_TWIPS = 720  # 窄列兜底线：低于此宽（约 1.27cm），两字内容（序号/日期）会一字一行竖排

TRPR_ORDER = ['w:cnfStyle', 'w:divId', 'w:gridBefore', 'w:gridAfter',
              'w:wBefore', 'w:wAfter', 'w:cantSplit', 'w:trHeight',
              'w:tblHeader', 'w:tblCellSpacing', 'w:jc', 'w:hidden']


def _luma_hex(hex6):
    """颜色亮度 0~255（<128 视为深色）"""
    try:
        r, g, b = int(hex6[0:2], 16), int(hex6[2:4], 16), int(hex6[4:6], 16)
        return (r * 299 + g * 587 + b * 114) / 1000
    except Exception:
        return 255.0


def _iter_css_colors(text):
    """迭代文本中的 CSS 颜色（#RRGGBB / #RGB / rgba），归一为 6 位大写 HEX"""
    pat = (r'#([0-9a-fA-F]{6})\b'
           r'|#([0-9a-fA-F]{3})\b'
           r'|rgba?\(\s*(\d{1,3})\s*,\s*(\d{1,3})\s*,\s*(\d{1,3})\s*(?:,[\d.\s]+)?\)')
    for m in re.finditer(pat, text):
        h6, h3, r, g, b = m.groups()
        if h6:
            yield h6.upper()
        elif h3:
            yield ''.join(c.upper() * 2 for c in h3)
        else:
            yield '%02X%02X%02X' % (int(r), int(g), int(b))


def _extract_cover_deep_color(html_path):
    """从 HTML 源提取封面深色端（C4：渐变转 Word 丢失为浅色底）。

    候选 = 所有 linear-gradient(...) 声明段（截到分号）中的颜色取亮度最低者；
    封面渐变通常为全文档最深，body 背景渐变很浅不会胜出。
    无渐变时退回 .title 系规则块的纯色 background。提取失败返回 None。
    """
    try:
        css = io.open(html_path, encoding='utf-8').read()
    except Exception as exc:
        print(f"[WARN] 读取 HTML 失败（{exc}），无法提取封面深色端")
        return None
    best, best_luma = None, 255.0
    for m in re.finditer(r'linear-gradient\(', css, re.I):
        seg_end = css.find(';', m.start())
        seg = css[m.start():seg_end if seg_end > 0 else m.start() + 600]
        for color in _iter_css_colors(seg):
            luma = _luma_hex(color)
            if luma < best_luma:
                best, best_luma = color, luma
        # 截 600 字符也扫完，避免跨声明污染仅靠长度上限粗约杅；
        # 同窗口内非渐变声明颜色极浅或同色系，取最深逻辑鲁棒
    if best is not None:
        return best
    for m in re.finditer(
            r'\.title(?:-\w+)?\s*\{[^}]*?background\s*:\s*([^;}]+)', css):
        for color in _iter_css_colors(m.group(1)):
            return color
    return None


def _cover_state(doc):
    """读封面（首表格首单元格）底色与文字色，判定可读性。

    返回 (state, fill, text) ：
      'dark-ok'                 深底（通常可读，无需兜底）
      'light-dark-text'         浅底+深字（合法设计，不动）
      'unreadable'              浅底+浅字（必须兜底）
    """
    if not doc.tables:
        return 'no-table', None, None
    cell = doc.tables[0].rows[0].cells[0]
    tcPr = cell._tc.tcPr
    fill = None
    if tcPr is not None:
        shd = tcPr.find(qn('w:shd'))
        if shd is not None:
            f = (shd.get(qn('w:fill')) or '').strip('#').upper()
            if f and f != 'AUTO':
                fill = f
    text = None
    for p in cell.paragraphs:
        for r in p.runs:
            try:
                if r.font.color and r.font.color.rgb is not None:
                    t = str(r.font.color.rgb).upper()
                    if t and t != 'AUTO':
                        text = t
                        break
            except Exception:
                pass
        if text:
            break
    if fill and len(fill) == 6 and _luma_hex(fill) < 128:
        return 'dark-ok', fill, text
    if text and len(text) == 6 and _luma_hex(text) < 128:
        return 'light-dark-text', fill, text
    return 'unreadable', fill, text


def _trPr_insert_ordered(trPr, el):
    """按 OOXML CT_TrPr schema 顺序插入元素"""
    name = 'w:' + el.tag.split('}')[-1]
    idx = TRPR_ORDER.index(name)
    for child in trPr:
        n = 'w:' + child.tag.split('}')[-1]
        if n in TRPR_ORDER and TRPR_ORDER.index(n) > idx:
            child.addprevious(el)
            return
    trPr.append(el)


def _set_col_width(tbl, col_idx, width):
    """同步设置 gridCol 与该列所有行单元格 tcW（dxa）"""
    grid_cols = tbl._tbl.tblGrid.findall(qn('w:gridCol'))
    if col_idx < len(grid_cols):
        grid_cols[col_idx].set(qn('w:w'), str(width))
    for row in tbl.rows:
        tcs = row._tr.findall(qn('w:tc'))
        if col_idx >= len(tcs):
            continue
        tc = tcs[col_idx]
        tcPr = tc.find(qn('w:tcPr'))
        if tcPr is None:
            tcPr = OxmlElement('w:tcPr')
            tc.insert(0, tcPr)
        for old in tcPr.findall(qn('w:tcW')):
            tcPr.remove(old)
        tcW = OxmlElement('w:tcW')
        tcW.set(qn('w:w'), str(width))
        tcW.set(qn('w:type'), 'dxa')
        tcPr.insert(0, tcW)


def _fix_narrow_columns(tbl, tbl_no):
    """窄列兜底：gridCol < MIN_COL_TWIPS 时补齐，缺量由本表最宽列让出，总宽不变。
    返回修复明细 [(col_idx, old, new, donor_idx)] 。极窄整表无法让宽时仅报 WARN 不改。"""
    grid_cols = tbl._tbl.tblGrid.findall(qn('w:gridCol'))
    if not grid_cols:
        return []
    widths = []
    for c in grid_cols:
        try:
            widths.append(int(c.get(qn('w:w')) or 0))
        except Exception:
            widths.append(0)
    if sum(widths) <= 0:
        return []
    detail = []
    changed = True
    while changed:  # 多窄列时可能需多轮重新找最宽列
        changed = False
        for i, w in enumerate(widths):
            if not (0 < w < MIN_COL_TWIPS):
                continue
            donor = max(range(len(widths)), key=lambda k: widths[k])
            if donor == i or widths[donor] <= MIN_COL_TWIPS:
                continue
            give = min(MIN_COL_TWIPS - w, widths[donor] - MIN_COL_TWIPS)
            if give <= 0:
                continue
            widths[i] += give
            widths[donor] -= give
            detail.append((i, w, widths[i], donor))
            changed = True
    if detail:
        for col_idx in range(len(widths)):
            _set_col_width(tbl, col_idx, widths[col_idx])
    return detail


def _make_fld_elem(tag, val=None, text=None):
    """创建 Word 域元素（fldChar / instrText）"""
    el = OxmlElement(tag)
    if val is not None:
        el.set(qn('w:fldCharType'), val)
    if text is not None:
        el.set(qn('xml:space'), 'preserve')
        el.text = text
    return el


def _set_cell_bg(cell, color_hex):
    """设置单元格背景色（shading）"""
    tcPr = cell._tc.get_or_add_tcPr()
    for old in tcPr.findall(qn('w:shd')):
        tcPr.remove(old)
    shd = OxmlElement('w:shd')
    shd.set(qn('w:val'), 'clear')
    shd.set(qn('w:color'), 'auto')
    shd.set(qn('w:fill'), color_hex)
    # 插入到合适位置
    anchor = None
    for tag in ('w:noWrap', 'w:tcMar', 'w:textDirection',
                'w:tcFitText', 'w:vAlign', 'w:hideMark'):
        anchor = tcPr.find(qn(tag))
        if anchor is not None:
            break
    if anchor is not None:
        anchor.addprevious(shd)
    else:
        tcPr.append(shd)


def _add_para_border(paragraph, position, color="A6B4C8", sz="4", space="1"):
    """为段落添加单线边框"""
    pPr = paragraph._p.get_or_add_pPr()
    pBdr = pPr.find(qn('w:pBdr'))
    if pBdr is None:
        pBdr = OxmlElement('w:pBdr')
        pPr.append(pBdr)
    border = OxmlElement('w:' + position)
    border.set(qn('w:val'), 'single')
    border.set(qn('w:sz'), sz)
    border.set(qn('w:space'), space)
    border.set(qn('w:color'), color)
    pBdr.append(border)


def _enable_update_fields(doc):
    """设置 <w:updateFields w:val="true"/>：打开文档时自动更新域。

    目录页码缓存的是生成环境（Word COM）的分页结果；用户端 WPS/Word 的分页
    与生成环境存在 ±1~2 行差异（实测同一文档三端页码可差 1~2 页），使目录页码
    与正文实际页码不一致。updateFields 让打开端按本机分页重算目录域，是跨渲染器
    页码漂移的唯一根治手段（用户在弹窗中选择不更新时为固有限制，交付提示 F9 兜底）。
    """
    settings = doc.settings.element
    if settings.find(qn('w:updateFields')) is None:
        uf = OxmlElement('w:updateFields')
        uf.set(qn('w:val'), 'true')
        settings.append(uf)
        print("[OK] updateFields 已设置：打开文档时自动更新域（目录页码随本机分页刷新）")


def _refold_trailing_watermark(docx_path):
    """COM 保存后重新收敛尾部 AIGC 水印段（2026-11-04 实测固化）。

    现象：正文恰好排满最后一页时，尾部水印段被挤到新页 → 产生一页只有水印
    （甚至纯空）的空白尾页。根因：postprocess 第一次 _merge_trailing_hidden_paragraph
    运行时，Word COM 尚未在文档里注入第二组 AIGC 水印；COM 的 d.Save() 保存后
    该组水印才存在，第一次收敛管不到。故在 COM 之后重新打开、再收敛一次。
    """
    try:
        from docx import Document as _Doc
        _d = _Doc(docx_path)
        _n = _merge_trailing_hidden_paragraph(_d)
        if _n:
            _d.save(docx_path)
            print(f"[OK] 尾部水印再收敛: 合并 {_n} 个水印/空段（消除空白尾页）")
    except Exception as exc:
        print(f"[WARN] 尾部水印再收敛失败: {exc}")


def _inject_update_fields_zip(docx_path):
    """zip 层注入 w:updateFields（必须在 Word COM 保存之后调用）。

    2026-11-04 实测：Word COM 的 d.Save() 会重写 settings.xml，把
    python-docx 写入的 w:updateFields 清除（域已被 Word 更新后该标记被移除）。
    因此 COM 链路结束后必须以 zip 直改方式重新注入，确保用户端打开时自动
    刷新目录域（跨渲染器分页差异下页码才不错位）。
    """
    import zipfile
    import shutil
    try:
        with zipfile.ZipFile(docx_path, "r") as zin:
            names = zin.namelist()
            data = {n: zin.read(n) for n in names}
        if "word/settings.xml" not in data:
            print("[WARN] settings.xml 不存在，跳过 updateFields 注入")
            return False
        xml = data["word/settings.xml"].decode("utf-8")
        if "updateFields" in xml:
            print("[OK] updateFields 已在位（打开时自动更新域）")
            return True
        if "</w:settings>" not in xml:
            print("[WARN] settings.xml 结构异常，跳过 updateFields 注入")
            return False
        xml = xml.replace("</w:settings>",
                          '<w:updateFields w:val="true"/></w:settings>', 1)
        data["word/settings.xml"] = xml.encode("utf-8")
        tmp_path = docx_path + ".tmp"
        with zipfile.ZipFile(tmp_path, "w", zipfile.ZIP_DEFLATED) as zout:
            for n in names:
                zout.writestr(n, data[n])
        shutil.move(tmp_path, docx_path)
        print("[OK] updateFields 已注入（zip 层，COM 保存后）：打开文档时自动更新域")
        return True
    except Exception as exc:
        print(f"[WARN] updateFields 注入失败: {exc}")
        return False


def process_toc(doc):
    """插入自动目录域：找到"目录"标题段，替换其后占位段为 TOC field"""
    toc_title = None
    toc_hint = None
    for p in doc.paragraphs:
        t = p.text.replace(' ', '').replace('\u3000', '')
        if toc_title is None and t == '目录':
            toc_title = p
        if toc_hint is None and ('自动生成目录' in p.text or '目录内容生成中' in p.text):
            toc_hint = p
    if toc_title is None:
        print("[WARN] 未找到[目录]标题段，跳过 TOC 插入")
        return
    if toc_hint is None:
        print("[WARN] 未找到目录占位段，跳过 TOC 插入")
        return

    # 目录标题居中 + 加大字号
    toc_title.alignment = WD_ALIGN_PARAGRAPH.CENTER
    for r in toc_title.runs:
        r.font.size = Pt(22)
        r.font.bold = True
        r.font.color.rgb = RGBColor(0x0f, 0x1e, 0x33)

    # 清空占位段内容，替换为 TOC 域
    for child in list(toc_hint._p):
        if child.tag != qn('w:pPr'):
            toc_hint._p.remove(child)
    r1 = toc_hint.add_run()
    r1._r.append(_make_fld_elem('w:fldChar', 'begin'))
    r2 = toc_hint.add_run()
    r2._r.append(_make_fld_elem('w:instrText', text=' TOC \\o "1-2" \\h \\z \\u '))
    r3 = toc_hint.add_run()
    r3._r.append(_make_fld_elem('w:fldChar', 'separate'))
    r4 = toc_hint.add_run('目录内容生成中——若未显示，请全选后按 F9 更新域')
    r4.font.size = Pt(11)
    r4.font.color.rgb = RGBColor(0x5b, 0x6b, 0x80)
    r5 = toc_hint.add_run()
    r5._r.append(_make_fld_elem('w:fldChar', 'end'))
    print("[OK] TOC 域已插入")
    # 目录页码跨渲染器漂移根治：打开端自动更新域
    _enable_update_fields(doc)


def process_cover_color(doc, color_hex):
    """封面底色兜底：第一个表格统一压成指定深色底 + 白字"""
    if not doc.tables:
        print("[WARN] 无表格，跳过封面底色处理")
        return
    cover_tbl = doc.tables[0]
    for row in cover_tbl.rows:
        for cell in row.cells:
            _set_cell_bg(cell, color_hex)
            # 移除段落自带浅色底（继承单元格深色底）
            for p in cell.paragraphs:
                pPr = p._p.pPr
                if pPr is not None:
                    for sh in pPr.findall(qn('w:shd')):
                        pPr.remove(sh)
                # 文字统一改白色
                for r in p.runs:
                    r.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
    print(f"[OK] 封面底色已设为 #{color_hex} + 白字")


def _make_sect_para(doc):
    """生成一个带分节符（sectPr）的空段落，用作新节的结束/起始标记"""
    body_sectPr = doc.element.body.find(qn('w:sectPr'))
    if body_sectPr is None:
        return None
    sect_copy = copy.deepcopy(body_sectPr)
    for tag in ('w:headerReference', 'w:footerReference', 'w:pgNumType', 'w:type'):
        for el in sect_copy.findall(qn(tag)):
            sect_copy.remove(el)
    new_p = OxmlElement('w:p')
    pPr = OxmlElement('w:pPr')
    spacing = OxmlElement('w:spacing')
    spacing.set(qn('w:before'), '0')
    spacing.set(qn('w:after'), '0')
    spacing.set(qn('w:line'), '20')
    spacing.set(qn('w:lineRule'), 'exact')
    rPr = OxmlElement('w:rPr')
    sz = OxmlElement('w:sz')
    sz.set(qn('w:val'), '2')
    szCs = OxmlElement('w:szCs')
    szCs.set(qn('w:val'), '2')
    rPr.append(sz)
    rPr.append(szCs)
    pPr.append(spacing)
    pPr.append(rPr)
    pPr.append(sect_copy)
    new_p.append(pPr)
    return new_p


def _is_toc_entry(p):
    """判定段落是否为目录条目：TOC 条目段必含 PAGEREF 页码域指令。
    注意：不能以 "_Toc" 作信号——COM 更新目录后会给正文标题段插入同名书签
    （bookmarkStart name="_Toc..."），裸 _Toc 会把正文标题误判成目录条目（实测）。
    仅用于候选过滤，不删除任何内容；误判时最多 WARN 跳过分节（安全降级）。"""
    try:
        xml = p._p.xml
    except Exception:
        return False
    return 'PAGEREF' in xml


def _has_sect_para_before(p):
    """检查段落的前一个兄弟是否已是带 sectPr 的分节段（幂等防重：二次后处理不叠加分节符）。
    注意前兄弟可能是表格等非段落节点，必须校验 tag 为 w:p。"""
    prev = p._p.getprevious()
    if prev is None or prev.tag != qn('w:p'):
        return False
    pPr = prev.find(qn('w:pPr'))
    return pPr is not None and pPr.find(qn('w:sectPr')) is not None


def _para_keep_next(p_el):
    """判断段落元素是否设置了 keepNext（w:keepNext）。
    2026-11-04 引入：converter 已给 .sec-tag 眉题段标 keepNext，postprocess 据此
    识别"紧贴第一章标题的眉题段"，分节时将眉题链一并划入正文节（避免眉题残留目录节末页）。"""
    pPr = p_el.find(qn('w:pPr'))
    return pPr is not None and pPr.find(qn('w:keepNext')) is not None


def process_section_split(doc, header_text=None, page_number=False):
    """目录与正文分节：在正文第一章前插入分节符

    节1 = 封面 + 目录（无页眉无页码）
    节2 = 正文（页眉可选、页码从 1 起）
    """
    # 找正文第一章标题：主锚点 = Heading 1 样式段（转换器硬契约 h1.heading →
    # doc.styles["Heading 1"]，2026-11-10 根治：原'一、'文本前缀匹配三次爆雷
    # ——2026-11-04 两次（TOC 条目同名/眉题链残留）+ 2026-11-10 一次（01 眉题
    # 体例静默跳过分节致整轮返工），按样式定位与编号体例解耦，一、/第一章/无编号
    # 均能命中；TOC 条目按 toc N 样式跳过。2026-11-04 教训保留：分节符不得插到
    # 目录条目前（目录标题会被劈进封面节独占一页）
    body_h1 = None
    for p in doc.paragraphs:
        name = (p.style.name if p.style is not None else '') or ''
        if name.lower().startswith('toc'):
            continue
        if name == 'Heading 1':
            body_h1 = p
            break
    if body_h1 is None:
        # 后备：样式未命中（非本链路转换器产物/标题无 heading 语义 class）时，
        # 退回原'一、'文本匹配，_is_toc_entry 防目录条目同名误命中
        for p in doc.paragraphs:
            if _is_toc_entry(p):
                continue
            if p.text.strip().startswith('一、'):
                body_h1 = p
                print("[INFO] Heading 1 样式未命中，已按'一、'文本后备定位正文第一章")
                break
    if body_h1 is None:
        print("[WARN] 未找到正文第一章（Heading 1 样式与'一、'文本均未命中），跳过分节")
        return

    # 在正文前插入分节段（正文节起始；幂等：已有分节段则跳过）
    if doc.element.body.find(qn('w:sectPr')) is None:
        print("[WARN] 未找到 body sectPr，跳过分节")
        return
    new_p = _make_sect_para(doc)
    # 2026-11-04 修复：正文节起点前移到"紧邻第一章标题的眉题链"最前。
    # 原逻辑把分节段插在标题段前，紧贴标题的 .sec-tag 眉题段（PART 01 等）被留在目录节末页。
    # 现从第一章标题向前扫描连续 keepNext 段（converter 已给 sec-tag 段标 keepNext），
    # 将分节段插到该链最前，使眉题与标题一起翻入正文节；无眉题时行为不变（仍插标题前）。
    anchor = body_h1._p
    prev = anchor.getprevious()
    while prev is not None and prev.tag == qn('w:p') and _para_keep_next(prev):
        anchor = prev
        prev = anchor.getprevious()
    # 幂等检查与插入点基于同一锚点 anchor（而非 body_h1）：二次后处理时 anchor 直接
    # 前兄弟即上次插入的分节段，避免重复叠加分节符。
    if new_p is not None:
        _prev = anchor.getprevious()
        _already = (_prev is not None and _prev.tag == qn('w:p')
                    and _prev.find(qn('w:pPr')) is not None
                    and _prev.find(qn('w:pPr')).find(qn('w:sectPr')) is not None)
        if not _already:
            anchor.addprevious(new_p)

    # 在"目录"标题前也插入分节段（目录节起始）：使"目录"标题与 TOC 同节同页，
    # 封面节（节0）= 封面，目录节（节1）= 目录标题 + TOC，正文节（节2）= 正文。
    # 2026-11-04 缺陷固化：原先只在正文前分节，"目录"标题残留在封面节，封面铺满一页后
    # "目录"标题被挤到第2页、TOC 在第3页，目录标题与条目分页。
    if new_p is not None:
        for p in doc.paragraphs:
            if p.text.replace(' ', '').replace('\u3000', '') == '目录':
                if not _has_sect_para_before(p):
                    sect_a = _make_sect_para(doc)
                    if sect_a is not None:
                        p._p.addprevious(sect_a)
                break

    # 配置正文节（取最后一节）。2026-11-10 修复：原硬编码 sections[2] 且
    # 防御阈值 <3，无目录文档仅 2 节时被提前 return，页码/页眉整体缺失
    # （2026-11-10 研报页码缺失事故）。改 sections[-1] 兼容三节/两节两种结构；
    # 阈值改 <2，仅拦截“分节完全失败（1节）”场景。
    if len(doc.sections) < 2:
        print("[WARN] 分节后 sections < 2，跳过页眉页码配置")
        return
    sec2 = doc.sections[-1]
    sec2.start_type = 2  # NEW_PAGE

    # 页眉
    if header_text:
        sec2.header.is_linked_to_previous = False
        hp = sec2.header.paragraphs[0]
        for r in list(hp.runs):
            r._r.getparent().remove(r._r)
        hp.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = hp.add_run(header_text)
        run.font.size = Pt(9)
        run.font.color.rgb = RGBColor(0x5b, 0x6b, 0x80)
        run.font.name = 'Microsoft YaHei'
        _add_para_border(hp, "bottom")
        print(f"[OK] 正文页眉已设为: {header_text}")

    # 页脚页码
    if page_number:
        sec2.footer.is_linked_to_previous = False
        fp = sec2.footer.paragraphs[0]
        _has_ftext = any(r.text.strip() for r in fp.runs)
        if not _has_ftext:
            for r in list(fp.runs):
                r._r.getparent().remove(r._r)
        fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
        fr = fp.add_run()
        fr.font.size = Pt(9)
        fr._r.append(_make_fld_elem('w:fldChar', 'begin'))
        fr2 = fp.add_run()
        fr2._r.append(_make_fld_elem('w:instrText', text=' PAGE '))
        fr3 = fp.add_run()
        fr3._r.append(_make_fld_elem('w:fldChar', 'end'))
        # 页码从 1 起
        sectPr2 = sec2._sectPr
        for el in sectPr2.findall(qn('w:pgNumType')):
            sectPr2.remove(el)
        pgNum = OxmlElement('w:pgNumType')
        pgNum.set(qn('w:start'), '1')
        cols = sectPr2.find(qn('w:cols'))
        if cols is not None:
            cols.addprevious(pgNum)
        else:
            sectPr2.append(pgNum)
        print("[OK] 正文页码已添加（从 1 起）")


def process_table_header(doc):
    """所有表格：表头跨页重复 + 表题防孤行 + 行 cantSplit + 窄列兜底（C1）"""
    count = 0
    cantsplit = 0
    narrow_fixed = []
    for tno, tbl in enumerate(doc.tables, start=1):
        if len(tbl.rows) < 3:
            # 无表头语义的短表（封面表/卡片表）仍做 cantSplit 防跨页切断
            for row in tbl.rows:
                trPr = row._tr.get_or_add_trPr()
                if trPr.find(qn('w:cantSplit')) is None:
                    _trPr_insert_ordered(trPr, OxmlElement('w:cantSplit'))
                    cantsplit += 1
            continue
        # C1-a 窄列兜底（仅数据表）：gridCol < 720 twips 补齐防竖排
        for col_idx, old, new, donor in _fix_narrow_columns(tbl, tno):
            narrow_fixed.append((tno, col_idx, old, new, donor))
        for row in tbl.rows:
            trPr = row._tr.get_or_add_trPr()
            if trPr.find(qn('w:cantSplit')) is None:
                _trPr_insert_ordered(trPr, OxmlElement('w:cantSplit'))
            cantsplit += 1
        # 表头"只补不改"（2026-11-04 时间线误标事故固化）：
        # 表格是否有表头，由转换端按 HTML 语义（<thead> 或首行 <th>）判定并打
        # tblHeader 标记（html2docx_core.process_table）；本函数绝不新增 tblHeader ——
        # 无表头语义的表格（时间线两列表等）若在此被无差别标记，Word/WPS 会把
        # 首行数据行当成表头（跨页重复、表头样式），属数据语义错误。
        tr = tbl.rows[0]._tr
        trPr = tr.get_or_add_trPr()
        if trPr.find(qn('w:tblHeader')) is not None:
            # 仅对真表头做表头行 keepNext（防表头孤行在页尾）
            for cell in tbl.rows[0].cells:
                for p in cell.paragraphs:
                    p.paragraph_format.keep_with_next = True
            count += 1

    # 表题段落 keepNext（防表题孤行）
    caption_count = 0
    for p in doc.paragraphs:
        t = p.text.strip()
        if t.startswith('表') and any(c.isdigit() for c in t[:4]):
            p.paragraph_format.keep_with_next = True
            caption_count += 1

    print(f"[OK] 表头跨页标记: {count} 张表格, 表题防孤行: {caption_count} 个")
    print(f"[OK] 行不跨页 cantSplit: {cantsplit} 行")
    if narrow_fixed:
        for tno, col_idx, old, new, donor in narrow_fixed:
            print(f"[WARN] 窄列兜底（防竖排）: 表{tno} 第{col_idx + 1}列 {old}→{new}"
                  f" twips（由最宽列第{donor + 1}列让宽）")
    else:
        print("[OK] 窄列检查: 无 <720 twips 列（无竖排风险）")


def _is_aigc_watermark(p):
    """判定段落是否为 AIGC 水印段（平台注入：可见"AI生成" + 隐藏"AIGC标识:uuid"）"""
    texts = []
    for r in p.findall(f".//{qn('w:r')}"):
        txt = "".join(t.text or "" for t in r.findall(qn('w:t')))
        if txt.strip():
            texts.append(txt.strip())
    if not texts:
        return False
    return all(re.match(r'^AI\s*生成$|^AIGC', t) for t in texts)


def _merge_trailing_hidden_paragraph(doc):
    """尾部隐藏段/水印段治理（无条件执行）：平台注入的 AIGC 标识段（可见"AI生成" +
    隐藏"AIGC标识:uuid"）独立占行，正文恰好排满最后一页时会被挤到新页 → 产生
    一页只有水印的空白尾页。处理：把末尾连续的"仅水印"段落合并进前一个可见段落
    （水印文字以原格式保留在正文段末尾），文档尾部不再存在独立占行的水印段。

    2026-11-04 修复：此前只合并 vanish 隐藏段，可见"AI生成"段因判定为 visible
    而遗漏，仍独立占行被挤成空白页（实测 P9 仅"AI生成"）。
    """
    body = doc.element.body
    paras = body.findall(qn('w:p'))
    if len(paras) < 2:
        return 0
    # 从尾部往回收集"仅水印/无可见文本"段落
    hidden = []
    for p in reversed(paras):
        visible = False
        for r in p.findall(f".//{qn('w:r')}"):
            txt = "".join(t.text or "" for t in r.findall(qn('w:t')))
            if txt.strip() and r.find(f".//{qn('w:vanish')}") is None:
                visible = True
                break
        if visible and not _is_aigc_watermark(p):
            break
        hidden.append(p)
    if not hidden:
        return 0
    # 最靠前的水印段之前的兄弟段落作为合并目标
    first_hidden = hidden[-1]
    prev = first_hidden.getprevious()
    while prev is not None and prev.tag != qn('w:p'):
        prev = prev.getprevious()
    if prev is None:
        return 0
    merged = 0
    for p in reversed(hidden):
        for r in list(p.findall(qn('w:r'))):
            prev.append(r)
        body.remove(p)
        merged += 1
    return merged


def update_com(docx_path):
    """用 Word COM 更新目录域 + 强制表头 HeadingFormat + 保存

    崩溃自愈（2026-10-27 补齐，对齐 scripts-guide「脚本编写规范」与
    check_word._ComManager 口径）：Word COM 偶发 RPC 中断（实测过），
    仅对 RPC 类故障重开一次会话重试（只重试一次，防循环）；其他异常
    （文件占用/损坏等）不重试，按旧版 WARN 降级，避免空转。
    单会话内完成：Open → TOC 循环 Update → Fields.Update → 表头
    循环 → Save → ComputeStatistics → Close → Quit。
    """
    try:
        import win32com.client
    except ImportError:
        print("[WARN] 未安装 pywin32，无法用 COM 更新目录域")
        print("       目录将显示占位文字，请在 Word 中全选后按 F9 手动更新")
        return

    def _run_once():
        """单次 COM 会话；成功返回总页数，失败抛异常"""
        word = None
        try:
            word = win32com.client.DispatchEx('Word.Application')
            word.Visible = False
            word.DisplayAlerts = 0
            d = word.Documents.Open(os.path.abspath(docx_path))

            # 更新目录域
            for i in range(1, d.TablesOfContents.Count + 1):
                d.TablesOfContents(i).Update()
            d.Fields.Update()

            # 表头跨页重复的 WPS 兼容双保险（只补不改）：仅对 OOXML 已带 tblHeader
            # 标记的真数据表确认 HeadingFormat；无表头语义的表格（时间线两列表等）
            # 绝不设置 —— 与 process_table_header 的"只补不改"口径一致
            # （2026-11-04 时间线首行被误当表头事故固化）。
            for ti in range(1, d.Tables.Count + 1):
                t = d.Tables(ti)
                try:
                    if t.Rows(1).HeadingFormat:
                        t.Rows(1).HeadingFormat = True
                except Exception:
                    pass

            d.Save()
            pages = d.ComputeStatistics(2)
            d.Close(False)
            return pages
        finally:
            # 无论成败都释放 Word 实例（Open 中途抛异常时防进程泄漏，
            # Quit 也失败时进程残留由上游用户处置，不在此无限重试）
            if word:
                try:
                    word.Quit()
                except Exception:
                    pass

    for attempt in (1, 2):
        try:
            pages = _run_once()
            print(f"[OK] COM 更新完成，总页数: {pages}")
            return
        except Exception as e:
            msg = str(e)
            is_rpc = ("RPC" in msg or "rpc" in msg or "远程过程调用" in msg
                      or "0x800706" in msg)
            if attempt == 1 and is_rpc:
                print(f"[WARN] COM RPC 中断（{msg}），重开会话重试一次")
                continue  # finally 已 Quit 坏实例，此处重开
            print(f"[WARN] COM 更新失败: {e}")
            print("       目录可能需要手动更新（Word 中全选后按 F9）")
            return


def main():
    parser = argparse.ArgumentParser(
        description='Word 文档后处理（参数化，按需启用）'
    )
    parser.add_argument('docx', help='docx 文件路径')
    parser.add_argument('--toc', action='store_true', help='插入自动目录域')
    parser.add_argument('--header-text', type=str, default=None,
                        help='正文节页眉文字')
    parser.add_argument('--page-number', action='store_true',
                        help='页脚加页码')
    parser.add_argument('--cover-no-header', action='store_true',
                        help='封面/目录与正文分节（封面无页眉页码）')
    parser.add_argument('--cover-color', type=str, default=None,
                        help='封面底色兜底（如 1E3A5F）；显式指定时无条件应用')
    parser.add_argument('--cover-color-from', type=str, default=None,
                        help='从 HTML 提取封面渐变深色端作兜底（浅底+浅字才压色；'
                             '已是深色/浅底深字自动跳过）；与 --cover-color 同给时后者优先')
    parser.add_argument('--table-header', action='store_true',
                        help='表头跨页重复 + WPS 兼容 + 表题防孤行 + 行 cantSplit + 窄列兜底')
    parser.add_argument('--update-com', action='store_true',
                        help='用 Word COM 更新目录域和表头')
    args = parser.parse_args()

    if not os.path.exists(args.docx):
        print(f"[ERROR] 文件不存在: {args.docx}")
        sys.exit(1)

    # 检查至少有一个处理项
    actions = [args.toc, args.header_text, args.page_number,
               args.cover_no_header, args.cover_color, args.cover_color_from,
               args.table_header]
    if not any(actions):
        print("[ERROR] 未指定任何后处理选项，请至少指定一个（如 --toc）")
        sys.exit(1)

    doc = Document(args.docx)
    print(f"[INFO] 打开: {args.docx} ({len(doc.sections)} sections, {len(doc.tables)} tables)")

    # 尾部隐藏段治理（无条件）：AIGC 隐藏标识段独立占行在排满页时会产生空白尾页
    _merged = _merge_trailing_hidden_paragraph(doc)
    if _merged:
        print(f"[OK] 尾部隐藏段治理: 合并 {_merged} 个隐藏段到前一可见段")

    # 封面底色：显式 --cover-color 优先无条件应用；
    # 自动来源（--cover-color-from）先用 _cover_state 判定，仅不可读组合（浅底+浅字）才压色
    cover_hex = args.cover_color.lstrip('#').upper() if args.cover_color else None
    cover_auto = False
    if cover_hex is None and args.cover_color_from:
        extracted = _extract_cover_deep_color(args.cover_color_from)
        if extracted:
            cover_hex = extracted
            cover_auto = True
            print(f"[INFO] 已从 HTML 提取封面深色端: #{extracted}")
        else:
            print("[WARN] 未能从 HTML 提取到封面渐变深色端（无 linear-gradient/.title 纯色背景），跳过封面底色处理")
    if cover_hex:
        if cover_auto:
            state, fill, textc = _cover_state(doc)
            if state == 'dark-ok':
                print(f"[INFO] 封面已是深色 (#{fill})，跳过兜底压色")
            elif state == 'light-dark-text':
                print(f"[INFO] 封面为浅底+深字（#{textc}）合法设计，跳过兜底")
            else:
                print(f"[INFO] 封面当前 {state if state != 'unreadable' else '浅底+浅字（不可读）'}"
                      f"（底色 #{fill}，字色 #{textc}），应用自动兜底")
                process_cover_color(doc, cover_hex)
        else:
            process_cover_color(doc, cover_hex)

    if args.toc:
        process_toc(doc)

    if args.cover_no_header:
        process_section_split(doc, args.header_text, args.page_number)
    else:
        # 不分节但需要页眉/页码：加到唯一节
        if args.header_text:
            sec = doc.sections[0]
            sec.header.is_linked_to_previous = False
            hp = sec.header.paragraphs[0]
            for r in list(hp.runs):
                r._r.getparent().remove(r._r)
            hp.alignment = WD_ALIGN_PARAGRAPH.CENTER
            run = hp.add_run(args.header_text)
            run.font.size = Pt(9)
            run.font.color.rgb = RGBColor(0x5b, 0x6b, 0x80)
            _add_para_border(hp, "bottom")
            print(f"[OK] 页眉已设为: {args.header_text}")
        if args.page_number:
            sec = doc.sections[0]
            sec.footer.is_linked_to_previous = False
            fp = sec.footer.paragraphs[0]
            _has_ftext = any(r.text.strip() for r in fp.runs)
            if not _has_ftext:
                for r in list(fp.runs):
                    r._r.getparent().remove(r._r)
            fp.alignment = WD_ALIGN_PARAGRAPH.CENTER
            fr = fp.add_run()
            fr.font.size = Pt(9)
            fr._r.append(_make_fld_elem('w:fldChar', 'begin'))
            fr2 = fp.add_run()
            fr2._r.append(_make_fld_elem('w:instrText', text=' PAGE '))
            fr3 = fp.add_run()
            fr3._r.append(_make_fld_elem('w:fldChar', 'end'))
            print("[OK] 页码已添加")

    if args.table_header:
        process_table_header(doc)

    doc.save(args.docx)
    print(f"[OK] 已保存: {args.docx}")

    # COM 更新（目录域 + 表头 HeadingFormat）
    if args.update_com or args.toc:
        update_com(args.docx)
        # 2026-11-04 实测：COM 的 Word d.Save() 会再次注入一组 AIGC 水印段，
        # 正文排满时被挤成只有水印的空白尾页；须在 COM 后重新收敛尾部水印。
        _refold_trailing_watermark(args.docx)
        # COM 的 d.Save() 会重写 settings.xml、清除 updateFields（2026-11-04 实测），
        # 必须在 COM 之后以 zip 层重新注入
        if args.toc:
            _inject_update_fields_zip(args.docx)

    # 产物盖章（收尾强制补盖：COM 的 d.Save() 会把 lastModifiedBy 重写为编辑器用户名，
    # 必须在链路最后一次保存之后盖章，否则下次重转误报 [DRIFT]；见 scripts-guide.md 产物盖章纪律）
    try:
        stamp_skill_output(args.docx)
        print("[OK] 产物盖章完成 (lastModifiedBy=html-generator)")
    except Exception as exc:
        print(f"[WARN] 产物盖章失败（下次重转该产物可能误报 [DRIFT]）: {exc}")


if __name__ == '__main__':
    main()
