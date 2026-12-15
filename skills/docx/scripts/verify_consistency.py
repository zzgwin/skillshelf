#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
verify_consistency.py — HTML 生成后自检（三查之三）

与 chart_validator.py（图表数学）、post_gen_check.py（版式/结构/几何）**三查齐发**：
    python scripts/verify_consistency.py <html文件> [--json]

检查项（与另两查检查面零重叠，补官方工具不覆盖的缺口）：
  1. cite↔source 配对（FAIL）：每个 <a class="cite" href="#source-N"> 必须有 <li id="source-N">；
     存在未被正文引用的来源 → WARN（冗余来源，删除或补引用）
  2. 内部锚点配对（FAIL）：href="#X"（目录/交叉引用）必须有 id="X"，否则跳转失效
  3. 指标数字一致性（WARN，人工确认）：.stat .num / .stat-inline .v 中的数字（去千分位/单位）
     应能在表格单元格或 SVG <text> 中找到；找不到 → 派生数或口径待核
     （2026-11-05 事故：正文增量 +1,219 与表格 8,224/7,151.2 不一致，只能靠此查兜底；
       封面 .value 为日期/机构名不查；1~2 位纯整数视为图例百分比类噪声不查，防告警疲劳）
  4. SVG 文字重叠（WARN）：svg[data-chart-type] 内 <text> 两两 bbox 交叠 >2px
     （环形图中心多行文字间距不足、图内标签互压等；依赖 Playwright，未装自动 SKIP）

