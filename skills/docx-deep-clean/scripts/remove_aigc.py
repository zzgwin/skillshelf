#!/usr/bin/env python3
"""docx AIGC 标识深度清除脚本

功能：
  1. 删除 document.xml 中 AIGC 隐藏段落（vanish + BFBFBF + sz16 特征）
  2. 删除 custom.xml 中 AIGC 自定义属性节点
  3. 清理 custom.xml 中 WPS 特有属性（KSOProductBuildVer / ICV / KSOTemplateDocerSaveRecord）
  4. 清理 core.xml 中 WPS 修改者标识（lastModifiedBy: WPS_xxx -> 原作者）
  5. 清理 app.xml 中 WPS Application 标识（WPS Office -> Microsoft Office Word）
  6. 清理所有 XML 中的 wps.cn 命名空间引用
  7. 删除 customXml 目录及 Content_Types 引用
  8. 最终验证无残留

用法:
  python remove_aigc.py <docx_path> [--output <output_path>] [--backup]

参数:
  docx_path    要处理的 docx 文件路径
  --output     输出路径（默认原地替换）
  --backup     保留原文件备份（_备份.docx）

输出:
  处理报告，包括发现与清除的每项内容
"""

import os
import re
import sys
import shutil
import zipfile
import tempfile
import json
from xml.etree import ElementTree as ET


def extract_aigc_content(extract_dir):
    """提取并输出原始 AIGC 标识内容"""
    report = {"document_hidden_text": None, "custom_aigc_property": None}

    # 1. document.xml 隐藏段落
    doc_path = os.path.join(extract_dir, "word", "document.xml")
    if os.path.exists(doc_path):
        with open(doc_path, "r", encoding="utf-8") as f:
            content = f.read()
        pattern = r'<w:p[^>]*>.*?<w:r[^>]*>.*?<w:t>(AIGC[^<]*)</w:t>.*?</w:r>.*?</w:p>'
        m = re.search(pattern, content, re.DOTALL)
        if m:
            report["document_hidden_text"] = m.group(1)

    # 2. custom.xml AIGC 属性
    custom_path = os.path.join(extract_dir, "docProps", "custom.xml")
    if os.path.exists(custom_path):
        with open(custom_path, "r", encoding="utf-8") as f:
            content = f.read()
        prop_pattern = r'name="AIGC"><vt:lpwstr>(.*?)</vt:lpwstr>'
        m = re.search(prop_pattern, content)
        if m:
            json_str = m.group(1).replace("&quot;", '"')
            try:
                report["custom_aigc_property"] = json.loads(json_str)
            except json.JSONDecodeError:
                report["custom_aigc_property"] = json_str

    return report


def remove_aigc_hidden_paragraph(extract_dir):
    """删除 document.xml 中的 AIGC 隐藏段落"""
    doc_path = os.path.join(extract_dir, "word", "document.xml")
    if not os.path.exists(doc_path):
        return 0
    with open(doc_path, "r", encoding="utf-8") as f:
        content = f.read()
    # 匹配含 AIGC 关键字的完整段落（属性顺序无关，兼容不同 rPr 属性排列）
    pattern = r'<w:p[^>]*>(?:(?!<w:p[ >]).)*?<w:t[^>]*>AIGC[^<]*</w:t>(?:(?!</w:p>).)*?</w:p>'
    count = len(re.findall(pattern, content, re.DOTALL))
    content = re.sub(pattern, "", content, flags=re.DOTALL)
    with open(doc_path, "w", encoding="utf-8") as f:
        f.write(content)
    return count


def remove_custom_aigc_property(extract_dir):
    """删除 custom.xml 中的 AIGC 属性节点"""
    custom_path = os.path.join(extract_dir, "docProps", "custom.xml")
    if not os.path.exists(custom_path):
        return False
    with open(custom_path, "r", encoding="utf-8") as f:
        content = f.read()
    content = re.sub(
        r'<property[^>]*name="AIGC">.*?</property>',
        "",
        content,
        flags=re.DOTALL,
    )
    with open(custom_path, "w", encoding="utf-8") as f:
        f.write(content)
    return True


def remove_wps_custom_properties(extract_dir):
    """删除 custom.xml 中的 WPS 特有属性"""
    custom_path = os.path.join(extract_dir, "docProps", "custom.xml")
    if not os.path.exists(custom_path):
        return 0
    with open(custom_path, "r", encoding="utf-8") as f:
        content = f.read()
    wps_props = ["KSOProductBuildVer", "ICV", "KSOTemplateDocerSaveRecord"]
    count = 0
    for prop in wps_props:
        pattern = rf'<property[^>]*name="{prop}">.*?</property>'
        if re.search(pattern, content, flags=re.DOTALL):
            content = re.sub(pattern, "", content, flags=re.DOTALL)
            count += 1
    with open(custom_path, "w", encoding="utf-8") as f:
        f.write(content)
    return count


