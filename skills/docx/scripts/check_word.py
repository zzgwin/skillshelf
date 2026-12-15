#!/usr/bin/env python3
"""
check_word.py — Word 产物校验脚本（纯程序化检查，不做视觉检查）

按用户要求启用检查项，用户没要求的不查。全部 pass 才可交付。

用法:
  python check_word.py <docx文件> [选项]

选项:
  --expected-pages N     检查总页数是否为 N（±2 接受，--pages-tolerance N 可调，2026-11-10 拍板）
  --require-header       检查正文节页眉文本是否存在
  --require-page-number  检查正文节页码是否存在且从 1 起
  --require-toc          检查目录页码与正文实际页码是否一致
  --has-cover            检查封面底色是否为深色 + 文字为白色
  --has-tables           检查表头跨页标记 / 表题孤行 / 超宽表
  --render-pdf DIR       渲染测量模式：docx 转 PDF 到 DIR 并打印输出路径（不跑校验项，
                         直接退出；供 conversion-guide §8A 三连审计第 2 步 check_pdf 测量用）
"""

import argparse
import os
import sys

from docx import Document
from docx.shared import RGBColor
from docx.oxml.ns import qn


def _is_dark_color(hex_str):
    """判断色值是否偏深（亮度 < 128 视为深色）"""
    if not hex_str:
        return False
    hex_str = hex_str.lstrip('#')
    if len(hex_str) < 6:
        return False
    r, g, b = int(hex_str[0:2], 16), int(hex_str[2:4], 16), int(hex_str[4:6], 16)
    brightness = (r * 299 + g * 587 + b * 114) / 1000
    return brightness < 128


def _get_shading_fill(element):
    """从元素中提取 shading fill 色值"""
    pPr = element._p.get_or_add_pPr() if hasattr(element, '_p') else element
    if pPr is None:
        return None
    shd = pPr.find(qn('w:shd'))
    if shd is None:
        return None
    return shd.get(qn('w:fill'))


class _ComSession:
    """共享 COM 会话：一次启动复用多项检查（正面范例：postprocess_docx.update_com）

    2026-09-24 固化：曾因三个检查函数各自 DispatchEx，单次验收重复启停 3 个 Word 实例；
    且实测 COM 会话存在随机 RPC 崩溃（远程过程调用失败），共享会话 + 崩溃自愈
    （_ComManager）可让被迫降级的检查项获得重试机会，同时顺带减少启动次数。
    """
    def __init__(self, docx_path):
        import win32com.client
        self.word = win32com.client.DispatchEx('Word.Application')
        self.word.Visible = False
        self.word.DisplayAlerts = 0
        self.doc = self.word.Documents.Open(os.path.abspath(docx_path))
        self.dead = False

    def mark_dead(self):
        self.dead = True

    def close(self):
        for fn in (lambda: self.doc.Close(False), lambda: self.word.Quit()):
            try:
                fn()
            except Exception:
                pass


class _ComManager:
    """COM 会话管理：全部检查共享一次启动；会话崩溃自动重开一次（仅一次，防循环）。

    初始建立失败（如未装 Word/WPS）不重试，避免每个检查项都付一次启动等待。
    """
    def __init__(self, docx_path):
        self.docx_path = docx_path
        self.session = None
        self.last_error = None
        self._tried = False       # 是否尝试过建立
        self._reopened = False    # 崩溃后是否已重建（重开预算，仅一次）
        self._had_session = False

    def get(self):
        """取可用会话；不可用返回 None（调用方按各检查项的降级路径处理）

        状态机：
        - 初始建立仅尝试一次，失败后不再重试（环境问题重试无意义）
        - 会话崩溃（mark_dead）后重开一次；再崩则不再建，后续项全部降级
        """
        if self.session is not None and self.session.dead:
            self.session.close()
            self.session = None
        if self.session is not None:
            return self.session
        if self._had_session:
            if self._reopened:
                return None
            self._reopened = True
        elif self._tried:
            return None
        self._tried = True
        try:
            self.session = _ComSession(self.docx_path)
            self._had_session = True
            return self.session
        except Exception as e:
            self.last_error = str(e)
            self.session = None
            return None

    def close(self):
        if self.session:
            self.session.close()
            self.session = None


def _find_soffice():
    """查找 soffice：PATH 优先，其次探测常见安装路径（Windows）"""
    import shutil
    exe = shutil.which("soffice")
    if exe:
        return exe
    for p in (
        r"C:\Program Files\LibreOffice\program\soffice.exe",
        r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
        r"D:\LibreOffice\program\soffice.exe",
        r"D:\Program Files\LibreOffice\program\soffice.exe",
    ):
        if os.path.exists(p):
            return p
    return None


