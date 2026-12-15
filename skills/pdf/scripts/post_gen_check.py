#!/usr/bin/env python3
"""
post_gen_check.py — HTML 生成后脚本校验工具（几何测量 + 结构检查，不截图）

  十六项检查（第 1-4、8、10、12-13、15 项几何测量 + 第 5-7、9、14、16-18 项纯 bs4/正则检查；
  编号 11 已移除——原「IR 白名单契约」是 Word 转换器专属防线（它只提取白名单子元素），
  本技能 PDF 走 Chromium 整页渲染、零语义提取，不存在内容丢弃路径，故不检查。跳号保留，
  与其他文档中对第 12/13/14/16/17 项的既有引用保持一致）：

  1. 短内容列拆行：① th 渲染行数 >1 → 表头被拆成多行（如"序号"竖排）；② 短内容列（所有非空单元格 ≤6 字符）td 渲染行数 >1 → 单元格内容折行（如"已上线"被拆成"已上/线"，2026-10-21 事故）
  2. nowrap 标签被裁剪：.tag 右边界超出 .table-wrap 容器 → 文字被 overflow 截断
  3. 柱形图标签侵入上方文字：绝对定位 .bar-val 顶部越过上方文字底部 → 标签侵入
  4. SVG 渲染完整性：svg 渲染尺寸≈0 或图形子元素 getBBox 全零 → 数学校验通过但浏览器未渲染
  8. 卡片网格溢出：.card-grid/.compare-grid/.stat-grid/[data-cols] 容器内直接子卡片
     右缘超出容器右缘，或同一行卡片数 > data-cols → 卡片被挤成窄条或溢出页面
     （2026-10-21 事故：6 张卡放同一 data-cols=3 网格、骨架 flex 无换行，全挤单行）。
     几何检查按 y 坐标分行判定；结构预检（bs4，WARN）仅提示缺失 data-cols
  5. 语义结构完整性（纯 bs4，零依赖）：pre.code 无 <code> 子标签 → FAIL；
      timeline li 无 <p> → FAIL。2026-09-29 事故固化。标准写法见 pdf-generator-spec.md 规则 20：
      代码块必须 pre.code>code 嵌套，时间线 li 描述必须用 p 包裹，保证块级排版
      层级正确。
  6. 复用类污染与伪插画（纯 bs4+正则，零依赖）：
      S3: title+end_page 组合复用且基础 .title 含 display:flex 或非空 ::after/::before
          文字装饰 → FAIL（2026-10-21 事故：封面样式写进基础 .title，尾页继承后
          横排拥挤 + 装饰大字叠印）；无 end_page 复用但基础类被污染 → WARN
          （2026-10-22 收紧：flex 判定仅限“直接作用于 .title 本体”的选择器，
            .title .title-meta 这类 flex 长在后代注册类上的规则不再误报；
            同日修 textLineCount：胶囊双 rect 误拆两行，见下方第 1b 项）
     S4: CSS 中 conic-gradient 出现双百分比分段（X% Y%）→ WARN（插画携带业务
         数据的伪图表，数据更新即静默失真）
  7. 类名契约（纯 bs4，零依赖，WARN 级，2026-10-21 事故固化）：
      内容元素的 class 不在注册表（references/class-registry.md 同步维护）且无
      data-* 契约属性、非附加类/装饰/布局壳 → WARN；封面(.title)/尾页(.end_page)
      类区域容器内的自定义类可能跑位（区域容器要求显式注册类或标准标签，
      否则骨架级联样式预期之外，排版不可控）；图表区域附近的图例/标签类
      文本建议用注册类（legend-list/legend-item 等）或 p/li 标准标签承载，
      保证打印态排版稳定；其余容器按普通块渲染（内容不丢）。
      事故：封面 .badges 沉底、章节眉题 .sec-tag 与标题割裂。
      WARN 不拦截交付，逐项确认（改注册名或明确接受预期）后再交付。
17. 装饰类样式完整性（纯 bs4+正则，WARN 级，2026-11-06 图标空白事故固化）：
      HTML 正文中出现的 icon-/art-/deco-/ic2- 前缀装饰类，必须在 <style> 里有对应
      选择器（含 ::before/::after、复合选择器）。缺失 → WARN（纯装饰缺失不阻断，
      但必须暴露）。事故：class="icon-star"/"icon-success" 用了但 <style> 无对应规则
      → 图标空白；而第 7 项对前缀类默认"开放豁免"、不反查样式是否存在，故漏报。
18. 线性列表误用卡片（纯 bs4，WARN 级，2026-11-11 固化）：
      不在 .card-grid/.compare-grid/.stat-grid 内的独立 .card ≥ 4 个 → WARN。
      .card 默认 break-inside:avoid（并排网格需要完整呈现），拿它承载新闻条目、
      条款、FAQ、操作步骤等单列线性内容时，一条约 250px 的卡片在页底差几像素
      就整块推到下页，前页留白 25%~90%（2026-11-11 行业周报第 2 页 33%、
      第 5 页 21%、第 7 页 91%）。线性内容应改用 .entry + .entry-head
      （转换器注入 break-inside:auto，仅头部不可拆，页尾只留零头）。
      已出现 .entry/.entry-list 的文档不提示；1~3 个整宽大卡属正常版式，不提示。
9. 封面/尾页装饰定位审计（纯 bs4+正则，零依赖，2026-10-27 事故修复固化）：
      封面/尾页容器通用 `> * { position: relative; z-index:1 }` 特异性(0,2,0)
      高于装饰元素 `.orb/.hero-year { position:absolute }`(0,1,0)，会把绝对定位
      装饰压成 relative 占位 → 撑高、正文下移、装饰重叠遮挡。修复：模板统一
      改为 `> *:not([data-decor="true"])`。本项拦截两个回归：裸 `> *` 提权规则
      （S1 → FAIL）；封面/尾页内声明 absolute 的装饰类元素漏 data-decor（S2 → FAIL）。
  10. 封面/尾页伪元素装饰文字越界检测（几何，2026-10-27 封面 2026 大字被裁事故固化）：
      封面/尾页容器的 ::before/::after 装饰文字（大年份、数据水印等，content 非空）
      绝对定位时，用探针元素复制其样式测量实际矩形，若任一方向超出容器边界
      （典型事故：bottom:-38px + overflow:hidden → 大字底部被裁 38px 显示不全），
      报 FAIL。探针法只测 ::before/::after 的 content 文字，不测背景纹理类（content:''）。
  12. 插画配文与图形主体相交（几何，2026-10-28 年度回顾配文压图事故固化）：
      .art-* 插画容器内，带文字的配文子节点与图形主体（无文字且宽高均 ≥30px 的
      构件，如台阶/人物/火箭；≤30px 的星点圆点属小装饰不算，面积 ≥容器 90% 的
      满幅背景层不算）矩形交叠宽高均 ≥8px（防角部擦边误报）→ FAIL。配文必须落
      净空区；不透明底衬只作可读性兜底，不能盖在主体上。事故：配文默认写左下角，
      而插画主体常规站位正是左下（深金字压深蓝剪影不可读），交付后才暴露。
  13. hero/尾页内容居中偏差与深底反色（几何，2026-10-28 尾页事故固化）：
      适用 .end_page 与「居中意图」hero（computed text-align === center，左对齐
      变体 title-angle 不查居中）。①居中偏差：文字子块中心与容器中心水平差
      >10px → FAIL（事故：纵向 flex 内 p 带 max-width:640px 贴左 82px，骨架
      .slide.hero 的 align-items:center 被无声丢弃）；②深底深字/浅底浅字：
      容器背景全部色档亮度 <0.35 判深底，其上文字亮度 <0.2 → FAIL（事故：
      .slide 全局深字规则落到尾页深蓝渐变上几乎不可读）；对称查浅底（>0.65）
      浅字（>0.8）。hero 内局部反色底（白卡深字）豁免。
  14. 整表 avoid 误用（纯 bs4+正则，FAIL 级；2026-10-28 扫地机评测 53.3% 留白 + 2026-11-10 验收报告 47% 留白两次事故固化）：
      数据行 > SMALL_TABLE_MAX_ROWS（当前 5）的表，被整表
      break-inside: avoid 命中（三种载体任一：CSS 规则块——含 @media print
      与普通段、page-break-inside 旧写法、table 内联 style）→ FAIL。设计口径：
      表格默认可拆顺延跨页（行级 avoid + 表头重复由转换器加），只有 ≤5 行且
      实测高 <300px 的小表才允许整块 avoid。旧版只拦 ≥15 行，导致 6~14 行、
      325~450px 的中等表成了监管真空，整表推到下页后前页留白 39%~47%。
      合法不报：小表（≤5 行）整表 avoid、tr 行级 avoid 永远合法；
      超过 300px 的小表由转换端实测兜底自动解禁（见 html2pdf 高表 pass）。

  15. 封面数据栏折行/压窄/溢出（几何，2026-11-02 固化）：
      .title-meta 三栏以上时，数据栏宽度 < 封面宽度 70% → WARN（父级 column flex
      下按内容收缩，三栏被压窄）；.value 渲染行数 >1 → FAIL（数值折行）；
      .meta-item 内容溢出列宽 >2px → FAIL。事故：封面日期折两行、
      "2,864 万元"被拆成"2,864 万/元"，此前只能靠看图发现。

第 1-4、8、10、12-13、15 项依赖 Playwright（headless Chromium 几何测量）；未安装 Playwright 时
自动 SKIP 几何检查（打 [SKIP] 提示继续），不退出。
第 5-7、9、14、16-18 项与第 8 项结构预检始终运行（仅需 bs4），未安装 bs4 时 SKIP 并提示。

用法:
  python post_gen_check.py <html文件> [--json]

输出:
  默认：人类可读 PASS/FAIL/SKIP/WARN 报告；--json：结构化 JSON 报告
退出码: 0 = 全部通过（含 SKIP/WARN 项）；1 = 存在 FAIL 项
只读检查，不修改 HTML。
"""

import asyncio
import json
import os
import re
import sys

# Windows 下 stdout/stderr 默认可能非 UTF-8（如 GBK），强制设为 UTF-8 避免中文输出乱码
if hasattr(sys.stdout, 'reconfigure'):
    sys.stdout.reconfigure(encoding='utf-8')
if hasattr(sys.stderr, 'reconfigure'):
    sys.stderr.reconfigure(encoding='utf-8')

# 可选依赖：Playwright（几何检查 1-4 项）
_HAS_PLAYWRIGHT = False
try:
    from playwright.async_api import async_playwright
    _HAS_PLAYWRIGHT = True
except ImportError:
    pass

# 可选依赖：bs4（结构检查第 5 项）
_HAS_BS4 = False
try:
    from bs4 import BeautifulSoup, Tag, NavigableString
    _HAS_BS4 = True
except ImportError:
    pass


# ===== 第 5 项：语义结构完整性检查（纯 bs4，零依赖） =====

def check_semantic_structure(html_path):
    """检查 HTML 语义结构是否符合标准写法。

    检查项：
      S1: <pre class="code"> 内必须嵌套 <code> 标签——语义结构标准写法的组成
          部分，嵌套保证代码块内容的标签语义完整（标准写法：pre.code>code）。
      S2: <ol class="timeline"> 的 <li> 内描述必须用 <p> 包裹——时间线节点
          的描述是块级段落，裸文本会导致排版层级混乱（标准写法：li>strong+p）。

    返回: {"pre_without_code": [...], "timeline_li_without_p": [...]}
    每项为问题定位文本（首句 20 字）。
    """
    issues = {"pre_without_code": [], "timeline_li_without_p": []}

    if not _HAS_BS4:
        return issues  # bs4 不可用时由调用方打 SKIP

    with open(html_path, "r", encoding="utf-8-sig") as f:
        soup = BeautifulSoup(f.read(), "lxml")

    # S1: pre.code 内无 <code> 子标签
    for pre in soup.find_all("pre", class_="code"):
        if not pre.find("code"):
            text = pre.get_text(strip=True)[:20]
            issues["pre_without_code"].append(text)

    # S2: timeline li 内无 <p>
    for tl in soup.find_all("ol", class_="timeline"):
        for li in tl.find_all("li", recursive=False):
            if not li.find("p"):
                text = li.get_text(strip=True)[:20]
                issues["timeline_li_without_p"].append(text)

    return issues


