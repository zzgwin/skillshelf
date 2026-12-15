# -*- coding: utf-8 -*-
"""
common.py —— 设备迁移技能公共层
职责：统一 JSON 输出、错误分级、Python 解释器探测、stdin 密码读取、
      暂存区管理、路径规范化、排除模式匹配。
零接口原则：不依赖主程序任何 API，全部文件层实现。
"""
import json
import os
import re
import sys
import time
import uuid
import shutil
import tempfile
import platform
from pathlib import Path

# ---------------------------------------------------------------------------
# 运行时版本自检（环境兜底：copytree(dirs_exist_ok=True) 等特性需 3.8+，
# 声明支持 3.9+；低版本直接给出可执行的中文指引，不让用户看 TypeError 堆栈）
# ---------------------------------------------------------------------------
if sys.version_info < (3, 9):
    _msg = {
        "ok": False,
        "errors": [{
            "code": "PYTHON_TOO_OLD",
            "level": "blocking",
            "message": (f"当前 Python 版本过低（{sys.version.split()[0]}），本技能需要 Python 3.9 及以上。"
                        "请让 TeleAgent 使用内置 Python 运行时，或安装 Python 3.9+ 后重试"),
        }],
        "warnings": [],
        "data": {},
    }
    try:
        print(json.dumps(_msg, ensure_ascii=False, indent=2))
    except UnicodeEncodeError:
        print(json.dumps(_msg, ensure_ascii=True, indent=2))
    sys.exit(1)

# ---------------------------------------------------------------------------
# 平台与常量
# ---------------------------------------------------------------------------
PLATFORM = sys.platform  # 'win32' | 'darwin' | 'linux'
IS_WINDOWS = PLATFORM == 'win32'
IS_MACOS = PLATFORM == 'darwin'
IS_LINUX = PLATFORM == 'linux'

# 错误分级（对应技术方案 14.1）
BLOCKING = "blocking"          # 阻断：终止操作
RECOVERABLE = "recoverable"    # 可恢复：用户处理后可继续
SKIPPABLE = "skippable"        # 可跳过：该项跳过其余继续
INFO = "info"                  # 提示：仅报告

# 迁移包格式版本
MIGRATION_FORMAT_VERSION = "1.0.0"

# 暂存区前缀
EXPORT_STAGING_PREFIX = "export-staging-"
IMPORT_STAGING_PREFIX = "migration-staging-"

# 旧暂存区清理阈值：超过该秒数的暂存目录视为残留，可清理
STALE_STAGING_SECONDS = 24 * 3600

# 用户手工副本/备份排除模式（方案 4.3）
COPY_PATTERNS = [
    re.compile(r'.*[ -]副本.*$'),      # xxx - 副本 / xxx - 副本.db
    re.compile(r'.*_副本.*$'),         # xxx_副本
    re.compile(r'.*\.bak$'),           # *.bak
    re.compile(r'.*\.json\.bak$'),
]

# 工作空间文件树内临时物排除（方案 8.1）
TREE_EXCLUDE_DIRS = {'.temp', '__pycache__'}
TREE_EXCLUDE_FILE_PATTERNS = [
    re.compile(r'^\.~lock\..*$'),     # LibreOffice/WPS 锁文件
    re.compile(r'^~\$.*$'),            # Office/WPS 打开临时文件
    re.compile(r'.*\.log$'),           # 运行日志类
]


# ---------------------------------------------------------------------------
# 统一 JSON 输出（所有脚本唯一出口，供 AI 渲染）
# ---------------------------------------------------------------------------
def emit(data, ok=None, errors=None, warnings=None, exit_code=None):
    """统一 JSON 输出结构。exit_code 默认按 ok 决定：ok=True → 0，否则 1。"""
    payload = {
        "ok": bool(ok) if ok is not None else not errors,
        "errors": errors or [],
        "warnings": warnings or [],
        "data": data if data is not None else {},
    }
    out = json.dumps(payload, ensure_ascii=False, indent=2, default=str)
    try:
        print(out)
    except UnicodeEncodeError:
        # 控制台编码不支持中文时降级为 ASCII 转义（内容不丢失）
        print(json.dumps(payload, ensure_ascii=True, indent=2, default=str))
    code = exit_code if exit_code is not None else (0 if payload["ok"] else 1)
    sys.exit(code)


