# -*- coding: utf-8 -*-
"""
apply_migration.template.py —— 第二段生效脚本执行体（模板）
由 make_apply_script.py 按本次导入实例参数生成配套 apply-params.json 后交付。
自包含：仅用标准库，不依赖技能目录（目标应用已退出，技能运行时不可用）。

执行阶段（用户双击启动器后看到的步骤）：
  [1/6] 检测 TeleAgent 进程是否已退出（2s 轮询，上限 120s；超时按 R 重检/其他键退出）
  [2/6] 检测工作空间文件占用（列出占用清单；按任意键继续/30s 自动重检/按 Q 放弃）
  [3/6] 冷备份目标数据（断点续跑：已备份项自动跳过）
  [4/6] 原子替换（目录级 rename 切换；跨卷自动走同卷 incoming 中转；断点续跑）
  [5/6] 校验（数据库 integrity_check + 关键目录文件数）
        ＋ 路径残留终检［旧机路径反扫/桥接伪装检测/伴随 .bak 清理；残留红灯
        不回滚（残留属完整性缺陷而非数据损坏），报告红标由用户决定修复或重迁］
  [6/6] 写导入报告 → 清理暂存区 → 提示用户自行打开 TeleAgent
任一步失败：自动回滚备份并校验恢复结果；中断后重新双击按阶段记录断点续跑。
完成前请勿启动应用。

只读预检（--preflight，AI 在引导用户退出应用前运行）：
验证本脚本与参数在正式执行前可跑：Python 版本/参数完整性/断点状态/暂存区替换源/
磁盘空间（备份+替换按盘分算）/目标可写性/回滚可用性（每个既有替换目标都有备份，
防回滚误删）/备份源可读提示；不写任何数据、不改断点状态；占用清单（含高危标记）
与 TeleAgent 运行中属提示不算失败。输出 JSON，检查项全过 exit 0，否则 exit 1。
"""
import sys
import os
import io
import json
import time
import re
import shutil
import sqlite3
import traceback
from pathlib import Path

IS_WIN = sys.platform == 'win32'

# 2026-10-26 三平台启动链路修复（TeleAgent-logs-20261025-174517 实机缺陷：
# mac/Linux 双击后脚本主流程从未启动，phase 停 staging、startedAt=null）。
# ① 启动日志前置：PARAMS 未就绪时先写脚本同目录固定日志，早期异常必留痕；
# ② boot 痕迹：bootAt/bootPhase 独立字段，不污染断点语义（startedAt 仍是
#    “真正动数据”语义）；③ 进程检测自免疫 + 封闭匹配 + 白盒展示 + 逃生门。
# 纪律：apply 与 rollback 两模板同构修复，禁止单边改。
IS_PREFLIGHT = '--preflight' in sys.argv
BOOT_LOG = Path(__file__).resolve().parent / 'apply-run.log'


def _nc(p):
    """路径归一比较（2026-10-26）：Windows/macOS（APFS 大小写不敏感）折叠
    小写；Linux 保持原样。os.path.normcase 在 POSIX 是恒等函数，mac 上
    大小写漂移会导致回滚覆盖预检漏配/误报。"""
    s = os.path.abspath(str(p))
    return s.lower() if (IS_WIN or sys.platform == 'darwin') else s


def _sqlite_uri(p):
    """SQLite 只读 URI（2026-10-26 修复）：路径含 ? #% 时未转义会截断/错位
    解析致“数据库无法读取”误报回滚。百分号编码（UTF-8），保留盘符冒号与 /。"""
    from urllib.parse import quote
    return f"file:{quote(str(p).replace(chr(92), '/'), safe=':/')}?mode=ro&immutable=1"

# 锁标志文件陈旧阈值：超 24h 视为崩溃残留并忽略
STALE_LOCK_SECONDS = 24 * 3600

# ---------------------------------------------------------------------------
# Windows 长路径防御（2026-10-24 实机缺陷回归：专家包内嵌技能构建产物嵌套过深，
# 最终落位 241 字符本身合法，但 .mig-incoming-<长ts> 换位后缀把最深中转路径顶到
# 270 > MAX_PATH 260，替换失败自动回滚；此前解压阶段同样在 260 整卡失败）。
# 纪律：仅系统调用瞬间包裹；参数/报告/日志保持普通路径；裸 .exists()/.is_dir()
# 对 >260 一律返回 False（深项会被静默跳过），判断必须走 _ex/_isd/_isf。
# 模板自包含，故 wp 与 common.py 内同名函数各存一份，修改时两处同步。
# ---------------------------------------------------------------------------
def wp(p):
    if not IS_WIN:
        return str(p)
    s = os.path.abspath(str(p)).replace('/', '\\')
    if s.startswith('\\\\?\\'):
        return s
    if s.startswith('\\\\'):
        return '\\\\?\\UNC' + s[1:]
    return '\\\\?\\' + s


def _ex(p):
    return os.path.exists(wp(p))


def _isd(p):
    return os.path.isdir(wp(p))


def _isf(p):
    return os.path.isfile(wp(p))


def _plain(s):
    """剥掉 wp() 前缀，用户可见路径（日志/报告）一律用普通形式。"""
    if s.startswith('\\\\?\\UNC\\'):
        return '\\\\' + s[8:]
    if s.startswith('\\\\?\\'):
        return s[4:]
    return s

# 断点状态合法值（load_state 默认 pending；执行失败写 backup_failed / rolled_back）
PHASE_WHITELIST = {'pending', 'staging', 'backup_failed', 'apply', 'verify',
                   'done', 'rolled_back'}

if IS_WIN:
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
        sys.stderr.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass

PARAMS = None
STATE = None


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------
def load_params():
    global PARAMS
    p_file = Path(__file__).resolve().parent / 'apply-params.json'
    PARAMS = json.loads(p_file.read_text(encoding='utf-8'))
    return PARAMS


def load_state():
    global STATE
    s_file = Path(PARAMS['stateFile'])
    state = {}
    if s_file.is_file():
        try:
            state = json.loads(s_file.read_text(encoding='utf-8'))
        except (ValueError, OSError):
            state = {}
    # 补齐字段默认值（初始状态文件可能由生成器写入，仅含 phase 等字段）
    defaults = {
        "phase": "pending",
        "backupPath": PARAMS['backupDir'],
        "stagingPath": PARAMS['stagingDir'],
        "startedAt": time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
        "manifestChecksum": PARAMS.get('manifestChecksum'),
        "backedUpItems": [],
        "appliedItems": [],
    }
    for k, v in defaults.items():
        state.setdefault(k, v)
    STATE = state
    return STATE


def save_state():
    Path(PARAMS['stateFile']).write_text(
        json.dumps(STATE, ensure_ascii=False, indent=2), encoding='utf-8')


def log(msg):
    line = f"{time.strftime('%H:%M:%S')} {msg}"
    try:
        print(line, flush=True)
    except UnicodeEncodeError:
        print(line.encode('ascii', 'replace').decode('ascii'), flush=True)
    # 启动日志前置（2026-10-26）：PARAMS 未就绪（早期异常）时写脚本同目录固定
    # 日志；就绪后用 PARAMS['logFile']（生成器保证两路径一致，不另开副本）。
    target = (PARAMS or {}).get('logFile') or str(BOOT_LOG)
    try:
        with open(target, 'a', encoding='utf-8') as f:
            f.write(line + "\n")
    except (OSError, ValueError):
        pass


def read_key(prompt=None):
    """读单键。交互控制台：msvcrt/termios；管道（无 TTY）返回 None。"""
    import threading
    result = {"v": None}

    def _pipe_reader():
        try:
            line = sys.stdin.readline()
            if line:
                result["v"] = line.strip()[:1]
        except Exception:
            pass

    try:
        if not sys.stdin.isatty():
            t = threading.Thread(target=_pipe_reader, daemon=True)
            t.start()
            t.join(3)
            return result["v"]
        if IS_WIN:
            import msvcrt
            if prompt:
                print(prompt, end='', flush=True)
            ch = msvcrt.getwch()
            print(ch, flush=True)
            return ch
        import termios, tty
        fd = sys.stdin.fileno()
        old = termios.tcgetattr(fd)
        try:
            if prompt:
                print(prompt, end='', flush=True)
            # setcbreak（非 setraw，2026-10-26）：保留 ISIG，Ctrl+C/Ctrl+Z 可用；
            # 原裸 raw 模式下用户习惯的中止手段全部失灵，强化“脚本失控”感知
            tty.setcbreak(fd)
            ch = sys.stdin.read(1)
            print(ch, flush=True)
            return ch
        finally:
            termios.tcsetattr(fd, termios.TCSADRAIN, old)
    except Exception:
        return None


