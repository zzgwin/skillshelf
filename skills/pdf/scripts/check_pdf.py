#!/usr/bin/env python3
"""
check_pdf.py — PDF 产物验收脚本（纯程序化检查，不做视觉检查）

PDF 由 Chromium 渲染生成，视觉保真 ~95%（近乎 1:1），因此验收重点是
结构性 / 页数类缺陷，而非逐像素视觉比对：

   1. 文件可打开、页数正常（>0，可选 --expected-pages N 校验目标页数；默认 ±2 达标，--direction max/min 改单向硬边界）
  2. 无空白页：每页必须有文本或图片；检测中间空白页（非末尾）
  3. 每页文字量合理：任一页纯文本 < 阈值视为内容异常（仅文字页；图片页跳过）
  4. 非法数异常：尾页为空白页时给出警告（Chromium 渲染常见残留）
  5. 页尾留白（可选 --max-tail-blank N）：检测正文页内容底部位置与留白。
      **口径（2026-11-05 修订，与 conversion-guide §10 同步）**：不再用“页尾留白
      百分比”一刀切 FAIL——有真实内容自然收尾、仅尾部留白大的页（如时间线/卡片
      顺延后收尾）视为**正常分页**，一律 PASS 不提示；**仅当页面内容极少
      （有效字符数 < RESIDUAL_TEXT_MIN=40，近空白/残句）且尾部留白 > N 时**，
      才是“真残页/残部独占页”（真缺陷），判 FAIL。封面（第 1 页）与尾页（最后 1 页）豁免。
背景：① 2026-09-24 研发年度总结报告事故 —— 4 个近空页（最高 94% 留白，每页仅
      一行残句文字）漏过旧版“空白页”检测，本项由此补齐“残页”兜底；
      ② 2026-11-04 智能家居商务提案第 6 页 87% 留白案 —— 该页含 2 个时间线节点
      （真实内容自然收尾）被旧逻辑误判 FAIL，实属正常分页代价，故改为“仅内容极
      少的真残页才 FAIL”。
      测量口径：文字块（排除右下角页码）+ 含描边的矢量（表格边框/卡片边框）
      + 位图 bbox（配图页，2026-10-27 补齐——此前纯图页被误报 100% 留白）；
      纯填充矩形（卡片底色/斑马纹背景）不算内容，防背景块把留白顶成“已填满”。

用法:
  python check_pdf.py <pdf文件> [--expected-pages N] [--min-chars N] [--max-tail-blank 40] [--diagnose] [--json]

输出:
  默认：人类可读 PASS/FAIL 报告；--json：结构化 JSON
退出码: 0 = 全部通过；1 = 存在缺陷；2 = 运行错误
只读检查，不修改 PDF。
"""

import argparse
import json
import os
import sys

# Windows 下 stdout/stderr 默认可能非 UTF-8（如 GBK），强制设为 UTF-8 避免中文输出乱码
if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')
if hasattr(sys.stderr, 'reconfigure'):
    sys.stderr.reconfigure(encoding='utf-8')

try:
    import pymupdf as fitz  # PyMuPDF（新版接口名，避免旧 fitz 接口的 deprecation warning 混入输出）
except ImportError:
    try:
        import fitz  # 旧版本兜底
    except ImportError:
        print("[ERROR] 缺少 pymupdf 依赖，请先运行: pip install pymupdf")
        sys.exit(1)


# 页面有效字符数低于该值且尾部留白大，视为“真残页/近空白页”（真缺陷）
# 40 ≈ 约一两行文字；高于此值说明页面含一段真实内容（自然收尾即正常分页）
RESIDUAL_TEXT_MIN = 40


