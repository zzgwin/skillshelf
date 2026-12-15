#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
estimate_pages.py — 转换前页数估页器（块高装箱法）

定位：三查通过后、转换前，用 Playwright 以 Word 版心宽加载 HTML，逐块测高，
按"段落按行拆装、不可拆块整体装"贪心装箱，模拟 Word 分页得预估页数。
预估总数 = 封面 1（检测到 .title 且非 end_page）+ 目录 1（检测到目录锚点）+ 正文装箱页数。
精度依赖全局系数 k（references/estimate_calibration.json），--record 实测页数回填自拟合。

用法：
    python scripts/estimate_pages.py <html> [--target "10-12"|"10"|"10+"] [--verbose]
    python scripts/estimate_pages.py <html> --record 9 [--target "10-12"]
                                            # 回填实测页数并自动拟合 k 后复验

出口码：0=达标/未比较；2=低于目标；3=超出目标；4=环境/测量错误。
本脚本为 docx-generator 技能自有文件（不与上游 html-generator 同步）。
"""
import argparse
import json
import re
import sys
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
DEFAULT_CALIB = SKILL_DIR / "references" / "estimate_calibration.json"

# ---- 页内测量 JS：摘断点 + 版心宽化 + 逐块分类测高 ----
MEASURE_JS = r"""
() => {
  const out = [];
  // 1) 摘除含 max-width 的媒体规则（防止版心宽度触发响应式单列塌陷）
  for (const sheet of document.styleSheets) {
    let rules; try { rules = sheet.cssRules; } catch (e) { continue; }
    const idx = [];
    for (let i = 0; i < rules.length; i++) {
      const r = rules[i];
      if (r.media && /max-width/i.test(r.media.mediaText)) idx.push(i);
    }
    for (let i = idx.length - 1; i >= 0; i--) { try { sheet.deleteRule(idx[i]); } catch (e) {} }
  }
  // 2) 撤销 body 宽度限制/内外边距 → 块以视口（=版心宽）排列
  Object.assign(document.body.style, { maxWidth: 'none', width: 'auto', padding: '0', margin: '0' });

  const blockH = (el) => {
    const r = el.getBoundingClientRect(); const cs = getComputedStyle(el);
    return r.height + (parseFloat(cs.marginTop) || 0) + (parseFloat(cs.marginBottom) || 0);
  };
  const lineH = (el) => {
    const cs = getComputedStyle(el);
    if (cs.lineHeight && cs.lineHeight !== 'normal') return parseFloat(cs.lineHeight);
    return (parseFloat(cs.fontSize) || 15) * 1.6;
  };
  const desc = (el) => (el.textContent || '').replace(/\s+/g, ' ').trim().slice(0, 18);
  const vis = (el) => el.getBoundingClientRect().height > 0.5;
  const clsOf = (el) => (el.getAttribute && el.getAttribute('class')) || '';
  const hasCls = (el, name) => clsOf(el).split(/\s+/).includes(name);
  const clsHas = (el, sub) => clsOf(el).indexOf(sub) >= 0;

  const push = (type, el, unbreakable, extra) => {
    const h = blockH(el);
    if (!(h > 0.5)) return;
    out.push(Object.assign({
      type: type, desc: desc(el), h: Math.round(h * 10) / 10,
      line_h: Math.round(lineH(el) * 10) / 10, unbreakable: !!unbreakable
    }, extra || {}));
  };

  // 多列网格 → 按行分组（同 offsetTop 同行，行高≈相邻行距，末行为自身高）
  const gridRows = (el) => {
    const kids = Array.from(el.children).filter(vis);
    if (!kids.length) return;
    const rows = [];
    for (const k of kids) {
      const top = k.getBoundingClientRect().top;
      const row = rows.length ? rows[rows.length - 1] : null;
      if (row && Math.abs(row.top - top) < 10) {
        row.h = Math.max(row.h, blockH(k)); row.n += 1;
      } else {
        rows.push({ top: top, h: blockH(k), n: 1 });
      }
    }
    const label = el.tagName.toLowerCase() + '.' + (clsOf(el).split(/\s+/)[0] || '');
    rows.forEach((r, i) => {
      const pitch = (i + 1 < rows.length) ? Math.max(rows[i + 1].top - r.top, r.h) : r.h;
      out.push({ type: 'gridrow', desc: label + ' 行' + (i + 1) + '(' + r.n + '件)',
                 h: Math.round(pitch * 10) / 10, line_h: 24, unbreakable: true });
    });
  };

  const visit = (el) => {
    if (!el || el.nodeType !== 1 || !vis(el)) return;
    if (el.getAttribute('data-decor') === 'true') return;
    const tag = el.tagName.toLowerCase();
    const clsL = clsOf(el).split(/\s+/);

    if (clsL.includes('end_page')) { push('endpage', el, true); return; }
    if (clsL.includes('title')) { push('cover', el, true); return; }  // 封面整体（含复用 .title 的尾页已在上一行截获）
    if (clsL.includes('toc-title') || /自动生成目录/.test(el.textContent || '')) {
      out.push({ type: 'tocmarker', desc: '目录锚点', h: 0, line_h: 0, unbreakable: true }); return;
    }
    if (tag === 'svg' || clsHas(el, 'chart-box')) { push('chart', el, true); return; }  // 图表区整体（转 Word 为截图）
    if (tag === 'aside' || clsHas(el, 'callout')) { push('callout', el, true); return; }
    if (tag === 'table') {
      el.querySelectorAll('tr').forEach((tr) => push('tr', tr, true));
      return;
    }
    if (tag === 'pre') { push('code', el, true); return; }
    if (tag === 'img' || tag === 'figure') { push('image', el, true); return; }
    if (tag === 'li') {
      if (el.closest('.timeline')) push('li-row', el, true);   // 时间线 li → 表格行
      else push('li', el, false);
      return;
    }
    if (/^h[1-6]$/.test(tag)) { push('heading', el, true, { keepnext: true }); return; }
    if (tag === 'p' || tag === 'blockquote') { push('para', el, false); return; }

    if (clsHas(el, 'stat-grid') || clsHas(el, 'card-grid') || clsHas(el, 'bento') || el.hasAttribute('data-cols')) {
      const kids = Array.from(el.children).filter((k) => k.nodeType === 1);
      if (kids.length >= 2) { gridRows(el); return; }
    }
    if (clsHas(el, 'stat') || clsHas(el, 'card') || clsHas(el, 'caption')) { push('block', el, true); return; }

    // 通用容器：递归子节点
    const kids = Array.from(el.children).filter((k) => k.nodeType === 1);
    if (!kids.length) {
      if ((el.textContent || '').trim()) push('para', el, false);
      return;
    }
    kids.forEach(visit);
  };

  Array.from(document.body.children).forEach(visit);
  return out;
}
"""


def load_calib(path):
    if not path.exists():
        return {"content_px": {"w": 657.7, "h": 1009.2}, "k": 1.0, "history": []}
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_calib(path, calib):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(calib, f, ensure_ascii=False, indent=2)


def measure_blocks(html_path, content_w_px):
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("[ERROR] 缺少 playwright；请用转换链同源环境运行（conda html-convert 或 "
              "%USERPROFILE%\\.html-convert-env\\Scripts\\python.exe）")
        sys.exit(4)
    url = Path(html_path).resolve().as_uri()
    blocks = None
    with sync_playwright() as p:
        try:
            browser = p.chromium.launch(headless=True)
        except Exception as e:
            print("[ERROR] Chromium 启动失败: %s" % e)
            sys.exit(4)
        page = browser.new_page(viewport={"width": int(round(content_w_px)), "height": 1600})
        page.goto(url, wait_until="networkidle")
        page.wait_for_timeout(300)
        blocks = page.evaluate(MEASURE_JS)
        browser.close()
    if not blocks:
        print("[ERROR] 页内未测量到任何块（HTML 是否为空/加载失败）")
        sys.exit(4)
    return blocks


def pack(blocks, H, k):
    """贪心装箱：封面/目录算前缀，正文逐块装（可拆块按行）。返回 (前缀, 正文页数, 布局明细)。"""
    prefix = 0
    body = []
    has_toc = False
    for b in blocks:
        if b["type"] == "cover":
            prefix += 1
        elif b["type"] == "tocmarker":
            has_toc = True  # 去重：目录标题段与占位段同属一页目录，只计一次
        else:
            body.append(b)
    prefix += 1 if has_toc else 0

    def fits(cur, h):
        return cur + h <= H + 0.5

    pages, cur, detail = 1, 0.0, []
    for i, b in enumerate(body):
        h = b["h"] * k
        start = pages
        # heading keep_with_next：需容纳标题+后块开头，否则先翻页
        if b.get("keepnext") and i + 1 < len(body):
            nb = body[i + 1]
            nh = nb["h"] * k
            if nb.get("unbreakable"):
                chunk = min(nh, 180.0)
            else:
                chunk = min(nh, 2 * (nb.get("line_h", 24) * k))
            if not fits(cur, h) or not fits(cur + h, chunk):
                pages += 1
                cur = 0.0
                start = pages
        if b.get("unbreakable"):
            if not fits(cur, h):
                pages += 1
                cur = 0.0
                start = pages
            cur += h
        else:
            lh = max(1.0, b.get("line_h", 24) * k)
            n = max(1, int(round(h / lh)))
            per = h / n
            for _ in range(n):
                if not fits(cur, per):
                    pages += 1
                    cur = 0.0
                cur += per
        detail.append({"type": b["type"], "desc": b["desc"], "h": round(h, 1),
                       "page": start, "unbreakable": b.get("unbreakable", False)})
    return prefix, pages, detail


def parse_target(t):
    if not t:
        return None, None
    m = re.match(r"^(\d+)\s*-\s*(\d+)$", t.strip())
    if m:
        return int(m.group(1)), int(m.group(2))
    m = re.match(r"^(\d+)\s*\+$", t.strip())
    if m:
        return int(m.group(1)), None
    m = re.match(r"^(\d+)$", t.strip())
    if m:
        return max(1, int(m.group(1)) - 2), int(m.group(1)) + 2  # 单值±2 接受（2026-11-10 页数容差拍板，与 check_word/check_pdf/convert.ps1 同口径）
    print('[ERROR] --target 格式应为 "10-12" / "10+" / "10"：%s' % t)
    sys.exit(4)


def verdict(est, lo, hi):
    if lo is None:
        return 0, ""
    if est < lo:
        ref = (lo + hi) / 2.0 if hi else float(lo)
        return 2, "缺 %.1f 页（参照目标%s）" % (ref - est, ("中值 %g" % ref))
    if hi is not None and est > hi:
        return 3, "超 %.1f 页（目标上限 %d）" % (est - hi, hi)
    return 0, ""


def supplement_hints(gap_pages, H, k):
    line_h = 27.0 * max(k, 0.3)
    lines_per_page = int(H / line_h)
    chars_per_page = int(lines_per_page * 36)
    lines = int(gap_pages * lines_per_page)
    return lines, int(lines * 36), chars_per_page


def main():
    if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
        try:
            sys.stdout.reconfigure(encoding="utf-8")
        except Exception:
            pass
    ap = argparse.ArgumentParser(description="转换前页数估页器（块高装箱法）")
    ap.add_argument("html")
    ap.add_argument("--target", help='目标页数：10-12 / 10+ / 10')
    ap.add_argument("--calib", default=str(DEFAULT_CALIB))
    ap.add_argument("--record", type=int, metavar="ACTUAL", help="回填实测总页数并拟合 k 后复验")
    ap.add_argument("--verbose", action="store_true", help="打印全部块布局明细")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    args = ap.parse_args()

    html_path = Path(args.html)
    if not html_path.exists():
        print("[ERROR] 文件不存在: %s" % html_path)
        sys.exit(4)
    calib_path = Path(args.calib)
    calib = load_calib(calib_path)
    W = float(calib["content_px"]["w"])
    H = float(calib["content_px"]["h"])
    k = float(calib.get("k", 1.0))

    blocks = measure_blocks(html_path, W)
    n_body = sum(1 for b in blocks if b["type"] not in ("cover", "tocmarker"))
    tot_h = sum(b["h"] for b in blocks if b["type"] not in ("cover", "tocmarker"))

    prefix, body_pages, detail = pack(blocks, H, k)
    est = prefix + body_pages
    if args.json:
        print(json.dumps({"est": est, "prefix": prefix, "body_pages": body_pages, "k": k,
                          "blocks": len(blocks), "body_blocks": n_body}, ensure_ascii=False))
        return

    print("[估页] 块 %d（封面 %d | 目录 %d | 正文 %d | 正文总高 %.0fpx）"
          % (len(blocks), prefix and 1 or 0,
             sum(1 for b in blocks if b["type"] == "tocmarker"), n_body, tot_h))
    print("[估页] k=%.3f → 正文装箱 %d 页（有效页高 %.0fpx）" % (k, body_pages, H))

    if args.record:
        target_body = args.record - prefix
        if target_body < 1:
            print("[ERROR] --record %d − 前缀 %d：正文页数非法" % (args.record, prefix))
            sys.exit(4)
        if body_pages == target_body:
            print("[校准] k=%.3f 已命中实测，无需拟合" % k)
        else:
            k_new = k * target_body / float(body_pages)
            _, body2, _ = pack(blocks, H, k_new)
            calib["k"] = round(k_new, 4)
            calib.setdefault("history", []).append({
                "date": __import__("datetime").date.today().isoformat(),
                "html": html_path.name,
                "est_before": est, "actual": args.record, "k_before": round(k, 4),
                "k_after": round(k_new, 4), "body_before": body_pages, "body_after": body2,
            })
            save_calib(calib_path, calib)
            print("[校准] 实测 %d 页 → k %.3f→%.3f，复验正文 %d 页 → 估算总数 %d"
                  % (args.record, k, k_new, body2, prefix + body2))
            k, body_pages, est = k_new, body2, prefix + body2

    lo, hi = parse_target(args.target)
    code, msg = verdict(est, lo, hi)
    line = "=" * 46
    print(line)
    print("预估总页数: %d（前缀 %d + 正文 %d）" % (est, prefix, body_pages))
    if args.target:
        print("目标页数: %s %s" % (args.target, ("→ " + msg) if msg else "→ 达标"))
        if code == 2:
            ref = ((lo + hi) / 2.0) if hi else float(lo)
            gap = ref - est
            ln, ch, cpp = supplement_hints(gap * 1.15, H, k)
            print("补量建议: 缺 %.1f 页 × 1.15 余量 ≈ %.1f 页等效（段落文本 ≈%d 行 / ≈%d 字，约 %d 字/页）"
                  % (gap, gap * 1.15, ln, ch, cpp))
        elif code == 3:
            print("瘦身/合并建议: 减弱段落或合并小节，重估后再转")
    else:
        print("（未传 --target，仅作哨兵参考）")
    if args.verbose:
        print("-" * 46)
        for d in detail:
            print("  P%-3d %6.0fpx %-9s %s" % (d["page"], d["h"], d["type"], d["desc"]))
    print(line)
    sys.exit(code)


if __name__ == "__main__":
    main()