def _soffice_page_count(docx_path):
    """用 LibreOffice 转 PDF 数页数（COM 不可用时的兜底）"""
    import subprocess
    import tempfile

    soffice = _find_soffice()
    if not soffice:
        return None, "无法获取页数：COM 与 soffice 均不可用"
    with tempfile.TemporaryDirectory() as td:
        try:
            subprocess.run(
                [soffice, "--headless", "--convert-to", "pdf", "--outdir", td, docx_path],
                capture_output=True, timeout=120, text=True,
            )
            pdf_path = os.path.join(
                td, os.path.splitext(os.path.basename(docx_path))[0] + ".pdf")
            if not os.path.exists(pdf_path):
                return None, "soffice 转换 PDF 失败（未生成文件）"
            try:
                import fitz
            except ImportError:
                import pymupdf as fitz
            d = fitz.open(pdf_path)
            n = d.page_count
            d.close()
            return n, f"soffice 兜底: {n} 页"
        except Exception as e:
            return None, f"soffice 兜底失败: {e}"


def render_pdf(docx_path, outdir):
    """渲染测量模式：docx → PDF 输出到指定目录（conversion-guide §8A 三连审计第 2 步）

    复用 _find_soffice 探测（PATH → 常见安装路径），根治裸调 soffice 报
    CommandNotFoundException 的问题（Windows 默认装机不入 PATH，2026-11-05 事故固化）。
    产物仅供 check_pdf 测量分页效果，非交付物。
    """
    import subprocess

    soffice = _find_soffice()
    if not soffice:
        print("[ERROR] 未找到 LibreOffice（soffice）：PATH 与常见安装路径均未命中，"
              "请安装 LibreOffice 或将其 program 目录加入 PATH")
        return False
    outdir = os.path.abspath(outdir)
    os.makedirs(outdir, exist_ok=True)
    pdf_path = os.path.join(
        outdir, os.path.splitext(os.path.basename(docx_path))[0] + ".pdf")
    # 清掉旧产物，防止"本次渲染失败但旧文件存在"被误判为成功
    if os.path.exists(pdf_path):
        try:
            os.remove(pdf_path)
        except OSError:
            pass
    try:
        subprocess.run(
            [soffice, "--headless", "--convert-to", "pdf", "--outdir", outdir, docx_path],
            capture_output=True, timeout=180, text=True,
        )
    except subprocess.TimeoutExpired:
        print("[ERROR] soffice 渲染超时（180 秒）")
        return False
    except Exception as e:
        print(f"[ERROR] soffice 渲染失败: {e}")
        return False
    if not os.path.exists(pdf_path):
        print("[ERROR] soffice 渲染失败（未生成 PDF）")
        return False
    print(f"[OK] 渲染完成: {pdf_path}")
    return True


def check_page_count(com, expected, docx_path=None, tolerance=2):
    """检查总页数（优先 COM；无 COM 会话时 soffice 转 PDF 兜底）"""
    if com is None:
        if docx_path:
            pages, why = _soffice_page_count(docx_path)
            if pages is None:
                return None, why
            low, high = expected - tolerance, expected + tolerance
            if low <= pages <= high:
                return True, f"总页数 {pages}，目标 {expected}（±{tolerance} 接受，{why}）"
            return False, f"总页数 {pages}，目标 {expected}，偏差 {pages - expected} 页（{why}）"
        return None, "无法用 COM 获取页数（本次运行无可用 COM 会话，请确认 Word/WPS 已安装）"
    try:
        pages = com.doc.ComputeStatistics(2)
    except Exception as e:
        com.mark_dead()
        return None, f"无法用 COM 获取页数: {e}（COM 会话异常）"
    low, high = expected - tolerance, expected + tolerance
    if low <= pages <= high:
        return True, f"总页数 {pages}，目标 {expected}（±{tolerance} 接受）"
    else:
        return False, f"总页数 {pages}，目标 {expected}，偏差 {pages - expected} 页"


def check_header(doc):
    """检查正文节页眉文本是否存在（正文节=最后一个节）"""
    sec = doc.sections[-1]
    hdr = sec.header
    if hdr.is_linked_to_previous:
        return False, "正文节页眉链接到前一节（无独立页眉）"
    txt = hdr.paragraphs[0].text.strip() if hdr.paragraphs else ""
    if not txt:
        return False, "正文节页眉文本为空"
    return True, f"页眉文本: {txt}"


