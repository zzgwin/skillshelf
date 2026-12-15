#!/usr/bin/env python3
"""
impact_analyzer.py — PDF 转换前影响分析（精简版 · PDF 专用）

用法:
  python impact_analyzer.py <input.html> [--json]

功能：扫描 HTML 中对 PDF 输出有影响的特性，生成已知限制清单。
PDF 由 Chromium 按打印态整页渲染，视觉保真 ~95%（近乎 1:1），无结构降级、
无内容丢失路径，因此本分析只覆盖极少数已知限制，供交付说明引用，
**不再作为转换确认的触发条件**（PDF 链路默认直转）。

覆盖的限制项（全部为告知级，无阻塞级）：
  1. 动画/过渡效果：PDF 为静态产物，动效定格为静帧（生成端规则已要求
     基础样式完整承载最终视觉，冻结后仍完整可读）
  2. 浮动定位（position/float）：分页处可能位置偏移
  3. 内联 <script> 交互组件（用户自带 HTML 时可能出现）：Tab 面板全部展开、
     折叠全部展开、搜索/复制/返回顶部按钮隐藏——交互丢失，内容保留
  4. .page-header / .page-footer：将被提取为每页重复显示的页眉/页脚
    （Playwright header/footer template 注入）

--json 模式：输出结构化 JSON，供 LLM 解析后写入交付说明。
  示例输出: {"need_remind": true, "format": "pdf", "items": ["...", "..."]}

依赖：beautifulsoup4（可选，缺失时按正则兜底扫描）
"""

import sys
import os
import json
import re

# Windows 下 stdout/stderr 默认可能非 UTF-8（如 GBK），强制设为 UTF-8 避免中文输出乱码
if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')
if hasattr(sys.stderr, 'reconfigure'):
    sys.stderr.reconfigure(encoding='utf-8')

# 确保同目录模块可被 import（即使从其他目录调用或通过 -m 运行）
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:
    from bs4 import BeautifulSoup
    _HAS_BS4 = True
except ImportError:
    _HAS_BS4 = False


def is_decorative_node(el):
    """是否为显式标记的装饰性节点（data-decor="true"）。

    装饰标记制：确需出现在 DOM 的装饰节点必须带 data-decor="true"。
    真数据图表不标 data-decor。此处用于筛选 SVG：仅统计非装饰性 SVG
    （数据图表），装饰 SVG 不计入图表数量提示。
    """
    try:
        return str(el.get("data-decor", "")).strip().lower() == "true"
    except AttributeError:
        return False


# 交互组件特征（检测 HTML 中的遗留交互组件——本技能生成端不产交互组件，
# 但用户自带的 HTML 可能含有；html2pdf.py 会自动静态化，内容不丢）
INTERACTIVE_FEATURES = [
    ("tab-nav", "Tab 切换交互 → PDF 全部面板展开、按钮文字提升为面板标题（内容不丢）"),
    ("table-search-input", "表格搜索 → PDF 保留完整表格（无搜索功能）"),
    ("collapse-trigger", "折叠展开交互 → PDF 全部展开为段落（内容不丢）"),
    ("code-copy-btn", "代码复制按钮 → PDF 按钮丢失，代码保留"),
    ("back-to-top", "返回顶部按钮 → PDF 按钮丢失（无影响）"),
]

# CSS 特性 → PDF 已知限制映射（仅两例，其余特性 PDF 均原生保留）
CSS_KNOWN_ISSUES = {
    "transform_animation": "动画/过渡效果将定格为静帧（基础样式承载的最终视觉不受影响）",
    "position_float": "浮动定位在 PDF 分页处可能位置偏移",
}


