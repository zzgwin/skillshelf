#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
extract_old.py — 旧 HTML 一键提取结构化摘要

用途：生成新版文档时，需复用旧版 HTML 的结构、数据口径、装饰清单时调用，
      以秒级脚本替代 explore 子代理/人工通读整份旧文件，减少生成耗时。

用法：
    python scripts/extract_old.py <旧html文件> [--json]

输出：
    [结构]  章节/区块顺序（section、sec-tag、h1/h2）
    [数据]  统计卡 .num、表格行、环形图/柱条图数值、图例、图表标签
    [装饰]  封面变体、插画 .art-*、图标 .icon-*/.ic2-*、动画 @keyframes、SVG 类型
    [档位]  body 的 data-palette / data-decoration

只读，不修改任何文件。
"""
import argparse
import json
import re
import sys
from pathlib import Path

try:
    from bs4 import BeautifulSoup
except ImportError:
    print("需要 bs4：pip install beautifulsoup4", file=sys.stderr)
    sys.exit(1)


def _clean(el, limit=40):
    if el is None:
        return ""
    txt = " ".join(el.get_text(" ", strip=True).split())
    return txt[:limit]


def extract_structure(soup):
    out = []
    for el in soup.select(".sec-tag, h1, h2, section.title"):
        cls = " ".join(el.get("class") or [])
        txt = _clean(el, 60)
        if "sec-tag" in cls:
            out.append(f"[sec-tag] {txt}")
        elif el.name == "section" and "title" in cls:
            out.append(f"[cover/end] {txt}")
        elif el.name in ("h1", "h2"):
            out.append(f"[heading] {txt}")
    return out


def extract_stats(soup):
    out = {"stat": [], "table": [], "legend": [], "labels": [], "donut": []}
    for el in soup.select(".stat .num"):
        out["stat"].append(_clean(el, 30))
    for el in soup.select("table.table"):
        rows = []
        for tr in el.select("tr")[:12]:
            cells = [_clean(c, 24) for c in tr.find_all(["th", "td"])]
            rows.append(" | ".join(cells))
        out["table"].append(rows)
    for el in soup.select(".legend-item"):
        out["legend"].append(_clean(el, 40))
    for el in soup.select(".chart-labels span"):
        out["labels"].append(_clean(el, 24))
    # 环形图中心文本
    for svg in soup.find_all("svg"):
        texts = [_clean(t, 16) for t in svg.find_all("text")]
        if texts:
            out["donut"].append(", ".join(texts[:2]))
    return out


def extract_decorations(soup, style_text):
    out = {"covers": [], "arts": [], "icons": [], "keyframes": [], "svg_types": []}
    for el in soup.select(".title"):
        cls = " ".join(el.get("class") or [])
        for name in ("title-split", "title-angle", "title-media"):
            if name in cls:
                out["covers"].append(name)
                break
        else:
            out["covers"].append("title-center")
    seen = set()
    for el in soup.select("[class*='art-']"):
        cls = " ".join(el.get("class") or [])
        for name in cls.split():
            if name.startswith("art-") and name not in seen:
                seen.add(name)
                out["arts"].append(name)
    seen = set()
    for el in soup.select("[class*='icon-'], [class*='ic2-']"):
        cls = " ".join(el.get("class") or [])
        for name in cls.split():
            if (name.startswith("icon-") or name.startswith("ic2-")) and name not in seen:
                seen.add(name)
                out["icons"].append(name)
    out["keyframes"] = re.findall(r"@keyframes\s+([\w-]+)", style_text or "")
    for svg in soup.find_all("svg"):
        if svg.find("polyline"):
            out["svg_types"].append("折线/面积")
        elif svg.find("path"):
            out["svg_types"].append("环形/饼图" if svg.find("circle") else "自定义path")
        else:
            out["svg_types"].append("未知")
    return out


def main():
    ap = argparse.ArgumentParser(description="旧 HTML 一键提取结构化摘要")
    ap.add_argument("html", help="旧 HTML 文件路径")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    args = ap.parse_args()

    path = Path(args.html)
    if not path.exists():
        print(f"文件不存在：{path}", file=sys.stderr)
        sys.exit(1)

    raw = path.read_text(encoding="utf-8", errors="replace")
    soup = BeautifulSoup(raw, "html.parser")
    style_text = "\n".join(s.get_text() for s in soup.find_all("style"))
    body = soup.find("body")

    cover_note = ""
    for c in soup.find_all(string=re.compile(r"cover:variant")):
        cover_note = str(c).strip()
        break

    data = {
        "palette": body.get("data-palette") if body else None,
        "decoration": body.get("data-decoration") if body else None,
        "cover_note": cover_note,
        "structure": extract_structure(soup),
        "stats": extract_stats(soup),
        "decorations": extract_decorations(soup, style_text),
    }

    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        print("=" * 52)
        print(f"文件：{path.name}")
        print(f"档位：palette={data['palette']} / decoration={data['decoration']}")
        if cover_note:
            print(f"封面：{cover_note}")
        print("— 结构 —")
        for s in data["structure"]:
            print(f"  {s}")
        print("— 数据 —")
        for k, v in data["stats"].items():
            if v:
                print(f"  [{k}] {v[:4]}")
        print("— 装饰 —")
        for k, v in data["decorations"].items():
            if v:
                print(f"  [{k}] {v}")
    return 0


if __name__ == "__main__":
    sys.exit(main())