# ---------------------------------------------------------------------------
# [1/6] 进程退出检测（2026-10-26 三平台重写：自免疫 + 封闭匹配 + 白盒 + 逃生门）
# ---------------------------------------------------------------------------
def list_processes():
    """收集 (pid, name_lower) 列表，排除脚本自身进程树（getpid/getppid）。
    Windows: tasklist CSV（第二列 PID）；POSIX: ps -e -o pid=,comm= / ucomm=。
    macOS comm= 可能输出可执行文件完整路径（…/bin/TeleAgent），补 basename 形态；
    ucomm ≤16 字符截断形态与完整形态互补登记。"""
    import subprocess
    procs = []
    self_pids = {os.getpid(), os.getppid()}
    try:
        if IS_WIN:
            out = subprocess.run(['tasklist', '/FO', 'CSV', '/NH'],
                                 capture_output=True, timeout=30).stdout
            try:
                text = out.decode('gbk', errors='replace')
            except Exception:
                text = out.decode('utf-8', errors='replace')
            for line in text.splitlines():
                parts = line.split('","')
                if len(parts) < 2:
                    continue
                try:
                    pid = int(parts[1].strip('"'))
                except ValueError:
                    continue
                procs.append((pid, parts[0].strip('"').lower()))
        else:
            for ps_fmt in (['ps', '-e', '-o', 'pid=,comm='],
                           ['ps', '-e', '-o', 'pid=,ucomm=']):
                try:
                    out = subprocess.run(ps_fmt, capture_output=True,
                                          timeout=30).stdout.decode('utf-8', 'replace')
                    for line in out.splitlines():
                        tok = line.split(None, 1)
                        if len(tok) != 2:
                            continue
                        try:
                            pid = int(tok[0])
                        except ValueError:
                            continue
                        name = tok[1].strip().lower()
                        procs.append((pid, name))
                        if '/' in name:
                            procs.append((pid, name.rsplit('/', 1)[-1].lower()))
                except Exception:
                    pass
    except Exception:
        pass
    return [(pid, name) for pid, name in procs if pid not in self_pids]


def running_teleagent():
    """封闭匹配（2026-10-26）：只认三种形态——精确名 / w+'.exe' / w+' helper'
    前缀（Electron Helper 家族，mac 退出后残留主场景）。原裸 startswith 废除
    （PY 路径中间含 teleagent 字样等场景全部关闭误伤）；自身进程树已在
    list_processes 排除（PyInstaller 宿主形态免疫）。返回 [(pid, name)] 白盒详情。"""
    want = {n.lower().strip() for n in PARAMS.get('processNames', [])
            if n and n.strip()}
    hits, seen = [], set()
    for pid, name in list_processes():
        for w in want:
            if name == w or name == w + '.exe' or name.startswith(w + ' helper'):
                if (pid, name) not in seen:
                    seen.add((pid, name))
                    hits.append((pid, name))
                break
    return hits


def _platform_kill_hint():
    return "taskkill /IM TeleAgent.exe /F" if IS_WIN else "pkill -f TeleAgent"


def _kill_teleagent_residuals(hits):
    """逃生门（2026-10-26）：用户按 Y 后由脚本结束封闭匹配命中的残留进程。
    只杀命中清单里的 PID，不扩大范围；逐项留痕。"""
    import subprocess
    for pid, name in hits:
        try:
            if IS_WIN:
                subprocess.run(['taskkill', '/PID', str(pid), '/T', '/F'],
                               capture_output=True, timeout=15)
            else:
                import signal
                os.kill(pid, signal.SIGKILL)
            log(f"      已结束残留进程 {name}（PID {pid}）")
        except Exception as e:
            log(f"      无法结束 {name}（PID {pid}）：{e}")


def wait_process_exit():
    log("[1/6] 正在检测 TeleAgent 进程是否已退出...")
    timeout = int(PARAMS.get('processWaitTimeoutSec', 120))
    interval = 2
    non_interactive = PARAMS.get('nonInteractive', False)
    while True:
        hits = running_teleagent()
        if not hits:
            log("      已确认全部退出。")
            return True
        detail = ', '.join(f"{name}（PID {pid}）" for pid, name in hits[:8])
        waited = 0
        while waited < timeout:
            time.sleep(interval)
            waited += interval
            if not running_teleagent():
                log("      已确认全部退出。")
                return True
        if non_interactive:
            log(f"      ✗ 检测到 TeleAgent 相关进程仍在运行（{detail}），本次不写入任何数据。")
            log(f"      多为退出后的残留进程，可执行后重试：{_platform_kill_hint()}")
            return False
        log(f"      ⚠ 检测到 TeleAgent 相关进程仍在运行：{detail}")
        if sys.platform == 'darwin':
            log("      提示：点窗口红叉不算退出，请用 ⌘Q 或 Dock 右键→退出。")
        log("      按 R 键重新检测；按 Y 键结束上述残留进程后继续；"
            "按其他任意键退出脚本（不会写入任何数据）。")
        key = read_key()
        if key is None:
            log("      已退出脚本（未写入任何数据）。")
            return False
        k = key.strip().lower()
        if k == 'r':
            continue
        if k == 'y':
            log(f"      正在结束残留进程（等价 {_platform_kill_hint()}）...")
            _kill_teleagent_residuals(running_teleagent())
            time.sleep(2)   # SIGKILL 后立即重检可能仍见 zombie/句柄未释放，留窗口
            continue
        log("      已退出脚本（未写入任何数据）。")
        return False


# ---------------------------------------------------------------------------
# [2/6] 文件占用检测
# ---------------------------------------------------------------------------
DOC_EXTS = {'.doc', '.docx', '.xls', '.xlsx', '.ppt', '.pptx', '.wps',
            '.et', '.dps', '.pdf', '.csv'}
DOC_HINT = {'doc': 'WPS/Word', 'docx': 'WPS/Word', 'xls': 'WPS/Excel',
            'xlsx': 'WPS/Excel', 'ppt': 'WPS/PPT', 'pptx': 'WPS/PPT',
            'wps': 'WPS', 'et': 'WPS表格', 'dps': 'WPS演示', 'pdf': 'PDF 阅读器',
            'csv': 'WPS/Excel'}


def hint_for(name):
    return DOC_HINT.get(Path(name).suffix.lower().lstrip('.'), '其他程序')


def try_exclusive(path: Path):
    """占用探测（2026-10-26 平台语义澄清）：Windows 上 open+rename 自检有效；
    POSIX 上 open(rb) 被占用也成功、flock 与 SQLite 的 fcntl 锁不互通、被打开
    的文件照样能 rename——任何“检测通过”承诺都是虚假的，故 POSIX 恒返回 True，
    真实冲突由 [4/6] 替换期失败兜底（给出 lsof 排查指引）。"""
    try:
        with open(wp(path), 'rb'):
            pass
        if IS_WIN:
            try:
                os.rename(wp(path), wp(path))
            except OSError:
                return False
        return True
    except (PermissionError, OSError):
        return False


def detect_occupancy():
    """返回 (占用清单, 陈旧残留清单, 随包迁移锁标志清单)。
    2026-10-26 修复（20261025-174517 实机缺陷同族）：
    · ~$ / .~lock. 锁标志【不再计入占用】——它们随包从源机搬来，目标机上
      没有任何进程持有，报“占用”用户永远找不到可关的程序（死循环）；
      降级为提示清单（与陈旧残留同样处理，不阻断）。
    · 扫描进度输出（preflight 下抑制，不污染 JSON）。"""
    locked = {}
    stale = []
    migrated = set()
    for root_s in PARAMS.get('occupancyRoots', []):
        root = Path(wp(root_s))
        if not root.is_dir():
            continue
        scanned = 0
        try:
            for f in root.rglob('*'):
                scanned += 1
                if not IS_PREFLIGHT and scanned % 2000 == 0:
                    log(f"      …已扫描 {scanned} 项")
                try:
                    if not f.is_file():
                        continue
                    name = f.name
                    if name.startswith('~$') or name.startswith('.~lock.'):
                        try:
                            age = time.time() - f.stat().st_mtime
                        except OSError:
                            age = 0
                        if age > STALE_LOCK_SECONDS:
                            stale.append(_plain(str(f)))
                            continue
                        migrated.add(_plain(str(f)))
                    elif f.suffix.lower() in DOC_EXTS and not try_exclusive(f):
                        locked.setdefault(_plain(str(f)), hint_for(name))
                except OSError:
                    continue
        except OSError:
            continue
    return ([{"path": p, "hint": h} for p, h in sorted(locked.items())],
            stale, sorted(migrated))


