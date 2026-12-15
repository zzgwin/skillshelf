#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
apply_typography.py — Word 字体/字号规格化（用户指定字体与模块字号时使用）

用法:
  python apply_typography.py <docx> [--font "字体名"] [--module "模块[:字体][:字号]" ...]

模块清单（别名自动归一）:
  标题一 / 标题二 / 标题三 / 正文 / 数据表格(表格) / 页码 / 封面主标题 / 封面副标题
  —— 用户指定哪个模块改哪个，未指定的模块一律不动。

字号写法:
  中文字号名（一号/小一/二号/小二/三号/小三/四号/小四/五号/小五/六号/小六/七号/八号）
  或精确磅值（"18pt" / "18磅" / "18"）

核心策略:
  1. 字体: 用户说的字体名原样写入 OOXML（声明式，永不改写）；
     run 层显式 rFonts 四槽全量替换 + 样式层(docDefaults/Normal/Heading) + 主题字体改向。
  2. 字号: 等值替换——先统计各模块当前默认字号(众数)，只替换 sz==默认值的 run；
     封面大字、小注、指标卡大数字等层级字号（!= 默认值）自动原地保护。
  3. 字体缺失: 不拦截、不改写用户字体名；仅在 fontTable 声明 altName 控制降级显示，
     并打印提示（本机预览为替代字体，装有该字体的电脑上打开正常）。
     不自动下载/安装字体（版权+系统变更边界），不做字体嵌入。