def measure_tail_blanks(doc):
    """逐页测正文页页尾留白百分比，返回 {页码: 百分比}

    豁免：第 1 页（封面）与最后一页（尾页）—— 封面/尾页天然不满页。
    口径：内容底 = max(文字块 y1, 含描边矢量 y1, 位图 bbox y1)；纯 fill 矩形视为背景块不计入。
    页码块排除：y0 > 页高-45 且 x0 > 页宽-220（右下角盖印区）。
    百分比分母 = (页高 - 68pt)，按 A4 默认上下边距约 34pt 估算，容忍误差。
    """
    blanks = {}
    total = doc.page_count
    if total <= 2:
        return blanks
    for i in range(1, total - 1):
        page = doc[i]
        r = page.rect
        H, W = r.height, r.width
        base = H - 34  # 底部安全区上界（页码盖印区上方）
        last_y = 0
        for b in page.get_text('blocks'):
            if b[6] != 0:  # 非文字块
                continue
            txt = (b[4] or '').strip()
            if not txt:
                continue
            if b[1] > H - 45 and b[0] > W - 220:  # 右下角页码块
                continue
            last_y = max(last_y, b[3])
        for d in page.get_drawings():
            if 's' not in (d.get('type') or ''):  # 仅含 fill 的矩形 = 背景块，不计入
                continue
            rc = d['rect']
            if rc.y1 <= base:
                last_y = max(last_y, rc.y1)
        # 位图内容计入（2026-10-27 修复：整页配图页此前 last_y=0 → 误报 100% 留白
        # FAIL，与本文件空白页检查“images 视为内容”的口径自相矛盾）
        for img_info in page.get_image_info():
            bbox = img_info.get("bbox")
            if bbox and bbox[3] <= base:
                last_y = max(last_y, bbox[3])
        if last_y <= 0:
            blanks[i + 1] = 100.0
            continue
        pct = (base - last_y) / (H - 68) * 100
        blanks[i + 1] = round(max(0.0, pct), 1)
    return blanks


def diagnose_page_breaks(doc, tail_threshold=20.0, gap_threshold=45.0):
    """逐页断点诊断：定位留白位置与相邻文字（不判合格，只供定位）。

    输出每页：尾部留白百分比/绝对高度、页内最大垂直空白及其两侧文字开头。
    2026-11-10 新增：此前只报“最大留白 X%”，不告诉是哪一页、被什么元素推开，
    排查靠肉眼翻页；本函数把断点直接锚到文字内容上。
    """
    rows = []
    total = doc.page_count
    for i in range(total):
        page = doc[i]
        H = page.rect.height
        blocks = [b for b in page.get_text('blocks')
                  if b[6] == 0 and (b[4] or '').strip()
                  and not (b[1] > H - 45 and b[0] > page.rect.width - 220)]
        if not blocks:
            rows.append({"page": i + 1, "tail_pct": 100.0, "tail_pt": None,
                         "gap_pt": None, "gap_after": "", "gap_before": ""})
            continue
        blocks.sort(key=lambda b: b[1])
        last_y = max(b[3] for b in blocks)
        tail_pt = max(0.0, (H - 34) - last_y)
        tail_pct = round(tail_pt / (H - 68) * 100, 1)
        gap_pt, after, before = 0.0, '', ''
        for a, b in zip(blocks, blocks[1:]):
            g = b[1] - a[3]
            if g > gap_pt:
                gap_pt = g
                after = a[4].strip().replace('\n', ' ')[:18]
                before = b[4].strip().replace('\n', ' ')[:18]
        rows.append({"page": i + 1, "tail_pct": tail_pct, "tail_pt": round(tail_pt),
                     "gap_pt": round(gap_pt), "gap_after": after, "gap_before": before})
    return rows, tail_threshold, gap_threshold


def _first_block_meta(doc, idx):
    """取第 idx 页（0-based）首个文字块的 (文本片段, 字号)，供断点归因。

    仅用于诊断展示：告诉人"本页留白后面紧跟着什么"，不做合格判定。
    排除右下角页码块。
    """
    if idx < 0 or idx >= doc.page_count:
        return ("", 0.0)
    page = doc[idx]
    H, W = page.rect.height, page.rect.width
    data = page.get_text("dict")
    blocks = []
    for b in data.get("blocks", []):
        if b.get("type") != 0 or not b.get("lines"):
            continue
        x0, y0 = b["bbox"][0], b["bbox"][1]
        if y0 > H - 45 and x0 > W - 220:  # 右下角页码
            continue
        blocks.append(b)
    if not blocks:
        return ("", 0.0)
    b = min(blocks, key=lambda x: x["bbox"][1])
    txt = " ".join(
        "".join(s.get("text", "") for s in line.get("spans", []))
        for line in b["lines"]
    ).strip()
    size = max(
        (s.get("size", 0) for line in b["lines"] for s in line.get("spans", [])),
        default=0.0,
    )
    return (txt[:26], round(float(size), 1))


