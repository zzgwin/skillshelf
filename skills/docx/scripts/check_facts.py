# -*- coding: utf-8 -*-
"""主动抽查脚本：确认关键数字/关键词确实存在于最终 docx 文本中。
防“转换丢一行表格/丢一个数字”这类文本量比对抓不住的小丢失。
用法：python check_facts.py <docx> "<k1,k2,k3...>"
一次提取段落+表格+页眉页脚全部文本，一趟查完，<1 分钟。
"""
import sys
from docx import Document


def main():
    if len(sys.argv) < 3:
        print('用法: python check_facts.py <docx> "<k1,k2,...>"')
        sys.exit(1)
    doc = Document(sys.argv[1])
    parts = []
    for p in doc.paragraphs:
        if p.text.strip():
            parts.append(p.text)
    for tbl in doc.tables:
        for row in tbl.rows:
            for cell in row.cells:
                if cell.text.strip():
                    parts.append(cell.text)
    for sec in doc.sections:
        for hf in (sec.header, sec.footer):
            try:
                for p in hf.paragraphs:
                    if p.text.strip():
                        parts.append(p.text)
            except Exception:
                pass
    full = ' '.join(parts)
    keys = [k.strip() for k in sys.argv[2].split(',') if k.strip()]
    miss = []
    for k in keys:
        ok = k in full
        print(f'  {k} -> {"命中" if ok else "未命中"}')
        if not ok:
            miss.append(k)
    print('---')
    if miss:
        print(f'未命中 {len(miss)} 项: {miss}')
        sys.exit(1)
    print('全部命中')


if __name__ == '__main__':
    main()