# ===== 第 16 项：heading 内嵌胶囊标签检测（纯 bs4，FAIL 级；2026-11-04 固化） =====

_PILL_TOKEN_RE = re.compile(r"(?:^|[-_])(tag|badge|pill)(?:$|[-_])", re.I)


def _is_pill_class(class_list):
    """判定 class 列表是否含胶囊类 token（tag/badge/pill 及其复合类）"""
    for c in class_list or []:
        if _PILL_TOKEN_RE.search(c or ""):
            return True
    return False


def check_heading_inline_tags(html_path):
    """检测 heading/h1-h6 内嵌"胶囊类"行内标签（tag/badge/pill）。

    背景（2026-11-04 星云平台卡片标题粘连事故）：`<h3>标题<span class="card-tag">…</span></h3>`
    标题与胶囊在文字流中直接拼接、无分隔间隙，视觉上“标题后半段冒出一段胶囊”，
    元信息层次丢失（如"星云工业互联网平台数字科技板块 · 投入 1.6 亿元"粘连）。
    生成端规则已禁止该写法（pdf-generator-spec.md 规则 29），本检查在生成期 FAIL 拦截。

    判定：
      - heading 内 class 含 tag/badge/pill 的 span/em/i/small/a → FAIL（胶囊标签）；
      - heading 内其他行内元素（如中英对照 <span class="en">）→ WARN（提示确认）；
      - <strong>/<b> 不报（标题本身已加粗，属合理强调）。
    返回: {"pill_tags": [...], "other_inline": [...]}，每项为问题定位文本。
    """
    issues = {"pill_tags": [], "other_inline": []}
    if not _HAS_BS4:
        return issues
    with open(html_path, "r", encoding="utf-8-sig") as f:
        soup = BeautifulSoup(f.read(), "lxml")
    for h in soup.find_all(["h1", "h2", "h3", "h4", "h5", "h6"]):
        label = h.get_text(strip=True)[:24]
        for el in h.find_all(["span", "em", "i", "small", "a"]):
            cls = el.get("class") or []
            if _is_pill_class(cls):
                issues["pill_tags"].append(f"{label} [{el.name}.{'.'.join(cls)}]")
            else:
                issues["other_inline"].append(f"{label} [{el.name}]")
    return issues


# ===== 第 6 项：复用类污染与伪插画检测（纯 bs4+正则，零依赖） =====

def _flex_targets_title_base(sel: str) -> bool:
    """判定选择器里的 flex 是否直接作用于 .title 本体（2026-10-22 收紧）。

    仅当 .title 是 flex 作用对象（选择器最后一个复合项本身含 .title）才判污染。
    排除两类旧误报：
      ① .title-split 等变体类（.title 后紧跟 '-'）；
      ② .title .title-meta 这类 flex 长在后代注册类上的规则——尾页（end_page）
        内并不存在 .title-meta 元素，该规则不会因 end_page 复用 .title 而被继承；
        即便将来尾页里出现 .title-meta，独立 `.title-meta` 选择器同样命中，
        后代写法与独立写法的污染面完全相同，报后代写法只是误报。
    """
    for part in sel.split(","):
        part = part.strip()
        if not part:
            continue
        tokens = part.split()
        if not tokens:
            continue
        compound = tokens[-1].strip()          # flex 作用于最后一个复合项
        base = re.sub(r"::?[a-zA-Z][\w-]*(\([^)]*\))?", "", compound).strip()
        for tm in re.finditer(r"\.title", base):
            nxt = base[tm.end():tm.end() + 1]
            if nxt == "-":
                continue                        # .title-xxx 变体类，跳过
            return True                         # flex 直接作用于 .title 本体
    return False


def check_style_isolation(html_path):
    """检测基础复用类被专属样式污染、插画携带业务数据。

    检查项（2026-10-21 事故固化，对应 pdf-generator-spec.md 规则 23 与
    aesthetics-guide.md §2.4 铁律 4）：
      S3: 存在 title+end_page 组合复用（尾页）时，基础 .title 规则含
          display:flex 或非空 ::after/::before 文字装饰 → FAIL；
          无 end_page 复用但基础 .title 仍被污染 → WARN（提前暴露风险）。
      S4: CSS 中 conic-gradient 参数含双百分比分段（如 "0 38%"）→ WARN
          （插画携带业务数据的伪图表，应改纯抽象意象或走 SVG 图表链路）。

    返回: {"reuse_class_pollution": [...], "pollution_reused": bool,
           "decor_with_data": [...]}
    """
    issues = {"reuse_class_pollution": [], "pollution_reused": False,
              "decor_with_data": []}

    if not _HAS_BS4:
        return issues  # bs4 不可用时由调用方打 SKIP

    with open(html_path, "r", encoding="utf-8-sig") as f:
        html = f.read()
    soup = BeautifulSoup(html, "lxml")

    # S3a: 是否存在 title + end_page 组合复用
    for sec in soup.find_all(class_="end_page"):
        if "title" in (sec.get("class") or []):
            issues["pollution_reused"] = True
            break

    # 提取全部 <style> 文本（含 head 与 body 内的）
    style_text = "\n".join(t.get_text() for t in soup.find_all("style"))

    problems = []

    # S3b: 基础 .title 规则含 display:flex（排除 .title-xxx 变体）
    # 扫描所有扁平规则块（[^{}]+\{[^{}]+\}，可覆盖 @media 嵌套内层）
    for m in re.finditer(r"([^{}]+)\{([^{}]+\})", style_text):
        sel, body = m.group(1), m.group(2)
        sel = re.sub(r"/\*.*?\*/", "", sel, flags=re.S).strip()  # 去掉块前 CSS 注释
        if not re.search(r"display\s*:\s*(?:inline-)?flex", body):
            continue
        # sel 中 flex 直接作用于 .title 本体才报（2026-10-22 收紧，详见
        # _flex_targets_title_base docstring；此前 7 个骨架中仅 mode-status.html
        # 存在后代写法，骨架已同步改为独立 .title-meta）
        if _flex_targets_title_base(sel):
            problems.append(
                f"基础 .title 含 display:flex（选择器 {sel.strip()[:48]}）—— "
                f"尾页 .title.end_page 会继承该布局导致横排拥挤；"
                f"封面横向布局应挂变体类（.title-split 等）")

    # S3c: 基础 .title::after / .title::before 携带非空文字装饰
    # （正则保证 .title 后紧跟 ::，排除 .title-split::after 变体）
    for m in re.finditer(r"\.title(::after|::before)\s*\{([^}]*)\}", style_text):
        pseudo, body = m.group(1), m.group(2)
        cm = re.search(r"content\s*:\s*([^;]+)", body)
        if not cm:
            continue
        val = cm.group(1).strip().strip("'\"")
        if val and val.lower() != "none":
            problems.append(
                f"基础 .title{pseudo} 携带非空装饰文字 content（{val[:24]}）—— "
                f"尾页 .title.end_page 会被叠印该装饰；装饰大字应挂变体类伪元素")

    issues["reuse_class_pollution"] = problems

    # S4: conic-gradient 双百分比分段（X% Y%）→ 伪插画
    for m in re.finditer(r"conic-gradient\s*\(([^()]*)\)", style_text, re.IGNORECASE):
        args = m.group(1)
        if re.search(r"\d+(?:\.\d+)?%\s*[, ]?\s*\d+(?:\.\d+)?%", args) or \
           re.search(r"\d+(?:\.\d+)?%\s+\d+(?:\.\d+)?%", args):
            issues["decor_with_data"].append(
                f"conic-gradient 参数含数据比例分段（{args.strip()[:60]}）—— "
                f"插画不得携带业务数据，应改纯抽象形状或走 SVG 图表链路")

    return issues


# ===== 第 9 项：封面/尾页装饰定位审计（纯 bs4+正则，零依赖） =====

def check_cover_decor(html_path):
    """检测封面/尾页 DOM 装饰节点的定位契约（2026-10-27 修复闭环固化）。

    事故根因：封面/尾页容器通用层级规则 `.X > * { position: relative; z-index: 1 }`
    特异性(0,2,0)高于装饰元素 `.orb/.hero-year { position: absolute }`(0,1,0)，
    把绝对定位装饰元素压成 relative 进入文档流，导致占位撑高、正文下移、装饰与
    正文重叠遮挡。修复：模板统一改为 `X > *:not([data-decor="true"])`，让带
    data-decor 的装饰回到绝对层背景。

    S1 裸提权规则：容器通用 `> *` 规则（.title/.slide.hero/.hero/.end_page 直接
        子代）含 position:relative 且未用 :not([data-decor...) 排除装饰，同时页面
        存在装饰（data-decor 元素 或 容器内 absolute 装饰类元素）→ FAIL。
    S2 装饰漏标：封面/尾页容器内元素命中 CSS 声明 position:absolute 的类，但未带
         data-decor="true" → FAIL（漏标致装饰定位契约失效，且无法被模板
        :not([data-decor) 排除、仍可能被裸规则提权占位）。

    返回: {"bare_lift_rules": [...], "decor_without_decor": []}
    """
    issues = {"bare_lift_rules": [], "decor_without_decor": []}
    if not _HAS_BS4:
        return issues

    with open(html_path, "r", encoding="utf-8-sig") as f:
        html = f.read()
    soup = BeautifulSoup(html, "lxml")
    style_text = "\n".join(t.get_text() for t in soup.find_all("style"))

    bare_sel_re = re.compile(r"(?:\.title|\.slide\.hero|\.hero|\.end_page)\s*>\s*\*")

    # S1: 裸提权规则（容器直接子代、含 position:relative、未排除 data-decor）
    bare_rules = []
    for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", style_text):
        sel, body = m.group(1), m.group(2)
        sel_clean = re.sub(r"/\*.*?\*/ ", "", sel, flags=re.S).strip()
        if not bare_sel_re.search(sel_clean):
            continue
        if not re.search(r"position\s*:\s*relative", body):
            continue
        if ":not([data-decor" in sel_clean:
            continue  # 已排除装饰节点（修复后的正确写法）
        bare_rules.append(sel_clean[:56])

    # 收集 CSS 中声明 position:absolute 的类名（跳过伪元素选择器）
    abs_classes = set()
    for m in re.finditer(
        r"\.([A-Za-z][\w-]*)\s*\{[^}]*position\s*:\s*(?:absolute)[^}]*\}", style_text):
        abs_classes.add(m.group(1))

    # 封面/尾页容器
    cover_sections = []
    for sec in soup.find_all(True):
        cls = set(sec.get("class") or [])
        if not cls:
            continue
        if ("title" in cls) or ("end_page" in cls) or ("hero" in cls and "slide" in cls):
            cover_sections.append(sec)

    # S2: 容器内命中 absolute 装饰类的元素 → 是否漏 data-decor
    has_abs_decor = False
    for sec in cover_sections:
        for el in sec.find_all(True):
            el_cls = set(el.get("class") or [])
            if not el_cls:
                continue
            if not (el_cls & abs_classes):
                continue
            has_abs_decor = True
            if not el.has_attr("data-decor"):
                issues["decor_without_decor"].append(
                    f"封面/尾页内「{'.'.join(sorted(el_cls))}」声明 absolute 定位但未带 "
                    f"data-decor=\"true\"——装饰漏标：定位契约失效，且无法被模板 "
                    f":not([data-decor) 排除，可能被容器裸 > * 规则提权占位重叠")

    has_decor_any = bool(
        soup.find(attrs={"data-decor": re.compile("true", re.I)}))

    # S1: 存在裸提权规则 且 存在装饰 → FAIL
    if bare_rules and (has_abs_decor or has_decor_any):
        for s in bare_rules:
            issues["bare_lift_rules"].append(
                f"容器通用层级「{s}」含 position:relative 且未排除装饰——会覆盖绝对定位装饰"
                f"（光斑/年份）致占位重叠；应改为 `:not([data-decor=\"true\"])`（与技能模板一致）")

    return issues


