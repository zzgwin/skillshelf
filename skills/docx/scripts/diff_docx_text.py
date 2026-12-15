#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""docx 文本对拍（docx 技能「HTML 回改工作流」用，2026-10-23 事故固化）。

两个职责，一次输出，不得混用：
1. SIM 同源度（字符级 ratio）：回答「是不是同一份文档」——
   ≥ 0.80 同源（认作主路径产物）；< 0.35 不同源；0.35~0.80 灰区交用户确认。
   与 pdf 技能 diff_pdf_text.py 同协议。SIM 与手改无关——手改再重
   （改掉全文 20%）SIM 仍 ≈ 0.80+，不会误判为不同文档。
2. DIFF 差异清单（行级 opcodes）：回答「用户有没有手改」——
   对拍「用户 docx vs 候选 HTML 现转临时 docx」，DIFF=0,0 = 未手改（纯阅读痕迹）。

噪声过滤（2026-10-23 实测固化）：平台 AIGC 水印「AI生成AIGC标识: <uuid>」
每次转换 UUID 必变，对拍时必然构成假差异、使 DIFF 永不为 0——本脚本对两侧
文本先剔除该水印子串（支持独立成行或混入段尾两种形态）再比对。

输出协议（与 pdf 技能 diff_pdf_text.py 一致）：
    首行  摘要（两侧路径与行数）
    差异  "+ xxx"（用户侧独有 = 手改新增/改后文本）/ "- xxx"（基准侧独有 = 改前文本），
          每条截断 120 字
    SIM=x.xx      字符级同源度（滤噪后）
    DIFF=<m>,<n>  末行汇总
    NO_TEXT_LAYER=<侧>  单侧可提取文本 < 50 字符时替代 SIM（近乎空文档），不出数值结论

退出码：0 = 零差异 / 1 = 有差异或 NO_TEXT_LAYER / 2 = 错误

用法：python diff_docx_text.py <用户侧.docx> <基准侧.docx>
依赖：python-docx（本技能既有依赖）。
"""
import difflib
import re
import sys

try:
    from docx import Document
except ImportError:
    print("ERROR=缺少依赖 python-docx，请安装后重试（docx 技能既有依赖）")
    sys.exit(2)

# 平台 AIGC 水印：独立成行 "AI生成AIGC标识: <uuid>" 或混入段尾；UUID 每次转换必变
AIGC_NOISE = re.compile(r"AI生成AIGC标识\s*[:：]?\s*[0-9a-fA-F-]{0,40}")
MIN_TEXT_CHARS = 50  # 单侧滤噪后全文低于此值 → 视为空文档，不出数值结论


def _strip_noise(text):
    return AIGC_NOISE.sub("", text).strip()


def extract_lines(path):
    """提取全部可见文本（段落 + 表格行）；返回 (行列表, 滤噪后全文)。"""
    doc = Document(path)
    lines, full_parts = [], []
    for p in doc.paragraphs:
        t = _strip_noise(p.text)
        if t:
            lines.append(t)
            full_parts.append(t)
    for tbl in doc.tables:
        for row in tbl.rows:
            cells = [_strip_noise(c.text.replace("\n", " ")) for c in row.cells]
            line = " | ".join(cells).strip(" |")
            if line:
                lines.append(line)
                full_parts.append(line)
    return lines, "\n".join(full_parts)


def main(argv):
    if len(argv) != 3:
        print("ERROR=usage: python diff_docx_text.py <用户侧.docx> <基准侧.docx>")
        return 2
    try:
        a_lines, a_full = extract_lines(argv[1])
        b_lines, b_full = extract_lines(argv[2])
    except Exception as exc:
        print("ERROR=%s" % exc)
        return 2

    print("用户侧(%s): %d 行 | 基准侧(%s): %d 行" % (argv[1], len(a_lines), argv[2], len(b_lines)))

    # 空文档检测：任一侧滤噪后近乎无文本 → 不出 SIM，交人工交互
    if len(a_full.strip()) < MIN_TEXT_CHARS or len(b_full.strip()) < MIN_TEXT_CHARS:
        which = "双侧" if (len(a_full.strip()) < MIN_TEXT_CHARS
                           and len(b_full.strip()) < MIN_TEXT_CHARS) else (
            "用户侧" if len(a_full.strip()) < MIN_TEXT_CHARS else "基准侧")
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
