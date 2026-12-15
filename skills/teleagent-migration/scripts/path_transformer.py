# -*- coding: utf-8 -*-
"""
path_transformer.py —— 绝对路径处理（方案 九 章）
- 自动转换矩阵（9.2）：账号数据根/配置根（DB 文本与 JSON 文件）、
  skills-metadata / experts-metadata 的 location、scheduler-daemon-state 的 dbPath、
  工作空间核心引用（session.directory / project.worktree，同一 DB 事务内改写）
- 需用户处理的路径（9.3）：工作空间目标目录、MCP command/env、Skill 硬编码路径、
  自定义 Tool/Plugin 路径
- 工作空间目标路径确认流程（9.4）：7 种歧义场景检测；用户三选一：
  新目标目录 / 备份后整体替换 / 取消该工作空间
"""
import sys
import os
import re
import json
import sqlite3
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (emit, error_item, BLOCKING, RECOVERABLE, normalize_path,
                     norm_key, is_within, read_json_file, write_json_file, IS_WINDOWS)
import db_snapshot

# 绝对路径识别（跨平台：盘符 / /Users / ~ / /home / /Volumes 等）
# 2026-10-19 第三轮实机反馈加固（URL/路径列表防误报，治 3 条 missing 误报）：
#   ① (?<![A-Za-z]) 负向后行——URL 方案头防护：https://ai.x/v1 的 "s://" 不再当盘符路径
#     （协议字母前必是 ASCII 字母；真路径前是行首/引号/空白/=/等，不冲突）；
#     x.com/Users/john 也不再当 posix 家目录。
#   ② 尾类追加 ; : ——列表分隔符不是路径字符：Windows PATH "C:\a;C:\b;${PATH}"
#     按 ; 分段逐个提取（真目录都登记，${PATH} 宏不登记）；posix PATH "/opt/x:/usr/bin"
#     按 : 分段（NTFS 文件名本就禁止 :、posix 路径不会以 : 续段，真路径不会误截）。
ABS_PATH_RE = re.compile(
    r'(?<![A-Za-z])(?:[A-Za-z]:[\\/][^\s"\',;:，。；）)]+|/(?:Users|home|Volumes|mnt|opt|root|tmp|var)/[^\s"\',;:，。；）)]+|~[/\\][^\s"\',;:，。；）)]+)'
)

# 锚点替换后“路径尾巴”的边界字符（空白/引号/逗号/分号/括号等）：替换段之后的连续
# 路径段到这些字符为止，跨平台归一分割符时不误伤后续内容（如 PATH 环境变量的 ${PATH}）
_PATH_TAIL_STOP = set(' \t\r\n"\'`，、。；）)】》}>&|')


# ---------------------------------------------------------------------------
# 工作空间目标路径建议与歧义检测（方案 9.4 七种场景）
# ---------------------------------------------------------------------------
def _source_tail(source_path, source_platform):
    """提取跨平台映射用的尾部路径（/Users/<u>/proj → proj；C:\\a\\proj → proj）。"""
    src = normalize_path(source_path)
    if not src:
        return None
    if source_platform == 'win32':
        # 必须按"源平台"切盘符：用运行平台的 os.path.splitdrive 在 macOS/Linux 上
        # 识别不了 C: 盘符（实测返回 ('', 'C:/…')），尾部会多带一段旧用户名
        import ntpath
        no_drive = ntpath.splitdrive(src)[1].strip('/')
        parts = [p for p in no_drive.split('/') if p]
        # 取最后两段（若多于两段），避免只取到盘符
        return '/'.join(parts[-2:]) if len(parts) >= 2 else (parts[0] if parts else None)
    parts = [p for p in src.split('/') if p]
    # /Users/<user>/<proj>… 或 /home/<user>/<proj>…：跳过家目录前缀，取剩余
    if len(parts) >= 3 and parts[0].lower() in ('users', 'home'):
        return '/'.join(parts[2:]) or None
    if len(parts) >= 2:
        return '/'.join(parts[-2:])
    return parts[-1] if parts else None


def _pick_drive():
    """Windows：从已有可写盘符中选一个（C 优先），跨平台映射用。非 Windows 返回 'C:'。"""
    if sys.platform != 'win32':
        return 'C:'
    import string
    import ctypes
    bitmask = ctypes.windll.kernel32.GetLogicalDrives()
    drives = [letter for i, letter in enumerate(string.ascii_uppercase) if bitmask & (1 << i)]
    return ('C:' if 'C' in drives else (drives[0] + ':' if drives else 'C:'))


def suggest_workspace_target(source_path, source_platform, target_platform,
                             default_ws_dir=None, source_default_ws=None,
                             source_home=None, target_home=None,
                             source_data_root=None, target_data_root=None):
    """
    计算建议目标路径（跨设备给"换算成目标设备"的默认建议，用户可确认或改，而非从零指定）：
    按优先级匹配，把源路径"翻译"到目标设备对应的位置：
      1. 默认工作空间（源默认工作空间路径 → 目标默认工作空间目录）
      2. 家目录对齐（源用户目录下 → 目标用户目录下，治"旧机用户名残留"）
      3. 数据根对齐（源数据根下 → 目标数据根下）
      4. 同平台且不在设备用户目录/数据根下：沿用源路径（盘符/占用由 detect_path_issues 兜底）
      5. 跨平台 → Windows：建议落到已有盘符 + 源项目尾路径
      6. 跨平台 → macOS/Linux：建议映射到目标主目录 + 源项目尾路径
    返回 (建议路径, reason)；reason 说明映射方式，均可在确认页被用户修改。
    """
    src = normalize_path(source_path)

    # 1) 默认工作空间：必须用"源设备当时的默认工作空间路径"判断（不得用目标默认目录比较，
    #    否则跨设备用户名不同永不命中 → 掉进"同平台沿用源路径"把默认空间也落到旧机路径）
    if default_ws_dir and source_default_ws \
            and norm_key(src) == norm_key(source_default_ws):
        return str(default_ws_dir), "默认工作空间：映射到目标设备默认工作空间目录（建议）"

    # 2) 家目录对齐（跨设备同平台最常见：C:\\Users\\issuser\\proj → C:\\Users\\<新用户>\\proj）
    if source_home and target_home:
        aligned = _prefix_align(src, source_home, target_home)
        if aligned is not None:
            return aligned, (f"跨设备路径对齐：源路径在用户目录下，已映射到目标设备用户目录 "
                             f"（{aligned}）；可改用其它目录")

    # 3) 数据根对齐
    if source_data_root and target_data_root:
        aligned = _prefix_align(src, source_data_root, target_data_root)
        if aligned is not None:
            return aligned, "跨设备路径对齐：源路径在数据根下，已映射到目标设备数据根（可改用其它目录）"

    # 4) 同平台：沿用源路径
    if source_platform == target_platform:
        return source_path, "同平台：沿用源路径"

    tail = _source_tail(src, source_platform) or 'workspace'
    if target_platform == 'win32':
        # 落到目标用户目录下（有家目录信息时），不再堆在盘符根
        base = normalize_path(target_home or str(Path.home()))
        if base and re.match(r'^[A-Za-z]:', base):
            suggested = str(Path(base).joinpath(*[p for p in tail.split('/') if p]))
            return suggested, (f"跨平台导入 Windows：建议落到目标用户目录下 {suggested}"
                               "（源路径无法直接对应，取项目尾路径；可改用其它盘符/目录）")
        drive = _pick_drive()
        suggested = f"{drive}\\{tail.replace('/', chr(92))}"
        return suggested, (f"跨平台导入 Windows：建议落到 {suggested}"
                           f"（源路径无法直接对应，默认取 {drive} 与项目尾路径；可改用其它盘符/目录）")
    # → macOS / Linux：映射到目标主目录
    return str(Path(target_home or Path.home()) / tail), \
        (f"跨平台：建议映射到目标设备主目录下 {tail}（可改用其它目标目录）")