# ===== 第 7 项：类名契约检查（纯 bs4，零依赖，WARN 级） =====

# 注册类名总表（与 references/class-registry.md 同步维护：
# 转换器每新增一个识别类名，两处同步登记）
_REGISTRY_CLASSES = {
    # 12 种块级语义类 + 2 种辅助类
    "title", "heading", "paragraph", "list", "table", "card", "stat",
    "timeline", "callout", "image", "code", "end_page",
    "cite", "source-list", "src-id", "source-link",
    # 封面/尾页/图表/时间线专用（注册类名，排版与校验的统一钩子，作用见
    # references/class-registry.md）
    "eyebrow", "badge-row", "status-pill", "title-meta", "meta-item",
    "value", "hero-year", "hero-img", "confidential-watermark",
    "cta-btn", "sec-tag", "chart-card", "chart-row", "bar", "bar-val",
    "chart-labels", "stat-inline", "item", "val", "v", "l", "cycle",
    "tl-time", "tl-tag", "time", "date", "tl-year",
    "collapse-arrow", "collapse-trigger", "collapse-content",
    # 图表卡/漏斗组件（与 class-registry.md 表 1 同步维护；
    # trend-card 等为历史注册名，保留以兼容存量 HTML）
    "trend-card", "sparkline-card", "bar-chart-card", "bar-chart-container",
    "funnel-wrap", "funnel-stage", "funnel-connector", "mini-chart",
    # 骨架自带视觉类（mode-status / mode-explainer / mode-compare，2026-10-27；
    # 骨架自身不应被自家检查器报 WARN）
    "task-list", "deep-dive", "compare-card", "compare-grid",
    # 装饰类（decoration-pack）
    "title-split", "title-angle", "title-media", "ts-text", "ts-deco",
    "tm-text", "bento", "badge", "tag", "textured", "grain",
    "steps", "rail", "sign-area", "divider", "table-wrap", "table-caption", "sub",
    # 骨架类（各 mode 骨架自带）
    "slide", "hero", "num", "label", "accent-line", "mode-deck", "mode-doc",
    "mode-compare", "mode-status", "mode-explainer", "mode-dashboard",
    # 页眉页脚（html2pdf.py 页眉页脚提取通道）；tab/collapse 为历史注册名，
    # 保留以兼容用户自带的含交互组件 HTML（转换链自动静态化，内容不丢）
    "page-header", "page-footer", "tab", "collapse", "faq",
    # 线性条目（2026-11-11 固化）：新闻条目/条款/FAQ/操作步骤的默认可拆结构，
    # 与 .card（默认 avoid，供并排网格）区分，见 pdf-generator-spec.md「线性条目结构」节
    "entry", "entry-list", "entry-head",
}
# 开放命名空间前缀（带前缀即合法，自创不逐个登记）；ic2- 为 icons-pack v4 前缀
_REGISTRY_PREFIXES = ("icon-", "art-", "deco-", "ic2-")
# data-* 契约属性（带任一即视为结构契约由属性承载，容器类名自由）
_DATA_ATTRS = ("data-cols", "data-layout", "data-colspan", "data-decor",
               "data-float", "data-caption", "data-variant", "data-level",
               "data-lang")
# 块级结构标签（布局壳豁免时认可的标准块；裸 span 等行内标签不算，
# 行内裸 span 集合恰恰是徽章带等"内容组"的组成单元，不算布局壳子元素）
_BLOCK_TAGS = {"p", "h1", "h2", "h3", "h4", "h5", "h6", "ul", "ol",
               "table", "figure", "blockquote", "section", "article", "pre"}
# 标准内容标签豁免：结构由标签本身承载，类名只是视觉钩子
# （结构由标签本身承载：p/td/li/span 各自按标准排版通道渲染，不依赖类名）
_TAG_EXEMPT = {"p", "h1", "h2", "h3", "h4", "h5", "h6", "td", "th", "li",
               "strong", "em", "b", "i", "a", "figcaption", "caption", "span"}
# 祖先内容块豁免：处于这些注册语义块内部的 div 并入所在块渲染属预期
# （内容不丢、位置在块内正确）。title/end_page/slide/hero 是区域容器不提供豁免——
# 封面/尾页内部结构必须显式注册或用标准标签，否则报（badges 事故即此类）
_ANCESTOR_EXEMPT = {"card", "callout", "stat", "timeline", "item",
                    "chart-row", "bar", "chart-labels", "stat-inline",
                    "list", "table", "code", "entry"}
_ZONE_CLASSES = {"title", "end_page", "slide", "hero"}


def _cls_registered(cls_name):
    if cls_name in _REGISTRY_CLASSES:
        return True
    return cls_name.startswith(_REGISTRY_PREFIXES)


def check_class_registry(html_path):
    """第 7 项：类名契约检查（WARN 级，2026-10-21 事故固化）。

    判定链（逐级豁免，剩下才 WARN）：
      ① 标准内容标签（p/td/li/span 等）→ 结构由标签承载，类名纯视觉，PASS
      ② 任一 class 在注册表（含开放前缀）→ 附加类/注册类规则，PASS
      ③ 带 data-* 契约属性（data-cols/data-decor 等）→ 契约由属性承载，PASS
      ④ 纯装饰（子树无文本无图无表）→ 仅作视觉装饰，PASS
      ⑤ 祖先内容块（card/callout/stat 等）内部 → 并入所在块渲染属预期，PASS；
         碰到 title/end_page 等区域容器即停（区域不提供豁免）
      ⑥ 布局壳（无直接文本且所有子元素均为注册类或标准块级标签）→ PASS
      ⑦ 剩下 = 仅自定义类名承载内容 → WARN，按区域分级提示：
         封面(.title)/尾页(.end_page) 内 → 排版不可控可能跑位；正文区 → 按普通块渲染

    WARN 不拦截交付（软性约束），逐项确认（改注册名或明确接受预期）后交付。
    返回: {"cover_zone": [...], "body_zone": [...], "custom_skin_only": int}
    """
    issues = {"cover_zone": [], "body_zone": [], "custom_skin_only": 0}

    if not _HAS_BS4:
        return issues  # bs4 不可用时由调用方打 SKIP

    with open(html_path, "r", encoding="utf-8-sig") as f:
        soup = BeautifulSoup(f.read(), "lxml")

    body = soup.body
    if body is None:
        return issues

    for el in body.find_all(True):
        classes = el.get("class") or []
        if not classes:
            continue
        # ① 标准内容标签豁免：结构由标签承载，类名纯视觉钩子（p.subtitle/td.em/span.cycle 等）
        if el.name in _TAG_EXEMPT:
            continue
        # ② 注册类（任一命中即 PASS，覆盖"注册类+自定义附加类"的皮肤写法）
        if any(_cls_registered(c) for c in classes):
            continue
        # ③ data-* 契约属性豁免（布局容器类名自由）
        if any(el.has_attr(a) for a in _DATA_ATTRS):
            continue
        # ④ 纯装饰豁免：子树无文本、无图/表
        if not el.get_text(strip=True) and not el.find(["img", "svg", "table", "canvas"]):
            continue
        # ④b 祖先内容块豁免：处于注册语义块内部（card/callout/stat 等）的 div
        # 并入所在块渲染属预期；碰到 title/end_page 等区域容器即停（区域不提供豁免）
        _p = el.parent
        _exempt = False
        while _p is not None and getattr(_p, "name", None) not in (None, "[document]"):
            _pcls = set(_p.get("class") or [])
            if _pcls & _ANCESTOR_EXEMPT:
                _exempt = True
                break
            if _pcls & _ZONE_CLASSES:
                break
            if _p.name == "body":
                break
            _p = _p.parent
        if _exempt:
            issues["custom_skin_only"] += 1
            continue
        # ⑤ 布局壳豁免：无直接文本且子元素全部为注册类或标准块级标签
        has_direct_text = any(
            isinstance(n, NavigableString) and n.strip() for n in el.children)
        if not has_direct_text:
            kid_tags = [c for c in el.children if isinstance(c, Tag)]
            if kid_tags and all(
                (any(_cls_registered(cc) for cc in (c.get("class") or [])) or c.name in _BLOCK_TAGS)
                for c in kid_tags):
                issues["custom_skin_only"] += 1
                continue
        # ⑥ 剩下 = 仅自定义类名承载内容 → 按区域分级 WARN
        in_cover = (el.find_parent(class_="title") is not None or
                    el.find_parent(class_="end_page") is not None)
        _desc = f"<{el.name} class=\"{' '.join(classes)[:36]}\"> {el.get_text(strip=True)[:20]}"
        if in_cover:
            issues["cover_zone"].append(_desc)
        else:
            issues["body_zone"].append(_desc)

    return issues


# ===== 第 17 项：装饰类样式完整性检查（bs4 + 正则，WARN 级；2026-11-06 图标空白事故固化） =====
# 背景：第 7 项把 icon-/art-/deco-/ic2- 视为"开放前缀"默认豁免，不反查样式是否存在。
# 事故：HTML 用了 class="icon-star"/"icon-success" 但 <style> 缺对应规则 → 图标空白，
#       第 7 项却报 PASS。本项补齐：正文用到的装饰前缀类，必须在 <style> 里能找
#       到对应选择器（含 ::before/::after、复合选择器），否则 WARN（纯装饰缺失不阻断，
#       但必须暴露，防生成器带着空白图标交付）。

def check_decor_css_defined(html_path):
    """第 17 项：装饰类必须有对应 <style> 规则（WARN 级）。
    返回 {"missing": [未定义样式的装饰类名]}。"""
    issues = {"missing": []}
    try:
        with open(html_path, "r", encoding="utf-8") as f:
            soup = BeautifulSoup(f.read(), "html.parser")
    except Exception as e:
        issues["missing"].append(f"解析失败: {e}")
        return issues
    if soup is None:
        return issues

    # 1) 收集正文里使用的装饰前缀类
    used = set()
    for el in soup.find_all(True):
        for c in (el.get("class") or []):
            if c.startswith(_REGISTRY_PREFIXES):
                used.add(c)

    # 2) 收集 <style> 中已定义的选择器类名（含 ::before/::after、复合选择器）
    defined = set()
    for st in soup.find_all("style"):
        text = st.get_text()
        for m in re.finditer(r"([^{}]+)\{[^{}]*\}", text):
            for cm in re.finditer(r"\.([A-Za-z][\w-]*)", m.group(1)):
                defined.add(cm.group(1))

    # 3) 差集 = 用了但没定义 → 装饰空白
    for c in sorted(used - defined):
        issues["missing"].append(c)
    return issues


# ===== （编号 11 已移除：原 IR 白名单契约是 Word 转换器专属防线；本技能 PDF 走 =====
# ===== Chromium 整页渲染，不存在内容丢弃路径。详见文件头注释） =====


# ===== 第 14 项：整表 avoid 误用（bs4+正则，FAIL 级；小表阈值 = SMALL_TABLE_MAX_ROWS） =====