def check_pdf(pdf_path, expected_pages=None, min_chars=2, max_tail_blank=None, direction='center', diagnose=False):
    """检查 PDF，返回 (results, defects)

    results: [(name, status, detail)]  status: True=pass / False=fail
    """
    results = []
    defects = []

    doc = fitz.open(pdf_path)
    total = doc.page_count

    # 1. 页数
    if total < 1:
        results.append(("可打开/页数", False, f"PDF 页数为 {total}（异常）"))
        defects.append(f"PDF 页数为 {total}（异常）")
    else:
        results.append(("页数", True, f"共 {total} 页"))
    if expected_pages:
        if direction == 'max':
            low, high, tag = 0, expected_pages, f"目标上限 ≤{expected_pages}"
        elif direction == 'min':
            low, high, tag = expected_pages, 10**9, f"目标下限 ≥{expected_pages}"
        else:
            low, high, tag = expected_pages - 2, expected_pages + 2, f"目标 {expected_pages}（±2 达标）"
        if low <= total <= high:
            results.append(("目标页数", True, f"实际 {total}，{tag}"))
        else:
            results.append(("目标页数", False, f"实际 {total}，{tag}，偏差 {total - expected_pages} 页"))
            defects.append(f"页数偏差：实际 {total} / 目标 {expected_pages}")

    # 2-3. 逐页检查
    blank_pages = []        # 完全无文本无图片的页
    empty_text_pages = []   # 无文本（可能纯图页，单独提示）
    low_text_pages = []     # 文字过少的页

    for i in range(total):
        page = doc[i]
        text = page.get_text().strip()
        images = page.get_images()

        # 统计非空白字符
        chars = len(text.replace("\n", "").replace(" ", ""))

        if not text and not images:
            blank_pages.append(i + 1)
        elif not text and images:
            empty_low = f"第 {i+1} 页：纯图片页（无文字，图片 {len(images)} 张）"
            empty_text_pages.append(i + 1)
        elif chars < min_chars and not images:
            low_text_pages.append(i + 1)

    if blank_pages:
        results.append(("空白页", False, f"以下页面无文本且无图片: {blank_pages}"))
        defects.append(f"空白页: {blank_pages}")
    else:
        results.append(("空白页", True, "无空白页"))

    if low_text_pages:
        results.append(("文字量", False, f"以下页面文字过少: {low_text_pages}"))
        defects.append(f"低文字量页: {low_text_pages}")
    else:
        results.append(("文字量", True, "所有页面文字量正常"))

    # 5. 页尾留白（可选 --max-tail-blank N 启用）
    # 口径（2026-11-05 修订）：不再用“留白百分比”一刀切 FAIL。
    #   有真实内容自然收尾、仅尾部留白大的页 → 视为正常分页，不提示；
    #   仅当“页面有效字符极少（<RESIDUAL_TEXT_MIN=40，近空白/残句）且尾部留白大”
    #   （>max_tail_blank）时，才是真残页（真缺陷）→ FAIL。
    if max_tail_blank is not None:
        blanks = measure_tail_blanks(doc)
        fail_pages = {}
        for p, v in blanks.items():
            page = doc[p - 1]
            chars = len(page.get_text().replace("\n", "").replace(" ", ""))
            if v > max_tail_blank and chars < RESIDUAL_TEXT_MIN:
                fail_pages[p] = v
        if fail_pages:
            detail = "、".join(f"第 {p} 页 {v}%" for p, v in sorted(fail_pages.items()))
            results.append(("页尾留白", False, f"以下正文页内容极少且留白大（真残页/残部独占，真缺陷）: {detail}"))
            defects.append(f"近空残页: {detail}")
        else:
            worst = max(blanks.values()) if blanks else 0
            results.append(("页尾留白", True, f"正文页最大留白 {worst:.0f}%；含真实内容自然收尾的留白页视为正常分页，仅内容极少且留白 >{max_tail_blank}% 才判 FAIL（封面/尾页已豁免）"))

    # 6. 断点诊断（--diagnose 时输出，不参与 PASS/FAIL，只做人看的定位）
    # 2026-11-11 改：逐页全量输出（原实现只列 >20% 留白或 >45pt 页内空白的页，
    #   20% 以下的空页看不见，且不告诉人下一页接的是什么）。现在每页一行：
    #   内容占比 + 尾部留白 + 断点块 + 下一页首块及其字号，由人判断是否可优化。
    #   仍不做任何合格判定，不影响 PASS/FAIL。
    diag_rows = None
    if diagnose:
        diag_rows, tail_th, gap_th = diagnose_page_breaks(doc)
        body = diag_rows[1:-1] if len(diag_rows) > 2 else []
        if not body:
            results.append(("断点诊断", None, "正文页不足，无诊断数据"))
        else:
            lines = []
            for r in body:
                p = r["page"]
                fill = 100 - (r.get("tail_pct") or 0)
                seg = "第 %d 页 内容占比 %.0f%%" % (p, fill)
                if r.get("tail_pt") is not None:
                    seg += "｜尾部留白 %dpt" % r["tail_pt"]
                if r.get("gap_after"):
                    seg += "｜页内最大空隙在「%s」之后" % r["gap_after"]
                nxt_txt, nxt_size = _first_block_meta(doc, p)  # doc[p] = 第 p+1 页
                if nxt_txt:
                    if nxt_size >= 16:
                        kind = "大标题"
                    elif nxt_size >= 13:
                        kind = "小节标题"
                    else:
                        kind = "正文/条目"
                    seg += "｜下一页首块「%s」%.1fpt（%s）" % (nxt_txt, nxt_size, kind)
                lines.append("  " + seg)
            detail = ("逐页填充率与断点归因（只打印不判定；封面/尾页豁免）：\n"
                      + "\n".join(lines))
            results.append(("断点诊断", None, detail))

    doc.close()
    return results, defects


