#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""docx 产物验章（HTML 回改工作流步骤 2① 用）。

章 = HTML 转换链收尾在 docProps/core.xml 盖写的 <cp:lastModifiedBy>html-generator</cp:lastModifiedBy>
（postprocess_docx.py 的 stamp_skill_output）。被 Word/WPS 保存过该值即被编辑器改写 —— 章失效，
说明 Word 侧可能存在人工修改，须进入对拍裁决。2026-10-23 换名重出漏检手改事故固化。

用法：
    python check_docx_stamp.py <目标.docx>

输出（单行）+ 退出码：
    STAMP=html-generator   章在：Word 侧未被外部保存过                  退出码 0
    STAMP=broken value=X   章失效：X 为改写者，可能存在人工修改         退出码 1
    STAMP=none             无章：外部文件 / 备选路径产物 / 无 core.xml  退出码 1
    ERROR=...              文件不存在或不是合法 docx                    退出码 2

纯标准库（zipfile + re），三平台零额外依赖。
"""
import re
import sys
import zipfile

STAMP_VALUE = "html-generator"


def main(argv):
    if len(argv) != 2:
        print("ERROR=usage: python check_docx_stamp.py <目标.docx>")
        return 2
    path = argv[1]
    try:
        with zipfile.ZipFile(path) as z:
            core = z.read("docProps/core.xml").decode("utf-8", "replace")
    except KeyError:
        print("STAMP=none")
        return 1
    except Exception as exc:  # 文件不存在 / 非 zip / 损坏
        print("ERROR=%s" % exc)
        return 2
    m = re.search(r"<cp:lastModifiedBy>([^<]*)</cp:lastModifiedBy>", core)
    if not m:
        print("STAMP=none")
        return 1
    val = m.group(1).strip()
    if val == STAMP_VALUE:
        print("STAMP=html-generator")
        return 0
    print("STAMP=broken value=%s" % val)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