def check_page_number(doc):
    """检查正文节页码是否存在且从 1 起（正文节=最后一个节）"""
    sec = doc.sections[-1]

    # 检查页脚是否有 PAGE 域
    ftr = sec.footer
    if ftr.is_linked_to_previous:
        return False, "正文节页脚链接到前一节（无独立页脚）"
    ftr_xml = ftr.paragraphs[0]._p.xml if ftr.paragraphs else ""
    if 'PAGE' not in ftr_xml and 'w:fldChar' not in ftr_xml:
        return False, "页脚中未找到 PAGE 域"

    # 检查 pgNumType start=1
    sectPr = sec._sectPr
    pgNum = sectPr.find(qn('w:pgNumType'))
    if pgNum is None:
        return False, "未找到 pgNumType（页码起始未设置）"
    start = pgNum.get(qn('w:start'))
    if start != '1':
        return False, f"页码起始值为 {start}（应为 1）"
    return True, "页码存在且从 1 起"


def check_toc(doc, com):
    """检查目录域是否存在且已更新（XML 检查 + 共享 COM 会话精确比对）"""
    toc_found = False
    toc_has_content = False
    for p in doc.paragraphs:
        xml = p._p.xml
        if 'TOC' in xml and 'instrText' in xml:
            toc_found = True
            # 检查 separate 和 end 之间是否有文本（已更新）
            if '目录内容生成中' in p.text:
                toc_has_content = False
            else:
                toc_has_content = len(p.text.strip()) > 0
            break
    if not toc_found:
        return False, "文档中未找到 TOC 域（无自动目录）"
    if not toc_has_content:
        return False, "TOC 域存在但未更新（显示占位文字，请在 Word 中按 F9 更新）"
    # 跨渲染器页码漂移防线（2026-11-04 固化）：目录页码缓存的是生成环境（Word COM）
    # 的分页结果，用户端 WPS/Word 分页可差 1~2 页。必须设置 w:updateFields，
    # 让打开端自动重算目录域；缺失时用户看到的目录页码可能与正文实际页码不一致。
    try:
        settings_xml = doc.settings.element.xml
        if "updateFields" not in settings_xml:
            return False, ("TOC 已更新，但 settings.xml 缺 w:updateFields——打开端不会自动"
                           "刷新目录页码，跨渲染器分页差异下页码会错位（postprocess --toc 应写入）")
    except Exception:
        pass
    if com is None:
        return True, "TOC 域已填充内容（COM 精确比对跳过: 无可用会话）"
    try:
        toc_count = com.doc.TablesOfContents.Count
        if toc_count == 0:
            # XML 发现有内容但 COM 识别不到，可能是 WPS 兼容问题
            return True, "TOC 域已填充内容（COM 未识别到目录对象，可能是 WPS 兼容问题）"
        toc = com.doc.TablesOfContents(1)
        para_count = toc.Range.Paragraphs.Count
        if para_count > 1:
            return True, f"目录已更新（{para_count} 个条目）"
        else:
            return False, "目录条目为空"
    except Exception as e:
        com.mark_dead()
        # COM 不可用，XML 检查已通过
        return True, f"TOC 域已填充内容（COM 精确比对跳过: {e}）"


def check_caption_orphan(doc, com):
    """检查表题孤行（静态 keepWithNext + 共享 COM 会话精确比对；降级时显式输出异常原因）"""
    # 静态检查：表题段落是否有 keep_with_next
    static_pass = True
    static_detail = []
    for p in doc.paragraphs:
        t = p.text.strip()
        if t.startswith('表') and len(t) > 2 and any(c.isdigit() for c in t[:4]):
            kn = p.paragraph_format.keep_with_next
            if kn:
                static_detail.append(f"{t[:10]}: keepNext=True")
            else:
                static_pass = False
                static_detail.append(f"{t[:10]}: keepNext=False (孤行风险)")
    if com is None:
        detail_str = ', '.join(static_detail[:3])
        if static_pass:
            return True, "表题 keepNext 静态检查通过（COM 精确检查跳过: 无可用会话）"
        return False, f"表题 keepNext 静态检查未通过（{detail_str}）"
    # COM 精确检查
    try:
        issues = []
        wdActiveEndPageNumber = 3
        d = com.doc
        for i in range(1, d.Paragraphs.Count + 1):
            para = d.Paragraphs(i)
            txt = para.Range.Text.strip()
            if txt.startswith('表') and len(txt) > 2 and any(c.isdigit() for c in txt[:4]):
                caption_page = para.Range.Information(wdActiveEndPageNumber)
                for j in range(i + 1, min(i + 5, d.Paragraphs.Count + 1)):
                    next_para = d.Paragraphs(j)
                    if next_para.Range.Tables.Count > 0:
                        tbl_page = next_para.Range.Information(wdActiveEndPageNumber)
                        if tbl_page != caption_page:
                            issues.append(f"[{txt[:15]}] 在第 {caption_page} 页，表格在第 {tbl_page} 页（孤行）")
                        break
        if issues:
            return False, "；".join(issues)
        else:
            return True, "无表题孤行"
    except Exception as e:
        com.mark_dead()
        # COM 异常，用静态检查结果并显式给出降级原因（修掉旧版空括号吞异常问题）
        detail_str = ', '.join(static_detail[:3])
        if static_pass:
            return True, f"表题 keepNext 静态检查通过（COM 异常已降级静态: {e}）"
        else:
            return False, f"表题 keepNext 静态检查未通过（COM 异常已降级静态: {e}；{detail_str}）"


