#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""PDF 文本对拍（pdf 技能「HTML 回改工作流」用，2026-10-23 事故固化）。

两个职责，一次输出，不得混用：
1. SIM 同源度（字符级 ratio）：回答「是不是同一份文档」——
   ≥ 0.80 同源（认作本技能主路径产物）；< 0.35 不同源；0.35~0.80 灰区交用户确认。
   SIM 与手改无关——手改再重（改掉 20% 内容）SIM 仍 ≈ 0.80+，天然不会误判为不同源。
2. DIFF 差异清单（行级 opcodes）：回答「用户有没有手改」——
   对拍「用户 PDF vs 当前 HTML 现转临时 PDF」，DIFF=0,0 = 未手改（或纯阅读痕迹）。

输出协议（与 docx 技能 diff_docx_text.py 一致，便于统一消费）：
    首行  摘要（两侧路径、页数、行数）
    差异  "+ xxx"（用户侧独有 = 手改新增/改后文本）/ "- xxx"（基准侧独有 = 改前文本），
          每条截断 120 字
    SIM=x.xx      字符级同源度
    DIFF=<m>,<n>  末行汇总（m=用户侧独有条数, n=基准侧独有条数）
    NO_TEXT_LAYER=<侧>  文本层缺失时替代 SIM 输出（扫描件/加密件），此时不出数值判定结论

退出码：0 = 零差异 / 1 = 有差异或 NO_TEXT_LAYER / 2 = 错误（文件不存在/无法解析）

用法：python diff_pdf_text.py <用户侧.pdf> <基准侧.pdf>
依赖：pdfplumber（本技能既有依赖）。
"""
import difflib
import sys

try:
    import pdfplumber
except ImportError:
    print("ERROR=缺少依赖 pdfplumber，请安装后重试（pdf 技能既有依赖）")
    sys.exit(2)

MIN_TEXT_CHARS = 50  # 单侧全文可提取字符低于此值 → 视为无文本层


def extract_lines(path):
    """逐页提取文本并拆行；返回 (行列表, 全文, 页数)。"""
    lines, full_parts, npages = [], [], 0
    with pdfplumber.open(path) as pdf:
        npages = len(pdf.pages)
        for page in pdf.pages:
            text = page.extract_text() or ""
            full_parts.append(text)
            for ln in text.splitlines():
                ln = ln.strip()
                if ln:
                    lines.append(ln)
    return lines, "\n".join(full_parts), npages


def main(argv):
    if len(argv) != 3:
        print("ERROR=usage: python diff_pdf_text.py <用户侧.pdf> <基准侧.pdf>")
        return 2
    pa, pb = argv[1], argv[2]
    try:
        a_lines, a_full, a_pages = extract_lines(pa)
        b_lines, b_full, b_pages = extract_lines(pb)
    except Exception as exc:
        print("ERROR=%s" % exc)
        return 2

    print("用户侧(%s): %d页 %d行 | 基准侧(%s): %d页 %d行"
          % (pa, a_pages, len(a_lines), pb, b_pages, len(b_lines)))

    # 文本层检测：任一侧无文本层（扫描件/加密件）→ 不出 SIM，交人工交互
    if len(a_full.strip()) < MIN_TEXT_CHARS or len(b_full.strip()) < MIN_TEXT_CHARS:
        which = "用户侧" if len(a_full.strip()) < MIN_TEXT_CHARS else "基准侧"
        if len(a_full.strip()) < MIN_TEXT_CHARS and len(b_full.strip()) < MIN_TEXT_CHARS:
            which = "双侧"
        print("NO_TEXT_LAYER=%s" % which)
        print("DIFF=unknown")
        return 1

    # 行级差异（手改检测）
    sm = difflib.SequenceMatcher(a=a_lines, b=b_lines, autojunk=False)
    only_a, only_b = [], []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag in ("delete", "replace"):
            only_a.extend(a_lines[i1:i2])
        if tag in ("insert", "replace"):
            only_b.extend(b_lines[j1:j2])
    for t in only_a:
        print("  + ", t[:120])
    for t in only_b:
        print("  - ", t[:120])

    # 字符级同源度（归属判定；与手改差异互不掺和）
    sim = difflib.SequenceMatcher(a=a_full, b=b_full, autojunk=False).ratio()
    print("SIM=%.2f" % sim)
    print("DIFF=%d,%d" % (len(only_a), len(only_b)))
    return 0 if not only_a and not only_b else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