def error_item(code, message, level=BLOCKING, hint=None):
    """构造一条错误/警告项。message 必须是用户可执行的解决方式，不展示堆栈/表名。"""
    item = {"code": code, "level": level, "message": message}
    if hint:
        item["hint"] = hint
    return item


# ---------------------------------------------------------------------------
# Python 解释器探测链（校准表开放问题6：其他机器可能无系统 Python）
# 2026-10-26 三平台启动链路修复（TeleAgent-logs-20261025-174517 实机缺陷）：
#   启动器候选必须按「用户完全退出 TeleAgent 后仍存在可用」排序：
#   ① TeleAgent 内置常驻运行时（runtimes/ 下，随应用安装持久存在）优先；
#   ② 当前解释器（sys.executable）仅在非临时形态时作首选——PyInstaller onefile
#     等临时形态（_MEIxxxx、/var/folders/…）在应用退出后路径即失效，降级为
#     "存在即可用"的普通候选；
#   ③ 系统 python3 / python 兜底。
#   find_python_candidates 返回有序候选列表（供启动器逐项实测注入），
#   find_python_interpreter 保持单值语义（旧调用方兼容）。
# ---------------------------------------------------------------------------
def _is_transient_python_path(p):
    """判断解释器路径是否为随进程生命周期的临时形态（应用退出后失效）。"""
    s = str(p)
    if not s:
        return True
    lowered = s.replace('\\', '/').lower()
    markers = ('/_mei', 'meipass', '/var/folders/', '/tmp/', 'temp/_mei',
               '/private/tmp/')
    try:
        if lowered.startswith(str(tempfile.gettempdir()).replace('\\', '/').lower()):
            return True
    except Exception:
        pass
    return any(m in lowered for m in markers)


def find_runtimes_pythons(data_root=None):
    """TeleAgent 内置常驻 Python 运行时候选：<DataRoot>/runtimes/**/python(.exe)。
    返回存在的绝对路径列表（含 bin/ 与平铺两种布局，Windows/macOS/Linux 同测）。"""
    found = []
    if not data_root:
        return found
    runtimes = Path(data_root) / "runtimes"
    if not runtimes.is_dir():
        return found
    exe_names = ("python.exe", "python", "python3", "python3.exe")
    try:
        for child in sorted(runtimes.iterdir()):
            for layout in (child / "bin", child):
                for nm in exe_names:
                    p = layout / nm
                    try:
                        if p.is_file() and str(p) not in found:
                            found.append(str(p))
                    except OSError:
                        continue
    except OSError:
        pass
    return found


def find_python_candidates(data_root=None):
    """返回启动器候选解释器有序列表（逐项实测语义由启动器模板执行）。
    排序纪律：常驻运行时 > 非临时形态的当前解释器 > 临时形态当前解释器
    > PATH 上的 python3 / python（/ py -3 on Windows）。"""
    cands = []

    def _add(p):
        if p and str(p) not in cands:
            cands.append(str(p))

    # 1) TeleAgent 内置常驻运行时（退出应用后仍在，跨平台最可靠）
    for p in find_runtimes_pythons(data_root):
        _add(p)
    # 2) 当前解释器：非临时形态优先
    self_exe = sys.executable or ""
    if self_exe and not _is_transient_python_path(self_exe):
        _add(self_exe)
    # 2.5) 临时形态当前解释器（应用退出后大概率失效，实测兜底无害）
    _add(self_exe)
    # 3) Windows py launcher / PATH 兜底（最后：双击终端 PATH 可能不含 Homebrew，
    #    /usr/bin/python3 可能是 CLT stub——只作兜底，不作首选）
    if IS_WINDOWS:
        cands += ["py", "python"]
    else:
        cands += ["python3", "python"]
    return cands


