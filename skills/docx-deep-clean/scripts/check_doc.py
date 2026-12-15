#!/usr/bin/env python3
"""docx 文档校验脚本

功能：
  1. 主体名称一致性检查：扫描全文提取所有疑似主体名称（甲方/乙方/公司名/项目名等），
     检测是否存在不一致的表述（如简称与全称混用、名称拼写差异等）
  2. 字体统一性检查：扫描所有 run 的字体属性（ascii/hAnsi/eastAsia/cs），
     列出文档中使用的所有字体及其出现次数，标记不一致项

用法:
  python check_doc.py <docx_path> [--subject <参考主体名>]

参数:
  docx_path    要检查的 docx 文件路径
  --subject    可选：指定参考主体名称，用于精确比对其在全文档中的一致性

输出:
  JSON 格式的校验报告
"""

import os
import sys
import re
import json
import zipfile
import tempfile
import shutil
from collections import Counter, defaultdict
from xml.etree import ElementTree as ET

# OOXML 命名空间
NS = {
    "w": "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
    "w14": "http://schemas.microsoft.com/office/word/2010/wordml",
}


def extract_text_from_xml(xml_content):
    """从 document.xml 提取所有文本内容，保留段落分隔"""
    # 提取所有 <w:t> 标签内的文本
    texts = re.findall(r"<w:t[^>]*>(.*?)</w:t>", xml_content, re.DOTALL)
    # 用段落标记分段
    paragraphs = re.split(r"</w:p>", xml_content)
    result = []
    for para in paragraphs:
        para_texts = re.findall(r"<w:t[^>]*>(.*?)</w:t>", para, re.DOTALL)
        if para_texts:
            result.append("".join(para_texts))
    return result


def check_subject_consistency(paragraphs, reference_subject=None):
    """检查主体名称一致性

    策略：
    1. 如果提供了参考主体名，在全文中搜索该名称的所有变体
    2. 自动提取疑似主体名称（含"公司""集团""局""中心""平台""系统"等关键词的段落）
    3. 对比检测不一致
    """
    full_text = "\n".join(paragraphs)
    issues = []

    # --- 提取疑似主体名称 ---
    # 匹配常见组织/系统名称模式
    org_patterns = [
        r'([\u4e00-\u9fa5]{2,15}(?:公司|集团|有限公司|股份公司|分公司|子公司|局|中心|院|所|站|台|部|处|科))',
        r'([\u4e00-\u9fa5]{2,20}(?:平台|系统|项目|工程|手册|方案))',
    ]

    found_names = Counter()
    for para in paragraphs:
        for pattern in org_patterns:
            matches = re.findall(pattern, para)
            for m in matches:
                found_names[m] += 1

    # --- 如果提供了参考主体名 ---
    if reference_subject:
        # 搜索参考名称在全文中的出现
        ref_variants = set()
        ref_variants.add(reference_subject)

        # 检查全文是否有该名称的不同写法
        # 提取参考名称的核心词（去掉后缀）
        core = re.sub(r'(公司|集团|有限公司|股份公司|分公司|子公司|局|中心|院|所|站|台|平台|系统|项目|工程|手册|方案)$', '', reference_subject)

        if core and len(core) >= 2:
            # 搜索包含核心词的所有名称
            for name in found_names:
                if core in name or name in reference_subject:
                    ref_variants.add(name)

        if len(ref_variants) > 1:
            issues.append({
                "type": "subject_variant",
                "severity": "warning",
                "message": f"参考主体名称「{reference_subject}」存在变体",
                "variants": list(ref_variants),
            })

    # --- 自动检测名称不一致 ---
    # 检查是否有相似名称（仅差1-2个字）
    names_list = list(found_names.keys())
    for i in range(len(names_list)):
        for j in range(i + 1, len(names_list)):
            n1, n2 = names_list[i], names_list[j]
            # 检查是否有包含关系（可能是全称与简称）
            if n1 in n2 or n2 in n1:
                continue  # 合理的简称/全称
            # 检查编辑距离是否很小（可能是不一致的表述）
            if abs(len(n1) - len(n2)) <= 2:
                # 简单相似度：共同字符比例
                common = sum(1 for c in n1 if c in n2)
                similarity = common / max(len(n1), len(n2))
                if similarity > 0.7 and similarity < 1.0:
                    issues.append({
                        "type": "subject_mismatch",
                        "severity": "warning",
                        "message": f"疑似不一致的名称:「{n1}」vs「{n2}」(相似度{similarity:.0%})",
                        "name1": n1,
                        "name2": n2,
                        "count1": found_names[n1],
                        "count2": found_names[n2],
                    })

    return {
        "found_names": dict(found_names.most_common()),
        "issues": issues,
    }


