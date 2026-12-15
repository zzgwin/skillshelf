#!/usr/bin/env python3
"""
postprocess_pdf.py — PDF 文档后处理（参数化，按需启用）

在 html2pdf.py 转换完成后运行，补充 Chromium page.pdf() 不支持的高级特性：
- 封面页不计页码、正文页码从 1 起（--cover-skip --page-number）
- 正文页眉文字（--header-text）
- 页脚文本 + 页码（--footer-text "文本"）

与 html2pdf.py 的 footer_template 机制互斥：
  · HTML 含 .page-footer 时，html2pdf.py 自动注入 Chromium 全局页脚（所有页含页码），
    此时不需运行 postprocess_pdf.py。
  · 需"封面不计页码"时，HTML 不写 .page-footer，转换后运行本脚本盖印页码。

用法:
  python postprocess_pdf.py <input.pdf> <output.pdf> [选项]

选项:
  --page-number          在正文页右下角盖印"第 N 页 / 共 M 页"
  --cover-skip           封面页（第 1 页）不计页码，正文从第 1 页起编号
  --header-text "文本"   正文页顶部盖印页眉文字（居中、灰字、带底线）
  --footer-text "文本"   正文页左下角盖印页脚文本

依赖：pymupdf（fitz），与 check_pdf.py 相同。
"""

import argparse
import os
import sys

# Windows 下 stdout/stderr 可能非 UTF-8，强制设为 UTF-8
if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')
if hasattr(sys.stderr, 'reconfigure'):
    sys.stderr.reconfigure(encoding='utf-8')

try:
    import pymupdf as fitz  # 新版接口名，避免旧 fitz 接口 deprecation warning 混入输出
except ImportError:
    try:
        import fitz  # 旧版本兜底
    except ImportError:
        print("[ERROR] 缺少 pymupdf 依赖，请先运行: pip install pymupdf")
    sys.exit(1)


def stamp_page_number(doc, cover_skip=False):
    """在正文页右下角盖印页码"""
    total = doc.page_count
    start = 1 if cover_skip else 0  # 封面页索引（0=第1页）；cover_skip 时跳过
    body_pages = total - start  # 正文页数
    if body_pages <= 0:
        print("[WARN] 无正文页可盖印页码")
        return

    COLOR = (0x5B / 255, 0x6B / 255, 0x80 / 255)  # #5b6b80 灰蓝
    FS = 8.5  # 与 html2pdf.py footer_template 字号一致
    RIGHT_MARGIN = 34   # 约 12mm
    BASELINE_UP = 22    # 距页底约 7.8mm

    for i in range(start, total):
        page = doc[i]
        page_num = i - start + 1  # 正文逻辑页码（从 1 起）
        text = f"第 {page_num} 页 / 共 {body_pages} 页"
        # 估算文字宽度
        try:
            w = fitz.get_text_length(text, fontname="china-s", fontsize=FS)
        except Exception:
            # 降级估算：中文 1.0×FS，数字/符号 0.5×FS
            w = FS * (sum(1.0 if ord(c) > 0x2E7F else 0.5 for c in text) + 0.5)
        x = page.rect.width - RIGHT_MARGIN - w
        y = page.rect.height - BASELINE_UP
        page.insert_text((x, y), text, fontname="china-s", fontsize=FS, color=COLOR)

    print(f"[OK] 页码已盖印: {'封面不计页码，' if cover_skip else ''}正文 {body_pages} 页从 1 起编号")


def stamp_header(doc, header_text, cover_skip=False):
    """在正文页顶部盖印页眉文字"""
    start = 1 if cover_skip else 0
    COLOR = (0x5B / 255, 0x6B / 255, 0x80 / 255)
    FS = 9
    TOP_MARGIN = 18  # 距页顶约 6.4mm

    for i in range(start, doc.page_count):
        page = doc[i]
        try:
            w = fitz.get_text_length(header_text, fontname="china-s", fontsize=FS)
        except Exception:
            w = FS * (sum(1.0 if ord(c) > 0x2E7F else 0.5 for c in header_text) + 0.5)
        x = (page.rect.width - w) / 2  # 居中
        y = TOP_MARGIN
        page.insert_text((x, y), header_text, fontname="china-s", fontsize=FS, color=COLOR)
        # 页眉底线
        line_y = y + 4
        left = 34  # 约 12mm
        right = page.rect.width - 34
        page.draw_line((left, line_y), (right, line_y),
                       color=(0x8F / 255, 0xA3 / 255, 0xBC / 255), width=0.5)

    count = doc.page_count - start
    print(f'[OK] 页眉已盖印: "{header_text}"，共 {count} 页')


def stamp_footer_text(doc, footer_text, cover_skip=False, has_page_number=False):
    """在正文页左下角盖印页脚文本"""
    start = 1 if cover_skip else 0
    COLOR = (0x5B / 255, 0x6B / 255, 0x80 / 255)
    FS = 8.5
    LEFT_MARGIN = 34
    BASELINE_UP = 22

    for i in range(start, doc.page_count):
        page = doc[i]
        y = page.rect.height - BASELINE_UP
        page.insert_text((LEFT_MARGIN, y), footer_text, fontname="china-s", fontsize=FS, color=COLOR)

    count = doc.page_count - start
    print(f'[OK] 页脚文本已盖印: "{footer_text}"，共 {count} 页')


def main():
    parser = argparse.ArgumentParser(
        description='PDF 文档后处理（参数化，按需启用）'
    )
    parser.add_argument('input_pdf', help='输入 PDF 文件路径（html2pdf.py 产物）')
    parser.add_argument('output_pdf', help='输出 PDF 文件路径')
    parser.add_argument('--page-number', action='store_true',
                        help='盖印页码（第 N 页 / 共 M 页）')
    parser.add_argument('--cover-skip', action='store_true',
                        help='封面页不计页码，正文从 1 起编号')
    parser.add_argument('--header-text', type=str, default=None,
                        help='正文页页眉文字')
    parser.add_argument('--footer-text', type=str, default=None,
                        help='正文页左下角页脚文本')
    args = parser.parse_args()

    if not os.path.exists(args.input_pdf):
        print(f"[ERROR] 输入文件不存在: {args.input_pdf}")
        sys.exit(1)

    actions = [args.page_number, args.header_text, args.footer_text]
    if not any(actions):
        print("[ERROR] 未指定任何后处理选项，请至少指定一个（如 --page-number）")
        sys.exit(1)

    doc = fitz.open(args.input_pdf)
    print(f"[INFO] 打开: {args.input_pdf} ({doc.page_count} 页)")

    # 执行顺序：页眉 → 页脚文本 → 页码
    if args.header_text:
        stamp_header(doc, args.header_text, args.cover_skip)

    if args.footer_text:
        stamp_footer_text(doc, args.footer_text, args.cover_skip, args.page_number)

    if args.page_number:
        stamp_page_number(doc, args.cover_skip)

    doc.save(args.output_pdf, garbage=3, deflate=True)
    doc.close()
    print(f"[OK] 已保存: {args.output_pdf}")


if __name__ == '__main__':
    main()