退出码：0 = 无 FAIL（WARN 逐项人工确认后放行）；1 = 存在 FAIL，必须修复。
只读，不修改任何文件。
"""
import argparse
import json
import re
import sys


def norm_numbers(text):
    """提取文本中的数字并规范化（去千分位），返回字符串列表。"""
    out = []
    for m in re.findall(r"\d[\d,，]*(?:\.\d+)?", text or ""):
        out.append(m.replace(",", "").replace("，", ""))
    return out


def to_float(s):
    try:
        return float(s)
    except ValueError:
        return None


def is_noise_number(n):
    """1~2 位纯整数视为图例百分比/序号类噪声，不参与一致性告警（防告警疲劳）。"""
    return "." not in n and len(n.lstrip("0")) <= 2


def run(html_path):
    issues = {"fails": [], "warns": [], "skips": []}
    try:
        with open(html_path, "r", encoding="utf-8") as f:
            html = f.read()
    except IOError as e:
        issues["fails"].append("无法读取文件：{0}".format(e))
        return issues

    # ---------- 检查 1/2/3：bs4 结构检查 ----------
    try:
        from bs4 import BeautifulSoup
    except ImportError:
        issues["skips"].append("未安装 bs4，检查 1/2/3 跳过（仅跑 Playwright 检查 4）")
        bs4_ok = False
    else:
        bs4_ok = True

    if bs4_ok:
        soup = BeautifulSoup(html, "html.parser")

        # 1. cite <-> source 配对
        cite_ids = set()
        for a in soup.find_all("a", class_="cite"):
            m = re.match(r"#source-(\d+)$", a.get("href", "") or "")
            if m:
                cite_ids.add(m.group(1))
            else:
                issues["fails"].append(
                    'cite 引用格式异常：href="{0}"（应为 #source-N）'.format(a.get("href")))
        src_ids = set()
        for li in soup.find_all("li"):
            m = re.match(r"source-(\d+)$", li.get("id", "") or "")
            if m:
                src_ids.add(m.group(1))
        for cid in sorted(cite_ids):
            if cid not in src_ids:
                issues["fails"].append(
                    '正文引用 [source-{0}] 无对应来源条目（缺 <li id="source-{0}">）'.format(cid))
        for sid in sorted(src_ids):
            if sid not in cite_ids:
                issues["warns"].append(
                    "来源 [source-{0}] 未被正文引用（冗余来源，删除或补引用）".format(sid))

        # 2. 内部锚点配对（目录/交叉引用）
        ids = set()
        for tag in soup.find_all(id=True):
            ids.add(tag.get("id"))
        for a in soup.find_all("a", href=True):
            href = a.get("href", "")
            if href.startswith("#") and href != "#" and not re.match(r"#source-\d+$", href):
                if href[1:] not in ids:
                    issues["fails"].append(
                        '内部跳转 href="{0}" 无对应 id="{1}"（目录/交叉引用失效）'.format(href, href[1:]))

        # 3. 指标数字一致性（key = .stat .num 与 .stat-inline .v；封面 .value 为日期/机构名不查）
        corpus = []
        for tag in soup.find_all(["td", "th"]):
            corpus.extend(norm_numbers(tag.get_text()))
        for tag in soup.find_all("text"):
            corpus.extend(norm_numbers(tag.get_text()))
        corpus_vals = [v for v in (to_float(x) for x in corpus) if v is not None]
        for el in soup.find_all(class_=["num", "v"]):
            if el.find_parent(class_="chart-labels") is not None:
                continue  # 隐藏校验标签行不算指标卡
            for n in norm_numbers(el.get_text()):
                if is_noise_number(n):
                    continue
                v = to_float(n)
                if v is None:
                    continue
                if not any(abs(v - cv) < 0.05 for cv in corpus_vals):
                    issues["warns"].append(
                        '指标数字 "{0}" 未出现在任何表格/SVG 中（派生数或口径待人工核对）'.format(
                            el.get_text().strip()))

    # ---------- 检查 4：SVG 文字重叠（Playwright 几何测量） ----------
    if "data-chart-type" in html:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            issues["skips"].append("未安装 Playwright，检查 4（SVG 文字重叠）跳过")
        else:
            try:
                with sync_playwright() as p:
                    browser = p.chromium.launch()
                    page = browser.new_page(viewport={"width": 1280, "height": 900})
                    page.goto("file:///" + html_path.replace("\\", "/"))
                    page.wait_for_timeout(400)
                    data = page.evaluate("""() => {
                        const out = [];
                        document.querySelectorAll('svg[data-chart-type]').forEach((svg, i) => {
                          const texts = [...svg.querySelectorAll('text')].map(t => {
                            const r = t.getBoundingClientRect();
                            return {s: t.textContent.trim(), x: r.x, y: r.y, w: r.width, h: r.height};
                          }).filter(o => o.w > 0 && o.h > 0);
                          for (let a = 0; a < texts.length; a++) {
                            for (let b = a + 1; b < texts.length; b++) {
                              const A = texts[a], B = texts[b];
                              const ox = Math.min(A.x+A.w, B.x+B.w) - Math.max(A.x, B.x);
                              const oy = Math.min(A.y+A.h, B.y+B.h) - Math.max(A.y, B.y);
                              if (ox > 2 && oy > 2) out.push({chart: i, a: A.s, b: B.s, ox: Math.round(ox), oy: Math.round(oy)});
                            }
                          }
                        });
                        return out;
                    }""")
                    browser.close()
                    for o in data:
                        issues["warns"].append(
                            'SVG#{0} 文字重叠："{1}" 与 "{2}" 交叠 {3}x{4}px（拉开 y 间距或错开锚点）'.format(
                                o["chart"], o["a"], o["b"], o["ox"], o["oy"]))
            except Exception as e:
                issues["skips"].append("Playwright 运行失败，检查 4 跳过：{0}".format(e))
    return issues


def main():
    ap = argparse.ArgumentParser(description="HTML 生成后自检（三查之三：引用/锚点/数字一致性/SVG 文字重叠）")
    ap.add_argument("html", help="HTML 文件路径")
    ap.add_argument("--json", action="store_true", help="以 JSON 输出")
    args = ap.parse_args()
    issues = run(args.html)
    passed = not issues["fails"]
    if args.json:
        print(json.dumps({"passed": passed, "issues": issues}, ensure_ascii=False, indent=2))
    else:
        print("[查3 verify_consistency]")
        for s in issues["skips"]:
            print("  [SKIP] {0}".format(s))
        for w in issues["warns"]:
            print("  [WARN] {0}".format(w))
        for f_ in issues["fails"]:
            print("  [FAIL] {0}".format(f_))
        print("结果: {0}（FAIL {1}，WARN {2}，SKIP {3}）".format(
            "通过" if passed else "不通过",
            len(issues["fails"]), len(issues["warns"]), len(issues["skips"])))
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())