def wait_occupancy():
    log("[2/6] 正在检测工作空间文件占用...")
    non_interactive = PARAMS.get('nonInteractive', False)
    stale_shown = False
    migrated_shown = False
    while True:
        locked, stale, migrated = detect_occupancy()
        if not stale_shown and stale:
            log(f"      （发现 {len(stale)} 个超过 24 小时的陈旧锁标志（崩溃残留），已自动忽略）")
            stale_shown = True
        if not migrated_shown and migrated:
            log(f"      （发现 {len(migrated)} 个随包迁移的 Office/WPS 锁标志残留"
                f"——源机产生、本机无进程持有，可忽略）")
            migrated_shown = True
        if not locked:
            log("      无文件占用。")
            return True
        if non_interactive:
            log("      ✗ 以下文件被占用，本次不写入任何数据：")
            for it in locked:
                log(f"         - {it['path']}（疑似 {it['hint']} 打开中）")
            return False
        log("      ⚠ 以下文件被其他程序占用，请关闭后继续：")
        for it in locked:
            log(f"         - {it['path']}    （疑似 {it['hint']} 打开中）")
        log("      关闭后按任意键继续；按 Q 放弃本次迁移")
        key = read_key()
        if key is None or key.strip().lower() == 'q':
            log("      已放弃本次迁移（未写入任何数据）。")
            return False
        # 按键 → 立即重检（2026-10-26：去掉多线程 30 秒自动重检——旧实现每轮
        # spawn 新 watch 线程抢占 stdin，旧线程吃掉按键、终端卡 raw 模式）


# ---------------------------------------------------------------------------
# [3/6] 冷备份（断点续跑：backedUpItems 跳过）
# ---------------------------------------------------------------------------
def safe_id(idstr):
    return idstr.replace(':', '__').replace('/', '_').replace('\\', '_')


def normalize_db_sidefiles(dbs, reason):
    """冻结态数据库伴随文件归一化：非空 -wal 先 checkpoint 折叠进主库
    （保数据），再删 -wal/-shm。仅在应用已确认完全退出后调用（本脚本
    自包含，不能依赖技能目录的 db_snapshot，逻辑同源）。
    reason: 日志用途说明。返回 (folded_dbs, errors)。"""
    folded, errors = [], []
    for dbp in dbs:
        db = Path(dbp)
        if not db.is_file():
            continue
        try:
            wal = Path(str(db) + '-wal')
            if wal.is_file() and wal.stat().st_size > 0:
                conn = sqlite3.connect(str(db))
                try:
                    conn.execute('PRAGMA wal_checkpoint(TRUNCATE)')
                    conn.commit()
                finally:
                    conn.close()
                folded.append(str(db))
            for suffix in ('-wal', '-shm'):
                Path(wp(str(db) + suffix)).unlink(missing_ok=True)
        except (sqlite3.Error, OSError) as e:
            errors.append(f"{db}: {e}")
    if folded:
        log(f"      已把 {len(folded)} 个库的 wal 未落盘数据折叠进主库（{reason}）")
    return folded, errors


def do_backup():
    log("[3/6] 正在备份目标数据...")
    log(f"      备份目录：{PARAMS['backupDir']}")
    # 备份前归一化目标侧已知 DB（应用已退出、库冻结）：非空 wal 先折叠再清，
    # 否则 file-copy 备份缺 wal 数据（回滚丢数据）、dir-copy 备份携带 wal/shm
    # （回滚后 wal 配旧库打不开/校验死局）。归一化失败禁止备份。
    folded, norm_errors = normalize_db_sidefiles(
        PARAMS.get('dbVerify', []), "备份目标库前")
    if norm_errors:
        for e in norm_errors:
            log(f"      ✗ 目标库归一化失败：{e}")
        log("      备份未开始。请处理后重新运行本脚本（断点续跑）。")
        STATE['phase'] = 'backup_failed'
        STATE['backupFailures'] = [{"id": "normalize_db", "error": str(e)}
                                   for e in norm_errors]
        save_state()
        return False
    backup_dir = Path(PARAMS['backupDir'])
    backup_dir.mkdir(parents=True, exist_ok=True)
    # 写入备份清单：供 import_engine --rollback 手动撤销时读取恢复
    (backup_dir / 'backup-plan.json').write_text(
        json.dumps({"plan": PARAMS.get('backupPlan', []),
                    "backedUpAt": time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())},
                   ensure_ascii=False, indent=2), encoding='utf-8')
    done = set(STATE.get('backedUpItems', []))
    failed = []
    for item in PARAMS.get('backupPlan', []):
        if item['id'] in done:
            continue
        src = Path(item['source'])
        if not _ex(src):
            STATE['backedUpItems'].append(item['id'])
            save_state()
            continue
        dst = backup_dir / safe_id(item['id'])
        try:
            if _isd(src):
                shutil.copytree(wp(src), wp(dst), dirs_exist_ok=True)
            else:
                os.makedirs(wp(dst.parent), exist_ok=True)
                shutil.copy2(wp(src), wp(dst))
            STATE['backedUpItems'].append(item['id'])
            save_state()
            log(f"      已备份 {item['id']}")
        except OSError as e:
            failed.append({"id": item['id'], "error": str(e)})
            log(f"      ✗ 备份失败：{item['id']}（{e}）")
    if failed:
        log("      备份未完成，请处理上述问题后重新运行本脚本（将断点续跑）。")
        STATE['phase'] = 'backup_failed'
        STATE['backupFailures'] = failed
        save_state()
        return False
    STATE['phase'] = 'apply'
    save_state()
    return True


# ---------------------------------------------------------------------------
# [4/6] 原子替换（断点续跑：appliedItems 跳过）
# 换位后缀短名纪律：.mi-<14位ts>/.mo-<14位ts>/.mi-tmp（旧版 .mig-incoming-<长ts>/
# .mig-old-<长ts> 在深目录下会顶超 MAX_PATH；短名白赚 ~19 字符余量，
# 且 cleanup_switch_residue 同时兼容清理新旧两代后缀）
# ---------------------------------------------------------------------------
MI_IN = '.mi-'
MI_OLD = '.mo-'
MI_TMP = '.mi-tmp'


def move_item(item):
    """单个替换项。返回 True/False。跨卷自动走同卷 incoming 中转。
    长路径防御：全部文件系统调用经 wp() 包裹；判断用 _ex/_isd（裸方法对
    >260 一律 False）。换位后缀用短名（.mi-/.mo-），旧版 .mig-incoming-<长ts>
    曾把 241 字符目录顶到 270，是 2026-10-24 实机替换失败根因。"""
    src = Path(item['from'])
    dst = Path(item['to'])
    kind = item.get('kind', 'file')
    if kind == 'cleanup':
        # 清理项（如替换 DB 前删除 -wal/-shm），不依赖源存在。
        # 清理失败绝不能静默继续：残留 -wal/-shm 配新 DB 是应用打不开的典型元凶，
        # 必须返回 False 触发自动回滚。
        try:
            if _isd(dst):
                shutil.rmtree(wp(dst))
            elif _ex(dst):
                os.remove(wp(dst))
        except OSError:
            pass
        return not _ex(dst)
    if not _ex(src):
        # 源缺失：merge 型无源可忽略；否则视为失败
        return bool(item.get('merge'))
    os.makedirs(wp(dst.parent), exist_ok=True)
    if kind == 'file':
        tmp = dst.with_name(dst.name + MI_TMP)
        for attempt in range(3):
            try:
                shutil.copy2(wp(src), wp(tmp))
                os.replace(wp(tmp), wp(dst))
                return True
            except PermissionError:
                time.sleep(0.5)
        return False
    # dir
    if item.get('merge'):
        try:
            shutil.copytree(wp(src), wp(dst), dirs_exist_ok=True)
            return True
        except OSError:
            return False
    ts = time.strftime('%Y%m%d%H%M%S')
    incoming = dst.with_name(dst.name + MI_IN + ts)
    old = dst.with_name(dst.name + MI_OLD + ts)
    if _ex(incoming):
        shutil.rmtree(wp(incoming), ignore_errors=True)
    if _ex(old):
        shutil.rmtree(wp(old), ignore_errors=True)
    try:
        shutil.copytree(wp(src), wp(incoming))
        if _ex(dst):
            os.rename(wp(dst), wp(old))
        os.rename(wp(incoming), wp(dst))
        # 旧内容留在 .mo-<ts>（verify 通过后由 cleanup_switch_residue 统一清理）
        return True
    except OSError:
        shutil.rmtree(wp(incoming), ignore_errors=True)
        return False


