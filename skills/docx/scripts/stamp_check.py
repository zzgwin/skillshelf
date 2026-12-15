#!/usr/bin/env python3
"""stamp_check.py — 产物盖章检测（只读，不修改任何文件）

用途：convert 入口（win/convert.ps1 / unix/convert.sh）覆盖同名 docx 前调用，
检测旧产物是否被 Word/WPS 等外部编辑器保存过（lastModifiedBy 被重写）。

判定（退出码）：
  0  clean   lastModifiedBy == docx_utils.SKILL_STAMP（管线出品，未被人工保存，可覆盖）
  1  DRIFT   lastModifiedBy != 盖章值（被外部编辑器保存过 → 入口拦截，见 [DRIFT] 输出）
  2  unread  文件无法解析（调用方按「已备份、无法验证」处理：告警后放行）

用法：python stamp_check.py <docx文件>
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from docx import Document

from docx_utils import SKILL_STAMP


def main():
    if len(sys.argv) != 2:
        print("[ERROR] 用法: python stamp_check.py <docx文件>")
        return 2
    path = sys.argv[1]
    if not os.path.exists(path):
        print("[ERROR] 文件不存在: {}".format(path))
        return 2
    try:
        doc = Document(path)
        stamp = doc.core_properties.last_modified_by
    except Exception as exc:
        print("[ERROR] 无法读取 docx 元数据: {}".format(exc))
        return 2
    print("[STAMP] lastModifiedBy={!r}".format(stamp))
    if stamp == SKILL_STAMP:
        print("[OK] 带本技能盖章，未被人工保存（clean）")
        return 0
    print("[DRIFT] lastModifiedBy={!r} != {!r} —— 产物已被外部编辑器保存过（人工改动痕迹）".format(
        stamp, SKILL_STAMP))
    return 1


if __name__ == "__main__":
    sys.exit(main())