def main():
    parser = argparse.ArgumentParser(description='PDF 产物校验（纯脚本，无视觉检查）')
    parser.add_argument('pdf', help='PDF 文件路径')
    parser.add_argument('--expected-pages', type=int, default=None,
                        help='期望页数（默认 ±2 达标）')
    parser.add_argument('--direction', choices=['center', 'max', 'min'], default='center',
                        help='页数达标口径：center=±2（软性“约 N 页”默认）；max=只认≤N（硬上限）；min=只认≥N（硬下限）')
    parser.add_argument('--min-chars', type=int, default=2,
                        help='单页最少非空白字符数（默认 2）')
    parser.add_argument('--max-tail-blank', type=int, default=None,
                        help='页尾留白 FAIL 阈值百分比（如 40；不传则不检测）。'
                             '仅当页面有效字符 <RESIDUAL_TEXT_MIN(40) 且留白 >N% 的“真残页”才 FAIL；'
                             '有真实内容自然收尾的留白页视为正常分页，不判 FAIL。')
    parser.add_argument('--json', action='store_true',
                        help='输出 JSON')
    parser.add_argument('--diagnose', action='store_true',
                        help='输出逐页填充率与断点归因（内容占比、尾部留白、断点块、下一页首块；'
                             '只打印，不参与 PASS/FAIL）')
    args = parser.parse_args()

    if not os.path.exists(args.pdf):
        print(f"[ERROR] 文件不存在: {args.pdf}")
        sys.exit(1)

    try:
        results, defects = check_pdf(args.pdf, args.expected_pages, args.min_chars, args.max_tail_blank, args.direction, args.diagnose)
    except Exception as e:
        print(f"[ERROR] PDF 检查失败: {e}")
        sys.exit(2)

    if args.json:
        report = {
            "file": args.pdf,
            "passed": len(defects) == 0,
            "defects": defects,
            "checks": [{"name": n, "status": ("pass" if s is True else "fail" if s is False else "warn"),
                        "detail": d} for n, s, d in results],
        }
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print("=" * 60)
        print("PDF 产物校验报告")
        print(f"文件: {args.pdf}")
        print("=" * 60)
        fail_count = 0
        pass_count = 0
        for name, status, detail in results:
            if status is True:
                icon = "PASS"
                pass_count += 1
            elif status is False:
                icon = "FAIL"
                fail_count += 1
            else:
                icon = "WARN"
            print(f"  [{icon}] {name}: {detail}")
        print("-" * 60)
        if fail_count > 0:
            print(f"结果: {pass_count} pass / {fail_count} fail")
            print(">>> 有不通过项，请修复后重新校验 <<<")
            sys.exit(1)
        else:
            print(f"结果: {pass_count} pass / 0 fail")
            print(">>> 全部 pass，可交付 <<<")
            sys.exit(0)


if __name__ == '__main__':
    main()