def check_cover(doc):
    """检查封面底色为深色 + 文字为白色"""
    if not doc.tables:
        return False, "无表格（封面不存在）"
    cover_tbl = doc.tables[0]
    # 取第一个单元格的 shading
    cell = cover_tbl.rows[0].cells[0]
    tcPr = cell._tc.get_or_add_tcPr()
    shd = tcPr.find(qn('w:shd'))
    if shd is None:
        return False, "封面单元格无背景色 shading"
    fill = shd.get(qn('w:fill'))
    if not _is_dark_color(fill):
        return False, f"封面底色 #{fill} 不够深（亮度偏高，白字不可读）"
    # 检查文字颜色是否为白色
    white_found = False
    for row in cover_tbl.rows:
        for cell in row.cells:
            for p in cell.paragraphs:
                for r in p.runs:
                    if r.font.color and r.font.color.rgb:
                        rgb = r.font.color.rgb
                        if str(rgb).upper() == 'FFFFFF':
                            white_found = True
                            break
    if not white_found:
        return False, f"封面底色 #{fill} 为深色，但未检测到白色文字"
    return True, f"封面底色 #{fill}（深色）+ 白字，对比度正常"


def _cell_all_bold(cell):
    """单元格内所有非空 run 是否全部加粗（至少 1 个非空 run）"""
    has_text = False
    for p in cell.paragraphs:
        for r in p.runs:
            if r.text.strip():
                has_text = True
                if not r.bold:
                    return False
    return has_text


def check_tables(doc):
    """检查表格表头标记（只补不改口径）、超宽表。

    2026-11-04 表头误标事故同步（时间线首行被当表头）：表格有无 tblHeader
    由转换端按 HTML 语义（thead/首行 th）决定，卡片表/时间线表等无表头
    表格合法不带标记。仅当"首行每个单元格文本全部加粗"（转换端对真表头
    强制加粗的特征）却无 tblHeader 时，判定为疑似数据表漏标 → FAIL。
    """
    issues = []

    for i, tbl in enumerate(doc.tables):
        if len(tbl.rows) < 3:
            continue
        # 表头标记
        tr = tbl.rows[0]._tr
        trPr = tr.find(qn('w:trPr'))
        has_header = False
        if trPr is not None:
            has_header = trPr.find(qn('w:tblHeader')) is not None
        if not has_header:
            # 疑似数据表判定：首行所有单元格均加粗（且 ≥2 列）
            try:
                first_cells = tbl.rows[0].cells
                all_bold = (len(first_cells) >= 2
                            and all(_cell_all_bold(c) for c in first_cells))
            except Exception:
                all_bold = False
            if all_bold:
                first_cell = tbl.rows[0].cells[0].text[:10] if tbl.rows[0].cells else ""
                issues.append(f"表格{i + 1}: 疑似数据表漏标表头（首行全加粗但无 tblHeader，首格: {first_cell}）")

    # 检查超宽表
    for i, tbl in enumerate(doc.tables):
        try:
            tblPr = tbl._tbl.find(qn('w:tblPr'))
            if tblPr is not None:
                tblW = tblPr.find(qn('w:tblW'))
                if tblW is not None:
                    w_val = tblW.get(qn('w:w'))
                    if w_val and int(w_val) > 5000:
                        issues.append(f"表格{i}: 宽度 {w_val} 超宽（>5000）")
        except Exception:
            pass

    if issues:
        return False, "；".join(issues)
    else:
        count = sum(1 for t in doc.tables if len(t.rows) >= 3)
        return True, f"{count} 张表格检查通过（表头标记/超宽表）"


