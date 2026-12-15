#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
calc_chart.py — SVG 图表坐标参数化计算

用途：生成含 SVG 图表（环形图/饼图/折线图）时，用本脚本计算 path 坐标/折线点，
      替代每次临时手写 Python，减少生成耗时并保证坐标程序化（SKILL 规则 15）。

用法：
    # 环形图/饼图：参数为 标签:百分比 列表（百分比可不为整数，总和应为 100）
    python scripts/calc_chart.py donut "智能产品:42,行业方案:26,数据服务:14,海外:12,其他:6" \
        --cx 110 --cy 110 --r 84 --colors "#1E3A5F,#33547F,#B79A4A,#9C8438,#C9D3EA"

    # 折线图：--data 为数值列表（多组用 ; 分隔），--labels 为类别标签，--viewbox W H
    python scripts/calc_chart.py line --data "16.5,19.2,22.5,28.0;2.4,2.9,3.6,4.6" \
        --labels "2023,2024,2025,2026" --viewBox 360 190 --colors "#1E3A5F,#B79A4A"

    # 注入模式（推荐，坐标零手抄）：HTML 预置锚点对 <!-- chart:名 --> / <!-- /chart:名 -->
    python scripts/calc_chart.py donut "智能产品:42,行业方案:26" \
        --out report.html --anchor donut1 --center "合计|68|示意"
    python scripts/calc_chart.py line --data "16.5,19.2,22.5" --labels "2023,2024,2025" \
        --viewBox 480 260 --show-values --out report.html --anchor line1

输出：默认只读打印（可直接粘贴）；加 --out/--anchor 时把完整 SVG 片段写入目标 HTML
      的锚点区间（幂等可重跑，坐标零手抄；折线自动带隐藏 .chart-labels 供校验）。