# 2026-10-28 扫地机评测第 2 页 53.3% 留白 + 2026-11-10 验收报告第 2/7 页 47%/39%
# 留白两次事故固化（生成期拦截）。
# 设计口径（2026-11-10 与用户确认）：表格默认可拆顺延跨页，生成端不写任何
# break-inside；只有“数据行 ≤5 且实测高 <300px”的小表、或用户明确要求“表格不跨页”
# 时才允许整表 avoid。旧版只拦 ≥15 行，6~14 行的中等表（325~450px）落在三处
# 阈值的夹缝里：生成规范让写 avoid、校验不报、转换兜底（460px）又够不着。

# 小表阈值（单一事实源；高度部分由转换端 703px 视口实测兜底，此处只做行数断言）
SMALL_TABLE_MAX_ROWS = 5

_BREAK_AVOID_RE = re.compile(r'(?:^|[\s;}])(?:page-)?break-inside\s*:\s*avoid\b', re.I)


def check_long_table_break(html_path):
    """第 14 项：数据行 > SMALL_TABLE_MAX_ROWS 的表不得被整表 break-inside: avoid。

    检测三种载体（Chromium 全认）：CSS 规则中作用于表的 avoid 选择器（@media print
    与普通段同扫——非 print 段的 avoid 同样作用于打印态）、page-break-inside 旧写
    法、table 元素内联 style。合法不报：小表（≤5 行）整表 avoid 属例外条款允许
    的用法；tr 行级 avoid 永远合法。选择器匹配用 soupsieve（随 bs4 自带），解析
    异常跳过该条（宁漏不误伤，check_pdf 留白检测兜底）。

    高度维度（≤5 行但 ≥300px）不在本项判，由 html2pdf 高表 pass 按 703px 视口
    实测后自动解禁，避免本项在无 Playwright 环境下产生假 FAIL。
    返回 {"violations": [...], "long_tables": int, "skipped_reason": None|str}
    """
    issues = {"violations": [], "long_tables": 0, "skipped_reason": None}
    if not _HAS_BS4:
        issues["skipped_reason"] = "bs4 未安装"
        return issues

    with open(html_path, "r", encoding="utf-8-sig") as f:
        soup = BeautifulSoup(f.read(), "lxml")

    # ① 收集 CSS 规则中的 avoid 选择器（朴素逐条匹配：嵌套 @media 外壳天然展开）
    avoid_selectors = []
    for style in soup.find_all("style"):
        text = style.string or style.get_text()
        if not text or "break" not in text:
            continue
        for sel, decls in re.findall(r"([^{}]+)\{([^{}]*)\}", text):
            if _BREAK_AVOID_RE.search(decls):
                sel = sel.strip()
                if sel and not sel.startswith("@"):
                    avoid_selectors.append(sel)
    # ② 内联 avoid 表
    inline_ids = {id(t) for t in soup.find_all("table")
                  if _BREAK_AVOID_RE.search(t.get("style") or "")}
    # ③ selector 命中缓存（解析失败记 None 跳过，宁漏不误伤）
    _cache = {}

    def _matched_ids(sel):
        if sel not in _cache:
            try:
                _cache[sel] = {id(el) for el in soup.select(sel)}
            except Exception:
                _cache[sel] = None
        return _cache[sel]

    for t in soup.find_all("table"):
        tbody = t.find("tbody")
        if tbody is not None:
            rows = tbody.find_all("tr")
        else:
            thead = t.find("thead")
            thead_ids = {id(x) for x in thead.find_all("tr")} if thead else set()
            rows = [r for r in t.find_all("tr") if id(r) not in thead_ids]
        if len(rows) <= SMALL_TABLE_MAX_ROWS:
            continue
        # 分层架构图（table.arch-table）是“图”不是数据表：整层错位比跨页更难读，
        # 允许整块 avoid；若其高度 ≥300px 仍会被 html2pdf 大块兜底 pass 自动解禁。
        if "arch-table" in (t.get("class") or []):
            continue
        issues["long_tables"] += 1
        hit_src = ""
        if id(t) in inline_ids:
            hit_src = "内联 style"
        else:
            for sel in avoid_selectors:
                ids = _matched_ids(sel)
                if ids and id(t) in ids:
                    hit_src = "CSS 规则「%s」" % sel
                    break
        if not hit_src:
            continue
        first = t.find("td") or t.find("th")
        label = first.get_text(strip=True)[:10] if first else "(空表)"
        issues["violations"].append(
            "表「%s…」（数据行 %d > 小表阈值 %d 行）被%s施加整表 break-inside: avoid——"
            "print 态整表放不下会连标题整块推页，前页留白 39%%~47%%"
            "（2026-10-28 53.3%%、2026-11-10 47%% 两次事故）。修法：删除整表 avoid"
            "（默认就跨页顺延，行级 avoid 与表头重复由转换器加）；"
            "仅 ≤%d 行且实测高 <300px 的小表、或用户要求“表格不跨页”时才写 avoid。"
            % (label, len(rows), SMALL_TABLE_MAX_ROWS, hit_src, SMALL_TABLE_MAX_ROWS))
    return issues


# ===== 第 8 项：卡片网格溢出（结构预检仅查缺失 data-cols；几何硬校验见 CHECK_JS 第 8 项） =====

def check_card_overflow(html_path):
    """bs4 结构预检：卡片网格容器是否显式标注 data-cols。

    2026-10-21 事故背景：.card-grid 用 display:flex 且无 flex-wrap 时，超过一行的
    卡片不会换行而是挤在同一行、被压成窄条甚至溢出容器。骨架已加 flex-wrap +
    [data-cols] 列数基数（每行按 data-cols 自动换行），因此"卡片数 > data-cols"
    属多行网格正常形态；是否真的按行换行、是否溢出，由几何检查按 y 坐标分行判定
    （见 CHECK_JS 第 8 项），此处只提示缺失 data-cols。

    返回: {"no_data_cols": [...], "over_data_cols": [...]}（over_data_cols 保留键位，恒为空）
    """
    issues = {"no_data_cols": [], "over_data_cols": []}
    if not _HAS_BS4:
        return issues

    with open(html_path, "r", encoding="utf-8-sig") as f:
        soup = BeautifulSoup(f.read(), "lxml")

    _CARD_CLASSES = ("card", "compare-card", "stat")
    for grid in soup.find_all(class_=re.compile(r"(card-grid|compare-grid|stat-grid)")):
        classes = set(grid.get("class") or [])
        direct_cards = [
            c for c in grid.find_all(recursive=False)
            if c.get("class") and any(x in _CARD_CLASSES for x in c.get("class"))
        ]
        if not direct_cards:
            continue
        cols_raw = grid.get("data-cols")
        cols = int(cols_raw) if cols_raw and cols_raw.isdigit() else None
        grid_desc = "<{0} class=\"{1}\">".format(grid.name, " ".join(grid.get("class")))
        is_card_grid = ("card-grid" in classes) or ("compare-grid" in classes)
        if cols is None:
            if is_card_grid:
                issues["no_data_cols"].append(
                    grid_desc + " 含 " + str(len(direct_cards)) + " 张卡片但未写 data-cols，"
                    "建议显式标注 data-cols（以按列换行与打印态锁列）")

    return issues


# ===== 第 18 项：线性列表误用卡片（纯 bs4，WARN 级；2026-11-11 固化） =====

_CARD_GRID_CLASSES = {"card-grid", "compare-grid", "stat-grid"}


def _in_card_grid(el):
    """元素是否处于并排卡片网格容器内（网格内 .card 保持 avoid 是正确用法）。"""
    p = el.parent
    while p is not None:
        if any(x in _CARD_GRID_CLASSES for x in (p.get("class") or [])):
            return True
        p = p.parent
    return False


def check_card_as_list(html_path):
    """第 18 项：线性列表误用 .card 检测（WARN 级，不拦截交付）。

    背景：.card 默认 break-inside: avoid（并排网格需要的完整卡片呈现）。拿 .card
    承载新闻条目、条款、FAQ、操作步骤等单列线性内容时，一条约 250px 的卡片在
    页底差几像素就整块推到下一页，前页留白 25%~90%（2026-11-11 行业周报实测
    第 2 页 33%、第 5 页 21%、第 7 页 91%）。线性内容应改用 .entry + .entry-head
    （转换器对 .entry 注入 break-inside:auto，仅头部不可拆），页面顺延只留零头。

    保守判据（避免误伤合法版式）：
      - 只统计「不在 .card-grid / .compare-grid / .stat-grid 内」的独立 .card；
      - 独立 .card 数量 >= 4 才提示（1~3 个整宽大卡是正常版式，不提示）；
      - 文档已出现 .entry / .entry-list 时不提示（说明已按新结构组织）。

    返回: {"standalone_cards": int, "warn": bool, "sample": [片段...], "skipped": bool}
    """
    if not _HAS_BS4:
        return {"standalone_cards": 0, "warn": False, "sample": [], "skipped": True}

    with open(html_path, "r", encoding="utf-8-sig", errors="ignore") as f:
        soup = BeautifulSoup(f.read(), "html.parser")

    cards = soup.find_all(class_="card")
    if not cards:
        return {"standalone_cards": 0, "warn": False, "sample": [], "skipped": False}
    if soup.find(class_="entry") or soup.find(class_="entry-list"):
        return {"standalone_cards": 0, "warn": False, "sample": [], "skipped": False}

    standalone = [c for c in cards if not _in_card_grid(c)]
    sample = []
    for c in standalone[:3]:
        h = c.find(["h1", "h2", "h3", "h4", "strong"])
        txt = (h.get_text(" ", strip=True) if h else c.get_text(" ", strip=True))
        sample.append(txt[:24])
    return {"standalone_cards": len(standalone),
            "warn": len(standalone) >= 4,
            "sample": sample,
            "skipped": False}


