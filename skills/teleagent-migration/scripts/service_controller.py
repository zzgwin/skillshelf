# -*- coding: utf-8 -*-
"""
service_controller.py —— 进程与占用检测（方案 2.3 零接口 / 13.2）
- TeleAgent 进程退出检测（多进程名轮询；用于第二段生效前等待）
- 工作空间文件占用检测：锁标志文件（~$ 前缀、.~lock.*）+ 独占打开试探；
  列出被占用文件与疑似占用程序，绝不强杀
- 等待交互：等待用户关闭文件后按任意键继续 / 每隔 30 秒自动重检
- 瞬时锁（网盘/杀毒）自动重试 3 次 × 0.5s
跨平台：Windows（进程枚举 + 独占试探）、macOS/Linux（pgrep/lsof + 试探）
"""
import sys
import os
import time
import subprocess
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import emit, error_item, BLOCKING, RECOVERABLE, IS_WINDOWS, IS_MACOS

# TeleAgent 自有进程名（进程退出检测名单；2026-10-22 实机反馈修正）
# ⚠ 只允许登记 TeleAgent 自己的进程名。曾误把校准机上共存的企业终端管控服务
#   （tbAgent/tbAgentSrv/trantorAgent，Windows 系统服务形态、不随应用退出）
#   当作"伴随进程"写进名单，导致用户完全退出应用后生效/回滚脚本仍无限误报
#   "TeleAgent 仍在运行"（企业环境必现，企业终端装管控软件即触发）。
# 家族实测（按 ExecutablePath）：
#   Windows   TeleAgent.exe = Electron 主程序全家 + runtimes/super-agent-code/bin/
#             TeleAgent.exe（server 二进制同名）
#   mac/Linux server 二进制名 TeleAgent；主程序活着 ⇒ server 必在跑，测 server
#             即可覆盖主程序运行态（macOS 主程序为中文应用名，comm 可能输出
#             完整路径，故 unix 枚举补 basename 形态）
# 伴随 node.exe（IMService/SchedulerDaemon）等持有数据库文件但随主程序退出，
# 个别残留由第二道防线（文件占用检测）拦截，一律不得进本名单。
TELEAGENT_PROCESS_NAMES = ['TeleAgent']

# 进程退出等待参数（已确认：2s/次轮询，上限 120s）
PROCESS_POLL_INTERVAL = 2
PROCESS_WAIT_TIMEOUT = 120
# 文件占用重检参数（已确认：按键继续 + 30s 自动重检，无硬超时）
OCCUPANCY_AUTO_RETRY = 30
# 瞬时锁自动重试
TRANSIENT_RETRY_COUNT = 3
TRANSIENT_RETRY_INTERVAL = 0.5

# 锁标志文件陈旧阈值：超讨该秒数的 ~$ / .~lock 视为崩溃残留并忽略
STALE_LOCK_SECONDS = 24 * 3600

# 文档扩展名 → 疑似占用程序（仅提示，不作为判定依据）
_DOC_HINTS = {
    '.doc': 'WPS/Word', '.docx': 'WPS/Word', '.xls': 'WPS/Excel',
    '.xlsx': 'WPS/Excel', '.ppt': 'WPS/PPT', '.pptx': 'WPS/PPT',
    '.wps': 'WPS', '.et': 'WPS表格', '.dps': 'WPS演示',
    '.pdf': 'PDF 阅读器', '.csv': 'WPS/Excel',
}


# ---------------------------------------------------------------------------
# 进程检测
# ---------------------------------------------------------------------------
def _list_windows_process_names():
    try:
        out = subprocess.run(
            ['tasklist', '/FO', 'CSV', '/NH'],
            capture_output=True, text=True, timeout=30,
            encoding='gbk', errors='replace',
        ).stdout
        names = set()
        for line in out.splitlines():
            if line.strip():
                names.add(line.split('","')[0].strip('"').lower())
        return names
    except Exception:
        return set()


def _list_unix_process_names():
    names = set()
    for cmd in (['ps', '-e', '-o', 'comm='], ['ps', '-e', '-o', 'ucomm=']):
        try:
            out = subprocess.run(cmd, capture_output=True, text=True, timeout=30).stdout
            names |= {l.strip().strip('"').lower() for l in out.splitlines() if l.strip()}
        except Exception:
            pass
    # macOS comm= 可能输出可执行文件完整路径（…/bin/TeleAgent），补 basename 形态保证按名命中
    for v in list(names):
        if '/' in v:
            names.add(v.rsplit('/', 1)[-1].strip('"').lower())
    return names