def scan_html_from_soup(soup):
    """用 bs4 扫描，返回 (items, stats)"""
    body = soup.find("body")
    if body is None:
        return []

    items = []

    # 1. 页眉页脚检测（行为告知）
    has_header = body.find(class_="page-header") is not None
    has_footer = body.find(class_="page-footer") is not None
    if has_header or has_footer:
        parts = []
        if has_header:
            parts.append("页眉")
        if has_footer:
            parts.append("页脚")
        items.append("已检测到" + "、".join(parts) + "，将提取为每页重复显示（Playwright header/footer template）")

    # 2. 交互组件特征（用户自带 HTML 的遗留组件）
    for cls, desc in INTERACTIVE_FEATURES:
        if body.find(class_=cls) is not None:
            items.append(desc)

    # 3. CSS 特性扫描（style 内联属性 + <style> 块文本）
    all_styles = ""
    for elem in body.find_all(True):
        style = elem.get("style", "")
        if style:
            all_styles += style + "; "

    for style_tag in soup.find_all("style"):
        all_styles += (style_tag.string or style_tag.get_text() or "") + "; "

    if "transform" in all_styles or "animation" in all_styles or "transition" in all_styles:
        if CSS_KNOWN_ISSUES["transform_animation"] not in items:
            items.append(CSS_KNOWN_ISSUES["transform_animation"])
    if re.search(r'position\s*:\s*(absolute|fixed|sticky)\b', all_styles) or \
       re.search(r'float\s*:\s*(left|right)\b', all_styles):
        items.append(CSS_KNOWN_ISSUES["position_float"])

    # 4. 非装饰性 SVG 图表数（仅作为统计信息，PDF 原生渲染 SVG，无损）
    chart_svgs = [s for s in body.find_all("svg") if not is_decorative_node(s)]
    if chart_svgs:
        items.append(f"含 {len(chart_svgs)} 个数据图表 SVG（PDF 原生渲染，保真保留）")

    return items


def scan_html_from_regex(html_text):
    """无 bs4 时的正则兜底扫描"""
    items = []

    if re.search(r'class="[^"]*\bpage-header\b', html_text) or \
       re.search(r'class="[^"]*\bpage-footer\b', html_text):
        items.append("已检测到页眉/页脚将提取为每页重复显示（Playwright header/footer template）")

    for cls, desc in INTERACTIVE_FEATURES:
        if re.search(r'class="[^"]*\b' + re.escape(cls) + r'\b', html_text):
            items.append(desc)

    if re.search(r'\b(transform|animation|transition)\s*:', html_text):
        items.append(CSS_KNOWN_ISSUES["transform_animation"])
    if re.search(r'position\s*:\s*(absolute|fixed|sticky)\b', html_text) or \
       re.search(r'float\s*:\s*(left|right)\b', html_text):
        items.append(CSS_KNOWN_ISSUES["position_float"])

    return items


def analyze_html(html_path):
    """分析 HTML 文件，返回影响清单

    Returns:
        dict: {"need_remind": bool, "items": [str, ...], "format": "pdf"}
        need_remind=True 仅表示"存在已知限制需在交付说明中告知"，
        不构成转换阻塞（PDF 链路默认直转）。
    """
    with open(html_path, "r", encoding="utf-8-sig") as f:
        text = f.read()

    if _HAS_BS4:
        soup = BeautifulSoup(text, "lxml")
        items = scan_html_from_soup(soup)
    else:
        items = scan_html_from_regex(text)

    return {"need_remind": len(items) > 0, "items": items, "format": "pdf"}


def format_output(result):
    """格式化输出影响清单（人类可读模式）"""
    if not result["need_remind"]:
        print("[OK] 无已知限制，PDF 转近乎 1:1")
        return

    print("[提示] 以下特性在 PDF 输出中有已知限制（均为告知级，不阻塞转换）：")
    for item in result["items"]:
        print(f"  - {item}")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("用法: python impact_analyzer.py <input.html> [--json]")
        sys.exit(1)

    html_path = sys.argv[1]
    use_json = "--json" in sys.argv[2:]

    if not os.path.exists(html_path):
        print(f"[ERROR] 输入文件不存在: {html_path}")
        sys.exit(1)

    result = analyze_html(html_path)

    if use_json:
        print(json.dumps(result, ensure_ascii=False))
    else:
        format_output(result)

    # 退出码语义：0 = 无已知限制；1 = 有已知限制（仅供调用方记录，
    # 不再用于触发用户确认——PDF 链路默认直转）
    sys.exit(1 if result["need_remind"] else 0)