def derive_source_home(data_root):
    """从源数据根反推源设备家目录（对缺少 sourceHome 字段的存量包生效）。
    TeleAgent 数据根固定为 <家目录>/.local/share/TeleAgent（XDG，三平台一致），
    按该规则截断；兼容 Users/<名> 与 home/<名> 结构。推不出返回 None（回退数据根对齐）。"""
    if not data_root:
        return None
    s = normalize_path(data_root)
    i = s.lower().find('/.local/share/')
    if i > 0:
        return s[:i]
    parts = [p for p in s.split('/') if p]
    for idx, seg in enumerate(parts):
        if seg.lower() in ('users', 'home') and idx + 1 < len(parts):
            head = '/'.join(parts[:idx + 2])
            return head if idx > 0 else '/' + head
    return None


def _prefix_align(src, old_prefix, new_prefix):
    """src 落在 old_prefix 下时，把前缀替换为 new_prefix 返回；否则返回 None。
    前缀比较用大小写不敏感 key（Windows），切片用规范化原串，避免跨盘符误判。"""
    n_old = normalize_path(old_prefix)
    if not n_old or not norm_key(src).startswith(norm_key(n_old) + '/'):
        return None
    tail = src[len(n_old):].lstrip('/')
    return str(Path(new_prefix).joinpath(tail)) if tail else str(Path(new_prefix))


def detect_path_issues(source_path, target_path, existing_targets=None, target_platform=None):
    """
    7 种歧义场景检测（方案 9.4）。返回问题列表 [{type, message}]：
    1 源/目标平台不同 2 Windows 盘符缺失 3 目录已存在且非空
    4 大小写碰撞/保留名/非法字符/路径长度 5 多个工作空间映射到同一目标
    6 与账号数据冲突 7 不可写/容量不足（不可写在此检测，容量在预检）
    """
    issues = []
    tp = Path(target_path) if target_path else None
    if tp is None:
        issues.append({"type": "crossPlatform",
                       "message": "源平台与目标平台不同，路径语法无法直接对应，请指定目标目录"})
        return issues
    if target_platform == 'win32' or sys.platform == 'win32':
        m = re.match(r'^([A-Za-z]):', str(tp))
        if not m:
            issues.append({"type": "noDrive",
                           "message": f"目标路径缺少盘符: {tp}（Windows 需要盘符）"})
        else:
            import string
            import ctypes
            drives = []
            bitmask = ctypes.windll.kernel32.GetLogicalDrives() if sys.platform == 'win32' else 0
            if sys.platform == 'win32':
                for i, letter in enumerate(string.ascii_uppercase):
                    if bitmask & (1 << i):
                        drives.append(letter)
            if sys.platform == 'win32' and m.group(1).upper() not in drives:
                issues.append({"type": "driveMissing",
                               "message": f"目标设备不存在盘符 {m.group(1).upper()}:，请重新指定"})
    if tp.exists():
        if not tp.is_dir():
            issues.append({"type": "notDir",
                           "message": f"目标路径已存在且不是目录: {tp}"})
        else:
            try:
                non_empty = any(tp.iterdir())
            except OSError:
                non_empty = True
            if non_empty:
                issues.append({"type": "occupied",
                               "message": f"目标目录已存在非空内容: {tp}。"
                                          "可选：指定新目录，或选择「备份后整体替换」"})
    # 大小写碰撞/保留名/非法字符/长度
    if sys.platform == 'win32' or target_platform == 'win32':
        for part in tp.parts:
            stem = part.split('.')[0].upper()
            reserved = {'CON', 'PRN', 'AUX', 'NUL'} | {f'COM{i}' for i in range(1, 10)} | {f'LPT{i}' for i in range(1, 10)}
            if stem in reserved:
                issues.append({"type": "reservedName",
                               "message": f"目标路径包含 Windows 保留名: {part}"})
        # 非法字符检测：排除盘符冒号（os.path.splitdrive）
        no_drive = os.path.splitdrive(str(tp))[1]
        if re.search(r'[<>:"|?*]', no_drive[1:] if no_drive else no_drive):
            issues.append({"type": "illegalChar", "message": f"目标路径含非法字符: {tp}"})
        if len(str(tp)) > 240:
            issues.append({"type": "longPath",
                           "message": f"目标路径过长（{len(str(tp))} 字符，Windows 建议 ≤240）"})
    if existing_targets:
        for other_sid, other_path in existing_targets.items():
            if other_path and norm_key(other_path) == norm_key(str(tp)):
                issues.append({"type": "duplicateMapping",
                               "message": f"多个源工作空间被映射到同一目标目录: {tp}"})
            elif other_path and (is_within(tp, other_path) or is_within(other_path, tp)):
                issues.append({"type": "nestedMapping",
                               "message": f"目标目录与其他工作空间目标互相嵌套: {tp} 与 {other_path}"})
    return issues


# ---------------------------------------------------------------------------
# 配置/技能路径扫描（方案 9.3）
# ---------------------------------------------------------------------------
def scan_mcp_paths(cfg_json: dict):
    """扫描主配置中 MCP 的本地绝对路径。
    按实测结构（本机 TeleAgent.jsonc）：顶层键为 mcp（兼容旧键 mcpServers）；
    command 为字符串或数组（如 ["node", "C:\\…\\mcp-server.js"]）；
    环境变量键为 environment（兼容 env）。返回 [{kind, server, path, message}]。"""
    findings = []
    servers = cfg_json.get('mcp') or cfg_json.get('mcpServers') or {}
    if not isinstance(servers, dict):
        return findings
    for name, srv in servers.items():
        if not isinstance(srv, dict):
            continue
        cmd = srv.get('command')
        cmds = [cmd] if isinstance(cmd, str) else \
            ([str(x) for x in cmd if isinstance(x, str)] if isinstance(cmd, list) else [])
        for c in cmds:
            if ABS_PATH_RE.match(c):
                findings.append({"kind": "mcpCommand", "server": name,
                                 "path": c,
                                 "message": f"MCP 服务器「{name}」的 command 使用绝对路径: {c}"})
                break
        env = srv.get('environment') or srv.get('env') or {}
        if isinstance(env, dict):
            for k, v in env.items():
                if isinstance(v, str) and ABS_PATH_RE.search(v):
                    findings.append({"kind": "mcpEnv", "server": name, "key": k,
                                     "path": v,
                                     "message": f"MCP「{name}」环境变量 {k} 含本地路径: {v}"})
                    break
    return findings


def scan_text_paths_in_dir(root: Path, max_files=2000):
    """扫描账号 Skill 文本配置中的绝对路径（可识别的账号根路径可自动改写）。"""
    findings = []
    if not root.is_dir():
        return findings
    count = 0
    for f in root.rglob('*'):
        if count >= max_files:
            break
        if not f.is_file() or f.suffix.lower() not in ('.md', '.json', '.jsonc', '.txt', '.py', '.yaml', '.yml'):
            continue
        count += 1
        try:
            text = f.read_text(encoding='utf-8', errors='replace')
        except OSError:
            continue
        for m in ABS_PATH_RE.finditer(text):
            findings.append({"kind": "skillText", "file": str(f.relative_to(root)),
                             "path": m.group(0)[:200]})
            if len(findings) >= 50:
                return findings
    return findings


# ---------------------------------------------------------------------------
# 自动重写（导入第一段，暂存区内执行；方案 9.2 自动转换矩阵）
# ---------------------------------------------------------------------------
def _sep_for(platform):
    """平台原生分隔符：win32 → 反斜杠，其余 → 正斜杠。"""
    return chr(92) if (platform or sys.platform) == 'win32' else '/'


def _native_join(base, parts, platform):
    """按目标平台原生分隔符拼接路径（跨平台迁移的落点必须用目标机分隔符）。"""
    sep = _sep_for(platform)
    return str(base) + sep + sep.join(str(p) for p in parts)


def _pair_forms(old, new):
    """构建一个锚点的多种文本形态对：原样分隔符 / 正斜杠 / JSON 双反斜杠转义，
    Windows 追加小写形态（值/文件里大 小写混合时也能命中，新值保持原样大小写）。
    同形态去重；形态间互不覆盖（顺序保证先长锚点后短锚点由调用方排序）。"""
    pairs = []
    seen = set()

    def _add(o, n):
        if not o or not n or o == n or o in seen:
            return
        seen.add(o)
        pairs.append((o, n))

    o_raw, n_raw = str(old), str(new)
    o_norm = normalize_path(o_raw) or o_raw
    n_norm = normalize_path(n_raw) or n_raw
    _add(o_raw, n_raw)
    if o_norm != o_raw:
        _add(o_norm, n_norm)
    o_esc, n_esc = o_raw.replace('\\', '\\\\'), n_raw.replace('\\', '\\\\')
    if o_esc != o_raw:
        _add(o_esc, n_esc)
    if IS_WINDOWS:
        _add(o_raw.lower(), n_raw)
        _add(o_norm.lower(), n_norm)
        _add(o_esc.lower(), n_esc)
    return pairs