执行时机: postprocess_docx.py 之后、check_word.py 终验之前。
"""
import argparse
import re
import subprocess
import sys
import zipfile
from collections import Counter

from docx_utils import stamp_skill_output

W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
A = "http://schemas.openxmlformats.org/drawingml/2006/main"


def w(tag):
    return "{%s}%s" % (W, tag)


# ---------- 常量 ----------

CN_SIZES = {  # 中文字号名 -> 磅
    "一号": 26, "小一": 24, "二号": 22, "小二": 18, "三号": 16, "小三": 15,
    "四号": 14, "小四": 12, "五号": 10.5, "小五": 9, "六号": 7.5,
    "小六": 6.5, "七号": 5.5, "八号": 5,
}
MODULES = ["标题一", "标题二", "标题三", "正文", "数据表格", "页码", "封面主标题", "封面副标题"]
MODULE_ALIAS = {
    "表格": "数据表格", "表": "数据表格", "数据表": "数据表格",
    "标题1": "标题一", "标题2": "标题二", "标题3": "标题三",
    "heading1": "标题一", "heading2": "标题二", "heading3": "标题三",
    "封面标题": "封面主标题", "副标题": "封面副标题",
}
# 常见中文字体中英文双名（检测加速层，非白名单——表外字体走通用模糊匹配）
ALIAS = {
    "仿宋": ["fangsong", "simfang"], "楷体": ["kaiti", "simkai"], "黑体": ["simhei"],
    "宋体": ["simsun", "songti"], "微软雅黑": ["microsoft yahei", "msyh"],
    "等线": ["dengxian"], "华文中宋": ["stzhongsong"], "华文楷体": ["stkaiti"],
}
# 近邻降级表（altName 建议）：命中用表，未命中兜底 DEFAULT_FALLBACK
NEIGHBOR = {
    "仿宋": "宋体", "楷体": "宋体", "黑体": "微软雅黑", "华文中宋": "宋体",
    "方正小标宋": "宋体", "方正小标宋简体": "宋体", "方正小标宋_gbk": "宋体",
}
DEFAULT_FALLBACK = "宋体"
# 转换器常见默认字体（全局 font 指定时的残留校验对象）
LEGACY_FONTS = ["Microsoft YaHei", "微软雅黑", "DengXian", "等线", "Calibri", "Cambria",
                "PingFang SC", "Segoe UI", "Hiragino Sans GB", "Noto Sans SC"]


def parse_size(s):
    """字号写法 -> 半磅值(int)；无法解析返回 None"""
    s = s.strip()
    if s in CN_SIZES:
        pt = CN_SIZES[s]
    else:
        m = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(?:pt|磅|P)?", s, re.I)
        if not m:
            return None
        pt = float(m.group(1))
    v = int(round(pt * 2))
    return v if v > 0 else None


def parse_module_spec(spec_str):
    """'模块[:字体][:字号]' -> (模块名, font, size_halfpoints)；解析失败返回 None"""
    parts = [p.strip() for p in spec_str.split(":") if p.strip()]
    if not parts:
        return None
    name = parts[0]
    name = MODULE_ALIAS.get(name, MODULE_ALIAS.get(name.lower(), name))
    if name not in MODULES:
        return None
    font, size = None, None
    for p in parts[1:]:
        if size is None and parse_size(p) is not None:
            size = parse_size(p)
        elif font is None:
            font = p
        else:
            return None
    if font is None and size is None:
        return None
    return name, font, size


# ---------- 字体检测 ----------

def list_installed_fonts():
    """枚举本机字体族名。优先 GDI InstalledFontCollection（返回应用所见族名），
    失败降级注册表枚举。返回小写名集合。"""
    try:
        ps = ("[Console]::OutputEncoding=[Text.Encoding]::UTF8;"
              "Add-Type -AssemblyName System.Drawing;"
              "(New-Object System.Drawing.Text.InstalledFontCollection).Families"
              " | ForEach-Object { $_.Name }")
        out = subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                             capture_output=True, timeout=30).stdout
        names = {ln.strip().lower() for ln in out.decode("utf-8", "replace").splitlines() if ln.strip()}
        if names:
            return names, "GDI InstalledFontCollection"
    except Exception:
        pass
    # 降级：注册表枚举（条目名形如 "FangSong (TrueType)"，剥后缀）
    names = set()
    try:
        import winreg
        for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            try:
                key = winreg.OpenKey(root, r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts")
            except OSError:
                continue
            i = 0
            while True:
                try:
                    vname, _, _ = winreg.EnumValue(key, i)
                except OSError:
                    break
                i += 1
                vname = re.sub(r"\s*\((?:TrueType|OpenType)\)\s*$", "", vname).strip()
                if vname:
                    names.add(vname.lower())
        if names:
            return names, "注册表枚举"
    except Exception:
        pass
    return set(), "不可用"


def font_missing(user_font, installed):
    """判断用户字体是否未安装：精确/别名/包含匹配，全不中才算缺失"""
    if not user_font or not installed:
        return False if not user_font else None  # None = 无法检测（提示但不拦截）
    u = user_font.strip().lower()
    if u in installed:
        return False
    cands = set(ALIAS.get(user_font.strip(), [])) | set(ALIAS.get(u, []))
    for c in cands:
        if c in installed:
            return False
    for f in installed:
        if len(u) >= 2 and (u in f or f in u):
            return False
    return True


def neighbor_of(user_font):
    """altName 降级建议：内置近邻表 -> 兜底宋体"""
    u = user_font.strip()
    for k, v in NEIGHBOR.items():
        if k.lower() in u.lower() or u.lower() in k.lower():
            return v
    return DEFAULT_FALLBACK


# ---------- OOXML 工具 ----------

def read_docx(path):
    """docx -> {条目名: bytes}，保持顺序"""
    entries = {}
    with zipfile.ZipFile(path, "r") as z:
        for info in z.infolist():
            entries[info.filename] = z.read(info.filename)
    return entries


def write_docx(path, entries):
    """{条目名: bytes} -> docx；条目全部原样写回"""
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in entries.items():
            z.writestr(name, data)


def parse_xml(entries, name):
    if name not in entries:
        return None
    from lxml import etree
    return etree.fromstring(entries[name])


def to_bytes(root):
    from lxml import etree
    return etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)


def build_style_map(styles_root):
    """枚举 styles.xml 实际 styleId（不写死任何 ID）-> {styleId: 模块名}"""
    m = {}
    if styles_root is None:
        return m
    for st in styles_root.iter(w("style")):
        sid = st.get(w("styleId")) or ""
        name_el = st.find(w("name"))
        sname = (name_el.get(w("val")) if name_el is not None else "") or ""
        key = (sid + " " + sname).lower()
        if "heading 1" in key or "heading1" in key or sname == "标题 1":
            m[sid] = "标题一"
        elif "heading 2" in key or "heading2" in key or sname == "标题 2":
            m[sid] = "标题二"
        elif "heading 3" in key or "heading3" in key or sname == "标题 3":
            m[sid] = "标题三"
        elif sname.lower() == "normal" or sname == "正文":
            m[sid] = "正文"
    return m


def set_rfonts(rpr, font):
    """rPr 内 rFonts 四槽统一设为 font（无 rFonts 则新建，插在 rPr 首位）"""
    rf = rpr.find(w("rFonts"))
    if rf is None:
        rf = rpr.makeelement(w("rFonts"), {})
        rpr.insert(0, rf)
    for attr in ("ascii", "hAnsi", "eastAsia", "cs"):
        rf.set(w(attr), font)
    # 主题引用属性会绕过显式设置，必须清除
    for attr in ("asciiTheme", "hAnsiTheme", "eastAsiaTheme", "cstheme"):
        rf.attrib.pop(w(attr), None)


def run_sz(run_rpr):
    if run_rpr is None:
        return None
    el = run_rpr.find(w("sz"))
    try:
        return int(el.get(w("val"))) if el is not None else None
    except ValueError:
        return None


def set_sz(run_rpr, halfpoints):
    el = run_rpr.find(w("sz"))
    if el is not None:
        el.set(w("val"), str(halfpoints))
    # szCs 同步，保证复杂文种槽位一致
    cs = run_rpr.find(w("szCs"))
    if cs is not None:
        cs.set(w("val"), str(halfpoints))


# ---------- 主流程 ----------

def main():
    ap = argparse.ArgumentParser(description="Word 字体/字号规格化（产物级 OOXML 处理）")
    ap.add_argument("docx")
    ap.add_argument("--font", help='全局字体名，原样写入（如 "仿宋"）')
    ap.add_argument("--module", action="append", nargs="+", default=[],
                    help='模块规格，如 "标题一:小二" / "正文:仿宋:小四"，可空格连传或多次传入')
    args = ap.parse_args()

    # ---- 参数解析 ----
    global_font = args.font.strip() if args.font else None
    spec = {}  # 模块名 -> {"font":..., "size":...}
    for group in args.module:
        for s in group:
            parsed = parse_module_spec(s)
            if not parsed:
                print(f"[FAIL] 无法解析模块规格: {s}（可用模块: {'/'.join(MODULES)}；"
                      f"格式: 模块:字体:字号，后两项至少一项，字号支持中文字号名或磅值）")
                sys.exit(2)
            name, f, sz = parsed
            spec[name] = {"font": f, "size": sz}
    if not global_font and not spec:
        print("[FAIL] --font 与 --module 至少提供一项")
        sys.exit(2)

    # ---- 字体检测（只提示，不拦截） ----
    installed, src = list_installed_fonts()
    miss = None
    fonts_to_check = {global_font} | {v["font"] for v in spec.values() if v["font"]}
    missing_fonts = []
    for f in fonts_to_check:
        if font_missing(f, installed):
            missing_fonts.append(f)
    if installed:
        print(f"[INFO] 字体检测来源: {src}（共 {len(installed)} 族）")
    else:
        print("[WARN] 本机字体枚举不可用，跳过存在性检测（不影响写入）")

    # ---- 解包 ----
    entries = read_docx(args.docx)
    n_in = len(entries)
    doc = parse_xml(entries, "word/document.xml")
    styles = parse_xml(entries, "word/styles.xml")
    if doc is None or styles is None:
        print("[FAIL] 非法 docx：缺少 word/document.xml 或 word/styles.xml")
        sys.exit(2)

    style_map = build_style_map(styles)

    # ---- document.xml 段落归集（模块判定 + sz 分布统计） ----
    body = doc.find(w("body"))
    all_tbls = body.findall(w("tbl")) if body is not None else []
    cover_tbl = all_tbls[0] if all_tbls else None
    data_tbls = set()
    for tbl in all_tbls:
        if any(True for _ in tbl.iter(w("tblHeader"))):
            data_tbls.add(id(tbl))
    if cover_tbl is not None and id(cover_tbl) in data_tbls:
        data_tbls.discard(id(cover_tbl))  # 封面表不算数据表

    def module_of(p):
        anc = next(p.iterancestors(w("tbl")), None)
        if anc is not None:
            if anc is cover_tbl:
                return "封面"
            if id(anc) in data_tbls:
                return "数据表格"
        pstyle = p.find(w("pPr") + "/" + w("pStyle"))
        sid = pstyle.get(w("val")) if pstyle is not None else ""
        if sid in style_map and style_map[sid].startswith("标题"):
            return style_map[sid]
        return "正文"

    # sz 分布：模块 -> Counter{sz: run 数}
    dist = {m: Counter() for m in MODULES}
    cover_dist = Counter()
    for p in doc.iter(w("p")):
        mod = module_of(p)
        for r in p.iter(w("r")):
            szv = run_sz(r.find(w("rPr")))
            if szv:
                if mod == "封面":
                    cover_dist[szv] += 1
                elif mod in dist:
                    dist[mod][szv] += 1

    old_sz = {m: (dist[m].most_common(1)[0][0] if dist[m] else None) for m in MODULES}
    # 封面主标题=封面表内最大字号；副标题=次大字号（按 sz 数值降序，禁止按数量排序）
    cover_sorted = sorted(cover_dist.keys(), key=lambda x: int(x), reverse=True)
    old_sz["封面主标题"] = int(cover_sorted[0]) if cover_sorted else None
    old_sz["封面副标题"] = int(cover_sorted[1]) if len(cover_sorted) > 1 else None
    if old_sz["封面主标题"] and old_sz["封面主标题"] == old_sz["封面副标题"]:
        old_sz["封面副标题"] = None

    # ---- 字号等值替换 + 字体替换（document.xml） ----
    replaced = Counter()
    font_replaced = 0
    for p in doc.iter(w("p")):
        mod = module_of(p)
        for r in p.iter(w("r")):
            rpr = r.find(w("rPr"))
            # 字体：模块字体 > 全局字体
            target_font = None
            if mod == "封面":
                target_font = global_font
            elif mod in spec and spec[mod]["font"]:
                target_font = spec[mod]["font"]
            else:
                target_font = global_font
            if target_font:
                if rpr is None:
                    rpr = r.makeelement(w("rPr"), {})
                    r.insert(0, rpr)
                set_rfonts(rpr, target_font)
                font_replaced += 1
            # 字号：等值替换（封面主/副标题按各自 old 值）
            if mod == "封面":
                for m in ("封面主标题", "封面副标题"):
                    if m in spec and spec[m]["size"] and old_sz[m] and run_sz(rpr) == old_sz[m]:
                        set_sz(rpr, spec[m]["size"])
                        replaced[m] += 1
            elif mod in spec and spec[mod]["size"] and old_sz.get(mod) and run_sz(rpr) == old_sz[mod]:
                set_sz(rpr, spec[mod]["size"])
                replaced[mod] += 1

    # ---- footer / header（页码模块） ----
    footer_names = [n for n in entries if re.match(r"word/(footer|header)\d*\.xml$", n)]
    footer_old_sz = None
    for fname in footer_names:
        root = parse_xml(entries, fname)
        if root is None:
            continue
        for p in root.iter(w("p")):
            for r in p.iter(w("r")):
                rpr = r.find(w("rPr"))
                f = (spec.get("页码", {}).get("font")) or global_font
                if f:
                    if rpr is None:
                        rpr = r.makeelement(w("rPr"), {})
                        r.insert(0, rpr)
                    set_rfonts(rpr, f)
                if "页码" in spec and spec["页码"]["size"]:
                    if footer_old_sz is None:
                        footer_old_sz = run_sz(rpr)
                    if run_sz(rpr) == footer_old_sz:
                        set_sz(rpr, spec["页码"]["size"])
                        replaced["页码"] += 1
        entries[fname] = to_bytes(root)

    # ---- styles.xml（样式层：模块字体 + 模块字号 + docDefaults） ----
    styles_touched = []
    if styles is not None:
        for st in styles.iter(w("style")):
            sid = st.get(w("styleId")) or ""
            mod = style_map.get(sid)
            if not mod:
                continue
            rpr = st.find(w("rPr"))
            if rpr is None:
                continue
            f = (spec.get(mod, {}).get("font")) or global_font
            if f:
                set_rfonts(rpr, f)
            if mod in spec and spec[mod]["size"]:
                # 样式层是模块默认定义，用户指定了就无条件改（等值保护仅限 run 层）
                set_sz(rpr, spec[mod]["size"])
                styles_touched.append(f"{mod}:{spec[mod]['size']}")
        # docDefaults
        dd = styles.find(w("docDefaults") + "/" + w("rPrDefault") + "/" + w("rPr"))
        if dd is not None and global_font:
            set_rfonts(dd, global_font)
        entries["word/styles.xml"] = to_bytes(styles)

    # ---- theme1.xml（主题字体改向，仅全局字体） ----
    for name in [n for n in entries if re.match(r"word/theme/theme\d+\.xml$", n)]:
        root = parse_xml(entries, name)
        if root is None or not global_font:
            continue
        ns = {"a": A}
        for tag in ("latin", "ea", "cs"):
            for el in root.iter("{%s}%s" % (A, tag)):
                if el.get("typeface"):
                    el.set("typeface", global_font)
        entries[name] = to_bytes(root)

    # ---- fontTable.xml（字体条目补齐 + altName 降级） ----
    ft_name = "word/fontTable.xml"
    if ft_name in entries:
        from lxml import etree
        ft = parse_xml(entries, ft_name)
        if ft is not None:
            needed = {f for f in fonts_to_check if f}
            for f in needed:
                el = None
                for font_el in ft.iter(w("font")):
                    if font_el.get(w("name")) == f:
                        el = font_el
                        break
                if el is None:  # 条目不存在则新增
                    el = ft.makeelement(w("font"), {w("name"): f})
                    ft.append(el)
                if f in missing_fonts:  # 缺失字体写 altName 控制降级显示
                    if el.find(w("altName")) is None:
                        alt = el.makeelement(w("altName"), {w("val"): neighbor_of(f)})
                        el.insert(0, alt)
            entries[ft_name] = to_bytes(ft)

    entries["word/document.xml"] = to_bytes(doc)

    # ---- 残留校验（仅全局字体指定时，检查 document/styles/footer） ----
    if global_font:
        legacy_hit = []
        check_map = {"word/document.xml": to_bytes(doc), "word/styles.xml": to_bytes(styles)}
        for fname in footer_names:
            if fname in entries:
                check_map[fname] = entries[fname]
        for name, data in check_map.items():
            for lf in LEGACY_FONTS:
                if lf.encode("utf-8") in data:
                    legacy_hit.append((name, lf))
        if legacy_hit:
            print(f"[WARN] 旧字体残留 {len(legacy_hit)} 处: {legacy_hit[:8]}")
        else:
            print("[PASS] 旧字体残留: 0（document/styles/footer 已清零）")

    # ---- 打包 + 对账 + 试开 ----
    write_docx(args.docx, entries)
    verify = read_docx(args.docx)
    if len(verify) != n_in or set(verify) != set(entries):
        print(f"[FAIL] 打包条目对账失败: 解包 {n_in} 条 vs 打包 {len(verify)} 条")
        sys.exit(1)
    try:
        from docx import Document
        Document(args.docx)
        print("[PASS] 结构校验: python-docx 试开成功")
    except Exception as e:
        print(f"[FAIL] 结构校验: python-docx 试开失败: {e}")
        sys.exit(1)

    # 产物盖章（收尾补盖，保最后修改者=本技能管线；覆盖同名产物前
    # stamp_check.py 依此判断是否被人工保存过。见 scripts-guide.md 产物盖章纪律）
    try:
        stamp_skill_output(args.docx)
        print("[OK] 产物盖章完成 (lastModifiedBy=html-generator)")
    except Exception as e:
        print(f"[WARN] 产物盖章失败（下次重转该产物可能误报 [DRIFT]）: {e}")

    # ---- 报告 ----
    print("-" * 60)
    print("模块字号处理统计（等值替换 old→new，替换 run 数）:")
    for m in MODULES:
        tag = f"{m}(old={old_sz[m]})"
        if m in spec and spec[m]["size"]:
            print(f"  [改] {tag} -> {spec[m]['size']} 半磅({spec[m]['size']/2:g}pt)，"
                  f"替换 {replaced.get(m, 0)} 个 run（样式层已同步）")
        else:
            print(f"  [保持] {tag}（未指定，不动）")
    if styles_touched:
        print(f"[INFO] 样式层已改: {', '.join(sorted(set(styles_touched)))}")
    if font_replaced:
        print(f"[INFO] 字体写入: document.xml 中 {font_replaced} 个 run 已设置为目标字体")
    for f in missing_fonts:
        print(f"[提示] 本机未安装字体 [{f}]：文档字体名已按您的要求原样写入；"
              f"本机预览将按降级字体 [{neighbor_of(f)}] 显示，在装有 [{f}] 的电脑上打开即为原样。"
              f"（不会自动下载/安装字体）")
    if any(v["size"] for v in spec.values()):
        print("[提醒] 字号已变更，可能引起页数漂移——请运行 check_word.py --expected-pages 复查页数")
    print("[OK] 字体/字号规格化完成:", args.docx)


if __name__ == "__main__":
    main()