def cleanup_switch_residue():
    """成功后清理换位残留：新版 .mo-*/.mi-*/.mi-tmp 与旧版 .mig-old-*/
    .mig-incoming-*/.mig-tmp（旧版脚本已生成在盘机器的历次失败残留也一并兼容
    清理，如 2026-10-24 回滚机）。裸 rmtree 清 >260 深树必失败，一律经 wp()。
    返回实际删除成功的条目名列表——rmtree ignore_errors 被占用会静默失败，
    调用方按返回值记日志；删除失败的留盘由终检换位豁免+提示兜底留痕
    （2026-10-26，Windows 杀软占用是真实场景）。"""
    removed = []
    for item in PARAMS.get('moves', []):
        parent_p = Path(wp(Path(item['to']).parent))
        if not parent_p.is_dir():
            continue
        name = Path(item['to']).name
        for pat in (name + MI_OLD + '*', name + '.mig-old-*',
                    name + MI_IN + '*', name + '.mig-incoming-*'):
            for leftover in parent_p.glob(pat):
                shutil.rmtree(wp(leftover), ignore_errors=True)
                if not _ex(leftover):
                    removed.append(Path(leftover).name)
        for pat in (name + MI_TMP, name + '.mig-tmp'):
            for leftover in parent_p.glob(pat):
                try:
                    os.remove(wp(leftover))
                except OSError:
                    pass
                if not _ex(leftover):
                    removed.append(Path(leftover).name)
    return removed


def do_apply():
    log("[4/6] 正在原子替换目标数据...")
    done = set(STATE.get('appliedItems', []))
    for item in PARAMS.get('moves', []):
        if item['id'] in done:
            continue
        if not move_item(item):
            log(f"      ✗ 替换失败：{item['id']}（{item['to']}），开始自动回滚...")
            # POSIX 占用兑底（2026-10-26）：检测层不做假承诺，替换期失败时给出
            # 平台化可执行排查指引；Windows 上此处多为真实句柄占用
            if IS_WIN:
                log("      排查指引：Windows 上多为真实句柄占用，关闭打开该文件的程序后重试")
            elif item.get('to'):
                log(f"      排查指引：可执行 lsof +f -- \"{item['to']}\" 查看持有进程，关闭后重试")
            return False
        STATE['appliedItems'].append(item['id'])
        save_state()
        # cleanup 项是"删除目标侧残留"而非替换，日志措辞分开，避免误导排查
        if item.get('kind') == 'cleanup':
            log(f"      已清理目标侧残留 {item['id']}")
        else:
            log(f"      已替换 {item['id']}")
    STATE['phase'] = 'verify'
    save_state()
    return True


# ---------------------------------------------------------------------------
# [5/6] 校验
# ---------------------------------------------------------------------------
def do_verify():
    log("[5/6] 正在校验导入结果...")
    problems = []
    for dbp in PARAMS.get('dbVerify', []):
        p = Path(dbp)
        # 残留检查必须先于打开数据库：WAL 模式库即使用 mode=ro 打开也会创建
        # -wal/-shm（SQLite 行为，只读连接无权在关闭时清理），先开后查会把
        # 自己刚创建的文件判成"残留"，导致校验必然失败回滚（实测 SQLite 3.50）
        for suffix in ('-wal', '-shm'):
            if Path(str(dbp) + suffix).is_file():
                problems.append(f"残留 {suffix} 未清理: {dbp}{suffix}")
        try:
            # immutable=1：刚替换落位的库为冻结状态（应用未启动），零文件副作用
            conn = sqlite3.connect(_sqlite_uri(p), uri=True)
            result = [r[0] for r in conn.execute("PRAGMA integrity_check").fetchall()]
            conn.close()
            if result != ['ok']:
                problems.append(f"数据库校验失败: {p}（{'; '.join(result[:3])}）")
        except sqlite3.Error as e:
            problems.append(f"数据库无法读取: {p}（{e}）")
    for dv in PARAMS.get('dirVerify', []):
        p = Path(dv['path'])
        try:
            # 长路径防御：深工作空间裸 rglob 看不见 >260 子树会少算文件数，
            # 触发“目录内容异常”误判 → 导入成功却被強制回滚（2026-10-26 复审发现）
            n, scanned = 0, 0
            for f in Path(wp(p)).rglob('*'):
                scanned += 1
                if not IS_PREFLIGHT and scanned % 5000 == 0:
                    log(f"      …校验扫描已处理 {scanned} 项")
                if f.is_file():
                    n += 1
        except OSError:
            n = -1
        if n < int(dv.get('minFiles', 1)):
            problems.append(f"目录内容异常: {p}（文件数 {n}，预期 ≥ {dv.get('minFiles', 1)}）")
    if problems:
        for x in problems:
            log(f"      ✗ {x}")
        return False
    log("      校验通过。")
    return True


# ---------------------------------------------------------------------------
# [5.5/6] 路径残留终检（2026-10-23 新增关卡；红灯不回滚——残留属完整性
# 缺陷而非数据损坏，自动回滚代价过重；报告红标 + 完成页醒目提示。
# 背景实锤：scheduler.jobs.project_path 整库漏改致 5 条任务全部失效、
# 郸换现场 .bak 残留 542 处旧路径、演练 junction 桥接把残留伪装成可用）
# ---------------------------------------------------------------------------
SQLITE_HEAD = b'SQLite format 3\x00'
_LIKE_ESC = " LIKE ? ESCAPE '\\'"
# 换位暂存形态识别（2026-10-26 xinan 实机误报根因修复）：
# .mo-<14位ts>/.mi-<14位ts> 目录（move_item 换位暂存，ts=time.strftime
# ('%Y%m%d%H%M%S') 恰 14 位）、.mi-tmp/.mig-tmp 文件（file 型 move 中转残留，
# 本身带 SQLite 头必被发现）、旧版 .mig-old-*/.mig-incoming-*——这些只可能
# 是本技能换位动作产生（用户数据不会用该后缀命名），终检扫描窗口内在盘属
# 生命周期正常或清理失败遗留，不判残留。正则锚定 14 位数字防误伤用户目录。
_SWITCH_RESIDUE_PAT = re.compile(r'\.(mo|mi)-\d{14}$')


def _is_switch_residue_name(name):
    return bool(_SWITCH_RESIDUE_PAT.search(name)
                or name.endswith(('.mi-tmp', '.mig-tmp'))
                or '.mig-old-' in name or '.mig-incoming-' in name)