def _sorted_pairs(flat_map):
    """锚点替换顺序：长键优先（源家目录最短，必须最后尝试，防止短前缀截胡长锚点的尾巴）。"""
    return sorted(((o, n) for o, n in flat_map.items() if o), key=lambda x: -len(x[0]))


def build_auto_rewrite_map(manifest, target_data_root: Path, target_config_root: Path,
                           device_data_root=None, target_home=None, source_home=None):
    """构建两套重写映射，返回 (config_map, db_map)——A 级隔离：历史记录不改。

    config_map【设备/账号定位类文件专用】skills-metadata.json、嵌套专家包
      skills-metadata.json、experts-metadata.json、TeleAgent.jsonc：
        锚点 = 账号数据根 + 账号配置根 + 设备数据根 + 源家目录→目标家目录；
        形态 = 原样 / 正斜杠 / JSON 双反斜杠转义 / Windows 小写（见 _pair_forms）。
    db_map【DB(part.data) 与其余 JSON 值级兜底专用】只含前三类账号/设备根锚点，
      与历史行为一致；【绝不登记 sourceHome】——历史会话正文里的旧家目录路径
      属于历史记录，不得改写（每日日志同理，.md 不在任何通道内）。

    两条硬规则（2026-10-19 路径改写缺陷回归，实机 38+8+2 处残留根因）：
    1) dataRoot 的目标必须是设备数据根本体 device_data_root（如 .../TeleAgent），
       不得用账号数据根的 parent 凑（parent 是 .../TeleAgent/users，会把 runtimes
       等设备路径错映到 users 层）；device_data_root 为必传参数，禁止单点回退。
    2) JSON 文本层路径是双反斜杠转义形态（"C:\\\\Users\\\\..."），单反斜杠键
       在文本层永远匹配不上——必须登记转义形态（_pair_forms 已内置）。"""
    src = manifest.get('source', {})
    if device_data_root is None:
        raise ValueError("build_auto_rewrite_map 需要 device_data_root（设备数据根本体，"
                         "如 .../TeleAgent）。不得用账号数据根 parent 推导——"
                         "那是 2026-10-19 修复前的错位映射（错映到 .../users 层）")
    sh = source_home or src.get('sourceHome') or derive_source_home(src.get('dataRoot'))
    config_map, db_map = {}, {}
    core_pairs = [
        (src.get('accountDataRoot'), str(target_data_root)),
        (src.get('accountConfigRoot'), str(target_config_root)),
        (src.get('dataRoot'), str(device_data_root)),
    ]
    for old, new in core_pairs:
        if not (old and new):
            continue
        if norm_key(old) == norm_key(new):
            # 恒等锚点跳过：替换无意义，且某些形态对（小写→原样）会在
            # while 循环里无限命中（实机 E2E 死循环根因，2026-10-19）
            continue
        for o, n in _pair_forms(old, new):
            config_map.setdefault(o, n)
        # db_channel 保留历史双形态约定（规范化正斜杠 + 原样），db_snapshot
        # 的双分隔符替换依赖该形态
        db_map.setdefault(normalize_path(old), normalize_path(new))
        db_map.setdefault(str(old), str(new))
    if sh and target_home:
        # 仅 config_map：源家目录 → 目标家目录（DB/历史通道禁入，防历史被改）。
        # 恒等锚点整体跳过（同用户名跨机迁入/同机测试环境）：旧小写形态 vs 新原样
        # 形态字符串不同→替换后小写形态仍命中→无限替换（E2E 实测死循环根因）
        if norm_key(sh) != norm_key(target_home):
            for o, n in _pair_forms(sh, str(target_home)):
                config_map.setdefault(o, n)
    return config_map, db_map


def build_functional_extra(source_home, target_home):
    """功能字段改写通道的补充锚点：{源家目录: 目标家目录}（可能为空 dict）。

    为什么需要它（2026-10-26 终检对称律）：残留终检的 anchors 含源家目录，
    而改写通道 db_map 按 A 级隔离禁登 sourceHome、ws_map 只含已随包工作区
    ——功能字段（session.directory / project.worktree / todo.content /
    jobs.project_path 等）里位于源家目录下、又不属于任何已随包工作区的路径，
    两头不靠，落库即成“改不中但终检报红”死区（27163 实测：session.directory
    9 行 + jobs.project_path 1 行）。

    使用纪律：本映射【只允许】喂给功能表通道——apply_db_rewrites
    (functional_extra=...) / scheduler / im-service 的
    replace_text_paths_all_tables；严禁进入 part.data 历史正文通道
    （replace_text_paths_in_db 只吃 db_map，历史记录不改是硬规则）。

    恒等场景（同用户名跨机，norm_key 相等）返回 {}——沿用
    build_auto_rewrite_map 的恒等跳过纪律，杜绝小写形态无限替换与无效自改。
    """
    if not (source_home and target_home):
        return {}
    if norm_key(source_home) == norm_key(target_home):
        return {}
    return {str(source_home): str(target_home)}


def _relayout_to_sep(s, sep):
    """分隔符重排（跨平台归一用）：缩转义（成对反斜杠折半）→ 统一正斜杠 →
    折叠重复斜杠 → 重组为 sep。值层 sep=单反斜杠（win）/正斜杠；文本层
    win 需传双反斜杠转义形态。"""
    u = s.replace('\\\\', '\\').replace('\\', '/')
    while '//' in u:
        u = u.replace('//', '/')
    return u.replace('/', sep)


def _find_anchor(value, anchor):
    """值内查找锚点：Windows 大小写不敏感，其余平台区分。返回起始索引或 None。"""
    if not anchor:
        return None
    if IS_WINDOWS:
        return value.lower().find(anchor.lower())
    return value.find(anchor)


def _rewrite_value_forms(value, flat_map, target_platform):
    """值级锚点重写（JSON 解析后的单值，无转义层）：
    flat_map {源形态: 目标形态} 多形态匹配（长锚点优先）；
    命中后对替换段之后的连续路径尾巴做分隔符归一（跨平台迁移时尾巴不再携带
    源平台分隔符，治"/Users/新/…\\skills\\SKILL.md"混合斜杠）；同平台时恒等。
    返回 (新值, 是否命中)。"""
    if not isinstance(value, str) or not value or not flat_map:
        return value, False
    sep = _sep_for(target_platform)
    out = value
    hit_any = False
    for o, n in _sorted_pairs(flat_map):
        while True:
            i = _find_anchor(out, o)
            if i < 0:
                break
            end = i + len(o)
            t_end = end
            while t_end < len(out) and out[t_end] not in _PATH_TAIL_STOP:
                t_end += 1
            tail = out[end:t_end]
            unified = tail.replace('\\', '/')
            while '//' in unified:
                unified = unified.replace('//', '/')
            if sep == chr(92):
                unified = unified.replace('/', '\\')
            new_out = out[:i] + _relayout_to_sep(n, sep) + unified + out[t_end:]
            if new_out == out:
                break  # 进度保证：替换无变化则终止，杜绝无限命中
            out = new_out
            hit_any = True
            if t_end - end > 20000 or len(out) > 10_000_000:
                break  # 双保险：异常长尾巴/异常膨胀不应出现在真实数据
    return out, hit_any