def list_running_teleagent_processes(extra_names=None):
    """返回当前在跑的 TeleAgent 相关进程名列表（小写，去重）。"""
    # 过滤空串/空白项：手改 params 引入 "" 会使 startswith("") 恒真 → 全进程命中死局
    names = {n.lower().strip() for n in TELEAGENT_PROCESS_NAMES if n and n.strip()}
    if extra_names:
        names |= {n.lower().strip() for n in extra_names if n and n.strip()}
    present = _list_windows_process_names() if IS_WINDOWS else _list_unix_process_names()
    running = [n for n in sorted(names) if n in present or any(p.startswith(n) for p in present)]
    # Windows 下 tasklist 名称可能带 .exe
    if IS_WINDOWS:
        running = sorted(set(running) | {n for n in names if f"{n}.exe" in present})
    return running


def wait_teleagent_exit(timeout=PROCESS_WAIT_TIMEOUT,
                        poll_interval=PROCESS_POLL_INTERVAL,
                        extra_names=None,
                        interactive=False,
                        printer=None):
    """
    等待 TeleAgent 全部进程退出。
    - 非 interactive：轮询直到超时。返回 (all_exited, still_running)
    - interactive（生效脚本内）：超时后提示按 R 重检/其他键退出，循环直到退出或用户放弃
    """
    printer = printer or (lambda *a: None)
    deadline = time.time() + timeout
    while True:
        running = list_running_teleagent_processes(extra_names)
        if not running:
            return True, []
        if time.time() >= deadline:
            if not interactive:
                return False, running
            printer(f"⚠ TeleAgent 还在运行（{', '.join(running)}），请先完全退出应用。")
            printer("按 R 键重新检测；按其他任意键退出脚本（不会写入任何数据）。")
            key = _read_key()
            if key is None or (key or '').strip().lower() not in ('r', 'r\n'):
                return False, running
            deadline = time.time() + timeout
        else:
            time.sleep(poll_interval)


# ---------------------------------------------------------------------------
# 文件占用检测（两道防线的第二道；第一道在第一段预检内调用）
# ---------------------------------------------------------------------------
def _try_exclusive_open(path: Path):
    """尝试独占打开：被锁返回 False，可打开返回 True。"""
    try:
        with open(path, 'rb'):
            pass
        if IS_WINDOWS:
            try:
                os.rename(path, path)  # 重命名试探：被独占锁时抛 PermissionError
            except OSError:
                return False
        return True
    except (PermissionError, OSError):
        return False


def _find_lock_marker_files(root: Path):
    """扫描锁标志文件：~$xxx（Office/WPS 打开临时文件）、.~lock.*（LibreOffice）。"""
    markers = []
    try:
        for f in root.rglob('*'):
            if not f.is_file():
                continue
            name = f.name
            if name.startswith('~$') or name.startswith('.~lock.') or name.endswith('.lock~'):
                markers.append(f)
    except OSError:
        pass
    return markers


def detect_workspace_occupancy(ws_root: Path, probe_key_files=None):
    """
    检测工作空间目录占用情况。
    返回 {
      "lockedFiles": [{"path", "hint"}],   # 独占试探失败或存在锁标志
      "lockMarkers": [...],                # 锁标志文件
      "checkable": bool,                    # 目录是否可访问
    }
    """
    result = {"lockedFiles": [], "lockMarkers": [], "staleMarkers": [], "checkable": True}
    if not ws_root.exists():
        result["checkable"] = False
        return result
    # 1) 锁标志文件（超 STALE_LOCK_SECONDS 的视为崩溃残留，忽略并单独列出）
    for m in _find_lock_marker_files(ws_root):
        try:
            age = time.time() - m.stat().st_mtime
        except OSError:
            age = 0
        if age > STALE_LOCK_SECONDS:
            result["staleMarkers"].append(str(m.relative_to(ws_root)))
            continue
        rel = m.relative_to(ws_root)
        parent_doc = _guess_locked_doc(m, ws_root)
        result["lockMarkers"].append(str(rel))
        result["lockedFiles"].append({
            "path": str(parent_doc or rel),
            "hint": _doc_hint(parent_doc.name if parent_doc else m.name),
        })
    # 2) 关键文件独占试探（全部文件试探代价高，抽查关键文件 + 锁标志同目录文件）
    probes = list(probe_key_files or [])
    seen = {it["path"] for it in result["lockedFiles"]}
    for f in list(ws_root.rglob('*'))[:2000]:
        if f.is_file() and f.suffix.lower() in _DOC_HINTS:
            probes.append(f)
    for p in probes:
        p = Path(p)
        if not p.is_file() or str(p) in seen:
            continue
        if not _try_exclusive_open(p):
            try:
                rel = p.relative_to(ws_root)
            except ValueError:
                rel = p
            result["lockedFiles"].append({"path": str(rel), "hint": _doc_hint(p.name)})
            seen.add(str(p))
    return result


def _guess_locked_doc(marker: Path, root: Path):
    """由锁标志推测被锁文档：~$报告.docx → 报告.docx。"""
    name = marker.name
    if name.startswith('~$'):
        return marker.with_name(name[2:])
    if name.startswith('.~lock.'):
        return marker.with_name(name[len('.~lock.'):].rstrip('#').rstrip('~'))
    return None