def clean_core_xml(extract_dir):
    """清理 core.xml 中的 WPS 修改者标识"""
    core_path = os.path.join(extract_dir, "docProps", "core.xml")
    if not os.path.exists(core_path):
        return False
    with open(core_path, "r", encoding="utf-8") as f:
        content = f.read()
    # 获取原作者名
    creator_match = re.search(r"<dc:creator>([^<]*)</dc:creator>", content)
    creator = creator_match.group(1) if creator_match else "Author"
    # 替换 WPS_ 修改者
    content = re.sub(
        r"<cp:lastModifiedBy>WPS_[^<]*</cp:lastModifiedBy>",
        f"<cp:lastModifiedBy>{creator}</cp:lastModifiedBy>",
        content,
    )
    with open(core_path, "w", encoding="utf-8") as f:
        f.write(content)
    return True


def clean_app_xml(extract_dir):
    """清理 app.xml 中的 WPS Application 标识"""
    app_path = os.path.join(extract_dir, "docProps", "app.xml")
    if not os.path.exists(app_path):
        return False
    with open(app_path, "r", encoding="utf-8") as f:
        content = f.read()
    content = re.sub(
        r"<Application>WPS Office[^<]*</Application>",
        "<Application>Microsoft Office Word</Application>",
        content,
    )
    with open(app_path, "w", encoding="utf-8") as f:
        f.write(content)
    return True


def clean_wps_namespaces(extract_dir):
    """清理所有 XML 中的 wps.cn 命名空间引用"""
    cleaned_files = []
    for root_dir, dirs, files in os.walk(extract_dir):
        for fname in files:
            if not fname.endswith(".xml"):
                continue
            fpath = os.path.join(root_dir, fname)
            with open(fpath, "r", encoding="utf-8") as f:
                content = f.read()
            changed = False
            # 删除 wpsCustomData 命名空间声明
            if 'xmlns:wpsCustomData="http://www.wps.cn/officeDocument/2013/wpsCustomData"' in content:
                content = re.sub(
                    r'\s+xmlns:wpsCustomData="http://www\.wps\.cn/officeDocument/2013/wpsCustomData"',
                    "",
                    content,
                )
                changed = True
            # 清理 mc:Ignorable 中的 wpsCustomData
            if re.search(r'mc:Ignorable="[^"]*wpsCustomData', content):

                def fix_ignorable(m):
                    val = re.sub(r"wpsCustomData\s*", "", m.group(1)).strip()
                    return f'mc:Ignorable="{val}"' if val else ""

                content = re.sub(r'mc:Ignorable="([^"]*)"', fix_ignorable, content)
                changed = True
            if changed:
                with open(fpath, "w", encoding="utf-8") as f:
                    f.write(content)
                cleaned_files.append(fname)
    return cleaned_files


def remove_custom_xml_dir(extract_dir):
    """删除 customXml 目录及 Content_Types 引用"""
    custom_xml_dir = os.path.join(extract_dir, "customXml")
    removed = False
    if os.path.exists(custom_xml_dir):
        shutil.rmtree(custom_xml_dir)
        removed = True
    # 清理 Content_Types 引用
    ct_path = os.path.join(extract_dir, "[Content_Types].xml")
    if os.path.exists(ct_path):
        with open(ct_path, "r", encoding="utf-8") as f:
            content = f.read()
        if "customXml" in content:
            content = re.sub(
                r'<Override PartName="/customXml/[^"]*"[^>]*/>', "", content
            )
            with open(ct_path, "w", encoding="utf-8") as f:
                f.write(content)
    return removed


def verify_clean(extract_dir):
    """最终验证：扫描所有 XML 是否有残留"""
    keywords = [
        r"AIGC", r"ContentProducer", r"ProduceID", r"PropagateID",
        r"ContentPropagator", r"ReservedCode", r"wps\.cn", r"wpsCustomData",
        r"KSOProduct", r"KSOTemplate", r"WPS Office", r"WPS_",
    ]
    hidden_patterns = [
        '<w:vanish/><w:color w:val="BFBFBF"/><w:sz w:val="16"',
        '<w:vanish/><w:sz w:val="16"/><w:color w:val="BFBFBF"',
    ]
    issues = []
    for root_dir, dirs, files in os.walk(extract_dir):
        for fname in files:
            if not fname.endswith(".xml"):
                continue
            fpath = os.path.join(root_dir, fname)
            with open(fpath, "r", encoding="utf-8") as f:
                content = f.read()
            for kw in keywords:
                if re.search(kw, content):
                    issues.append(f"{fname} -> {kw}")
            for hp in hidden_patterns:
                if hp in content:
                    issues.append(f"{fname} -> 隐藏文本特征(vanish+BFBFBF+sz16)")
                    break
    return issues