def check_font_consistency(extract_dir):
    """检查字体统一性

    扫描所有 XML 中的 <w:rFonts> 和 <w:rPr> 字体定义，
    统计每种字体出现次数，标记不一致项
    """
    font_usage = Counter()

    # 扫描 document.xml 中的直接字体定义
    doc_path = os.path.join(extract_dir, "word", "document.xml")
    if os.path.exists(doc_path):
        with open(doc_path, "r", encoding="utf-8") as f:
            content = f.read()

        # 提取所有 <w:rFonts> 属性
        rfonts_matches = re.findall(r'<w:rFonts[^/]*/>', content)
        for rf in rfonts_matches:
            for attr in ["ascii", "hAnsi", "eastAsia", "cs"]:
                m = re.search(rf'{attr}="([^"]*)"', rf)
                if m and m.group(1):
                    font_usage[f"{attr}:{m.group(1)}"] += 1
            # 也检查 theme 引用
            for attr in ["asciiTheme", "hAnsiTheme", "eastAsiaTheme", "cstheme"]:
                m = re.search(rf'{attr}="([^"]*)"', rf)
                if m and m.group(1):
                    font_usage[f"{attr}:{m.group(1)}"] += 1

    # 扫描 styles.xml 中的样式字体定义
    styles_path = os.path.join(extract_dir, "word", "styles.xml")
    style_fonts = {}
    if os.path.exists(styles_path):
        with open(styles_path, "r", encoding="utf-8") as f:
            content = f.read()
        # 提取每个 style 的字体定义
        style_blocks = re.findall(r'<w:style[^>]*>.*?</w:style>', content, re.DOTALL)
        for block in style_blocks:
            style_id_match = re.search(r'w:styleId="([^"]*)"', block)
            style_id = style_id_match.group(1) if style_id_match else "unknown"
            rfonts = re.search(r'<w:rFonts[^/]*/>', block)
            if rfonts:
                fonts = {}
                for attr in ["ascii", "hAnsi", "eastAsia", "cs", "asciiTheme", "hAnsiTheme", "eastAsiaTheme", "cstheme"]:
                    m = re.search(rf'{attr}="([^"]*)"', rfonts.group(0))
                    if m and m.group(1):
                        fonts[attr] = m.group(1)
                if fonts:
                    style_fonts[style_id] = fonts

    # 扫描 theme/theme1.xml 中的主题字体
    theme_fonts = {}
    theme_path = os.path.join(extract_dir, "word", "theme", "theme1.xml")
    if os.path.exists(theme_path):
        with open(theme_path, "r", encoding="utf-8") as f:
            content = f.read()
        # majorFont (标题字体)
        major_match = re.search(r'<a:majorFont>.*?<a:latin typeface="([^"]*)"', content, re.DOTALL)
        if major_match:
            theme_fonts["majorFont_latin"] = major_match.group(1)
        major_ea = re.search(r'<a:majorFont>.*?<a:ea typeface="([^"]*)"', content, re.DOTALL)
        if major_ea and major_ea.group(1):
            theme_fonts["majorFont_eastAsia"] = major_ea.group(1)
        # minorFont (正文字体)
        minor_match = re.search(r'<a:minorFont>.*?<a:latin typeface="([^"]*)"', content, re.DOTALL)
        if minor_match:
            theme_fonts["minorFont_latin"] = minor_match.group(1)
        minor_ea = re.search(r'<a:minorFont>.*?<a:ea typeface="([^"]*)"', content, re.DOTALL)
        if minor_ea and minor_ea.group(1):
            theme_fonts["minorFont_eastAsia"] = minor_ea.group(1)

    # 分析不一致
    issues = []

    # 按字体类型分组分析
    latin_fonts = {k.split(":")[1]: v for k, v in font_usage.items() if k.startswith("ascii:") or k.startswith("hAnsi:")}
    east_asian_fonts = {k.split(":")[1]: v for k, v in font_usage.items() if k.startswith("eastAsia:")}
    theme_latin = {k.split(":")[1]: v for k, v in font_usage.items() if k.startswith("asciiTheme:") or k.startswith("hAnsiTheme:")}

    # 检查西文字体是否有多种
    if len(latin_fonts) > 1:
        issues.append({
            "type": "font_latin_inconsistent",
            "severity": "warning",
            "message": f"西文字体不统一，发现 {len(latin_fonts)} 种",
            "fonts": latin_fonts,
        })

    # 检查中文字体是否有多种
    if len(east_asian_fonts) > 1:
        issues.append({
            "type": "font_eastasia_inconsistent",
            "severity": "warning",
            "message": f"中文字体不统一，发现 {len(east_asian_fonts)} 种",
            "fonts": east_asian_fonts,
        })

    # 检查正文段落是否混用了主题字体和直接字体
    if theme_latin and latin_fonts:
        issues.append({
            "type": "font_mixed_directive",
            "severity": "info",
            "message": "文档中同时使用了主题字体引用和直接字体定义，可能导致不同段落字体视觉不一致",
            "theme_fonts": theme_latin,
            "direct_fonts": latin_fonts,
        })

    return {
        "font_usage": dict(font_usage.most_common()),
        "style_fonts": style_fonts,
        "theme_fonts": theme_fonts,
        "issues": issues,
    }


def check(docx_path, reference_subject=None):
    """主检查函数"""
    temp_dir = tempfile.mkdtemp(prefix="docx_check_")

    try:
        with zipfile.ZipFile(docx_path, "r") as zf:
            zf.extractall(temp_dir)

        # 提取文本
        doc_path = os.path.join(temp_dir, "word", "document.xml")
        paragraphs = []
        if os.path.exists(doc_path):
            with open(doc_path, "r", encoding="utf-8") as f:
                content = f.read()
            paragraphs = extract_text_from_xml(content)

        # 主体名称一致性
        subject_result = check_subject_consistency(paragraphs, reference_subject)

        # 字体统一性
        font_result = check_font_consistency(temp_dir)

        return {
            "file": docx_path,
            "paragraph_count": len(paragraphs),
            "subject_check": subject_result,
            "font_check": font_result,
        }

    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)

    docx_path = sys.argv[1]
    reference_subject = None

    for i in range(2, len(sys.argv)):
        if sys.argv[i] == "--subject" and i + 1 < len(sys.argv):
            reference_subject = sys.argv[i + 1]

    if not os.path.exists(docx_path):
        print(f"错误: 文件不存在 - {docx_path}")
        sys.exit(1)

    result = check(docx_path, reference_subject)

    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