def find_python_interpreter(data_root=None):
    """
    单值探测（旧接口保持）：按候选序返回第一个"退出应用后仍可用"的解释器。
    """
    cands = find_python_candidates(data_root)
    self_exe = sys.executable or ""
    # 非临时形态的当前解释器最可靠（本进程正在用它）
    if self_exe and not _is_transient_python_path(self_exe) and Path(self_exe).is_file():
        return self_exe
    for c in cands:
        if Path(c).is_file():
            return str(Path(c).resolve())
        try:
            import subprocess
            r = subprocess.run([c, "-c", "print(1)"], capture_output=True, timeout=10)
            if r.returncode == 0:
                import shutil as _sh
                full = _sh.which(c)
                if full:
                    return str(Path(full).resolve())
        except Exception:
            continue
    # 兜底：临时形态也比没有强（启动器实测链会再往下找）
    return self_exe


# ---------------------------------------------------------------------------
# stdin 密码读取（方案 6.6.2 / 13.3：密码经 stdin，禁止命令行参数）
# ---------------------------------------------------------------------------
def read_password_stdin(timeout_sec=60):
    """
    从 stdin 读取一行密码（去掉首尾空白与换行）。
    - 带 timeout 防止管道挂起；超时返回 None。
    - 密码只存在于返回值内存中，调用方用完即弃，本模块不做任何持久化。
    """
    import threading
    result = {"value": None}

    def _reader():
        try:
            line = sys.stdin.readline()
            if line:
                result["value"] = line.strip()
        except Exception:
            pass

    t = threading.Thread(target=_reader, daemon=True)
    t.start()
    t.join(timeout_sec)
    return result["value"]


# ---------------------------------------------------------------------------
# 长路径支撑（Windows MAX_PATH=260 防御，2026-10-24 实机缺陷回归）
# ---------------------------------------------------------------------------
def wp(p):
    """系统调用瞬间使用的 Windows 长路径包裹器。

    背景：专家包内嵌技能的构建产物（obj/Debug/net8.0/...）嵌套过深，叠加
    暂存区前缀/换位临时后缀后极易超过 Windows 传统 260 字符上限，导致
    解压/替换/清理失败（rmtree ignore_errors 吞错更是无感残留）。
    \\?\\ 前缀使 Win32 跳过 MAX_PATH 检查（实测 270+ 字符读写/解压/换位全通）。

    纪律：
    - 仅在最终系统调用处包裹（open/rename/copytree/rmtree/glob 根等），
      参数文件、报告、日志一律保持普通路径；
    - 裸 .exists()/.is_dir() 对 >260 路径一律返回 False，判断必须
      改用 Path(wp(x)).is_dir() / os.path.exists(wp(x))，否则深项被静默跳过；
    - 禁止对包裹后的路径做 resolve() 或与裸路径直接 relative_to。
    非 Windows 平台原样返回（无此限制）。幂等：已包裹的路径直接返回。
    """
    if sys.platform != 'win32':
        return str(p)
    s = os.path.abspath(str(p)).replace('/', '\\')
    if s.startswith('\\\\?\\'):
        return s
    if s.startswith('\\\\'):                              # UNC → \\?\UNC\server\share
        return '\\\\?\\UNC' + s[1:]
    return '\\\\?\\' + s


# ---------------------------------------------------------------------------
# 暂存区管理（方案 6.5 / 中断恢复：新 uuid 互不冲突 + 24h 旧残留清理）
# ---------------------------------------------------------------------------
def new_staging(prefix):
    """创建本次专用隔离暂存目录（系统临时区）。"""
    d = Path(tempfile.gettempdir()) / f"{prefix}{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:8]}"
    d.mkdir(parents=True, exist_ok=True)
    return d


def cleanup_stale_staging(prefix, keep_seconds=STALE_STAGING_SECONDS, max_items=None):
    """清理超过阈值的旧暂存区残留。正在运行的导出/导入不会超过阈值，不会被误删。"""
    base = Path(tempfile.gettempdir())
    removed, skipped = [], []
    for entry in base.glob(f"{prefix}*"):
        if not entry.is_dir():
            continue
        try:
            age = time.time() - entry.stat().st_mtime
        except OSError:
            continue
        if age > keep_seconds:
            try:
                # 长路径防御：深树残留裸 rmtree 必失败且被 ignore_errors 吞掉
                shutil.rmtree(wp(entry), ignore_errors=True)
                if not os.path.exists(wp(entry)):
                    removed.append(str(entry))
            except Exception:
                skipped.append(str(entry))
    return {"removed": removed, "skipped": skipped}