# ===== 第 1-4 项：几何检查的 JS 注入代码 =====
CHECK_JS = r"""
() => {
    const issues = { header_wrap: [], cell_wrap: [], tag_clipped: [], bar_label_intrusion: [], svg_render: [], grid_overflow: [], pseudo_decor_overflow: [], caption_overlap: [], hero_alignment: [], cover_meta: [] };

    // ---------- 1. 表头拆行检测 ----------
    function textLineCount(el) {
        // 2026-10-22 修复：只统计文本节点的行框。旧实现 selectNodeContents(el)
        // 会把带内边距的行内元素（如 .tag/.status-pill 状态胶囊）的
        // “元素框 + 内部文本框”两个不同 top 的重叠矩形数成两行，造成
        // 短内容列误报（当日三份总结文档 8 处误报，实际均单行）。
        // 修复后：真折行时文本节点仍产生 2 个不同 top 的矩形，照常报出。
        const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
        const lines = [];
        let node;
        while ((node = walker.nextNode())) {
            if (!node.nodeValue || !node.nodeValue.trim()) continue;
            const r = document.createRange();
            r.selectNodeContents(node);
            for (const rc of r.getClientRects()) {
                if (rc.height < 2 || rc.width < 2) continue;
                const y = Math.round(rc.top);
                if (lines.indexOf(y) === -1) lines.push(y);
            }
        }
        return lines.length;
    }
    document.querySelectorAll('table th').forEach((th, i) => {
        const text = (th.textContent || '').replace(/\s+/g, '').trim();
        if (!text || text.length > 6) return;
        const lineCount = textLineCount(th);
        if (lineCount > 1) {
            issues.header_wrap.push({
                index: i,
                header: text.slice(0, 24),
                line_count: lineCount,
                reason: '短内容表头被拆成 ' + lineCount + ' 行（如"序号"竖排），列宽不足'
            });
        }
    });

    // ---------- 1b. 短内容列单元格拆行检测（2026-10-21 年度总结事故固化） ----------
    // 判定：某列所有非空单元格文本均 ≤6 字符（短内容列）且无跨列/嵌套块级子元素时，
    // 实测任一 td 行数 >1 → 列宽容不下内容被折行（事故：状态列 8% 表头"状态"安全、"已上线"3 字拆两行）
    document.querySelectorAll('table').forEach((table, ti) => {
        const bodyRows = Array.from(table.querySelectorAll('tr')).filter(tr => {
            if (tr.parentElement && tr.parentElement.tagName === 'THEAD') return false;
            const hasTh = Array.from(tr.children).some(ch => ch.tagName === 'TH');
            return !hasTh;
        });
        if (!bodyRows.length) return;
        const colCount = Math.max.apply(null, bodyRows.map(tr => tr.children.length));
        for (let c = 0; c < colCount; c++) {
            const cells = bodyRows.map(tr => tr.children[c]).filter(Boolean);
            if (!cells.length) continue;
            if (cells.some(td => td.colSpan && td.colSpan > 1)) continue;
            if (cells.some(td => td.querySelector('br, p, div, ul, ol'))) continue;
            const texts = cells.map(td => (td.textContent || '').replace(/\s+/g, '').trim());
            const nonEmpty = texts.filter(t => t.length > 0);
            if (!nonEmpty.length) continue;
            // 短内容列：所有非空单元格均 ≤6 字符；长内容列的换行属正常排版，不检测
            if (nonEmpty.some(t => t.length > 6)) continue;
            cells.forEach((td, ri) => {
                if (!texts[ri]) return;
                const lineCount = textLineCount(td);
                if (lineCount > 1) {
                    issues.cell_wrap.push({
                        table_index: ti,
                        col: c + 1,
                        text: texts[ri].slice(0, 24),
                        line_count: lineCount,
                        reason: '短内容列单元格被拆成 ' + lineCount + ' 行——列宽按表头校核安全但容不下列内最长内容，需按最长内容加宽（可配合 nowrap，但列宽必须 ≥ 文字宽+内边距防裁剪）'
                    });
                }
            });
        }
    });

    // ---------- 2. nowrap 标签裁剪检测 ----------
    function findClipContainer(el) {
        let p = el.parentElement;
        while (p && p !== document.body && p.tagName !== 'TABLE') {
            const st = getComputedStyle(p);
            const overflowHidden = (st.overflow === 'hidden' || st.overflowX === 'hidden');
            const isCell = p.tagName === 'TD' || p.tagName === 'TH';
            const isWrap = p.classList.contains('table-wrap');
            if (overflowHidden && (isCell || isWrap || p.tagName === 'DIV')) return p;
            if (isWrap && (st.overflow === 'visible' || st.overflow === 'auto')) return p;
            p = p.parentElement;
        }
        return null;
    }
    document.querySelectorAll('.tag, [class*=" tag"], [class^="tag"]').forEach(tag => {
        const tagStyle = getComputedStyle(tag);
        if (tagStyle.whiteSpace !== 'nowrap') return;
        const clip = findClipContainer(tag);
        if (!clip) return;
        const clipStyle = getComputedStyle(clip);
        const scrollable = clipStyle.overflowX === 'auto' || clipStyle.overflowX === 'scroll';
        if (scrollable) return;
        const rect = tag.getBoundingClientRect();
        const clipRect = clip.getBoundingClientRect();
        const right_overflow = Math.round(rect.right - clipRect.right);
        if (right_overflow > 1) {
            issues.tag_clipped.push({
                tag: tag.textContent.trim().slice(0, 24),
                overflow_px: right_overflow,
                clip_in: clip.tagName + (clip.classList && clip.classList.length ? '.' + clip.classList[0] : ''),
                reason: 'nowrap 标签右边界超出' + clip.tagName + ' 容器 ' + right_overflow + 'px，被 overflow:hidden 裁剪'
            });
        }
    });

    // ---------- 3. 柱形图标签侵入上方文字检测 ----------
    document.querySelectorAll('.chart-row').forEach(row => {
        const rowRect = row.getBoundingClientRect();
        let prev = row.previousElementSibling;
        let above = null;
        while (prev) {
            const pr = prev.getBoundingClientRect();
            const txt = (prev.textContent || '').trim();
            if (pr.height > 0 && txt) { above = { el: prev, rect: pr }; break; }
            prev = prev.previousElementSibling;
        }
        if (!above) return;
        row.querySelectorAll('.bar-val').forEach(val => {
            const valStyle = getComputedStyle(val);
            if (valStyle.position !== 'absolute') return;
            const vrect = val.getBoundingClientRect();
            const intrude_px = Math.round(above.rect.bottom - vrect.top);
            if (intrude_px > 1) {
                issues.bar_label_intrusion.push({
                    label: val.textContent.trim().slice(0, 16),
                    intrude_px: intrude_px,
                    reason: '数值标签顶部侵入上方文字 ' + intrude_px + 'px'
                });
            }
        });
    });

    // ---------- 4. SVG 渲染完整性检测 ----------
    document.querySelectorAll('svg').forEach((svg, i) => {
        const label = svg.getAttribute('aria-label') || ('svg#' + i);
        const r = svg.getBoundingClientRect();
        if (r.width < 2 || r.height < 2) {
            issues.svg_render.push({
                index: i,
                label: label,
                reason: 'SVG 渲染尺寸 ' + Math.round(r.width) + 'x' + Math.round(r.height) +
                        '，浏览器未渲染出该图表（检查 viewBox / width / height / 父容器是否 display:none）'
            });
            return;
        }
        const shapes = svg.querySelectorAll('path, circle, rect, line, polyline, polygon');
        let drawable = 0;
        shapes.forEach(s => {
            const sr = s.getBoundingClientRect();
            if (sr.width < 1 && sr.height < 1) return;
            try {
                const bb = s.getBBox();
                if (bb.width > 0 || bb.height > 0) drawable++;
            } catch (e) { drawable++; }
        });
        if (shapes.length > 0 && drawable === 0) {
            issues.svg_render.push({
                index: i,
                label: label,
                reason: 'SVG 含 ' + shapes.length + ' 个图形元素但无可绘制内容（getBBox 全零），图形未渲染'
            });
        }
    });

    // ---------- 8. 卡片网格溢出/未换行检测（2026-10-21 事故固化） ----------
    // 两类缺陷：① 未换行挤压（同一行卡片数 > data-cols，卡片被压窄文字换行）；
    // ② 卡片右缘超出容器（min-content 过大挤爆容器）。任一命中即 FAIL
    function isCardLike(el) {
        if (!(el instanceof Element)) return false;
        const cls = Array.from(el.classList || []);
        return cls.some(x => x === 'card' || x === 'compare-card' || x === 'stat');
    }
    document.querySelectorAll('.card-grid, .compare-grid, .stat-grid, [data-cols]').forEach(grid => {
        const gridR = grid.getBoundingClientRect();
        if (gridR.width < 2 || gridR.height < 2) return;
        const kids = Array.from(grid.children).filter(isCardLike);
        if (!kids.length) return;
        const colsRaw = grid.getAttribute('data-cols');
        const colsNum = (colsRaw && /^\d+$/.test(colsRaw)) ? parseInt(colsRaw, 10) : null;
        // ① 按行分组：同行卡片数 > data-cols → 未换行挤压（含被压窄但未越界的情形）
        if (colsNum !== null) {
            const byRow = {};
            kids.forEach(k => {
                const key = Math.round(k.getBoundingClientRect().y);
                (byRow[key] = byRow[key] || []).push(k);
            });
            Object.keys(byRow).forEach(y => {
                const rowKids = byRow[y];
                if (rowKids.length > colsNum) {
                    issues.grid_overflow.push({
                        grid: grid.className || grid.tagName,
                        cols: colsRaw,
                        card: (rowKids[0].textContent || '').trim().slice(0, 16),
                        overflow_px: 0,
                        reason: '单行出现 ' + rowKids.length + ' 张卡片（data-cols=' + colsRaw +
                                '）——flex 容器未按行换行，卡片被压窄（文字疯狂换行），' +
                                '请拆分容器或确认骨架 flex-wrap+[data-cols] 生效'
                    });
                }
            });
        }
        // ② 卡片右缘超出容器右缘（挤压过重溢出页面）
        kids.forEach(k => {
            const kR = k.getBoundingClientRect();
            const overflow = Math.round(kR.right - gridR.right);
            if (overflow > 1) {
                const label = (k.textContent || '').trim().slice(0, 16);
                issues.grid_overflow.push({
                    grid: grid.className || grid.tagName,
                    cols: colsRaw || '-',
                    card: label,
                    overflow_px: overflow,
                    reason: '卡片「' + label + '」右缘超出容器 ' + overflow + 'px——卡片被挤压/溢出容器，' +
                            '请拆分容器或确认骨架 flex-wrap+[data-cols] 生效'
                });
            }
        });
    });

    // ---------- 10. 封面/尾页伪元素装饰文字越界检测（2026-10-27 封面 2026 大字被裁事故固化） ----------
    // 事故：封面装饰大字（::after content:"2026"）用 bottom:-38px 负偏移贴底，
    // 容器 overflow:hidden 把超出底边的 38px 整截掉 → 大字显示不全。
    // 检测法：遍历封面/尾页容器（.title/.end_page/.hero/.hc 等），取其
    // ::before/::after 的 content（非空文字装饰），用临时探针复制相同
    // 字体/字号/定位偏移，测量探针矩形是否超出容器矩形（任一边越界 >1px → FAIL）。
    // 只测文字装饰（content 非空且非 none）；背景纹理/光斑类（content:''）不测。
    function pseudoTextContent(el, which) {
        const cs = getComputedStyle(el, which);
        const c = (cs.content || '').trim();
        if (!c || c === 'none' || c === 'normal') return null;
        if (c === "''" || c === '""') return null;
        if (c.indexOf('url(') === 0) return null;
        return { raw: c, css: cs };
    }
    function stripPseudoQuotes(raw) {
        let v = raw;
        if ((v[0] === '"' && v[v.length - 1] === '"') || (v[0] === "'" && v[v.length - 1] === "'")) {
            v = v.slice(1, -1);
        }
        // \A / \a 换行转义 → 空格（装饰文字一般单行，多行也按整体矩形估算）
        v = v.replace(/\\[Aa]/g, ' ');
        v = v.replace(/\\"/g, '"').replace(/\\'/g, "'");
        return v;
    }
    const coverSel = ['.title', '.slide.hero', '.hero', '.end_page', '.hc',
                      '.title-split', '.title-angle', '.title-media', '.hero-title'];
    document.querySelectorAll(coverSel.join(',')).forEach(el => {
        const elRect = el.getBoundingClientRect();
        if (elRect.width < 2 || elRect.height < 2) return;
        ['::before', '::after'].forEach(which => {
            const info = pseudoTextContent(el, which);
            if (!info) return;
            const text = stripPseudoQuotes(info.raw);
            if (!text) return;
            // 仅当伪元素绝对/固定定位时才可能越界；相对/静态定位的文字装饰
            // 走文档流，不会被 overflow:hidden 裁剪（不在本检测范围）
            if (info.css.position !== 'absolute' && info.css.position !== 'fixed') return;
            const probe = document.createElement('span');
            probe.textContent = text;
            probe.style.position = info.css.position;
            probe.style.whiteSpace = 'nowrap';
            probe.style.visibility = 'hidden';
            probe.style.left = info.css.left;
            probe.style.top = info.css.top;
            probe.style.right = info.css.right;
            probe.style.bottom = info.css.bottom;
            probe.style.fontSize = info.css.fontSize;
            probe.style.fontWeight = info.css.fontWeight;
            probe.style.fontFamily = info.css.fontFamily;
            probe.style.letterSpacing = info.css.letterSpacing;
            probe.style.lineHeight = info.css.lineHeight;
            el.appendChild(probe);
            const pr = probe.getBoundingClientRect();
            el.removeChild(probe);
            if (pr.width < 2 || pr.height < 2) return;
            const over = {
                top: Math.round(elRect.top - pr.top),
                bottom: Math.round(pr.bottom - elRect.bottom),
                left: Math.round(elRect.left - pr.left),
                right: Math.round(pr.right - elRect.right)
            };
            const dirs = [];
            if (over.top > 1) dirs.push('上边超出 ' + over.top + 'px');
            if (over.bottom > 1) dirs.push('下边超出 ' + over.bottom + 'px');
            if (over.left > 1) dirs.push('左边超出 ' + over.left + 'px');
            if (over.right > 1) dirs.push('右边超出 ' + over.right + 'px');
            if (dirs.length) {
                issues.pseudo_decor_overflow.push({
                    container: el.tagName + '.' + (Array.from(el.classList).join('.') || ''),
                    which: which,
                    text: text.slice(0, 16),
                    overflow: dirs.join('；'),
                    reason: '伪元素装饰文字「' + text.slice(0, 16) + '」' + dirs.join('，') +
                            ' —— 容器 overflow:hidden 时该部分被裁切显示不全；' +
                            '请将定位偏移改为容器内安全值（如 bottom 非负、字号适配），' +
                            '禁止负偏移贴边（2026-10-27 封面 2026 大字被裁事故）'
                });
            }
        });
    });

    // ---------- 12. 插画配文与图形主体相交检测（2026-10-28 年度回顾配文压图事故固化） ----------
    // .art-* 插画容器内：带文字的配文子节点 与 图形主体（无文字且宽高均 ≥30px 的
    // 构件，如台阶/人物/火箭；≤30px 星点圆点是允许被底衬覆盖的小装饰不算，
    // 面积 ≥容器 90% 的满幅背景层不算）矩形交叠宽高均 ≥8px（防角部擦边误报）→ FAIL。
    // 事故根因：配文坐标默认写在左下角，而插画主体常规站位正是左下（台阶/人物脚部）。
    document.querySelectorAll('div, section').forEach(el => {
        const cls = Array.from(el.classList || []);
        if (!cls.some(c => c.indexOf('art-') === 0)) return;
        const boxR = el.getBoundingClientRect();
        if (boxR.width < 30 || boxR.height < 30) return;
        // 配文/主体都取任意深度后代（2026-10-28 复核修正：原只查直接子，配文包在子
        // 容器里时漏检）。配文 = 携带文本且无文本子元素的叶子节点；主体 = 无文本且
        // 宽高均 ≥30px 的构件（≥30px 的小装饰与满幅背景层按既有规则排除）。
        const allKids = Array.from(el.querySelectorAll('*'));
        const captions = allKids.filter(k => {
            if (!(k.textContent || '').trim()) return false;
            if (Array.from(k.children).some(c => (c.textContent || '').trim())) return false; // 叶子文本
            const r = k.getBoundingClientRect();
            return r.width > 2 && r.height > 2;
        });
        if (!captions.length) return;
        const subjects = allKids.filter(k => {
            if ((k.textContent || '').trim()) return false;
            const r = k.getBoundingClientRect();
            if (r.width < 30 || r.height < 30) return false;
            if (r.width * r.height >= boxR.width * boxR.height * 0.9) return false;
            return true;
        });
        captions.forEach(caption => {
            const cr = caption.getBoundingClientRect();
            subjects.forEach(sub => {
                const sr = sub.getBoundingClientRect();
                const w = Math.min(cr.right, sr.right) - Math.max(cr.left, sr.left);
                const h = Math.min(cr.bottom, sr.bottom) - Math.max(cr.top, sr.top);
                if (w >= 8 && h >= 8) {
                    issues.caption_overlap.push({
                        art: cls.join('.'),
                        caption: (caption.textContent || '').trim().slice(0, 16),
                        subject: sub.className || sub.tagName,
                        overlap: Math.round(w) + 'x' + Math.round(h),
                        reason: '配文压在图形主体「' + (sub.className || sub.tagName) + '」上（交叠 ' + Math.round(w) + 'x' + Math.round(h) + 'px）——配文必须落在与全部主体不相交的净空区；不透明底衬只是可读性兜底，不能盖在主体上（2026-10-28 年度回顾配文压台阶/人物事故）'
                    });
                }
            });
        });
    });

    // ---------- 13. hero/尾页 内容居中偏差与深底反色检测（2026-10-28 尾页事故固化） ----------
    // A 居中偏差（>10px）：居中意图容器（.end_page 或 text-align:center 的 .hero；
    //   title-angle 左对齐变体不查）内，非绝对定位的文字直接子块中心线与容器中心线水平偏差
    //   → 纵向 flex 内带 max-width 的子项默认贴左（骨架 .slide.hero 的 align-items:center
    //   被无声丢弃即触发）。
    // B 深底深字/浅底浅字：容器背景（纯色+渐变全部色档）均 <0.35 亮度判深底，其上直接
    //   含文本节点且亮度 <0.2 的文字 → FAIL；对称查浅底（>0.65）浅字（>0.8）。
    //   .slide 等全局深字规则落到深底 hero 上即触发；局部反色底（hero 内白卡深字）豁免。
    function lumOf13(r, g, b) {
        const f = v => { v /= 255; return v <= 0.03928 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4); };
        return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b);
    }
    function parseColors13(text) {
        const out = [];
        const re = /rgba?\(\s*([\d.]+)[,\s\/]+([\d.]+)[,\s\/]+([\d.]+)(?:[,\s\/]+([\d.]+))?\s*\)/g;
        let m;
        while ((m = re.exec(text)) !== null) {
            out.push({ r: +m[1], g: +m[2], b: +m[3], a: m[4] === undefined ? 1 : +m[4] });
        }
        return out;
    }
    function bgLums13(el) {
        const st = getComputedStyle(el);
        const cols = parseColors13(st.backgroundColor || '').concat(parseColors13(st.backgroundImage || ''));
        return cols.filter(c => c.a > 0.5).map(c => lumOf13(c.r, c.g, c.b));
    }
    document.querySelectorAll('.end_page, .hero, .title').forEach(el => {
        const clsArr = Array.from(el.classList || []);
        const st = getComputedStyle(el);
        const boxR = el.getBoundingClientRect();
        if (boxR.width < 40 || boxR.height < 40) return;
        const containerDesc = el.tagName + '.' + clsArr.join('.');
        const isEndPage = clsArr.indexOf('end_page') !== -1;
        // --- A 居中偏差 ---
        if (isEndPage || (st.textAlign === 'center' && clsArr.indexOf('hero') !== -1)) {
            Array.from(el.children).forEach(kid => {
                const kst = getComputedStyle(kid);
                if (kst.position === 'absolute' || kst.position === 'fixed') return;
                if (!(kid.textContent || '').trim()) return;
                const kr = kid.getBoundingClientRect();
                if (kr.width < 2 || kr.height < 2) return;
                const off = Math.round(Math.abs((kr.left + kr.right) / 2 - (boxR.left + boxR.right) / 2));
                if (off > 10) {
                    issues.hero_alignment.push({
                        container: containerDesc,
                        kind: 'center_offset',
                        block: (kid.textContent || '').trim().slice(0, 16),
                        offset_px: off,
                        reason: '文字块「' + (kid.textContent || '').trim().slice(0, 16) + '」中心与容器中心水平偏差 ' + off + 'px——居中容器内带 max-width 的 flex 子项默认贴左，须给容器 align-items:center 或子项 align-self:center，或去掉 max-width（2026-10-28 尾页不居中事故）'
                    });
                }
            });
        }
        // --- B 深底深字 / 浅底浅字（与对齐意图无关，左对齐封面 hero 也查颜色） ---
        const lums = bgLums13(el);
        if (!lums.length) return;
        const dark = lums.every(l => l < 0.35);
        const light = lums.every(l => l > 0.65);
        if (!dark && !light) return;
        el.querySelectorAll('*').forEach(t => {
            if (!(t.textContent || '').trim()) return;
            const hasDirectText = Array.from(t.childNodes).some(n => n.nodeType === 3 && n.nodeValue.trim());
            if (!hasDirectText) return;
            const cst = getComputedStyle(t);
            const tc = parseColors13(cst.color || '')[0];
            if (!tc) return;
            const tl = lumOf13(tc.r, tc.g, tc.b);
            // 局部遮罩可读豁免（2026-10-28 复核修正）：文字向上把祖先背景按 alpha 合成
            // 亮度，合成底与文字亮度差 >0.26（≈3:1）即视为该层提供了可读底衬——深底
            // hero 内半透明浅卡上的深字、浅底容器内深色徽章上的浅字 均豁免。原实现只
            // 认 alpha>0.5 的不透明层，半透明浅层被漏判 → 误报。
            let p = t, shielded = false;
            let baseLum = lums.reduce((a, b) => a + b, 0) / lums.length;
            while (p && p !== el) {
                const cols = parseColors13(getComputedStyle(p).backgroundColor || '');
                if (cols.length) {
                    const c = cols[cols.length - 1];
                    if (c.a > 0) {
                        baseLum = c.a * lumOf13(c.r, c.g, c.b) + (1 - c.a) * baseLum;
                        if (Math.abs(baseLum - tl) > 0.26) { shielded = true; break; }
                    }
                }
                p = p.parentElement;
            }
            if (shielded) return;
            if (dark && tl < 0.2) {
                issues.hero_alignment.push({
                    container: containerDesc,
                    kind: 'dark_on_dark',
                    block: (t.textContent || '').trim().slice(0, 16),
                    offset_px: 0,
                    reason: '深色背景（全部色档亮度 <0.35）上出现深色文字「' + (t.textContent || '').trim().slice(0, 16) + '」（文字亮度 ' + tl.toFixed(2) + ' <0.2）——深底 hero/尾页文字必须显式反白，警惕 .slide 等全局深字规则漏落（2026-10-28 尾页深底深字事故）'
                });
            } else if (light && tl > 0.8) {
                issues.hero_alignment.push({
                    container: containerDesc,
                    kind: 'light_on_light',
                    block: (t.textContent || '').trim().slice(0, 16),
                    offset_px: 0,
                    reason: '浅色背景（全部色档亮度 >0.65）上出现浅色文字「' + (t.textContent || '').trim().slice(0, 16) + '」（文字亮度 ' + tl.toFixed(2) + ' >0.8）——浅底容器文字须用深色或局部反色底'
                });
            }
        });
    });

    // ---------- 15. 封面数据栏折行/压窄/溢出检测（2026-11-02 固化） ----------
    // 背景：封面 .title-meta 在纵向 flex 父容器中会按内容宽度收缩，三栏被压窄后
    // 数值折行（事故：日期折两行、"2,864 万元"拆成"2,864 万/元"）。视觉检查移除后
    // 由本项做确定性兜底：数值单行、列内不溢出、三栏以上数据栏不显著窄于封面。
    document.querySelectorAll('.title-meta').forEach((meta, mi) => {
        const items = Array.from(meta.querySelectorAll('.meta-item'));
        if (!items.length) return;
        const cover = meta.closest('.title, .slide, .hero, .end_page') || meta.parentElement;
        let cw = 0;
        if (cover) {
            const cs = getComputedStyle(cover);
            cw = cover.clientWidth - (parseFloat(cs.paddingLeft) || 0) - (parseFloat(cs.paddingRight) || 0);
        }
        const mw = meta.getBoundingClientRect().width;
        if (items.length >= 3 && cw > 0 && mw < cw * 0.7) {
            issues.cover_meta.push({
                index: mi, kind: 'narrow',
                text: (meta.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 24),
                reason: '数据栏宽度 ' + Math.round(mw) + 'px，仅为封面宽度 ' + Math.round(cw) +
                        'px 的 ' + Math.round(mw / cw * 100) + '%——父级 column flex 下按内容收缩，三栏会被压窄'
            });
        }
        meta.querySelectorAll('.value').forEach(v => {
            const n = textLineCount(v);
            if (n > 1) {
                issues.cover_meta.push({
                    index: mi, kind: 'wrap',
                    text: (v.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 24),
                    reason: '封面数值被拆成 ' + n + ' 行——数值须单行（长值降字号或移入标签）'
                });
            }
        });
        items.forEach(it => {
            if (it.scrollWidth > it.clientWidth + 2) {
                issues.cover_meta.push({
                    index: mi, kind: 'overflow',
                    text: (it.textContent || '').trim().replace(/\s+/g, ' ').slice(0, 24),
                    reason: '列内文字溢出 ' + Math.round(it.scrollWidth - it.clientWidth) + 'px（列宽不足）'
                });
            }
        });
    });

    return issues;
}
"""