def rewrite_jsonc_text(text, flat_map, source_platform, target_platform):
    """TeleAgent.jsonc 文本级重写：保留注释与原格式（不解析重排）。
    多形态纯文本替换（含 JSON 转义双反斜杠/小写）——治单反斜杠键在
    "C:\\\\Users\\\\..."文本层永不命中的转义盲区；
    跨平台时替换段（锚点 + 尾巴）分隔符归一到目标平台；同平台恒等替换。
    返回 (新文本, 命中次数)。"""
    if not text or not flat_map:
        return text, 0
    cross = (source_platform or sys.platform) != (target_platform or sys.platform)
    out = text
    hits = 0
    for o, n in _sorted_pairs(flat_map):
        while True:
            i = _find_anchor(out, o)
            if i < 0:
                break
            prev_snapshot = out
            end = i + len(o)
            t_end = end
            while t_end < len(out) and out[t_end] not in _PATH_TAIL_STOP:
                t_end += 1
            tail = out[end:t_end]
            if cross:
                # 跨平台：按目标平台文本层形态重建整段（锚点段 + 尾巴一并归一）。
                # win32 目标 → JSON 转义双反斜杠；posix 目标 → 正斜杠
                t_sep = '\\\\' if target_platform == 'win32' else '/'
                span = _relayout_to_sep(n, t_sep)
                if tail:
                    span += _relayout_to_sep(tail, t_sep)
                out = out[:i] + span + out[t_end:]
            else:
                # 同平台：只替换锚点区 [i:end)，锚点后内容（含尾巴）从 end 原样接续。
                # 不得用 out[t_end:]（会把 [end,t_end) 尾巴整段吞掉——B2 实测教训）
                out = out[:i] + n + out[end:]
            hits += 1
            if out is prev_snapshot or out == prev_snapshot:
                # 进度保证：该锚点本轮替换未产生变化（恒等映射残留/构造性包含），
                # 立即终止——构建侧已跳过恒等对，此处为最后防线（E2E 死循环教训）
                break
    return out, hits


def _repoint_expert_segment(value, expert_key, canon_root, target_platform):
    """专家包路径形状归一（治 .tmp-new/.双名段等安装残留）：在值里定位
    …/experts/<E 段>（E=本条目 key，或 <E>.tmp-new/<E> 的安装临时结构），
    E 段之后的子树尾部原样保留到 canonical root 下。定位不到返回 None。
    注意：段定位用小写比较（Windows），尾部截取始终用原值（不破坏文件名大小写）。"""
    v = normalize_path(value)
    if not v or not expert_key:
        return None
    vl = v.lower() if IS_WINDOWS else v
    kl = expert_key.lower() if IS_WINDOWS else expert_key
    marker = '/experts/'
    start = 0
    while True:
        i = vl.find(marker, start)
        if i < 0:
            return None
        seg_start = i + len(marker)
        segs = v[seg_start:].split('/')
        seg0l = segs[0].lower() if IS_WINDOWS else segs[0]
        skip = None
        if seg0l == kl:
            skip = 1
        elif seg0l == kl + '.tmp-new':
            seg1l = segs[1].lower() if (IS_WINDOWS and len(segs) > 1) \
                else (segs[1] if len(segs) > 1 else '')
            # <E>.tmp-new/<E>/… 多一层重名段一并取消；<E>.tmp-new/… 视作 E 本体
            skip = 2 if (len(segs) > 1 and seg1l == kl) else 1
        if skip is not None:
            after = '/'.join(segs[skip:])
            sep = _sep_for(target_platform)
            if not after:
                return str(canon_root)
            return str(canon_root) + sep + after.replace('/', sep)
        start = i + len(marker)


def _audit_path_results(texts_by_file, config_map, target_platform):
    """⑤ 自检：改写全部完成后对相关文件做三项检查（全部进导入报告，不静默）。
    texts_by_file: {显示名: 文件文本}。返回 (residuals, mixed)。
    混合斜杠判定在值层进行（_unescape_token 先还原转义上下文）：跨平台残留的
    特征是同一 token 同时含 \\ 与 /（正常路径不会）。"""
    residuals, mixed = [], []
    probe = [o for o, _ in _sorted_pairs(config_map) if o]
    for label, text in texts_by_file.items():
        if not text:
            continue
        for o in probe:
            if o and o in text:
                residuals.append({"file": label, "anchor": o})
                break  # 每文件最多 1 条，防刷屏
        for m in ABS_PATH_RE.finditer(text):
            real = _unescape_token(m.group(0))
            if chr(92) in real and '/' in real:
                mixed.append({"file": label, "token": real[:120]})
    return residuals, mixed


def _unescape_token(tok):
    """文本层路径 token → 值层真实路径：JSON 字符串上下文（出现成对反斜杠
    序列）折半还原；注释/纯文本上下文（无成对反斜杠）原样返回（单反斜杠即本义）。"""
    if '\\\\' in tok:
        return tok.replace('\\\\', '\\')
    return tok


def _emit_post_check(post_check, value, label, reason, category='landing'):
    """重指/改写出的新路径登记为“落地存在性核验”项（apply_migration 收尾核验）。
    去重按 path（同一落点只核验一次），label 仅作展示。
    category（2026-10-19 第四轮：missing 分类输出，不再混在一个 ⚠ 里）：
      'landing'——metadata 重指/改写落点：包内实体的落位，缺失=真异常，保留 ⚠；
      'config' ——TeleAgent.jsonc 设备路径（MCP command/PATH 等）：运行时不随迁
                  是设计边界，缺失属预期，输出降为“重装或禁用”提示行。"""
    if isinstance(value, str) and value \
            and value not in {p['path'] for p in post_check}:
        post_check.append({"path": value, "label": label, "reason": reason,
                           "category": category})


# 环境变量宏占位（${PATH}/${TMPDIR}/…）：出现在路径中段时无法核验存在性——
# 成对 ${…} 才拦（孤立 $ 是合法文件名字符，不误伤）
_MACRO_RE = re.compile(r'\$\{[^}]*\}')

# 盘符形态头（C:\ 或 C:/）——jsonc 值层提取用：盘符段整体登记
# （NTFS 文件名禁 ':'，';' 已按 PATH 列表分段，空格合法不截断）
_DRIVE_HEAD_RE = re.compile(r'^[A-Za-z]:[\\/]')


def _extract_device_paths_for_audit(text, target_home_prefix=None):
    """从重写后的 jsonc 文本中提取设备路径（postCheck 用：存在性核验）。
    转义上下文先还原（_unescape_token），登记的是值层真实路径。
    2026-10-19 第三轮（URL 防误报）+ 第四轮（宏拦截 + 跳过留痕）：
      一道防线在 ABS_PATH_RE 顶部 (?<![A-Za-z])——https://ai.x/v1 的 "s://"
      不再命中盘符分支（正则层不命中，天然无痕）。此处拦两类并留痕（skipped，
      绝不静默丢弃）：
      ① token 含 '://' ——URL（http/https/ftp…）不是本地路径；
      ② token 含成对 ${…} 宏——环境变量占位无法核验存在性（PATH 尾巴 ";${PATH}"
        已被正则按 ; 截断，此处拦中段嵌宏形态；孤立 $ 是合法文件名字符不拦）。
      返回 (found, skipped)：found=待核验本地路径；skipped=[{token, reason}]。"""
    found, skipped = [], []

    def _skip(tok, why):
        if not any(s.get('token') == tok for s in skipped):
            skipped.append({"token": tok, "reason": why})

    for m in ABS_PATH_RE.finditer(text or ''):
        real = _unescape_token(m.group(0))
        if '://' in real:
            _skip(real, 'URL，非本地路径')
            continue
        if _MACRO_RE.search(real):
            _skip(real, '含 ${…} 环境变量宏，无法核验存在性')
            continue
        if real not in found:
            found.append(real)
    return found, skipped


def _strip_jsonc_comments(text):
    """剥 jsonc 注释（// 与 块注释），字符串字面量内的 // 不当注释（URL 防误剥）。
    返回可解析文本；解析结果是否合法由调用方判定（失败则降级）。"""
    out = []
    i, n = 0, len(text)
    in_str = in_esc = in_line = in_block = False
    while i < n:
        c = text[i]
        nxt = text[i + 1] if i + 1 < n else ''
        if in_line:
            if c == '\n':
                in_line = False
                out.append(c)
            i += 1
            continue
        if in_block:
            if c == '*' and nxt == '/':
                in_block = False
                i += 2
                continue
            i += 1
            continue
        if in_str:
            out.append(c)
            if in_esc:
                in_esc = False
            elif c == '\\':
                in_esc = True
            elif c == '"':
                in_str = False
            i += 1
            continue
        if c == '"':
            in_str = True
            out.append(c)
            i += 1
            continue
        if c == '/' and nxt == '/':
            in_line = True
            i += 2
            continue
        if c == '/' and nxt == '*':
            in_block = True
            i += 2
            continue
        out.append(c)
        i += 1
    return ''.join(out)