def _discover_sqlite_template(root, skip_dirs=(), switch_found=None):
    """文件头识别发现 SQLite 库（防库名漂移：应用侧新增库如 DIPS 也能被扫）。

    skip_dirs：扫描根下需跳过的子目录名（tool-output 等工具产物目录里的
    sqlite 副本属用户数据存档，非功能性载体，扫了必误报）。
    switch_found：可选 list——收集被豁免的换位暂存条目（2026-10-26：.mo-/.mi-
    暂存在终检窗口内可能仍在盘——清理调用曾晚于终检、或 rmtree 被占用静默
    失败，被换出的旧库会被当成本次导入残留报红灯，故按形态豁免；留痕交
    调用方输出提示，不静默）。
    长路径防御：迭代根经 wp() 包裹（裸 rglob 对 >260 子树静默不可见→残留终检盲区）；
    返回值保持普通路径（下游 sqlite URI 拼接不兼容 \\?\\ 前缀）。"""
    found = []
    base = Path(root)
    r = Path(wp(root))
    if not r.is_dir():
        return found
    skip = set(skip_dirs or ())
    scanned = 0
    for p in r.rglob('*'):
        scanned += 1
        if not IS_PREFLIGHT and scanned % 2000 == 0:
            log(f"      …残留终检已扫描 {scanned} 项")
        try:
            rel = p.relative_to(r)
            if rel.parts and rel.parts[0] in skip:
                continue
            # 换位暂存豁免：路径任一段命中形态即跳过——.mo-<ts> 目录可出现在
            # 账号根任意深度（moves[].to 决定）；.mi-tmp 文件残留本身带 SQLite
            # 头，不豁免必进发现清单。同一暂存目录下多文件去重，只记一次。
            if any(_is_switch_residue_name(seg) for seg in rel.parts):
                if switch_found is not None:
                    hit = next(seg for seg in rel.parts
                               if _is_switch_residue_name(seg))
                    if hit not in switch_found:
                        switch_found.append(hit)
                continue
            if not p.is_file() or p.stat().st_size < 100:
                continue
            with open(p, 'rb') as f:
                if f.read(16) == SQLITE_HEAD:
                    found.append((rel.as_posix(), base / rel))
        except OSError:
            continue
    return found
    skip = set(skip_dirs or ())
    scanned = 0
    for p in r.rglob('*'):
        scanned += 1
        if not IS_PREFLIGHT and scanned % 2000 == 0:
            log(f"      …残留终检已扫描 {scanned} 项")
        try:
            rel = p.relative_to(r)
            if rel.parts and rel.parts[0] in skip:
                continue
            if not p.is_file() or p.stat().st_size < 100:
                continue
            with open(p, 'rb') as f:
                if f.read(16) == SQLITE_HEAD:
                    found.append((rel.as_posix(), base / rel))
        except OSError:
            continue
    return found


def _discover_sqlite_device_root(root):
    """设备数据根浅层发现：只扫根下直接文件，不递归子目录。

    DIPS 等设备层库落在设备根而不在账号根下（实测：DIPS 在设备根、
    scanRoot=acc_data 扫不到）。不递归是为了避开根下的备份/migration-work
    目录（里面是旧库副本，扫了必误报）。返回普通路径（同上，URI 不兼容前缀）。"""
    found = []
    base = Path(root)
    r = Path(wp(root))
    if not r.is_dir():
        return found
    for p in r.iterdir():
        try:
            if not p.is_file() or p.stat().st_size < 100:
                continue
            with open(p, 'rb') as f:
                if f.read(16) == SQLITE_HEAD:
                    found.append((p.name, base / p.name))
        except OSError:
            continue
    return found


def _like_escape(s):
    return s.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')