async def run_checks(html_path):
    """Playwright 打开 HTML，执行四项几何检查，返回 (issues_dict, html_url)"""
    from urllib.parse import quote_from_bytes

    html_abs = os.path.abspath(html_path)
    path_parts = html_abs.replace(os.sep, "/").split("/")
    encoded_parts = []
    for part in path_parts:
        if part:
            encoded_parts.append(quote_from_bytes(part.encode("utf-8"), safe=""))
    html_url = "file:///" + "/".join(encoded_parts)

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()
        await page.goto(html_url, wait_until="load")
        await page.evaluate("() => document.fonts ? document.fonts.ready : Promise.resolve()")
        await page.wait_for_timeout(300)
        issues = await page.evaluate(CHECK_JS)
        await browser.close()
    return issues, html_url


def summarize(issues):
    """汇总几何问题数量"""
    n1 = len(issues.get("header_wrap", []))
    n1b = len(issues.get("cell_wrap", []))
    n2 = len(issues.get("tag_clipped", []))
    n3 = len(issues.get("bar_label_intrusion", []))
    n4 = len(issues.get("svg_render", []))
    n8 = len(issues.get("grid_overflow", []))
    n10 = len(issues.get("pseudo_decor_overflow", []))
    n12 = len(issues.get("caption_overlap", []))
    n13 = len(issues.get("hero_alignment", []))
    return n1, n1b, n2, n3, n4, n8, n10, n12, n13