def _extract_paths_from_jsonc_values(text, target_home_prefix=None):
    """jsonc 通道专用：按 JSON 字符串值提取设备路径（2026-10-19 第五轮遗留修复：
    自由文本正则在空白处截断——“Program Files”/John Doe 类带空格路径提取残缺，
    值层提取天然免疫，改写本身不受影响、仅审计核验提取受益）。
    值内规则：
      - 整值含 '://' → URL，跳过留痕（比正则防线更完整：不命中正则的 URL 值也留痕）；
      - 按 ';' 分段（Windows PATH 列表）；
      - 盘符形态段整段登记（含空格；NTFS 禁 ':'、';' 已分段）；
      - posix/tilde 形态段再按 ':' 分段（posix PATH 列表分隔符；值层无目录白名单——
        白名单是自由文本防误报手段，/usr/bin 等同样核验）；
      - 成对 ${…} 宏段跳过留痕；其余（相对路径/参数/名字）不登记。
    注释不是生效配置不参与提取；jsonc 畸形解析失败 → 降级回自由文本正则
    （_extract_device_paths_for_audit），保底不崩、行为同旧版。"""
    stripped = _strip_jsonc_comments(text or '')
    try:
        data = json.loads(stripped)
    except ValueError:
        return _extract_device_paths_for_audit(text, target_home_prefix)
    vals = []

    def _walk(node):
        if isinstance(node, str):
            vals.append(node)
        elif isinstance(node, dict):
            for v in node.values():
                _walk(v)
        elif isinstance(node, list):
            for v in node:
                _walk(v)

    _walk(data)
    found, skipped = [], []

    def _skip(tok, why):
        if not any(s.get('token') == tok for s in skipped):
            skipped.append({"token": tok, "reason": why})

    for val in vals:
        if '://' in val:  # URL 整值跳过（含 query 参数也不会被分段弄碎）
            _skip(val[:160], 'URL，非本地路径')
            continue
        for seg in val.split(';'):
            seg = seg.strip()
            if not seg:
                continue
            if _MACRO_RE.search(seg):
                _skip(seg, '含 ${…} 环境变量宏，无法核验存在性')
                continue
            if _DRIVE_HEAD_RE.match(seg):
                if seg not in found:
                    found.append(seg)
            elif seg[:1] in ('/', '~'):
                # posix/tilde 形态：':' 是 PATH 列表分隔符（路径不会以 : 续段）
                for part in seg.split(':'):
                    part = part.strip()
                    if part and part[:1] in ('/', '~') and part not in found:
                        found.append(part)
            # 其余（相对路径/命令参数/普通文本值）不登记
    return found, skipped