def process(docx_path, output_path=None, backup=False):
    """主处理函数"""
    if output_path is None:
        output_path = docx_path

    # 创建临时目录
    temp_dir = tempfile.mkdtemp(prefix="docx_clean_")

    try:
        # 解压
        with zipfile.ZipFile(docx_path, "r") as zf:
            zf.extractall(temp_dir)

        # 提取原始 AIGC 内容
        aigc_report = extract_aigc_content(temp_dir)

        # 执行清除
        steps = []
        n = remove_aigc_hidden_paragraph(temp_dir)
        steps.append(f"document.xml: 删除 {n} 个 AIGC 隐藏段落")

        remove_custom_aigc_property(temp_dir)
        steps.append("custom.xml: 删除 AIGC 属性节点")

        n = remove_wps_custom_properties(temp_dir)
        steps.append(f"custom.xml: 删除 {n} 个 WPS 特有属性(KSOProduct/ICV/KSOTemplate)")

        clean_core_xml(temp_dir)
        steps.append("core.xml: 清理 WPS 修改者标识")

        clean_app_xml(temp_dir)
        steps.append("app.xml: WPS Application -> Microsoft Office Word")

        cleaned = clean_wps_namespaces(temp_dir)
        steps.append(f"命名空间: 清理 {len(cleaned)} 个文件的 wps.cn 引用({', '.join(cleaned)})" if cleaned else "命名空间: 无 wps.cn 引用需清理")

        removed = remove_custom_xml_dir(temp_dir)
        steps.append("customXml: 删除目录及 Content_Types 引用" if removed else "customXml: 无需处理")

        # 验证
        issues = verify_clean(temp_dir)
        verification = {"passed": len(issues) == 0, "issues": issues}

        # 备份
        backup_path = None
        if backup:
            backup_path = docx_path.replace(".docx", "_备份.docx")
            if not os.path.exists(backup_path):
                shutil.copy2(docx_path, backup_path)

        # 重新打包
        with zipfile.ZipFile(output_path, "w", zipfile.ZIP_DEFLATED) as zf:
            for root_dir, dirs, files in os.walk(temp_dir):
                for fname in files:
                    fpath = os.path.join(root_dir, fname)
                    arcname = os.path.relpath(fpath, temp_dir)
                    zf.write(fpath, arcname)

        # 输出结果
        result = {
            "file": docx_path,
            "output": output_path,
            "backup": backup_path,
            "original_aigc": aigc_report,
            "steps": steps,
            "verification": verification,
            "original_size": os.path.getsize(docx_path),
            "output_size": os.path.getsize(output_path),
        }
        return result

    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        sys.exit(1)

    docx_path = sys.argv[1]
    output_path = None
    backup = False

    for i in range(2, len(sys.argv)):
        if sys.argv[i] == "--output" and i + 1 < len(sys.argv):
            output_path = sys.argv[i + 1]
        elif sys.argv[i] == "--backup":
            backup = True

    if not os.path.exists(docx_path):
        print(f"错误: 文件不存在 - {docx_path}")
        sys.exit(1)

    result = process(docx_path, output_path, backup)

    # 打印报告
    print("=" * 50)
    print("  AIGC 标识清除报告")
    print("=" * 50)
    print(f"\n文件: {result['file']}")
    print(f"原大小: {result['original_size']} 字节 -> 新大小: {result['output_size']} 字节")
    if result["backup"]:
        print(f"备份: {result['backup']}")

    print("\n--- 原始 AIGC 标识内容 ---")
    aigc = result["original_aigc"]
    if aigc["document_hidden_text"]:
        print(f"隐藏段落: {aigc['document_hidden_text']}")
    if aigc["custom_aigc_property"]:
        print(f"自定义属性: {json.dumps(aigc['custom_aigc_property'], ensure_ascii=False)}")
    if not aigc["document_hidden_text"] and not aigc["custom_aigc_property"]:
        print("未发现 AIGC 标识")

    print("\n--- 清除步骤 ---")
    for step in result["steps"]:
        print(f"  {step}")

    print("\n--- 最终验证 ---")
    v = result["verification"]
    if v["passed"]:
        print("  [PASS] 所有 AIGC 及 WPS 标识已彻底清除")
    else:
        print("  [FAIL] 存在残留:")
        for issue in v["issues"]:
            print(f"    {issue}")


if __name__ == "__main__":
    main()