def summarize_cover(issues):
    """封面数据栏：返回 (FAIL 数, WARN 数)。wrap/overflow 为 FAIL，narrow 仅 WARN。"""
    items = issues.get("cover_meta", [])
    fails = [x for x in items if x.get("kind") in ("wrap", "overflow")]
    warns = [x for x in items if x.get("kind") == "narrow"]
    return len(fails), len(warns)


def main():
    if len(sys.argv) < 2:
        print("用法: python post_gen_check.py <html文件> [--json]")
        sys.exit(1)

    html_path = sys.argv[1]
    use_json = "--json" in sys.argv[2:]

    if not os.path.exists(html_path):
        print(f"[ERROR] 输入文件不存在: {html_path}")
        sys.exit(1)

    has_fail = False  # 累计是否有 FAIL 项

    # ===== 第 5 项：语义结构检查（始终运行，仅需 bs4） =====
    struct_issues = {"pre_without_code": [], "timeline_li_without_p": []}
    struct_skipped = False
    if not _HAS_BS4:
        struct_skipped = True
    else:
        struct_issues = check_semantic_structure(html_path)
        if struct_issues["pre_without_code"] or struct_issues["timeline_li_without_p"]:
            has_fail = True

    # ===== 第 16 项：heading 内嵌胶囊标签（bs4，FAIL 级；2026-11-04 固化） =====
    htag_issues = {"pill_tags": [], "other_inline": []}
    htag_skipped = False
    if not _HAS_BS4:
        htag_skipped = True
    else:
        htag_issues = check_heading_inline_tags(html_path)
        if htag_issues["pill_tags"]:
            has_fail = True

    # ===== 第 6 项：复用类污染与伪插画检查（始终运行，仅需 bs4/正则） =====
    style_issues = {"reuse_class_pollution": [], "pollution_reused": False,
                    "decor_with_data": []}
    style_skipped = False
    if not _HAS_BS4:
        style_skipped = True
    else:
        style_issues = check_style_isolation(html_path)
        # S3: 只有实际发生 title+end_page 组合复用时才 FAIL；未复用但被污染 → WARN
        if style_issues["reuse_class_pollution"] and style_issues["pollution_reused"]:
            has_fail = True

    # ===== 第 9 项：封面/尾页装饰定位审计（始终运行，仅需 bs4/正则） =====
    decor_issues = {"bare_lift_rules": [], "decor_without_decor": []}
    decor_skipped = False
    if not _HAS_BS4:
        decor_skipped = True
    else:
        decor_issues = check_cover_decor(html_path)
        if decor_issues["bare_lift_rules"] or decor_issues["decor_without_decor"]:
            has_fail = True

    # ===== 第 7 项：类名契约检查（始终运行，仅需 bs4，WARN 级） =====
    registry_issues = {"cover_zone": [], "body_zone": [], "custom_skin_only": 0}
    registry_skipped = False
    if not _HAS_BS4:
        registry_skipped = True
    else:
        registry_issues = check_class_registry(html_path)
        # WARN 级：不置 has_fail，仅在报告中分级提示

    # ===== 第 8 项：卡片网格结构预检（bs4，WARN 级；几何硬校验在几何块） =====
    grid_issues = {"no_data_cols": [], "over_data_cols": []}
    grid_skipped = False
    if not _HAS_BS4:
        grid_skipped = True
    else:
        grid_issues = check_card_overflow(html_path)

    # ===== （编号 11 已移除，见文件头注释；原 IR 白名单契约检查不适用 PDF 链路） =====

    # ===== 第 14 项：整表 avoid 误用（bs4+正则，FAIL 级；阈值源 = 本文件 SMALL_TABLE_MAX_ROWS） =====
    ltb_issues = {"violations": [], "long_tables": 0, "skipped_reason": None}
    ltb_skipped = False
    if not _HAS_BS4:
        ltb_skipped = True
    else:
        ltb_issues = check_long_table_break(html_path)
        if ltb_issues["violations"]:
            has_fail = True
        if ltb_issues.get("skipped_reason"):
            ltb_skipped = True

    # ===== 第 17 项：装饰类样式完整性（bs4 + 正则，WARN 级） =====
    decor_css_issues = {"missing": []}
    decor_css_skipped = False
    if not _HAS_BS4:
        decor_css_skipped = True
    else:
        decor_css_issues = check_decor_css_defined(html_path)

    # ===== 第 18 项：线性列表误用卡片（bs4，WARN 级；2026-11-11 固化） =====
    card_list_issues = {"standalone_cards": 0, "warn": False, "sample": [], "skipped": False}
    card_list_skipped = False
    if not _HAS_BS4:
        card_list_skipped = True
    else:
        card_list_issues = check_card_as_list(html_path)

    # ===== 第 1-4 项：几何检查（需 Playwright） =====
    geo_issues = None
    geo_skipped = False
    geo_error = False
    if not _HAS_PLAYWRIGHT:
        geo_skipped = True
    else:
        try:
            geo_issues, html_url = asyncio.run(run_checks(html_path))
        except Exception as e:
            geo_issues = None
            geo_skipped = True
            geo_error = True
            # Playwright 已安装但 Chromium 未装/启动失败，或 CHECK_JS 运行时异常
            if not use_json:
                print(f"[WARNING] 几何检查启动失败: {e}")
                print("         几何检查未执行——本报告不构成「通过」结论；若为 JS 异常，"
                      "其埋在 r-string 内不参与编译、仅运行时暴露")

    # ===== 输出报告 =====
    if use_json:
        report = {
            "html": html_path,
            "semantic_structure": struct_issues,
            "semantic_skipped": struct_skipped,
            "heading_inline_tags": htag_issues,
            "htag_skipped": htag_skipped,
            "style_isolation": style_issues,
            "style_skipped": style_skipped,
            "class_registry": registry_issues,
            "registry_skipped": registry_skipped,
            "grid_structure": grid_issues,
            "grid_skipped": grid_skipped,
            "cover_decor": decor_issues,
            "decor_skipped": decor_skipped,
            "long_table_break": {"violations": ltb_issues.get("violations", []),
                                "long_tables": ltb_issues.get("long_tables", 0),
                                "skipped_reason": ltb_issues.get("skipped_reason")},
            "ltb_skipped": ltb_skipped,
            "card_as_list": card_list_issues,
            "card_list_skipped": card_list_skipped,
            "geometry_skipped": geo_skipped,
            "geometry_error": geo_error,
        }
        if geo_issues is not None:
            report["geometry"] = geo_issues
            n1, n1b, n2, n3, n4, n8, n10, n12, n13 = summarize(geo_issues)
            n15, n15w = summarize_cover(geo_issues)
            report["passed"] = (not has_fail) and (n1 + n1b + n2 + n3 + n4 + n8 + n10 + n12 + n13 + n15) == 0
        else:
            # 几何未执行且非显式 SKIP（缺 Playwright）：fail-closed，不得判通过
            report["passed"] = not has_fail if not geo_error else False
            report["geometry_error"] = geo_error
        report["all_skipped"] = bool(struct_skipped and geo_skipped and style_skipped and registry_skipped and decor_skipped and ltb_skipped)
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print("=" * 60)
        print("HTML 生成后校验报告（十七项检查，编号 11 已移除：含第 12/13 项插画配文与 hero 对齐反色、第 14 项整表 avoid 误用、第 15 项封面数据栏折行、第 16 项 heading 内嵌胶囊标签、第 18 项线性列表误用卡片）")
        print(f"文件: {html_path}")
        print("=" * 60)

        # 第 5 项：语义结构
        print("\n[5] 语义结构完整性")
        if struct_skipped:
            print("  [SKIP] 未安装 beautifulsoup4，结构检查未运行")
            print("         安装命令: pip install beautifulsoup4 lxml")
        else:
            pre_n = len(struct_issues["pre_without_code"])
            tl_n = len(struct_issues["timeline_li_without_p"])
            if pre_n == 0 and tl_n == 0:
                print("  [PASS] pre.code 均含 <code>；timeline li 均含 <p>")
            else:
                if pre_n > 0:
                    print(f"  [FAIL] {pre_n} 个 <pre class=\"code\"> 内未嵌套 <code> 标签（标准写法: <pre class=\"code\"><code>...</code></pre>）")
                    for t in struct_issues["pre_without_code"][:5]:
                        print(f"         - {t}...")
                if tl_n > 0:
                    print(f"  [FAIL] {tl_n} 个 timeline <li> 内未用 <p> 包裹描述（标准写法: <li><strong>标题</strong><p>描述</p></li>）")
                    for t in struct_issues["timeline_li_without_p"][:5]:
                        print(f"         - {t}...")

        # 第 16 项：heading 内嵌胶囊标签
        print("\n[16] heading 内嵌行内标签（防排版粘连）")
        if htag_skipped:
            print("  [SKIP] 未安装 beautifulsoup4，该项未运行")
        else:
            p_n = len(htag_issues["pill_tags"])
            o_n = len(htag_issues["other_inline"])
            if p_n == 0 and o_n == 0:
                print("  [PASS] heading 内无内嵌胶囊标签")
            else:
                if p_n > 0:
                    print(f"  [FAIL] {p_n} 处 heading 内嵌胶囊标签（tag/badge/pill）——胶囊随标题文字流直接拼接、无分隔间隙，排版层级丢失；请并入标题纯文本（用\"｜\"分隔）或改为标题下独立段落")
                    for t in htag_issues["pill_tags"][:5]:
                        print(f"         - {t}...")
                if o_n > 0:
                    print(f"  [WARN] {o_n} 处 heading 内含其他行内元素（中英对照等合理用法需确认字号一致、不与标题文字粘连）")
                    for t in htag_issues["other_inline"][:5]:
                        print(f"         - {t}...")

        # 第 6 项：复用类污染与伪插画
        print("\n[6] 复用类污染与伪插画")
        if style_skipped:
            print("  [SKIP] 未安装 beautifulsoup4，该项未运行")
        else:
            s3 = style_issues["reuse_class_pollution"]
            s4 = style_issues["decor_with_data"]
            if not s3 and not s4:
                print("  [PASS] 基础 .title 保持安全默认；未检出 conic-gradient 伪插画")
            else:
                reused = style_issues["pollution_reused"]
                for it in s3:
                    lvl = "FAIL" if reused else "WARN"
                    suffix = "（已发生 title+end_page 复用，样式被尾页继承）" if reused \
                             else "（当前未发生 end_page 复用，但基础类已污染）"
                    print(f"  [{lvl}] {it}{suffix}")
                for it in s4:
                    print(f"  [WARN] {it}")

        # 第 9 项：封面/尾页装饰定位审计
        print("\n[9] 封面/尾页装饰定位审计（封面/尾页装饰节点定位契约）")
        if decor_skipped:
            print("  [SKIP] 未安装 beautifulsoup4，该项未运行")
        else:
            bare = decor_issues["bare_lift_rules"]
            leak = decor_issues["decor_without_decor"]
            if not bare and not leak:
                print("  [PASS] 封面/尾页装饰定位契约满足：未用裸 > * 提权覆盖装饰；"
                      "绝对定位装饰均带 data-decor")
            else:
                for it in bare:
                    print(f"  [FAIL] {it}")
                for it in leak:
                    print(f"  [FAIL] {it}")
                print("         ↑ 封面/尾页装饰节点定位契约已破坏，修复后重跑")

        # 第 7 项：类名契约（WARN 级）
        print("\n[7] 类名契约（软性约束，WARN 不拦截交付）")
        if registry_skipped:
            print("  [SKIP] 未安装 beautifulsoup4，该项未运行")
        else:
            cov = registry_issues["cover_zone"]
            bod = registry_issues["body_zone"]
            if not cov and not bod:
                print(f"  [PASS] 未检出“仅自定义类名承载内容”；"
                      f"{registry_issues['custom_skin_only']} 个自定义类为布局壳/装饰/附加类，安全")
            else:
                for it in cov:
                    print(f"  [WARN] 封面/尾页区未注册类承载内容: {it}")
                for it in bod:
                    print(f"  [WARN] 正文区未注册类承载内容: {it}")
                if cov:
                    print("         ↑ 封面/尾页区转换器有排版位置预期，自定义类可能跑位；"
                          "建议改用注册名（见 references/class-registry.md 表 1），"
                          "或明确接受降级预期后交付")
                if bod:
                    print("         ↑ 正文区自定义类按容器分流：位于图表容器附近的"
                          "自定义类（如图例/标签）建议用注册类 legend-list/legend-item 并置于"
                          "图表容器内部，或用 p/li 标准标签承载，保证打印态排版稳定；"
                          "其余容器按普通块渲染，内容不会丢失")

        # 第 14 项：整表 avoid 误用（FAIL 级）
        print("\n[14] 整表 avoid 误用（print 态整块推页致前页留白）")
        if ltb_skipped:
            print("  [SKIP] %s" % (ltb_issues.get("skipped_reason") or "bs4 未安装"))
        else:
            if not ltb_issues["violations"]:
                print("  [PASS] 未对 >5 行的表写整表 avoid（表格默认可拆顺延；小表 avoid / tr 行级 avoid 合法）")
            else:
                for it in ltb_issues["violations"]:
                    print("  [FAIL] %s" % it)
                print("         ↑ 表格默认应可拆顺延，只有 ≤5 行小表才允许整块呈现；"
                      "删除整表 avoid 后重跑，禁止带着本项交付")

        # 第 8 项：卡片网格溢出（结构预检仅查缺失 data-cols；几何 FAIL）
        print("\n[8] 卡片网格溢出（结构预检 WARN + 几何 FAIL）")
        if grid_skipped:
            print("  [SKIP] 未安装 beautifulsoup4，结构预检未运行")
        else:
            nd = grid_issues["no_data_cols"]
            if not nd:
                print("  [PASS] 卡片网格均已标注 data-cols（换行与溢出由几何检查判定）")
            else:
                for it in nd:
                    print(f"  [WARN] {it}")
                print("         ↑ 补 data-cols 后由几何检查按行判定换行/溢出，无需人工看图")

        # 第 17 项：装饰类样式完整性（WARN 级）
        print("\n[17] 装饰类样式完整性（icon-/art-/deco-/ic2- 类必须有对应 CSS 规则）")
        if decor_css_skipped:
            print("  [SKIP] 未安装 beautifulsoup4，该项未运行")
        else:
            missing = decor_css_issues["missing"]
            if not missing:
                print("  [PASS] 所有装饰类（icon-/art-/deco-/ic2-）均有对应 <style> 规则")
            else:
                for c in missing:
                    print(f"  [WARN] 装饰类「{c}」在 HTML 中使用但 <style> 未定义对应规则（图标/插画将空白）")
                print("         ↑ 补写该类的 CSS 规则（含 ::before/::after）后重跑；纯装饰缺失不阻断交付，但须修复避免空白")

        # 第 18 项：线性列表误用卡片（WARN 级）
        print("\n[18] 线性列表是否误用卡片（WARN，不拦截交付）")
        if card_list_skipped:
            print("  [SKIP] 未安装 beautifulsoup4，该项未运行")
        elif card_list_issues.get("warn"):
            print(f"  [WARN] 检出 {card_list_issues['standalone_cards']} 个不在网格内的独立 .card，疑似用卡片承载线性列表")
            print("         线性内容（新闻条目/条款/FAQ/操作步骤）建议改用 .entry + .entry-head：")
            print("         条目可顺延跨页，只在页尾留零头，避免整条卡片被推到下页造成 25%~90% 留白")
            if card_list_issues.get("sample"):
                print("         样例: " + " / ".join(card_list_issues["sample"]))
        else:
            print(f"  [PASS] 未检出列表误用卡片（网格外独立卡片 {card_list_issues['standalone_cards']} 个，提示阈值 ≥4）")

        # 第 1-4 项：几何检查
        if geo_skipped:
            print("\n[1-4/8/10/12-13/15] 几何检查（表头/单元格拆行 / 标签裁剪 / 标签侵入 / SVG 渲染 / 卡片网格溢出 / 封面伪元素装饰文字越界 / 插画配文压图 / hero 尾页居中反色 / 封面数据栏折行）")
            if not _HAS_PLAYWRIGHT:
                print("  [SKIP] 未安装 Playwright，几何检查未运行")
                print("         安装命令: pip install playwright && playwright install chromium")
        else:
            n1, n1b, n2, n3, n4, n8, n10, n12, n13 = summarize(geo_issues)
            n15, n15w = summarize_cover(geo_issues)

            print("\n[1] 短内容列拆行（表头/单元格）")
            if not n1:
                print("  [PASS] 所有表格表头均为单行")
            else:
                for it in geo_issues["header_wrap"]:
                    print(f"  [FAIL] {it['header']} — 拆成 {it['line_count']} 行：{it['reason']}")
            if not n1b:
                print("  [PASS] 短内容列单元格均为单行")
            else:
                for it in geo_issues["cell_wrap"]:
                    print(f"  [FAIL] 表{it['table_index'] + 1} 第 {it['col']} 列「{it['text']}」— 拆成 {it['line_count']} 行：{it['reason']}")

            print("\n[2] nowrap 标签裁剪")
            if not n2:
                print("  [PASS] 所有 nowrap 标签均在容器内")
            else:
                for it in geo_issues["tag_clipped"]:
                    print(f"  [FAIL] 标签「{it['tag']}」{it['reason']}")

            print("\n[3] 柱形图标签侵入上方文字")
            if not n3:
                print("  [PASS] 柱形图数值标签均在安全区域")
            else:
                for it in geo_issues["bar_label_intrusion"]:
                    print(f"  [FAIL] 标签「{it['label']}」{it['reason']}")

            print("\n[4] SVG 渲染完整性")
            if not n4:
                print("  [PASS] 所有 SVG 图表均已渲染出图形")
            else:
                for it in geo_issues["svg_render"]:
                    print(f"  [FAIL] {it['label']} — {it['reason']}")

            if not n8:
                print("  卡片网格溢出（几何）：[PASS] 无卡片超出容器")
            else:
                print("  卡片网格溢出（几何）：")
                for it in geo_issues["grid_overflow"]:
                    print(f"  [FAIL] {it['grid']} 内「{it['card']}」{it['reason']}")

            print("\n[10] 封面/尾页伪元素装饰文字越界")
            if not n10:
                print("  [PASS] 封面/尾页伪元素装饰文字均在容器内")
            else:
                for it in geo_issues["pseudo_decor_overflow"]:
                    print(f"  [FAIL] {it['container']} {it['which']}「{it['text']}」{it['reason']}")

            print("\n[12] 插画配文与图形主体相交")
            if not n12:
                print("  [PASS] 插画配文均未压图形主体（或本页无 .art-* 插画配文）")
            else:
                for it in geo_issues["caption_overlap"]:
                    print(f"  [FAIL] {it['art']} 配文「{it['caption']}」{it['reason']}")

            print("\n[13] hero/尾页 内容居中偏差与深底反色")
            if not n13:
                print("  [PASS] 居中容器文字块未偏移；hero/尾页深浅底文字对比正常（或本页无此类容器）")
            else:
                for it in geo_issues["hero_alignment"]:
                    print(f"  [FAIL] {it['container']} {it['reason']}")

            print("\n[15] 封面数据栏折行/压窄/溢出")
            cover_all = geo_issues.get("cover_meta", [])
            cover_warn = [x for x in cover_all if x.get("kind") == "narrow"]
            cover_fail = [x for x in cover_all if x.get("kind") in ("wrap", "overflow")]
            if not cover_all:
                print("  [PASS] 封面数据栏数值单行、列内无溢出（或本页无 .title-meta）")
            else:
                for it in cover_warn:
                    print(f"  [WARN] 数据栏「{it['text']}」{it['reason']}")
                for it in cover_fail:
                    print(f"  [FAIL] 数据栏「{it['text']}」{it['reason']}")

            if n1 + n1b + n2 + n3 + n4 + n8 + n10 + n12 + n13 + n15 > 0:
                has_fail = True

        print("\n" + "-" * 60)
        if has_fail:
            print("结果: 存在 FAIL 项，请修复 HTML 后重新运行检查")
            sys.exit(1)
        elif geo_error:
            print("结果: 几何检查未执行（已发生异常）——本报告不构成「通过」结论，请先修复几何检查后重跑")
            sys.exit(2)
        elif struct_skipped and geo_skipped and style_skipped and registry_skipped and decor_skipped and ltb_skipped:
            print("结果: 全部 SKIP —— 本次零检查执行，本报告不构成质量结论")
            print("     请安装依赖后重跑: pip install beautifulsoup4 lxml playwright && playwright install chromium")
            sys.exit(2)
        else:
            print("结果: 全部 pass（含 WARN 项，请阅读上方 WARN 提示）")
            sys.exit(0)


if __name__ == "__main__":
    main()