def apply_json_rewrites(staging_data_dir, config_map, db_map=None, ws_map=None,
                        target_cfg_root=None, source_platform=None, target_platform=None):
    """暂存区路径重写（导入第一段）。2026-10-19 修订：通道与锚点配额（A 级隔离）。

    通道（按序）：
      1) 约定重指（治"形状错"：根级 skills 形态 / 专家包 .tmp-new 形态）——
         按文件实际落位规则重建路径（落点即真相，天然跨平台）：
           skills-metadata.json         → acc_cfg/skills/<skill>/SKILL.md（skill 随包）
           嵌套专家包 skills-metadata → acc_cfg/experts/<E>/skills/<skill>/SKILL.md
           experts-metadata.json        → 先专家根形状归一（杀 .tmp-new/双名段）
      2) 未命中约定的值走 config_map 值级前缀重写（含 sourceHome、多形态、
         跨平台分隔符归一——history 通道绝不含 sourceHome）
      3) TeleAgent.jsonc 文本级重写（转义形态 + 跨平台归一，保留注释）
      4) scheduler-daemon-state dbPath 重生（不信任源值）
      5) 其余 JSON 文本兜底（db_map：账号/设备根双形态；历史类文件 home 不动）

    返回 (fixed, broken, audit)；audit = {residuals, mixedSeparators, postCheck,
    removed, skipped}。
    postCheck 由 apply_migration 落地后逐项核验并写入 import-report.json：
    重指落点不存在 → 如实进报告，绝不静默、绝不假报成功。
    removed = 未随包且目标机现场也无实体的 metadata 条目（2026-10-19 第四轮
              对齐剔除留痕）；skipped = 非本地路径（URL/宏）跳过核验留痕。
    第四轮三件事：①未随包条目以目标机现场定生死（现场已有→保留核验；
    死条目→剔除留痕，不再指向空目录）；②postCheck 加 category——'config'
    （主配置设备路径，运行时不随迁属预期）与 'landing'（metadata 重指落点，
    缺失是真异常）；③URL/宏跳过留痕。"""
    db_map = db_map or {}
    target_platform = target_platform or sys.platform
    source_platform = source_platform or sys.platform
    fixed, broken = [], []
    residuals, mixed, post_check = [], [], []
    removed, skipped = [], []  # 第四轮：死条目对齐剔除留痕 / 非本地路径跳过留痕
    audit_files = {}  # {显示名: 改写后文本} —— ⑤ 自检扫描用

    # ---------------- 通道 1a：skills-metadata.json ----------------
    sm_path = staging_data_dir / 'config-resources' / 'skills-metadata.json'
    if sm_path.is_file():
        data = read_json_file(sm_path)
        if isinstance(data, dict):
            pkg_skills = staging_data_dir / 'config-resources' / 'skills'
            changed = False
            for key in list(data.keys()):
                item = data[key]
                if not (isinstance(item, dict) and isinstance(item.get('location'), str)):
                    continue
                loc = item['location']
                if (pkg_skills / key / 'SKILL.md').is_file():
                    final = _native_join(target_cfg_root, ('skills', key, 'SKILL.md'),
                                         target_platform)
                    if final and final != loc:
                        item['location'] = final
                        changed = True
                        fixed.append(
                            f"skills-metadata.json:{key}.location ← 随包 skill 按落位规则重指")
                    _emit_post_check(post_check, final, f"skill:{key}", "location 重指落点")
                else:
                    # 2026-10-19 第四轮：metadata 与落位对齐——未随包条目按锚点转译后
                    # 以目标机现场定生死（导入第一段本就运行在目标机上，判定真实可信）：
                    #   现场已有（应用级/用户级同名文件）→ 保留条目并核验，不误杀有效记录；
                    #   现场也没有（pdf-direct 类死条目/ghost）→ 对齐剔除+留痕（removed），
                    #   不再改写指向空目录、不进 needsManual、不出“需人工核查”红字。
                    final, hit = _rewrite_value_forms(loc, config_map, target_platform)
                    final = final or loc
                    if Path(final).exists():
                        if final != loc:
                            item['location'] = final
                            changed = True
                            fixed.append(
                                f"skills-metadata.json:{key}.location ← "
                                "锚点前缀重写（目标机现场已有，保留核验）")
                        _emit_post_check(post_check, final, f"skill:{key}",
                                         "location 改写落点")
                    else:
                        removed.append({
                            "item": f"skills-metadata.json:{key}", "skill": key,
                            "path": loc,
                            "reason": "源机登记在案但未随包落位、目标机现场也无此文件"
                                      "（源机遗留死条目），已按落位对齐剔除；"
                                      "如需使用请回源机修复后重新导出"})
                        fixed.append(
                            f"skills-metadata.json:{key} ← 未随包死条目对齐剔除")
                        del data[key]
                        changed = True
            if changed:
                write_json_file(sm_path, data)
        audit_files['config-resources/skills-metadata.json'] = \
            sm_path.read_text(encoding='utf-8', errors='replace')

    # ---------------- 通道 1b：嵌套专家包 skills-metadata.json ----------------
    exp_root = staging_data_dir / 'experts' / 'experts'
    if exp_root.is_dir():
        for edir in sorted(d for d in exp_root.iterdir() if d.is_dir()):
            emeta = edir / 'skills-metadata.json'
            if not emeta.is_file():
                continue
            data = read_json_file(emeta)
            if not isinstance(data, dict):
                continue
            changed = False
            for key in list(data.keys()):
                item = data[key]
                if not (isinstance(item, dict) and isinstance(item.get('location'), str)):
                    continue
                loc = item['location']
                if (edir / 'skills' / key / 'SKILL.md').is_file():
                    final = _native_join(
                        target_cfg_root, ('experts', edir.name, 'skills', key, 'SKILL.md'),
                        target_platform)
                    if final and final != loc:
                        item['location'] = final
                        changed = True
                        fixed.append(
                            f"{edir.name}/skills-metadata.json:{key}.location ← "
                            "专家包 skill 按落位规则重指（顺带杀 .tmp-new 形态）")
                    _emit_post_check(post_check, final, f"expert-skill:{edir.name}/{key}",
                                     "专家包 skill location 落点")
                else:
                    # 同 1a（第四轮）：未随包以目标机现场定生死，死条目对齐剔除+留痕
                    final, hit = _rewrite_value_forms(loc, config_map, target_platform)
                    final = final or loc
                    if Path(final).exists():
                        if final != loc:
                            item['location'] = final
                            changed = True
                            fixed.append(
                                f"{edir.name}/skills-metadata.json:{key}.location ← "
                                "锚点前缀重写（目标机现场已有，保留核验）")
                        _emit_post_check(post_check, final,
                                         f"expert-skill:{edir.name}/{key}",
                                         "专家包 skill location 改写落点")
                    else:
                        removed.append({
                            "item": f"{edir.name}/skills-metadata.json:{key}",
                            "skill": f"{edir.name}/{key}", "path": loc,
                            "reason": "专家包技能未随包落位、目标机现场也无此文件，"
                                      "已按落位对齐剔除"})
                        fixed.append(
                            f"{edir.name}/skills-metadata.json:{key} ← "
                            "未随包死条目对齐剔除")
                        del data[key]
                        changed = True
            if changed:
                write_json_file(emeta, data)
            audit_files[f'experts/{edir.name}/skills-metadata.json'] = \
                emeta.read_text(encoding='utf-8', errors='replace') if emeta.is_file() else ''

    # ---------------- 通道 1c：experts-metadata.json（账号级）----------------
    emeta_path = staging_data_dir / 'experts' / 'experts-metadata.json'
    if emeta_path.is_file():
        data = read_json_file(emeta_path)
        if isinstance(data, dict):
            changed = False
            for key, item in data.items():
                if not isinstance(item, dict):
                    continue
                canon_root = Path(target_cfg_root) / 'experts' / key
                in_pkg = (exp_root / key).is_dir()

                def _fix_field(fname, val):
                    """单字段：专家根形状归一优先，未命中再锚点前缀重写。"""
                    if not isinstance(val, str) or not val:
                        return val, False, ''
                    rep = _repoint_expert_segment(val, key, canon_root, target_platform)
                    if rep is not None and in_pkg:
                        return rep, rep != val, 'expert-canon'
                    newv, hit = _rewrite_value_forms(val, config_map, target_platform)
                    return newv, hit, 'anchor'

                for fname, fval in list(item.items()):
                    if isinstance(fval, str):
                        newv, hit, via = _fix_field(fname, fval)
                        if hit and newv != fval:
                            item[fname] = newv
                            changed = True
                            fixed.append(f"experts-metadata.json:{key}.{fname} ← {via}")
                            if fname in ('location', 'manifestPath', 'agentPath', 'avatarPath'):
                                _emit_post_check(post_check, newv, f"expert:{key}.{fname}",
                                                 "专家包字段改写后落点")
                    elif isinstance(fval, list):
                        # skills[] 数组：逐元素（skill 目录路径）
                        new_list = []
                        touched = False
                        for el in fval:
                            if isinstance(el, str):
                                newv, hit, via = _fix_field('skills[]', el)
                                if hit and newv != el:
                                    touched = True
                                    fixed.append(f"experts-metadata.json:{key}.skills[] ← {via}")
                                    _emit_post_check(post_check, newv, f"expert:{key}.skills",
                                                     "专家包 skill 落点")
                                new_list.append(newv if (newv and hit) else el)
                            else:
                                new_list.append(el)
                        if touched:
                            item[fname] = new_list
                            changed = True
            if changed:
                write_json_file(emeta_path, data)
        audit_files['experts/experts-metadata.json'] = \
            emeta_path.read_text(encoding='utf-8', errors='replace') if emeta_path.is_file() else ''

    # ---------------- 通道 2：其余指定文件残留（无 1c 未覆盖情形）----------------
    # （1a/1b 未随包死条目已对齐剔除进 removed；1c 未随包专家字段走锚点重写；
    #   兜底通道不重复处理指定文件）

    # ---------------- 通道 3：TeleAgent.jsonc（文本级，保留注释）----------------
    jsonc = staging_data_dir / 'config-resources' / 'TeleAgent.jsonc'
    if jsonc.is_file():
        try:
            jtext = jsonc.read_text(encoding='utf-8')
            jnew, hits = rewrite_jsonc_text(jtext, config_map,
                                            source_platform, target_platform)
            if hits:
                # 重写后文本中出现的设备路径 → 申请落地存在性核验
                # （cloud189-mcp 之类包未随迁移的 MCP 由此如实浮出，绝不静默）；
                # URL/宏等非本地路径跳过留痕（skipped），不核验、不出红字。
                # category='config'：运行时不随迁是设计边界，缺失属预期（第四轮分类）
                _paths, _skips = _extract_paths_from_jsonc_values(jnew)
                for p in _paths:
                    _emit_post_check(post_check, p, f"TeleAgent.jsonc:{Path(p).name}",
                                     "主配置设备路径（改写后落点）", category='config')
                for s in _skips:
                    if not any(x.get('token') == s.get('token') for x in skipped):
                        skipped.append(dict(s, source='TeleAgent.jsonc'))
                jsonc.write_text(jnew, encoding='utf-8')
                fixed.append(f"config-resources/TeleAgent.jsonc ← 文本级多形态重写（{hits} 处）")
            audit_files['config-resources/TeleAgent.jsonc'] = jnew
        except (OSError, UnicodeDecodeError):
            pass

    # ---------------- 通道 4：scheduler-daemon-state dbPath 重生 ----------------
    sds = staging_data_dir / 'scheduler' / 'scheduler-daemon-state.json'
    if sds.is_file():
        data = read_json_file(sds)
        if isinstance(data, dict):
            data['dbPath'] = str(staging_data_dir.parent / '__target__' / 'scheduler' / 'scheduler.db')
            data.pop('pid', None)          # 源设备 pid 无意义
            data.pop('tokenFile', None)
            write_json_file(sds, data)
            fixed.append('scheduler-daemon-state.json:dbPath')

    # ---------------- 通道 5：其余 JSON 文本兜底（历史类锚点配额 = db_map）----------------
    # 与历史行为保持一致：文本级双形态 replace（规范化 + 原样），不新增 sourceHome
    # 锚点（experts-sessions 等历史记录不得改写家目录）。skills/experts 指定文件
    # 已由通道 1 处理，按名跳过防止双写。
    _skip_names = {'skills-metadata.json', 'experts-metadata.json'}
    norm_db = {norm_key(k): v for k, v in db_map.items()}
    for p in staging_data_dir.rglob('*.json'):
        if p.name in ('checksums.json', 'manifest.json') or p.is_dir() or p.name in _skip_names:
            continue
        try:
            text = p.read_text(encoding='utf-8')
        except (OSError, UnicodeDecodeError):
            continue
        new_text = text
        for src_key, tgt in list(db_map.items()):
            new_text = new_text.replace(src_key, tgt)
        for src_key, tgt in norm_db.items():
            new_text = new_text.replace(src_key, tgt)
        if new_text != text:
            try:
                data = json.loads(new_text)
                write_json_file(p, data)
                fixed.append(str(p.relative_to(staging_data_dir)))
            except ValueError:
                pass
        audit_files[str(p.relative_to(staging_data_dir))] = new_text

    # ---------------- ⑤ 自检：残留 / 混合斜杠 ----------------
    residuals, mixed = _audit_path_results(audit_files, config_map, target_platform)

    audit = {"residuals": residuals, "mixedSeparators": mixed, "postCheck": post_check,
             "removed": removed, "skipped": skipped}
    return fixed, broken, audit


