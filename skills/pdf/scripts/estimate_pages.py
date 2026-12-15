#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
estimate_pages.py — PDF 转换前分页预演（页数预演器）

用途：
    在跑正式 PDF 转换之前，用无头 Chromium 按打印态（703px 版心）实测 HTML 中每个
    顶层块的真实高度，再按转换链（html2pdf.py）同款分页策略模拟分页，秒级输出：
    预演页数、逐页填充率、推页断点（哪块被整块推到下一页导致前页留白）。
    页数不对时按提示增删内容块（禁止改小字号/间距——用户纪律），达标后再转正式 PDF。

触发条件（写入 pdf-generator-spec.md 的工作流约定）：
    仅当用户指定了页数（"约 N 页"/"8~10 页"等）时必跑；未指定页数的任务不跑，
    按内容自然长度排版，零额外开销。

用法：
    python scripts/estimate_pages.py <html文件> [--expected-pages N]
    例：python scripts/estimate_pages.py ".temp/xx报告.html" --expected-pages 9
        （--expected-pages 9 的达标区间为 9±2，即 7~11 页）

    达标口径（--direction，默认 center）：
        center —— N±2 双向：软性要求（“约/大概/差不多 N 页”）
        max    —— 只认 ≤N：硬上限（“最多/不超过 N 页”“控制在一页内”）
        min    —— 只认 ≥N：硬下限（“至少 N 页”）
        软性要求尽力命中 N，±2 只是停止返工的闸门，不是目标；硬性要求禁止用 ±2 越过边界。

输出说明：
    预演页数 / 逐页填充率 / 推页断点清单 / 与目标页数的差值及删减/补量建议（px 量级）

校准常数（由真实 PDF 回测得出，修改必须附对账证据）：
    - usable_with_header = 1020：有 .page-header（顶边距 18mm）时每页可用高度
    - usable_no_header   = 1050：无页眉（顶边距 12mm）时每页可用高度
    - 回测记录（预演页数 vs 实际页数，每次转换后对账补记）：
        2026-11-10  压缩字号版可研报告    预演 11 / 实际 10（误差 +1）
        2026-11-10  恢复字号删减版可研报告 预演 10 / 实际 10（误差 0，仅删内容不改字号路径）
      残余偏差来源：表头跨页重复粒度、heading keep-with-next 粒度、流式块拆分处的边角损耗。
      每次实际转换后对账一次，持续收敛。