"""
import argparse
import io
import math
import re
import sys


def calc_donut(labels_pct, cx, cy, r):
    paths = []
    cum = 0
    for item in labels_pct:
        label, pct = item
        sa = cum / 100 * 360.0
        ea = (cum + pct) / 100 * 360.0
        sweep = ea - sa
        sx = cx + r * math.sin(math.radians(sa))
        sy = cy - r * math.cos(math.radians(sa))
        ex = cx + r * math.sin(math.radians(ea))
        ey = cy - r * math.cos(math.radians(ea))
        large = 1 if sweep > 180 else 0
        d = "M{:.1f},{:.1f} L{:.1f},{:.1f} A{:.1f},{:.1f} 0 {},1 {:.1f},{:.1f} Z".format(
            cx, cy, sx, sy, r, r, large, ex, ey)
        paths.append((label, pct, d))
        cum += pct
    return paths, cum


def calc_line(series, labels, view_w, view_h, colors):
    """series: list of value-lists；labels: 类别标签"""
    left, right, top, bottom = 46, view_w - 30, 18, view_h - 22
    n = len(labels)
    xs = [left + i * (right - left) / (n - 1) for i in range(n)]
    all_vals = [v for s in series for v in s]
    lo, hi = min(all_vals), max(all_vals)
    res = []
    for idx, vals in enumerate(series):
        ys = [bottom - (v - lo) / (hi - lo) * (bottom - top) for v in vals]
        res.append({
            "label_idx": idx,
            "color": colors[idx % len(colors)],
            "points": " ".join("{:.1f},{:.1f}".format(x, y) for x, y in zip(xs, ys)),
            "xs": xs,
            "ys": ys,
        })
    return res, xs


# ---------- 注入模式（--out）：生成完整 SVG 片段并写入锚点区间 ----------

DONUT_COLORS = ["#3C67FF", "#13C2C2", "#7C9BFF", "#AFC0DE", "#DCE6FF"]
LINE_COLORS = ["#3C67FF", "#0FA0A0", "#7C9BFF"]


def fmt_num(v):
    s = "%.1f" % float(v)
    return s.rstrip("0").rstrip(".") if "." in s else s


def build_donut_snippet(items, colors, cx, cy, r, hole, center_texts):
    """完整环形图 SVG：底圆 + 扇区 path + 白描边圈 + 中心孔 + 可选中心三行文字。
    中心文字 y 间距按主字号 25px 校准（≥26px 防交叠，pdf-generator-spec.md 首写检查清单第 6 条）。"""
    if hole <= 0:
        hole = round(r * 0.62, 1)
    side = int(round(max(cx, cy) + r + 20))
    paths, total = calc_donut(items, cx, cy, r)
    names = "、".join(it[0] for it in items)
    out = [
        '<svg data-chart-type="donut" viewBox="0 0 {side} {side}" role="img" aria-label="环形图：{names}" '
        'xmlns="http://www.w3.org/2000/svg" style="width:100%;max-width:{side}px;margin:0 auto;display:block;">'.format(
            side=side, names=names),
        '  <circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" fill="#EDF1F8"/>'.format(cx=cx, cy=cy, r=r),
    ]
    for i, (label, pct, d) in enumerate(paths):
        color = colors[i % len(colors)]
        out.append('  <path d="{d}" fill="{c}"/>  <!-- {label} {pct:g}% -->'.format(d=d, c=color, label=label, pct=pct))
    out.append('  <circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r:.1f}" fill="none" stroke="#FFFFFF" stroke-width="2"/>'.format(cx=cx, cy=cy, r=r))
    out.append('  <circle cx="{cx:.1f}" cy="{cy:.1f}" r="{hole:.1f}" fill="#FFFFFF"/>'.format(cx=cx, cy=cy, hole=hole))
    texts = [t for t in (center_texts or []) if t]
    if len(texts) == 1:
        slots = [(25, "#12224A", cy + 8, "800")]
    elif len(texts) == 2:
        slots = [(11, "#5C6273", cy - 14, "400"), (25, "#12224A", cy + 17, "800")]
    else:
        slots = [(11, "#5C6273", cy - 14, "400"), (25, "#12224A", cy + 17, "800"), (9.5, "#8A93A6", cy + 34, "400")]
    for t, (fs, fill, y, fw) in zip(texts[:3], slots):
        out.append('  <text x="{cx:.1f}" y="{y:.1f}" text-anchor="middle" font-size="{fs}" font-weight="{fw}" fill="{fill}">{t}</text>'.format(
            cx=cx, y=y, fs=fs, fw=fw, fill=fill, t=t))
    out.append("</svg>")
    return "\n".join(out), total


def build_line_snippet(series, labels, colors, view_w, view_h, show_values=False, value_suffix=""):
    """完整折线图片段：<div> 包 svg + 隐藏 .chart-labels（chart_validator 要求数据点=标签数）。
    --show-values 仅单线时生效（多线数值标签易互压）。"""
    res, xs = calc_line(series, labels, view_w, view_h, colors)
    label_y = view_h - 4
    names = "、".join(labels)
    out = [
        "<div>",
        '  <svg data-chart-type="line" viewBox="0 0 {w:.0f} {h:.0f}" role="img" aria-label="折线图：{names}" '
        'xmlns="http://www.w3.org/2000/svg" style="width:100%;height:auto;display:block;">'.format(
            w=view_w, h=view_h, names=names),
    ]
    for r in res:
        c = r["color"]
        out.append('    <polyline points="{pts}" fill="none" stroke="{c}" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"/>'.format(
            pts=r["points"], c=c))
        for x, y in zip(r["xs"], r["ys"]):
            out.append('    <circle cx="{x:.1f}" cy="{y:.1f}" r="4.6" fill="{c}" stroke="#FFFFFF" stroke-width="2"/>'.format(
                x=x, y=y, c=c))
        if show_values and len(res) == 1:
            for (x, y), v in zip(zip(r["xs"], r["ys"]), series[0]):
                out.append('    <text x="{x:.1f}" y="{y:.1f}" text-anchor="middle" font-size="11" font-weight="700" fill="{c}" '
                           'paint-order="stroke" stroke="#FFFFFF" stroke-width="3">{val}{suf}</text>'.format(
                               x=x, y=y - 11, c=c, val=fmt_num(v), suf=value_suffix))
    for x, lab in zip(xs, labels):
        out.append('    <text x="{x:.1f}" y="{ly:.0f}" text-anchor="middle" font-size="11" fill="#1F2329">{lab}</text>'.format(
            x=x, ly=label_y, lab=lab))
    out.append("  </svg>")
    hidden = "".join("<span>{}</span>".format(l) for l in labels)
    out.append('  <div class="chart-labels" style="position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0,0,0,0);">{}</div>'.format(hidden))
    out.append("</div>")
    return "\n".join(out)


def inject_snippet(html_path, anchor, snippet):
    """把 snippet 写入 HTML 的 <!-- chart:锚名 --> … <!-- /chart:锚名 --> 区间（幂等可重跑）。"""
    with io.open(html_path, "r", encoding="utf-8") as f:
        html = f.read()
    start = "<!-- chart:{0} -->".format(anchor)
    end = "<!-- /chart:{0} -->".format(anchor)
    pat = re.compile(re.escape(start) + r".*?" + re.escape(end), re.S)
    if not pat.search(html):
        raise SystemExit("锚点未找到：请先在 HTML 中写入 {0} 与 {1}".format(start, end))
    html = pat.sub(lambda m: start + "\n" + snippet + "\n" + end, html, count=1)
    with io.open(html_path, "w", encoding="utf-8") as f:
        f.write(html)


def main():
    ap = argparse.ArgumentParser(description="SVG 图表坐标参数化计算")
    sub = ap.add_subparsers(dest="chart", required=True)

    p_donut = sub.add_parser("donut", help="环形图/饼图")
    p_donut.add_argument("data", help="标签:百分比,逗号分隔，如 智能产品:42,行业方案:26")
    p_donut.add_argument("--cx", type=float, default=110)
    p_donut.add_argument("--cy", type=float, default=110)
    p_donut.add_argument("--r", type=float, default=84)
    p_donut.add_argument("--colors", default="", help="逗号分隔十六进制色，数量与扇区一致；缺省用墨蓝系默认色")
    p_donut.add_argument("--out", default="", help="目标 HTML 文件：算完直接注入锚点区间落盘")
    p_donut.add_argument("--anchor", default="", help="锚点名，对应 HTML 中 chart:名 与 /chart:名 注释对")
    p_donut.add_argument("--hole", type=float, default=0, help="环形中心孔半径，0＝自动（0.62r）")
    p_donut.add_argument("--center", default="", help='中心文字，最多 3 段用竖线分隔，如 "CR5|85|工业级整机"')

    p_line = sub.add_parser("line", help="折线图")
    p_line.add_argument("--data", required=True, help="数值列表，多线用 ; 分隔，如 '1,2,3;4,5,6'")
    p_line.add_argument("--labels", required=True, help="类别标签，逗号分隔")
    p_line.add_argument("--viewBox", nargs=2, type=float, default=[360, 190])
    p_line.add_argument("--colors", default="", help="每线颜色，逗号分隔；缺省用墨蓝系默认色")
    p_line.add_argument("--out", default="", help="目标 HTML 文件：算完直接注入锚点区间落盘")
    p_line.add_argument("--anchor", default="", help="锚点名，对应 HTML 中 chart:名 与 /chart:名 注释对")
    p_line.add_argument("--show-values", action="store_true", help="在数据点上方标注数值（仅单线时生效）")
    p_line.add_argument("--value-suffix", default="", help="数值标签后缀，如全角％或 /万")

    args = ap.parse_args()

    if args.chart == "donut":
        items = []
        for tok in args.data.split(","):
            tok = tok.strip()
            if ":" in tok:
                label, pct = tok.split(":", 1)
            else:
                label, pct = tok.rsplit("/", 1) if "/" in tok else (tok.rsplit(" ", 1))
            items.append((label.strip(), float(pct)))
        colors = [c.strip() for c in args.colors.split(",") if c.strip()] or list(DONUT_COLORS)
        if args.out:
            if not args.anchor:
                raise SystemExit("--out 需同时指定 --anchor")
            center_texts = [t.strip() for t in args.center.split("|") if t.strip()] if args.center else []
            snippet, total = build_donut_snippet(items, colors, args.cx, args.cy, args.r, args.hole, center_texts)
            inject_snippet(args.out, args.anchor, snippet)
            print("已注入 {0} 锚点 chart:{1}（扇区 {2} 个，百分比合计 {3:.1f}）".format(
                args.out, args.anchor, snippet.count("<path "), total))
        else:
            paths, total = calc_donut(items, args.cx, args.cy, args.r)
            print("# 环形图/饼图 path（直接复制进 <svg>）")
            for i, (label, pct, d) in enumerate(paths):
                color = colors[i] if i < len(colors) else "COLOR_%d" % i
                print(f'<path d="{d}" fill="{color}"/>  <!-- {label} {pct}% -->')
            print(f"# 扇区数={len(paths)} 百分比合计={total:.1f}")
            print("# 中心孔可选：<circle cx= cy= r= fill='#fff'/> + 中心文字 <text>")
            print("# 注入模式：--out {html} --anchor {名} 直接落盘，见文件头用法")

    elif args.chart == "line":
        series = [[float(v) for v in s.split(",") if v.strip()] for s in args.data.split(";")]
        labels = [l.strip() for l in args.labels.split(",") if l.strip()]
        colors = [c.strip() for c in args.colors.split(",") if c.strip()] or list(LINE_COLORS)
        w, h = args.viewBox
        if args.out:
            if not args.anchor:
                raise SystemExit("--out 需同时指定 --anchor")
            snippet = build_line_snippet(series, labels, colors, w, h, args.show_values, args.value_suffix)
            inject_snippet(args.out, args.anchor, snippet)
            print("已注入 {0} 锚点 chart:{1}（数据点 {2}，线数 {3}，含隐藏 .chart-labels）".format(
                args.out, args.anchor, len(labels), len(series)))
        else:
            res, xs = calc_line(series, labels, w, h, colors)
            print(f"# viewBox 0 0 {w:.0f} {h:.0f} 数据点={len(labels)} 线数={len(res)}")
            print("# x 轴标签坐标（可 text-anchor=middle 放置）")
            print(", ".join(f"{x:.1f}" for x in xs))
            for r in res:
                print(f'# 线{r["label_idx"]+1} 颜色 {r["color"]}')
                print(f'<polyline points="{r["points"]}" fill="none" stroke="{r["color"]}" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"/>')
                for x, y in zip(r["xs"], r["ys"]):
                    print(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="4" fill="{r["color"]}" stroke="#fff" stroke-width="1.5"/>')
            print("# 注意：SVG 外须同步写 .chart-labels（标签数=数据点数），供 chart_validator 校验")
            print("# 注入模式：--out {html} --anchor {名} 自动带隐藏 .chart-labels 直接落盘")
    return 0


if __name__ == "__main__":
    sys.exit(main())