def apply_db_rewrites(staging_db: Path, mapping, ws_map, functional_extra=None):
    """
    DB 路径重写：session.directory / project.worktree（同一事务内）+ 功能表全表扫。
    mapping：账号根映射（db_map——按 A 级隔离禁含 sourceHome）；ws_map：
    {源工作空间根: 目标根}；functional_extra：{源家目录: 目标家目录}
    （build_functional_extra 产出）——只进功能表通道，part.data 历史正文通道
    （replace_text_paths_in_db 依旧只吃 mapping）禁入不变。

    2026-10-23 修订：在原 part.data 专用替换之上，新增全表 TEXT 列扫描
    （排除 part/message——A 级历史隔离豁免不变）——session.permission /
    todo.content 等功能字段此前不在改写范围（实测残留 12+1 处）。
    2026-10-26 修订（终检对称律）：终检 anchors 含 sourceHome 而改写通道
    缺该锚点，源家目录下非随包工作区的功能路径成为“改不中但报红”死区
    （27163 实测 9+1 行）；functional_extra 补齐功能表通道锚点集，历史
    正文豁免不变。同图多锚点的长锚点优先排序（防家目录短锚劫持用户显式
    指定的工作区目标）在 db_snapshot 两函数内内置。
    """
    total = 0
    # 显式映射优先于通用家目录规则：同键时 ws_map / mapping 覆盖 functional_extra
    wsm = dict(functional_extra or {})
    wsm.update(ws_map or {})
    if wsm:
        total += db_snapshot.rewrite_session_paths(staging_db, wsm)
    if mapping:
        total += db_snapshot.replace_text_paths_in_db(staging_db, mapping)
        func_map = dict(functional_extra or {})
        func_map.update(mapping)
        total += db_snapshot.replace_text_paths_all_tables(
            staging_db, func_map, exclude_tables=('part', 'message'))
    return total