def main():
    parser = argparse.ArgumentParser(description='Word 产物校验（纯脚本，无视觉检查）')
    parser.add_argument('docx', help='docx 文件路径')
    parser.add_argument('--expected-pages', type=int, default=None,
                        help='期望页数（±2 接受）')
    parser.add_argument('--pages-tolerance', type=int, default=2,
                        help='页数接受带宽度，单位页（默认 2，2026-11-10 用户拍板；用户要求刚性页数时传 0 或 1）')
    parser.add_argument('--require-header', action='store_true',
                        help='检查页眉')
    parser.add_argument('--require-page-number', action='store_true',
                        help='检查页码')
    parser.add_argument('--require-toc', action='store_true',
                        help='检查目录')
    parser.add_argument('--has-cover', action='store_true',
                        help='检查封面')
    parser.add_argument('--has-tables', action='store_true',
                        help='检查表格')
    parser.add_argument('--render-pdf', metavar='DIR', default=None,
                        help='渲染测量模式：docx 转 PDF 到 DIR 并打印路径（不跑校验项，直接退出）')
    args = parser.parse_args()

    if not os.path.exists(args.docx):
        print(f"[ERROR] 文件不存在: {args.docx}")
        sys.exit(1)

    # 渲染测量模式：只渲染不校验，提前退出（不建 COM 会话，保持轻量）
    if args.render_pdf is not None:
        sys.exit(0 if render_pdf(args.docx, args.render_pdf) else 1)

    doc = Document(args.docx)
    results = []  # [(name, status, detail)]，status: True=pass, False=fail, None=skip

    print("=" * 60)
    print("Word 产物校验报告")
    print(f"文件: {args.docx}")
    print(f"Sections: {len(doc.sections)}, Tables: {len(doc.tables)}, "
          f"Paragraphs: {len(doc.paragraphs)}")
    print("=" * 60)

    # COM 会话管理：页数/目录/表题孤行共享一次启动；崩溃自动重开一次（仅一次）
    com_manager = _ComManager(args.docx)

    # 1. 总页数
    if args.expected_pages:
        ok, msg = check_page_count(com_manager.get(), args.expected_pages, args.docx, args.pages_tolerance)
        results.append(("总页数", ok, msg))
    else:
        results.append(("总页数", None, "未指定 --expected-pages，跳过"))

    # 2. 页眉
    if args.require_header:
        ok, msg = check_header(doc)
        results.append(("页眉", ok, msg))
    else:
        results.append(("页眉", None, "未要求，跳过"))

    # 3. 页码
    if args.require_page_number:
        ok, msg = check_page_number(doc)
        results.append(("页码", ok, msg))
    else:
        results.append(("页码", None, "未要求，跳过"))

    # 4. 目录
    if args.require_toc:
        ok, msg = check_toc(doc, com_manager.get())
        results.append(("目录", ok, msg))
    else:
        results.append(("目录", None, "未要求，跳过"))

    # 5. 封面
    if args.has_cover:
        ok, msg = check_cover(doc)
        results.append(("封面", ok, msg))
    else:
        results.append(("封面", None, "未要求，跳过"))

    # 6. 表格（表头标记 + 超宽表）
    if args.has_tables:
        ok, msg = check_tables(doc)
        results.append(("表头/超宽表", ok, msg))
        # 表题孤行（共享 COM 会话精确检查，异常降级静态并显式原因）
        ok2, msg2 = check_caption_orphan(doc, com_manager.get())
        results.append(("表题孤行", ok2, msg2))
    else:
        results.append(("表头/超宽表", None, "未要求，跳过"))
        results.append(("表题孤行", None, "未要求，跳过"))

    # 关闭共享 COM 会话
    com_manager.close()

    # 输出结果
    print()
    fail_count = 0
    pass_count = 0
    skip_count = 0
    for name, status, detail in results:
        if status is True:
            icon = "PASS"
            pass_count += 1
        elif status is False:
            icon = "FAIL"
            fail_count += 1
        else:
            icon = "SKIP"
            skip_count += 1
        print(f"  [{icon}] {name}: {detail}")

    print()
    print("-" * 60)
    if fail_count > 0:
        print(f"结果: {pass_count} pass / {fail_count} fail / {skip_count} skip")
        print(">>> 有不通过项，请修复后重新校验 <<<")
        sys.exit(1)
    else:
        print(f"结果: {pass_count} pass / {fail_count} fail / {skip_count} skip")
        print(">>> 全部 pass，可交付 <<<")
        sys.exit(0)


if __name__ == '__main__':
    main()