def _doc_hint(filename: str) -> str:
    ext = Path(filename).suffix.lower()
    return _DOC_HINTS.get(ext, '其他程序')


# ---------------------------------------------------------------------------
# 交互等待（生效脚本控制台用；已确认方案：列出占用清单 → 按键继续 + 30s 自动重检）
# ---------------------------------------------------------------------------
def _read_key():
    """跨平台读单键/一行。返回 None 表示 stdin 不可交互（管道模式）。"""
    try:
        if sys.stdin is None or sys.stdin.isatty() is False:
            # 管道下 isatty()=False：仍尝试 readline（非阻塞线程化）
            from common import read_password_stdin
            return read_password_stdin(timeout_sec=2)
        if IS_WINDOWS:
            import msvcrt
            ch = msvcrt.getwch()
            print(ch)
            return ch
        import termios, tty
        fd = sys.stdin.fileno()
        old = termios.tcgetattr(fd)
        try:
            tty.setraw(fd)
            ch = sys.stdin.read(1)
            print(ch)
            return ch
        finally:
            termios.tcsetattr(fd, termios.TCSADRAIN, old)
    except Exception:
        return None


def wait_occupancy_cleared(ws_roots, probe_key_files=None, interactive=True,
                           printer=None, on_recheck=None):
    """
    等待全部工作空间文件占用释放。
    返回 True=全部空闲；False=用户放弃退出。
    - 非 interactive：单次检测后返回
    - interactive：列出占用清单 → 等按键或 30s 自动重检
    """
    printer = printer or (lambda *a: None)
    while True:
        occupied = []
        for root in ws_roots:
            occ = detect_workspace_occupancy(Path(root), probe_key_files)
            if occ["lockMarkers"] or occ["lockedFiles"]:
                occupied.append({"root": str(root), **{k: occ[k] for k in ('lockedFiles', 'lockMarkers', 'checkable')}})
        if not occupied:
            return True
        if not interactive:
            return False
        printer("⚠ 以下文件被其他程序占用，请关闭后继续：")
        for ws in occupied:
            for it in ws["lockedFiles"]:
                printer(f"    - {it['path']}    （疑似 {it['hint']} 打开中）")
        printer(f"关闭后按任意键继续（每 {OCCUPANCY_AUTO_RETRY} 秒也会自动重新检测一次；按 Q 放弃本次迁移）")
        import threading
        stop = threading.Event()
        key_holder = {}

        def _watch_key():
            k = _read_key()
            if k is not None:
                key_holder['key'] = k
                stop.set()

        t = threading.Thread(target=_watch_key, daemon=True)
        t.start()
        for _ in range(int(OCCUPANCY_AUTO_RETRY * 10)):
            if stop.wait(0.1):
                break
        if stop.is_set():
            key = key_holder.get('key', '')
            if key is not None and key.strip().lower() == 'q':
                return False
            # 用户按键 → 立即重检
        else:
            printer("…自动重新检测中")
        if on_recheck:
            on_recheck()


# ---------------------------------------------------------------------------
# 瞬时锁重试（文件操作级）
# ---------------------------------------------------------------------------
def retry_file_op(fn, attempts=TRANSIENT_RETRY_COUNT, interval=TRANSIENT_RETRY_INTERVAL):
    """对文件操作做瞬时锁自动重试。"""
    last = None
    for i in range(attempts):
        try:
            return fn()
        except PermissionError as e:
            last = e
            time.sleep(interval)
    raise last


# ---------------------------------------------------------------------------
# CLI 自检
# ---------------------------------------------------------------------------
if __name__ == '__main__':
    import argparse, tempfile
    ap = argparse.ArgumentParser()
    ap.add_argument('--self-test', action='store_true')
    ap.add_argument('--check-dir', help='检测指定目录占用情况')
    args = ap.parse_args()
    if args.check_dir:
        emit(detect_workspace_occupancy(Path(args.check_dir)), ok=True)
    elif args.self_test:
        tmp = Path(tempfile.mkdtemp(prefix='sc-selftest-'))
        try:
            # 造一个 ~$ 锁标志
            (tmp / '报告.docx').write_text('x', encoding='utf-8')
            (tmp / '~$报告.docx').write_text('lock', encoding='utf-8')
            occ = detect_workspace_occupancy(tmp)
            running = list_running_teleagent_processes()
            emit({
                "occupancyDetected": len(occ['lockMarkers']) == 1 and len(occ['lockedFiles']) >= 1,
                "lockMarkers": occ['lockMarkers'],
                "lockedFiles": occ['lockedFiles'],
                "teleagentRunning": running,
                "transientRetryWorks": retry_file_op(lambda: (tmp / '报告.docx').read_text(encoding='utf-8')) == 'x',
            }, ok=len(occ['lockMarkers']) == 1)
        finally:
            import shutil
            shutil.rmtree(tmp, ignore_errors=True)