def do_residue_verify():
    """导入落地后旧机路径残留终检 + 数据库伴随 .bak 白名单清理。

    分级：
      FAIL（红灯，residueProblems；不触发回滚）——功能性载体残留：
        · 账号数据根下全部 SQLite 库（动态发现）TEXT 列含 anchors，
          teleagent.db 的 part/message 表除外（A 级历史隔离豁免，计数到
          exempted——SQL 层扫，不按文件大小跳：字节扫跳大文件曾致漏判）
        · 定位类配置文件（residueTextFiles）含 anchors
        · 源家目录/数据根仍在目标机存在（演练 junction 桥接伪装检测）
      计数（不红）——历史会话正文豁免量、清理的 .bak。
    返回 problems 列表（空=通过）。幂等，断点重跑无害。
    """
    problems, exempted, cleaned, unreadable = [], [], [], []
    anchors = PARAMS.get('residueAnchors', [])
    scan_root = PARAMS.get('residueScanRoot')
    skip_dirs = PARAMS.get('residueScanSkipDirs', [])
    device_root = PARAMS.get('residueDeviceRoot')
    exempt_map = PARAMS.get('residueExemptTables', {})
    db_targets = []
    switch_residue = []
    if not (anchors and scan_root):
        # 旧版（2026-10-23 前）生成的参数文件无残留键——明示跳过，不假通过
        STATE['residueCheck'] = {"checkedAt": time.strftime(
            '%Y-%m-%dT%H:%M:%SZ', time.gmtime()), "problems": [],
            "note": "旧版参数无残留锚点，跳过终检"}
        save_state()
        log("      路径残留终检跳过（本脚本由旧版技能生成，无残留锚点参数）。")
        return []
    db_targets += _discover_sqlite_template(scan_root, skip_dirs,
                                             switch_found=switch_residue)
    if device_root:
        db_targets += _discover_sqlite_device_root(device_root)
    for rel_key, dbp in db_targets:
        # 伴随 .bak 白名单清理（db 改写备份残留；白名单防误删用户文件）
        for suffix in ('-wal.bak', '-shm.bak', '.bak'):
            bp = Path(str(dbp) + suffix)
            if bp.is_file():
                try:
                    bp.unlink()
                    cleaned.append(bp.name)
                except OSError:
                    pass
        try:
            conn = sqlite3.connect(_sqlite_uri(dbp), uri=True)
            try:
                tables = [r[0] for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'")]
                for t in tables:
                    cols = [r[1] for r in conn.execute(
                        f'PRAGMA table_info("{t}")')]
                    _ex_tables = exempt_map.get(rel_key, ())
                    for col in cols:
                        conds = ' OR '.join('"' + col + '"' + _LIKE_ESC
                                            for _ in anchors)
                        try:
                            n = conn.execute(
                                f'SELECT COUNT(*) FROM "{t}" WHERE {conds}',
                                ['%' + _like_escape(a) + '%' for a in anchors]
                            ).fetchone()[0]
                        except sqlite3.Error:
                            continue
                        if not n:
                            continue
                        if t in _ex_tables:
                            exempted.append(
                                f"{rel_key}:{t}.{col}={n}（历史记录豁免）")
                        else:
                            problems.append(
                                f"DB 残留: {rel_key} {t}.{col} 命中 {n} 行")
            finally:
                conn.close()
        except sqlite3.Error as e:
            # 发现列表里可能有伪 SQLite 头/损坏文件（不可读≠残留）：记录不崩
            unreadable.append(f"{rel_key}（{e}）")
    # 定位类配置文件（failfast 红灯层；db 循环外，只扫一遍）
    for tf in PARAMS.get('residueTextFiles', []):
        p = Path(tf)
        if not p.is_file():
            continue
        try:
            text = p.read_text(encoding='utf-8', errors='replace')
        except OSError:
            continue
        hits = sum(text.count(a) for a in anchors)
        if hits:
            problems.append(f"配置残留: {p.name} 命中 {hits} 处")
    # 演练桥接伪装检测：旧机根在目标机仍存在（恒等场景由生成侧过滤，不传入）
    for probe in PARAMS.get('residueProbes', []):
        if probe and Path(probe).exists():
            problems.append(
                f"旧机路径在新机上仍存在: {probe}——若是演练/测试建的目录联接"
                "（junction），请拆除后重新运行本脚本，桥接会把残留伪装成可用")
    STATE['residueCheck'] = {
        "checkedAt": time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
        "problems": problems, "exempted": exempted,
        "cleanedBackups": cleaned, "unreadable": unreadable,
        "switchResidue": switch_residue}
    save_state()
    if cleaned:
        log(f"      已清理数据库备份残留 {len(cleaned)} 个"
            f"（{', '.join(cleaned[:6])}{'...' if len(cleaned) > 6 else ''}）")
    if unreadable:
        log(f"      ⚠ {len(unreadable)} 个疑似库文件无法读取（伪 sqlite 头/损坏，"
            f"已跳过不计残留）：{', '.join(unreadable[:4])}")
    if switch_residue:
        # 换位暂存属本技能产物（用户数据不会用该后缀命名），不红灯不计数，
        # 留痕给出可执行动作——防 cleanup 静默失败后用户无从知晓
        log(f"      ⚠ 检测到 {len(switch_residue)} 个换位暂存残留未清理"
            f"（{', '.join(switch_residue[:3])}"
            f"{'…' if len(switch_residue) > 3 else ''}）——不影响迁移结果，"
            "可安全删除；重新运行本脚本通常可自动清理")
    if problems:
        for x in problems:
            log(f"      ✗ {x}")
        log("      ⚠ 旧路径残留不触发回滚（数据本身完好）；请按导入报告处理或重新迁移")
    else:
        log("      路径残留终检通过。")
        if exempted:
            log(f"      （历史豁免 {len(exempted)} 组，见导入报告 residueCheck）")
    return problems


# ---------------------------------------------------------------------------
# 回滚（自动，从备份恢复）
# ---------------------------------------------------------------------------
def do_rollback():
    log("      正在回滚目标数据至导入前状态...")
    backup_dir = Path(PARAMS['backupDir'])
    applied = list(STATE.get('appliedItems', []))
    plan_by_id = {it['id']: it for it in PARAMS.get('backupPlan', [])}
    moves_by_id = {m['id']: m for m in PARAMS.get('moves', [])}
    restored, removed = [], []
    for item_id in reversed(applied):
        mv = moves_by_id.get(item_id, {})
        # 清理项（-wal/-shm 垃圾）与 merge 项（blob 合并）不参与回滚
        if mv.get('kind') == 'cleanup' or mv.get('merge'):
            continue
        item = plan_by_id.get(item_id)
        if item is None:
            # 替换前目标不存在（新增型）→ 回滚即删除新增内容。
            # 防御：若目标实际命中某备份项的原位（moves 与 backup 计划 id 漂移的兜底），
            # 说明不是\"新增\"，删除会误删已备份数据 → 跳过并提示人工恢复。
            target = Path(mv.get('to', ''))
            t_norm = _nc(target) if target else ''
            hit_plan = bool(t_norm) and any(
                it.get('source') and _nc(it['source']) == t_norm
                for it in PARAMS.get('backupPlan', []))
            if hit_plan:
                log(f"      ⚠ 回滚跳过 {item_id}：目标 {target} 命中备份计划但 id 未匹配，"
                    f"请从备份目录人工恢复：{PARAMS['backupDir']}")
                continue
            try:
                if _isd(target):
                    shutil.rmtree(wp(target))
                elif _ex(target):
                    os.remove(wp(target))
                removed.append(item_id)
            except OSError as e:
                log(f"      ✗ 回滚删除失败：{item_id}（{e}），请手动处理：{target}")
            continue
        src = backup_dir / safe_id(item_id)
        target = Path(item['source'])
        try:
            if not _ex(src):
                continue
            if _ex(target):
                if _isd(target):
                    shutil.rmtree(wp(target))
                else:
                    os.remove(wp(target))
            os.makedirs(wp(target.parent), exist_ok=True)
            if _isd(src):
                shutil.copytree(wp(src), wp(target))
            else:
                shutil.copy2(wp(src), wp(target))
            restored.append(item_id)
            log(f"      已回滚 {item_id}")
        except OSError as e:
            log(f"      ✗ 回滚失败：{item_id}（{e}），请从备份目录手动恢复：{backup_dir}")
    # 清理切换残留（.mo- 目录中是新数据，恢复后应删除；含旧版 .mig-* 兼容清扫）
    cleanup_switch_residue()
    # 恢复后归一化：dir 型备份可能带回 wal/shm（历史备份或异常形态）；
    # 非空 wal 折叠进恢复后的库（数据不丢）再删，残留 wal 配旧库会打不开
    folded, norm_errors = normalize_db_sidefiles(
        PARAMS.get('dbVerify', []), "回滚恢复后")
    for e in norm_errors:
        log(f"      ⚠ 回滚后库归一化失败：{e}（请手动处理目标侧 -wal/-shm）")
    # 校验恢复结果
    ok = True
    for item_id in restored:
        item = plan_by_id[item_id]
        if not _ex(item['source']):
            log(f"      ⚠ 回滚校验：{item['source']} 未恢复（原数据可能本来不存在）")
    for dbp in PARAMS.get('dbVerify', []):
        p = Path(dbp)
        if not p.is_file():
            continue
        try:
            # immutable=1：恢复后的库为冻结态，零文件副作用
            conn = sqlite3.connect(_sqlite_uri(p), uri=True)
            result = [r[0] for r in conn.execute("PRAGMA integrity_check").fetchall()]
            conn.close()
            if result != ['ok']:
                log(f"      ⚠ 回滚后 DB 校验失败：{p}（{'; '.join(result[:2])}）")
                ok = False
        except sqlite3.Error as e:
            log(f"      ⚠ 回滚后 DB 无法读取：{p}（{e}）")
            ok = False
        for suffix in ('-wal', '-shm'):
            if Path(str(dbp) + suffix).is_file():
                log(f"      ⚠ 回滚后残留 {suffix}：{dbp}{suffix}（请手动删除）")
                ok = False
    STATE['phase'] = 'rolled_back'
    STATE['rollbackAt'] = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
    # 回滚成功后清空已应用清单：重跑脚本按断点续跑会重新执行替换阶段，
    # 否则"已应用但实际已被回滚"会导致跳过替换→校验失败→再回滚的死循环；
    # backedUpItems 保留（备份仍在且幂等，重跑时自动跳过重复备份）
    STATE['appliedItems'] = []
    save_state()
    return ok


# ---------------------------------------------------------------------------
# [6/6] 报告与收尾
# ---------------------------------------------------------------------------
def write_report(extra):
    report = dict(PARAMS.get('reportPrelude', {}))
    report.update({
        "finishedAt": time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
        "result": extra.get('result'),
        # 2026-10-26：--report 回读 apply-run.log 的定位键（复审发现原报告缺这两个键，
        # 远程定性 runLogTail 功能失效）；旧报告无此键时 cmd_report 优雅降级为空
        "workDir": PARAMS.get('workDir'),
        "stateFile": PARAMS.get('stateFile'),
        "replacedItems": STATE.get('appliedItems', []),
        "backedUpItems": STATE.get('backedUpItems', []),
        "backupPath": PARAMS['backupDir'],
        "rollback": extra.get('rollback'),
        "dataVerification": extra.get('verify'),
        "pathAudit": extra.get('pathAudit'),
        "residueCheck": STATE.get('residueCheck'),
    })
    p = Path(PARAMS['backupDir']) / 'import-report.json'
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    return p


def finish_ok():
    # 清理暂存区与切换残留（stage 10：保留备份供恢复）
    cleanup_switch_residue()
    try:
        shutil.rmtree(wp(Path(PARAMS['stagingDir'])), ignore_errors=True)
    except OSError:
        pass
    STATE['phase'] = 'done'
    save_state()
    # 路径落地核验（2026-10-19 修订阶段⑤）：导入时重指/改写出的路径在替换完成后
    # 逐项验证存在性；缺失项如实进报告与控制台，绝不静默、绝不假报成功。
    # 第四轮：missing 按 category 分组输出——'config'（主配置设备路径：MCP 等运行时
    # 不随迁是设计边界）为预期类，降为"重装或禁用"提示行；其余（metadata 重指落点
    # 缺失）是真异常类，保留 ⚠。
    _pa = PARAMS.get('pathAudit') or []
    _missing = [e for e in _pa if not os.path.exists(str(e.get('path', '')))]
    _miss_cfg = [e for e in _missing if e.get('category') == 'config']
    _miss_real = [e for e in _missing if e.get('category') != 'config']
    _path_audit = {"checked": len(_pa),
                   "missingCount": len(_missing),
                   "missing": _missing,
                   "missingConfig": _miss_cfg,
                   "missingLanding": _miss_real,
                   "skipped": PARAMS.get('pathAuditSkipped') or [],
                   "removed": PARAMS.get('pathAuditRemoved') or []}
    report_path = write_report({"result": "success", "verify": "passed",
                                "pathAudit": _path_audit})
    log("[6/6] 完成！")
    log(f"      导入报告：{report_path}")
    _res = STATE.get('residueCheck') or {}
    if _res.get('problems'):
        log(f"      ⚠ 路径残留终检发现 {len(_res['problems'])} 处旧机路径残留"
            f"（详见导入报告 residueCheck；数据完好，未触发回滚）：")
        for x in _res['problems'][:8]:
            log(f"         {x}")
    log(f"      目标数据备份（恢复用）：{PARAMS['backupDir']}")
    if _miss_real:
        log(f"      ⚠ 路径落地核验：{len(_miss_real)}/{len(_pa)} 个改写落点不存在"
            f"（真异常，详见导入报告 pathAudit.missingLanding）：")
        for e in _miss_real[:8]:
            log(f"         {e.get('label', '')} → {e.get('path')}")
    if _miss_cfg:
        log(f"      提示：{len(_miss_cfg)} 处主配置路径未随迁移包（预期行为，不影响迁移结果）")
        log("         MCP 等运行时不随迁移携带，请重装对应服务或在其配置中禁用：")
        for e in _miss_cfg[:8]:
            log(f"         {e.get('label', '')} → {e.get('path')}")
    _removed = PARAMS.get('pathAuditRemoved') or []
    if _removed:
        log(f"      提示：源机登记但未随包落位的技能条目 {len(_removed)} 个已按落位对齐剔除"
            f"（详见导入报告 pathAudit.removed；如需使用请回源机修复后重新导出）")
    _skipped = PARAMS.get('pathAuditSkipped') or []
    if _skipped:
        log(f"      提示：跳过核验的非本地路径 {len(_skipped)} 条"
            f"（URL/环境变量宏，详见导入报告 pathAudit.skipped）")
    log("      请自行打开 TeleAgent 查看迁移结果。")
    for r in PARAMS.get('finalReminders', []):
        log(f"      提醒：{r}")
    log("      按任意键关闭本窗口。")
    if not PARAMS.get('nonInteractive'):
        read_key()


def finish_rollback(reason):
    report_path = write_report({"result": "rolled_back", "rollback": reason,
                                "verify": "failed"})
    log("[6/6] 已自动回滚。")
    log(f"      原因：{reason}")
    log(f"      导入报告：{report_path}")
    log(f"      备份目录：{PARAMS['backupDir']}")
    log("      处理后可重新双击本脚本重试（会断点续跑）。")
    log("      按任意键关闭本窗口。")
    if not PARAMS.get('nonInteractive'):
        read_key()


# ---------------------------------------------------------------------------
# --preflight 只读预检（不写任何数据、不改断点状态）
# ---------------------------------------------------------------------------
def _dir_size(p: Path):
    total = 0
    if _isf(p):
        try:
            return os.stat(wp(p)).st_size
        except OSError:
            return 0
    for root, dirs, files in os.walk(wp(p)):
        for fn in files:
            try:
                total += os.stat(os.path.join(root, fn)).st_size
            except OSError:
                pass
    return total


def _probe_writable(p: Path):
    """目录可写探针：建目录（幂等）→ 写删临时文件 → 仅删除自建且已空的目录。
    探针名用短前缀 .mi-probe-（旓名 .mig-preflight-probe- 在深目录会顶超限）。"""
    try:
        existed = _ex(p)
        os.makedirs(wp(p), exist_ok=True)
        probe = p / ('.mi-probe-' + time.strftime('%H%M%S'))
        Path(wp(probe)).write_text('probe', encoding='utf-8')
        os.remove(wp(probe))
        if not existed:
            try:
                os.rmdir(wp(p))
            except OSError:
                pass
        return True, ''
    except OSError as e:
        return False, str(e)


def _nearest_existing(p: Path):
    """向上找最近存在的祖先（用于 disk_usage 探测盘空间）。"""
    while not p.exists():
        parent = p.parent
        if parent == p:
            return p
        p = parent
    return p


def _disk_of(p: Path):
    """目标盘标识：Windows 返回盘符（大写），其他平台统一 '/'。"""
    drive, _ = os.path.splitdrive(str(p))
    return drive.upper() if drive else os.path.sep


def preflight():
    results = []

    def item(name, ok, message='', hint=None):
        results.append({"name": name, "ok": bool(ok), "message": message, "hint": hint or []})

    def report():
        out = {
            "title": "TeleAgent 设备迁移 · 第二段预检（只读，未写入任何数据）",
            "ok": all(r['ok'] for r in results),
            "checks": results,
            "occupiedFiles": locked,
            "staleLocks": stale,
            "migratedLocks": migrated_locks,
            "crossVolume": cross_vol,
            "replacedExistingCount": replaced_count,
            "notes": [
                "预检在应用运行时执行：应用自身/运行中进程的文件占用属预期，正式执行前需完全退出"
                + ("（Windows：含系统托盘图标）" if IS_WIN else
                   "（macOS：⌘Q 退出，点窗口红叉不算退出）" if sys.platform == 'darwin' else
                   "（Linux：含系统托盘）"),
                "migratedLocks 是随包迁移的 Office/WPS 锁标志残留（源机产生、本机无进程持有），可忽略",
                "占用文件请在退出应用前先关闭（正式脚本会再次检测并等待）",
                "预检通过不等于双击启动链路可用：预检跑在技能运行时 Python 里，双击走启动器实测链（两环境不同）",
                "预检通过不等于执行期绝无故障（如 IO 错误），仍有断点续跑+自动回滚兑底",
            ],
        }
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0 if out['ok'] else 1

    # 1) Python 版本（执行环境）
    v = sys.version_info
    item("pythonVersion", (v.major, v.minor) >= (3, 9),
         f"当前解释器 Python {v.major}.{v.minor}.{v.micro}（需 3.9+）")

    # 2) 参数文件可读 + 必填字段（深度结构由生成器源头 fail-fast，此处只验文件可用）
    try:
        load_params()
        required = ('stagingDir', 'backupDir', 'stateFile', 'moves', 'backupPlan')
        missing = [k for k in required if k not in PARAMS]
        item("paramsFile", not missing,
             "apply-params.json 可读且字段齐全" if not missing else f"缺少字段: {', '.join(missing)}")
    except Exception as e:
        item("paramsFile", False, f"apply-params.json 无法读取: {e}")
        locked, stale, cross_vol, replaced_count = [], [], [], 0
        return report()

    # 3) 断点状态（只读，不修改）：可读 + phase 白名单 + 异常组合提示
    try:
        load_state()
        ph = STATE.get('phase', 'pending')
        ok_ph = ph in PHASE_WHITELIST
        item("stateFile", ok_ph,
             f"断点状态: {ph}（预检不改动）" if ok_ph else f"断点状态异常: {ph}")
        if ok_ph and ph in ('apply', 'verify') and not STATE.get('appliedItems'):
            results[-1]['message'] += "；提示：phase 与已应用清单不一致，正式脚本会重跑替换阶段（幂等）"
    except Exception as e:
        item("stateFile", False, f"状态文件异常: {e}")

    # 4) 暂存区与替换源完整性（cleanup 项无源；merge 项缺源可忽略）
    staging = Path(PARAMS['stagingDir'])
    item("stagingDir", staging.is_dir(), "暂存区存在" if staging.is_dir() else f"暂存区缺失: {staging}")
    missing_src = []
    for m in PARAMS.get('moves', []):
        if m.get('kind') == 'cleanup':
            continue
        src = Path(m.get('from', ''))
        # 长路径防御：深源（如深 unknown 条目）裸 exists 必 False → 预检假失败（2026-10-26 复审）
        if not _ex(src) and not m.get('merge'):
            missing_src.append(str(src))
    item("movesSources", not missing_src,
         "替换源文件齐全" if not missing_src
         else f"{len(missing_src)} 个替换源缺失（前 5 个: {', '.join(missing_src[:5])}）")

    # 5) 回滚可用性（防回滚误删）：目标已存在且非新增/cleanup/merge 的替换项，
    #    其目标路径必须命中备份计划 source；否则回滚时按 id 查不到会被当"新增"删目标。
    plan_srcs = {_nc(it['source'])
                 for it in PARAMS.get('backupPlan', [])}
    uncovered = []
    for m in PARAMS.get('moves', []):
        if m.get('kind') == 'cleanup' or m.get('merge'):
            continue
        to = Path(m.get('to', ''))
        if _ex(to) and _nc(to) not in plan_srcs:
            uncovered.append(str(to))
    item("rollbackCoverage", not uncovered,
         "每个将被替换的既有目标都有备份（回滚可恢复）" if not uncovered
         else f"{len(uncovered)} 个既有替换目标缺少备份，回滚可能误删（前 5: {', '.join(uncovered[:5])}）")

    # 6) 磁盘空间（按盘分算）：
    #    备份：backupDir 所在盘须 > 备份总量×1.1；
    #    替换：逐项串行，file 项 tmp 峰值=单文件、dir 非 merge 项需整份 incoming，
    #         按目标盘分组取单盘峰值（merge/cleanup 不计入）。
    backup_need = 0
    for it in PARAMS.get('backupPlan', []):
        s = Path(it['source'])
        if _ex(s):
            backup_need += _dir_size(s)
    try:
        free = shutil.disk_usage(_nearest_existing(Path(PARAMS['backupDir']))).free
        item("diskSpaceBackup", free > backup_need * 1.1,
             f"备份需约 {backup_need // (1024 * 1024)} MB，备份盘可用 {free // (1024 * 1024)} MB")
    except OSError as e:
        item("diskSpaceBackup", False, f"无法检测备份盘空间: {e}")

    per_disk = {}
    for m in PARAMS.get('moves', []):
        if m.get('kind') == 'cleanup' or m.get('merge') or not m.get('to'):
            continue
        size = _dir_size(Path(m.get('from', ''))) if Path(m.get('from', '')).exists() else 0
        disk = _disk_of(Path(m['to']).parent)
        ent = per_disk.setdefault(disk, {"need": 0, "sample": Path(m['to'])})
        ent['need'] = max(ent['need'], size)
    disk_problems = []
    for disk, ent in sorted(per_disk.items()):
        try:
            free = shutil.disk_usage(_nearest_existing(ent['sample'])).free
            if free <= ent['need']:
                disk_problems.append(
                    f"{disk}: 需约 {ent['need'] // (1024 * 1024)} MB，可用 {free // (1024 * 1024)} MB")
        except OSError as e:
            disk_problems.append(f"{disk}: 无法检测（{e}）")
    item("diskSpaceReplace", not disk_problems,
         "替换空间充足" if not disk_problems else "替换空间不足: " + "; ".join(disk_problems[:5]))

    # 7) 可写性：备份目录 + 各替换目标父目录 + 状态/日志所在目录（探针自动清理）
    targets = {Path(PARAMS['backupDir']), Path(PARAMS['stateFile']).parent}
    for m in PARAMS.get('moves', []):
        if m.get('kind') == 'cleanup' or not m.get('to'):
            continue
        targets.add(Path(m['to']).parent)
    unwritable = []
    for t in sorted(targets):
        ok, err = _probe_writable(t)
        if not ok:
            unwritable.append(f"{t}（{err}）")
    item("writableTargets", not unwritable,
         "备份目录与替换目标均可写" if not unwritable else f"不可写: {'；'.join(unwritable[:5])}")

    # 8) 备份源可读性（提示级，不算失败：预检时应用运行，部分源可能临时占用）
    unreadable = []
    for it in PARAMS.get('backupPlan', []):
        s = Path(it['source'])
        if not _ex(s):
            continue  # 执行器设计为"源不存在则跳过并记入已备份"
        try:
            if _isd(s):
                next(Path(wp(s)).iterdir())
            else:
                with open(wp(s), 'rb'):
                    pass
        except (OSError, StopIteration):
            unreadable.append(str(s))
    item("backupSourcesReadable", True,
         (f"{len(unreadable)} 个备份源当前不可读（可能被应用临时占用，退出后应可读）"
          if unreadable else "备份源可读"), hint=unreadable[:5])

    # 9) 文件占用（提示级）：命中替换目标/备份源的标"高危"，hint 可判定的标"可关"
    locked, stale, migrated_locks = detect_occupancy()
    high_keys = set()
    for m in PARAMS.get('moves', []):
        high_keys.add(_nc(m.get('to', '')))
    for it in PARAMS.get('backupPlan', []):
        high_keys.add(_nc(it.get('source', '')))
    for it in locked:
        key = _nc(it['path'])
        it['high'] = key in high_keys
        it['closable'] = bool(it.get('hint')) and it['hint'] != '其他程序'

    # 10) 同卷告警（提示级）：跨卷走拷贝路径耗时更长，非错误
    cross_vol = []
    for m in PARAMS.get('moves', []):
        if m.get('kind') == 'cleanup' or not m.get('from') or not m.get('to'):
            continue
        if _disk_of(Path(m['from'])) != _disk_of(Path(m['to'])):
            cross_vol.append(m['id'])

    # 11) 将整体替换的既有目标数量（信息级）
    replaced_count = sum(1 for m in PARAMS.get('moves', [])
                         if m.get('kind') != 'cleanup' and not m.get('merge')
                         and Path(m.get('to', '')).exists())

    return report()


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
def main():
    if '--preflight' in sys.argv[1:]:
        return preflight()
    # 启动日志前置（2026-10-26）：PARAMS 就绪前先写同目录固定日志，任何早期
    # 异常必留痕——杜绝"无输出、无日志、state 不动"三无盲区（实机缺陷复盘）
    try:
        with open(BOOT_LOG, 'a', encoding='utf-8') as f:
            f.write(f"===== boot {time.strftime('%Y-%m-%dT%H:%M:%SZ')} "
                    f"pid={os.getpid()} platform={sys.platform} "
                    f"py={sys.version.split()[0]} argv={sys.argv[1:2]} =====\n")
    except OSError:
        pass
    try:
        load_params()
    except Exception:
        log("启动失败：apply-params.json 无法读取（本脚本必须与 apply-params.json 同目录）。")
        log(traceback.format_exc(limit=3))
        print("按任意键关闭。")
        read_key()
        return 1
    load_state()
    # boot 痕迹（独立字段，不污染断点语义）：远程一看即知脚本是否跑起来过、
    # 卡在哪一阶段——A 类（进程/占用卡死）与 B 类（Python 未启动）一眼分辨
    STATE['bootAt'] = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
    STATE['bootPhase'] = 'checking-process'
    save_state()
    non_interactive = PARAMS.get('nonInteractive', False)

    # 断点续跑：按已持久化阶段跳到相应位置
    if STATE['phase'] == 'done':
        log("本迁移此前已完成。如需重做请删除状态文件或使用新的迁移包。")
        return 0
    if STATE['phase'] == 'rolled_back':
        log("本迁移此前已回滚。处理完问题后可重新运行：备份将复用（跳过），替换阶段重新执行。")

    log("=" * 60)
    log("TeleAgent 设备迁移 · 第二阶段生效脚本")
    log("=" * 60)
    log("提示：执行期间请勿启动 TeleAgent；关闭窗口=安全取消（不写入），")
    log("      重新双击本脚本可断点续跑，不会产生半成品状态。")

    # [1/6] 进程
    if not wait_process_exit():
        return 1
    # [2/6] 占用
    STATE['bootPhase'] = 'checking-occupancy'
    save_state()
    if not wait_occupancy():
        return 1
    # [3/6] 备份
    STATE['bootPhase'] = 'backup'
    save_state()
    if STATE['phase'] not in ('apply', 'verify'):
        if not do_backup():
            return 1
    else:
        log("[3/6] 备份此前已完成，跳过。")
    # [4/6] 替换
    STATE['bootPhase'] = 'apply'
    save_state()
    if not do_apply():
        ok = do_rollback()
        finish_rollback("替换阶段失败")
        return 1
    # [5/6] 校验
    STATE['bootPhase'] = 'verify'
    save_state()
    if not do_verify():
        do_rollback()
        finish_rollback("校验阶段失败")
        return 1
    # 换位暂存先清后检（2026-10-26 xinan 实机误报根因：终检扫描窗口内
    # .mo-/.mi- 换位暂存仍在盘，被换出的旧库（上一轮旧版导入落地残留）被当
    # 成本次导入残留报红——move_item 设计本意即"verify 通过后清理"，原清理
    # 调用却放在 finish_ok 晚于终检。此处提前：幂等（重跑 glob 空转）；断点
    # 续跑 phase=verify 重走本段安全；回滚走 backupDir 不依赖 .mo-，提前清
    # 理无碍；finish_ok 内原调用保留为兜底。删除失败（占用）由终检豁免兜底。）
    cleaned_switch = cleanup_switch_residue()
    if cleaned_switch:
        log(f"      已清理换位暂存残留 {len(cleaned_switch)} 个"
            f"（{', '.join(cleaned_switch[:4])}"
            f"{'…' if len(cleaned_switch) > 4 else ''}）")
    # [5.5/6] 路径残留终检（红灯不回滚，2026-10-23 新增关卡）
    STATE['bootPhase'] = 'residue-check'
    save_state()
    do_residue_verify()
    # [6/6] 完成
    STATE['bootPhase'] = 'done'
    save_state()
    finish_ok()
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        log("已手动中止。当前进度已记录，重新双击本脚本可断点续跑。")
        sys.exit(130)
    except Exception:
        log("发生未预期错误：")
        log(traceback.format_exc(limit=3))
        log("目标数据未被破坏（已写入部分会保留备份）。重新运行本脚本可断点续跑。")
        if not (PARAMS or {}).get('nonInteractive', False):
            log("按任意键关闭。")
            read_key()
        sys.exit(1)