if __name__ == '__main__':
    import argparse, tempfile
    ap = argparse.ArgumentParser()
    ap.add_argument('--self-test', action='store_true')
    args = ap.parse_args()
    if args.self_test:
        tmp = Path(tempfile.mkdtemp(prefix='pt-selftest-'))
        try:
            # 歧义检测
            occupied = tmp / 'occupied'
            occupied.mkdir()
            (occupied / 'x.txt').write_text('x', encoding='utf-8')
            issues = detect_path_issues('/Users/dev/proj', str(occupied),
                                        existing_targets={'ws2': str(occupied)},
                                        target_platform='win32')
            got_types = {i['type'] for i in issues}
            check_occupied = 'occupied' in got_types and 'duplicateMapping' in got_types
            issues2 = detect_path_issues('/Users/dev/proj', r'Q:\不存在的盘\proj')
            check_drive = any(i['type'] == 'driveMissing' for i in issues2)
            # 建议
            sug1, _ = suggest_workspace_target('/Users/dev/proj', 'darwin', 'win32',
                                               target_home=r'C:\Users\newuser')
            # 跨平台 → Windows：落到目标用户目录（而非盘符根）
            check_cross_suggest = isinstance(sug1, str) \
                and 'newuser' in sug1 and sug1.replace('\\', '/').endswith('proj')
            # macOS → Linux：映射到主目录下项目名
            sug_ml, _ = suggest_workspace_target('/Users/dev/proj', 'darwin', 'linux',
                                                 target_home='/home/newuser')
            check_mac_linux = isinstance(sug_ml, str) \
                and '/home/newuser' in sug_ml.replace('\\', '/') \
                and 'proj' in sug_ml.replace('\\', '/')
            # Linux → macOS：同样映射主目录
            sug_lm, _ = suggest_workspace_target('/home/dev/proj', 'linux', 'darwin',
                                                 target_home='/Users/newuser')
            check_linux_mac = isinstance(sug_lm, str) \
                and '/Users/newuser' in sug_lm.replace('\\', '/') \
                and 'proj' in sug_lm.replace('\\', '/')
            # win → mac：映射主目录
            sug_wm, _ = suggest_workspace_target(r'C:\work\proj', 'win32', 'darwin',
                                                 target_home='/Users/newuser')
            check_win_mac = isinstance(sug_wm, str) \
                and '/Users/newuser' in sug_wm.replace('\\', '/') \
                and 'proj' in sug_wm.replace('\\', '/')
            sug2, _ = suggest_workspace_target(r'C:\work\proj', 'win32', 'win32')
            check_same = sug2 == r'C:\work\proj'
            # 跨设备同平台：源路径在旧机用户目录下 → 对齐到目标用户目录（问题 2 回归用例）
            sug_home, why_home = suggest_workspace_target(
                r'C:\Users\issuser\proj', 'win32', 'win32',
                source_home=r'C:\Users\issuser', target_home=r'C:\Users\newuser')
            check_home_align = isinstance(sug_home, str) \
                and 'newuser' in sug_home and 'issuser' not in sug_home \
                and sug_home.endswith('proj')
            # 同设备同平台但不在用户目录下 → 仍沿用源路径
            sug_same2, _ = suggest_workspace_target(
                r'D:\work\proj', 'win32', 'win32',
                source_home=r'C:\Users\issuser', target_home=r'C:\Users\newuser')
            check_same_keep = sug_same2 == r'D:\work\proj'
            # 默认工作空间：源默认路径 → 目标默认目录（用源默认路径判断，非目标默认目录）
            sug_def, why_def = suggest_workspace_target(
                r'C:\Users\issuser\.local\share\TeleAgent\TeleAgent的工作空间', 'win32', 'win32',
                default_ws_dir=r'C:\Users\newuser\.local\share\TeleAgent\TeleAgent的工作空间',
                source_default_ws=r'C:\Users\issuser\.local\share\TeleAgent\TeleAgent的工作空间',
                source_home=r'C:\Users\issuser', target_home=r'C:\Users\newuser',
                source_data_root=r'C:\Users\issuser\.local\share\TeleAgent',
                target_data_root=r'C:\Users\newuser\.local\share\TeleAgent')
            check_default_align = isinstance(sug_def, str) \
                and 'newuser' in sug_def and 'issuser' not in sug_def
            # 数据根对齐：源数据根下的项目 → 目标数据根
            sug_dr, _ = suggest_workspace_target(
                r'C:\Users\issuser\.local\share\TeleAgent\Projects\x', 'win32', 'win32',
                source_home=r'C:\Users\issuser', target_home=r'C:\Users\newuser',
                source_data_root=r'C:\Users\issuser\.local\share\TeleAgent',
                target_data_root=r'C:\Users\newuser\.local\share\TeleAgent')
            check_dr_align = isinstance(sug_dr, str) \
                and 'newuser' in sug_dr and 'issuser' not in sug_dr
            # JSON 重写（新 API：三元组 + 平台参数 + target_cfg_root）
            stage = tmp / 'stage'
            (stage / 'config-resources').mkdir(parents=True)
            # 随包 skill 目录（第四轮：1a 按包内实体走约定重指分支）
            (stage / 'config-resources' / 'skills' / 'test-skill').mkdir(parents=True)
            (stage / 'config-resources' / 'skills' / 'test-skill'
             / 'SKILL.md').write_text('# t', encoding='utf-8')
            write_json_file(stage / 'config-resources' / 'skills-metadata.json',
                            {"test-skill": {"location": "/OLD/cfg/skills/test-skill"},
                             "ghost": {"location": "/OLD/cfg/skills/ghost"}})
            write_json_file(stage / 'experts' / 'experts-metadata.json',
                            {"expert-x": {"location": "/OLD/cfg/experts/x"}})
            # TeleAgent.jsonc：路径前缀替换且保留注释（实测键 mcp、command 为数组）
            (stage / 'config-resources' / 'TeleAgent.jsonc').write_text(
                '// 主配置注释保留\n{"mcp": {"s": {"command": ["node", "C:\\OLD\\cfg\\mcp-server.js"]}}}',
                encoding='utf-8')
            flat = {"/old/cfg": "/NEW/cfg", "/OLD/cfg": "/NEW/cfg",
                    "c:/old/cfg": "c:/new/cfg", "C:\\OLD\\cfg": "C:\\NEW\\cfg"}
            fixed, broken, audit = apply_json_rewrites(
                stage, flat, target_cfg_root=Path('/NEW/cfg'))
            sm = read_json_file(stage / 'config-resources' / 'skills-metadata.json')
            em = read_json_file(stage / 'experts' / 'experts-metadata.json')
            # 值层分隔符归一为目标平台原生（Windows 上正斜杠值会规整为反斜杠），
            # 断言用 normalize+lower 保证三平台 self-test 稳定
            # 随包条目走约定重指（第四轮）：落点为完整 SKILL.md 文件路径；
            # 未随包 ghost 死条目对齐剔除。断言用 normalize+lower 保三平台稳定
            check_rewrite = (
                normalize_path(sm['test-skill']['location']).lower()
                == '/new/cfg/skills/test-skill/skill.md'
                and normalize_path(em['expert-x']['location']).lower()
                == '/new/cfg/experts/x')
            # 2026-10-19 第四轮：未随包死条目对齐剔除（removed 留痕，不再指向空目录）
            check_prune = ('ghost' not in sm and any(
                'ghost' in str(r.get('item', '')) for r in audit.get('removed', [])))
            jtext = (stage / 'config-resources' / 'TeleAgent.jsonc').read_text(encoding='utf-8')
            check_jsonc_rewrite = ('// 主配置注释保留' in jtext
                                   and 'NEW' in jtext and 'OLD' not in jtext
                                   and any('TeleAgent.jsonc' in x for x in fixed))
            # 第五轮：jsonc 值层提取（带空格免疫 + 畸形降级）
            _fx, _fs = _extract_paths_from_jsonc_values(
                '{"cmd": "C:\\\\Users\\\\John Doe\\\\x\\\\server.js", '
                '"u": "https://a.com/v1"}')
            check_value_extract = (
                _fx == [r'C:\Users\John Doe\x\server.js'] and len(_fs) == 1
                and 'a.com' in _fs[0].get('token', ''))
            _bx, _bs = _extract_paths_from_jsonc_values('{"broken": "C:\\\\Users\\\\x')
            check_value_fallback = (isinstance(_bx, list) and _bx == [r'C:\Users\x']
                                    and _bs == [])
            check_audit_shape = (isinstance(audit, dict)
                                 and isinstance(audit.get('postCheck'), list)
                                 and isinstance(audit.get('residuals'), list)
                                 and isinstance(audit.get('removed'), list)
                                 and isinstance(audit.get('skipped'), list)
                                 and all(e.get('category') for e in audit['postCheck']))

            # 双映射（A 级隔离 + dataRoot 错位修复；2026-10-19 实机 38+8+2 根因回归）
            cfg_map, db_map2 = build_auto_rewrite_map(
                {'source': {'dataRoot': r'C:\Users\old\.local\share\TeleAgent',
                            'sourceHome': r'C:\Users\old'}},
                Path(r'C:\Users\new\.local\share\TeleAgent\users\v1_x'),
                Path(r'C:\Users\new\.config\TeleAgent\users\v1_x'),
                device_data_root=Path(r'C:\Users\new\.local\share\TeleAgent'),
                target_home=r'C:\Users\new')
            check_dual_isolation = (
                r'C:\Users\old' in cfg_map
                # 不变量：db_map 不含“等于源家目录”的键（账号/设备根键天然包含家目录
                # 前缀属正常现象，不得用于判隔离）
                and all(k not in (r'C:\Users\old', r'c:\users\old',
                                  r'C:/Users/old', r'c:/users/old')
                        for k in db_map2))
            check_dual_dataroot = (
                db_map2.get(normalize_path(r'C:\Users\old\.local\share\TeleAgent'))
                == normalize_path(r'C:\Users\new\.local\share\TeleAgent')
                and r'\users' not in db_map2.get(
                    normalize_path(r'C:\Users\old\.local\share\TeleAgent'), '').lower())
            try:
                build_auto_rewrite_map({'source': {}}, Path('/a'), Path('/b'))
                check_require_device = False
            except ValueError:
                check_require_device = True

            # 跨平台 jsonc：转义形态命中 + 尾部分隔符归一（win 源 → mac 目标）
            esc_key = 'C:\\\\Users\\\\old'          # 文本层双反斜杠转义形态
            map_cross = {esc_key: '/Users/new'}
            jtext2 = rewrite_jsonc_text(
                '"C:\\\\Users\\\\old\\\\proj\\\\x" // 注释保留', map_cross,
                'win32', 'darwin')[0]
            check_cross_jsonc = ('/Users/new/proj/x' in jtext2
                                 and '\\\\' not in jtext2 and '注释保留' in jtext2)

            # 专家包 .tmp-new 形状归一
            canon = Path(r'C:\Users\new\.config\TeleAgent\users\v1_x') / 'experts' / 'e1'
            rep = _repoint_expert_segment(
                r'C:\Users\old\.config\TeleAgent\users\v1_x\experts\e1.tmp-new\e1\skills\s\SKILL.md',
                'e1', canon, 'win32')
            check_expert_repoint = (
                rep is not None
                and normalize_path(rep).lower().startswith(normalize_path(canon).lower())
                and normalize_path(rep).lower().endswith('/experts/e1/skills/s/skill.md'))

            # MCP 扫描：按实测结构（键 mcp、command 数组、environment），兼容旧键
            mcp = scan_mcp_paths({"mcp": {
                "a": {"command": "/opt/homebrew/bin/uv"},
                "b": {"command": ["node", "/Users/x/y/mcp-server.js"]},
                "c": {"command": "npx", "environment": {"DATA": "/Users/x/y"}},
                "d": {"command": ["node", "server.js"]}}})
            mcp_legacy = scan_mcp_paths({"mcpServers": {
                "e": {"command": "C:\\tools\\x.exe", "env": {"P": "/Users/x/y"}}}})
            check_mcp = len(mcp) == 3 and len(mcp_legacy) == 2
            # 家目录反推（对缺 sourceHome 的存量包生效）
            check_derive1 = derive_source_home(r'C:\Users\old\.local\share\TeleAgent') == 'C:/Users/old'
            check_derive2 = derive_source_home('/Users/old/.local/share/TeleAgent') == '/Users/old'
            check_derive3 = derive_source_home('/home/old/.local/share/TeleAgent') == '/home/old'
            check_derive4 = derive_source_home(r'D:\TeleAgent\data') is None
            check_derive5 = derive_source_home(None) is None
            # 文本路径扫描
            sd = tmp / 'skills'
            sd.mkdir()
            (sd / 'SKILL.md').write_text('路径 C:\\work\\proj\\x 引用', encoding='utf-8')
            found = scan_text_paths_in_dir(sd)
            check_scan = len(found) >= 1
            emit({
                "occupied+duplicate": check_occupied, "driveMissing": check_drive,
                "crossPlatformGivesWindowsSuggestion": check_cross_suggest,
                "macLinuxSuggestsHome": check_mac_linux,
                "linuxMacSuggestsHome": check_linux_mac,
                "winMacSuggestsHome": check_win_mac,
                "samePlatformKeeps": check_same,
                "samePlatformHomeAligned": check_home_align,
                "samePlatformNonHomeKeeps": check_same_keep,
                "defaultWorkspaceAligned": check_default_align,
                "dataRootAligned": check_dr_align,
                "jsonLocationRewrite": check_rewrite,
                "metadataPrune": check_prune,
                "jsoncPathRewriteKeepsComments": check_jsonc_rewrite,
                "jsoncValueExtract": check_value_extract,
                "jsoncValueFallback": check_value_fallback,
                "auditShape": check_audit_shape,
                "dualMapHomeIsolation": check_dual_isolation,
                "dualMapDataRootFixed": check_dual_dataroot,
                "deviceRootRequired": check_require_device,
                "crossPlatformJsoncSeparators": check_cross_jsonc,
                "expertTmpNewRepoint": check_expert_repoint,
                "mcpScanNewAndLegacy": check_mcp,
                "deriveSourceHome": all([check_derive1, check_derive2, check_derive3,
                                          check_derive4, check_derive5]),
                "textScan": check_scan,
            }, ok=all([check_occupied, check_drive, check_cross_suggest, check_mac_linux,
                       check_linux_mac, check_win_mac, check_same,
                       check_home_align, check_same_keep, check_default_align, check_dr_align,
                       check_rewrite, check_prune, check_jsonc_rewrite, check_audit_shape,
                       check_dual_isolation, check_dual_dataroot, check_require_device,
                        check_cross_jsonc, check_expert_repoint, check_mcp,
                        check_value_extract, check_value_fallback,
                       all([check_derive1, check_derive2, check_derive3, check_derive4,
                            check_derive5]),
                       check_scan]))
        finally:
            import shutil
            shutil.rmtree(tmp, ignore_errors=True)