依赖：playwright（与 post_gen_check.py 共用，无需额外安装）
"""
import argparse
import sys
from pathlib import Path

try:
    from playwright.sync_api import sync_playwright
except ImportError:
    print("[estimate] 缺少 playwright，无法几何预演；请先安装依赖（scripts/requirements.txt）")
    sys.exit(2)

CALIB = {
    "usable_with_header": 1020.0,
    "usable_no_header": 1050.0,
    "row_gap": 14.0,        # 卡片网格换行时的行间距近似
}

JS_MEASURE = r"""
() => {
  function mh(el){
    const cs = getComputedStyle(el);
    return Math.round((el.getBoundingClientRect().height
      + (parseFloat(cs.marginTop)||0) + (parseFloat(cs.marginBottom)||0)) * 10) / 10;
  }
  function labelOf(el){
    const cap = el.querySelector('.table-caption, h1, h2, h3, .toc-title');
    if (cap) return (cap.textContent||'').trim().slice(0, 18);
    const p = el.querySelector('p');
    if (p) return (p.textContent||'').trim().slice(0, 14);
    return el.tagName.toLowerCase() + '.' + (el.className||'').toString().split(' ')[0];
  }
  const out = { has_header: !!document.querySelector('.page-header'), blocks: [] };
  document.querySelectorAll('body > *').forEach(el => {
    const cls = el.className.toString();
    if (cls.includes('page-header')) return;
    const it = { label: labelOf(el), tag: el.tagName, cls: cls.slice(0, 36),
                 h: mh(el), kind: 'flow', kids: [], cols: 1 };
    if (cls.includes('end_page')) { it.kind = 'end'; }
    else if (cls.includes('title')) { it.kind = 'cover'; }
    else if (cls.includes('table-wrap')) {
      it.kind = 'table';
      const cap = el.querySelector('.table-caption'), th = el.querySelector('thead');
      it.cap = cap ? mh(cap) : 0;
      it.thead = th ? mh(th) : 0;
      el.querySelectorAll('tbody tr').forEach(tr => it.kids.push(mh(tr)));
    }
    else if (cls.includes('card-grid') || cls.includes('stat-grid')) {
      it.kind = 'cards';
      it.cols = parseInt(el.dataset.cols || '2');
      Array.from(el.children).forEach(c => it.kids.push(mh(c)));
    }
    else if (cls.includes('timeline')) {
      it.kind = 'lis';
      Array.from(el.children).forEach(c => it.kids.push(mh(c)));
    }
    else if (['chart-card','callout','toc','sec-head'].some(k => cls.includes(k))) { it.kind = 'avoid'; }
    else if (el.tagName === 'H1' || el.tagName === 'H2' || el.tagName === 'H3') { it.kind = 'avoid'; it.head = true; }
    out.blocks.push(it);
  });
  return out;
}
"""


def simulate(blocks, usable):
    """按转换链分页策略模拟：封面/尾页独占；avoid 整块推页；表格行级拆分+表头重复；
    卡片按行分组推页；heading 绑定下一块首单元。返回 (pages, pushes)。"""
    pages = []           # 每页已用高度
    pushes = []          # (前页序号, 块标签, 块高度) —— 整块推页断点
    cur = [0.0]

    def newpage():
        pages.append(cur[0]); cur[0] = 0.0

    def place_unit(h, label):
        if cur[0] > 0 and cur[0] + h > usable:
            pushes.append((len(pages) + 1, label, h))
            newpage()
        cur[0] += h

    def place_flow(h):
        while h > 0:
            room = usable - cur[0]
            if h <= room:
                cur[0] += h; break
            cur[0] = usable      # 本页填满
            h -= room            # 剩余进下一页
            newpage()

    cover = next((b for b in blocks if b['kind'] == 'cover'), None)
    endb = next((b for b in blocks if b['kind'] == 'end'), None)
    flow = [b for b in blocks if b['kind'] not in ('cover', 'end')]

    if cover: pages.append(cover['h'])          # 封面独占 P1

    pend = 0.0                                   # 待绑定的 heading 高度
    for b in flow:
        ph, pend = pend, 0.0
        if b['kind'] == 'avoid':
            if b.get('head'):
                pend = b['h']; continue         # heading 记入下一块
            place_unit(ph + b['h'], b['label'])
        elif b['kind'] == 'table':
            first = ph + b['cap'] + b['thead'] + (b['kids'][0] if b['kids'] else 0)
            if cur[0] > 0 and cur[0] + first > usable:
                pushes.append((len(pages) + 1, b['label'], first))
                newpage()
            cur[0] += ph + b['cap'] + b['thead']
            for trh in b['kids']:
                if cur[0] + trh > usable:
                    newpage()
                    cur[0] += b['thead']        # 跨页表头重复
                cur[0] += trh
        elif b['kind'] == 'cards':
            n = max(1, b.get('cols', 2))
            rows = [b['kids'][i:i + n] for i in range(0, len(b['kids']), n)] or [[b['h']]]
            for ridx, row in enumerate(rows):
                rh = sum(row) + (CALIB['row_gap'] if ridx > 0 else 0)
                place_unit(rh + (ph if ridx == 0 else 0), b['label'])
        elif b['kind'] == 'lis':
            for idx, lh in enumerate(b['kids'] or [b['h']]):
                place_unit(lh + (ph if idx == 0 else 0), b['label'])
        else:
            place_flow(ph + b['h'])
    if cur[0] > 0: newpage()
    if endb: pages.append(endb['h'])             # 尾页独立成页
    return pages, pushes


def main():
    ap = argparse.ArgumentParser(description="PDF 转换前分页预演")
    ap.add_argument("html", help="HTML 文件路径")
    ap.add_argument("--expected-pages", type=int, default=None, help="用户指定的目标页数（默认 ±2 达标）")
    ap.add_argument("--direction", choices=["center", "max", "min"], default="center",
                    help="达标口径：center=±2（软性“约 N 页”默认）；max=只认≤N（硬上限）；min=只认≥N（硬下限）")
    args = ap.parse_args()

    html_path = Path(args.html)
    if not html_path.exists():
        print("[estimate] 文件不存在: %s" % html_path); sys.exit(2)

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 703, "height": 1200})
        page.emulate_media(media="print")
        page.goto(html_path.resolve().as_uri())
        page.wait_for_timeout(400)
        data = page.evaluate(JS_MEASURE)
        browser.close()

    usable = CALIB["usable_with_header"] if data["has_header"] else CALIB["usable_no_header"]
    pages, pushes = simulate(data["blocks"], usable)

    print("=" * 56)
    print("[estimate] %s" % html_path.name)
    print("[estimate] 页眉: %s → 每页可用 %.0fpx | 顶层块 %d 个" % (
        "有" if data["has_header"] else "无", usable, len(data["blocks"])))
    print("[estimate] 预演页数: %d 页" % len(pages))
    for i, u in enumerate(pages, 1):
        tag = "封面" if i == 1 and data["blocks"] and data["blocks"][0]["kind"] == "cover" else ""
        tail = (1 - u / usable) * 100
        mark = " ←!" if tail > 35 and tag == "" and i not in (1, len(pages)) else ""
        print("  P%02d 填充 %5.1f%% 尾留白 %4.1f%%%s %s" % (i, u / usable * 100, tail, mark, tag))
    if pushes:
        print("[estimate] 推页断点（前页留白的来源，优先在此删/并内容）:")
        for pg, label, h in pushes:
            print("   - P%02d ← 「%s」(%dpx) 整块推到下一页" % (pg, label, round(h)))

    if args.expected_pages:
        exp = args.expected_pages
        got = len(pages)
        if args.direction == "max":
            ok, tag = (got <= exp), "≤%d（硬上限）" % exp
            action = "删减" if got > exp else "已达上限内（如需更饱满可少量补充）"
        elif args.direction == "min":
            ok, tag = (got >= exp), "≥%d（硬下限）" % exp
            action = "补充" if got < exp else "已达下限内（如需更精炼可少量删减）"
        else:
            ok, tag = (exp - 2 <= got <= exp + 2), "%d±2（软性达标）" % exp
            action = "删减" if got > exp else ("补充" if got < exp else "")
        if ok:
            print("[estimate] 结论: 达标（预演 %d 页，%s）→ 可转正式 PDF" % (got, tag))
        else:
            delta = got - exp
            px = abs(delta) * 1000
            print("[estimate] 结论: 不达标（预演 %d 页，%s，差 %+d 页）" % (got, tag, delta))
            print("[estimate] 建议: %s约 %dpx 内容（≈ %d 个中块/≈ %d 行），只动内容块不改字号间距 → 复跑达标后再转" % (action, px, px // 300, px // 25))
    print("=" * 56)


if __name__ == "__main__":
    main()