def list_stale_staging(prefix, keep_seconds=3600):
    """列出可能仍在活动/残留的暂存目录（1 小时内算活动，仅列出供告知）。"""
    base = Path(tempfile.gettempdir())
    items = []
    for entry in base.glob(f"{prefix}*"):
        if entry.is_dir():
            try:
                items.append({
                    "path": str(entry),
                    "sizeBytes": _dir_size(entry),
                    "lastModified": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(entry.stat().st_mtime)),
                })
            except OSError:
                pass
    return items


def _dir_size(p: Path):
    total = 0
    root = Path(wp(p))
    for f in root.rglob('*'):
        try:
            if f.is_file():
                total += f.stat().st_size
        except OSError:
            pass
    return total


# ---------------------------------------------------------------------------
# 路径工具（方案 9.1：规范化、包含关系；跨平台）
# ---------------------------------------------------------------------------
def normalize_path(p):
    """路径规范化：统一分隔符、去尾部斜杠、Windows 大小写不敏感比较用小写。"""
    if p is None:
        return None
    s = str(p).replace('\\', '/')
    s = s.strip()
    while len(s) > 1 and s.endswith('/'):
        s = s[:-1]
    return s


def norm_key(p):
    """用于比较的 key：Windows/macOS（默认大小写不敏感文件系统经验上 Win 必须忽略大小写）。"""
    n = normalize_path(p)
    if n is None:
        return None
    return n.lower() if IS_WINDOWS else n


def is_within(child, parent):
    """判断路径 child 是否位于 parent 目录内（含等于）。"""
    c, pt = norm_key(child), norm_key(parent)
    if not c or not pt:
        return False
    return c == pt or c.startswith(pt.rstrip('/') + '/')


def same_path(a, b):
    return norm_key(a) == norm_key(b)


# ---------------------------------------------------------------------------
# 文件排除判定（方案 4.3 / 8.1）
# ---------------------------------------------------------------------------
def is_copy_or_backup_file(name: str) -> bool:
    """用户手工副本类：* - 副本*、*_副本*、*.bak 默认排除。"""
    for pat in COPY_PATTERNS:
        if pat.match(name):
            return True
    return False


def tree_should_exclude(rel_path: Path):
    """工作空间文件树排除判定：.temp/、__pycache__/、.~lock.*、~$*、*.log。"""
    for part in rel_path.parts:
        if part in TREE_EXCLUDE_DIRS:
            return True
    name = rel_path.name
    for pat in TREE_EXCLUDE_FILE_PATTERNS:
        if pat.match(name):
            return True
    return False


# ---------------------------------------------------------------------------
# 普通文件复制（方案 2.3：复制后复查修改时间，期间变更则重新复制）
# ---------------------------------------------------------------------------
def stable_copy(src: Path, dst: Path, max_attempts=3):
    """复制文件并在复制后复查 mtime；源在复制期间被修改则重新复制。
    长路径防御：两端路径在系统调用瞬间经 wp() 包裹，调用方传普通路径即可。"""
    s, d = Path(wp(src)), Path(wp(dst))
    os.makedirs(str(d.parent), exist_ok=True)
    for _ in range(max_attempts):
        mtime_before = s.stat().st_mtime
        shutil.copy2(str(s), str(d))
        if abs(s.stat().st_mtime - mtime_before) < 0.001 and s.stat().st_size == d.stat().st_size:
            return True
    return True  # 多次尝试后仍接受最后一次结果（导出报告会整体校验）


# ---------------------------------------------------------------------------
# 人类可读大小
# ---------------------------------------------------------------------------
def human_size(n):
    try:
        n = int(n)
    except (TypeError, ValueError):
        return "?"
    for unit in ['B', 'KB', 'MB', 'GB', 'TB']:
        if n < 1024 or unit == 'TB':
            return f"{n:.1f}{unit}" if unit != 'B' else f"{n}B"
        n /= 1024


def read_json_file(path, default=None):
    try:
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return default


def write_json_file(path, data):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2, default=str)
