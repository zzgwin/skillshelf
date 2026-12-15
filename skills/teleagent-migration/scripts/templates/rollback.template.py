# -*- coding: utf-8 -*-
"""
rollback.template.py —— 手动回滚脚本执行体（模板）
由 make_rollback_script.py 按本次导入实例参数生成配套 rollback-params.json 后交付。
自包含：仅用标准库，不依赖技能目录（目标应用已退出，技能运行时不可用）。

用途：导入成功后想回到导入前状态时双击「回滚迁移」执行本脚本。
恢复计划（restorePlan）在生成时已从 moves + backupPlan 推导好，本模板只执行：
  - restore：被覆盖项从备份目录还原到原位置——事务性换位：备份内容先落
    「.rb-incoming」，再与目标现有内容换位（现有内容保名保留为「.rb-old」），
    校验通过后才统一删除 .rb-old；任何失败自动反向换位，目标回到运行本
    脚本之前的状态（导入后状态仍完整可用）
  - remove：导入时新增的项 → 移入回收区（rollback-removed/），不硬删；失败回退时移回原位
  - cleanup：恢复 DB 前先清 DB 伴随文件——非空 -wal 先 checkpoint 折叠进当前库
    （数据随 .rb-old 保留，恢复/回退都不丢），再删 -wal/-shm（旧 wal 配新 db
    是"回滚后打不开"的元凶；scheduler.db / im-service.db 同样处理）
  - merge（blob 合并）不参与回滚：GUID 全局唯一幂等，残留无冲突风险

执行阶段（用户双击启动器后看到的步骤）：
  [1/5] 检测 TeleAgent 进程是否已退出
  [2/5] 检测恢复目标文件占用（列清单等待关闭）
  [3/5] 按计划恢复（条目级换位；中断/半途换位可自动修复续跑）
  [4/5] 校验：DB 归一化 + integrity_check + -wal/-shm 无残留 + 主配置可解析 + 已恢复项存在
  [5/5] 写回滚报告 → 提示用户打开 TeleAgent
失败语义（事务性）：恢复期任一条目失败或校验未通过 → 自动把已换位/已移除
的条目全部反向回退，回到运行本脚本之前的状态；反向回退自身被占用卡住时置
phase=reversing，处理后重新双击续跑回退。
关窗=安全取消（已完成的换位保留，按 doneItems 续跑；半途换位重新运行时自动修复）。

只读预检（--preflight）：参数/备份目录/恢复源/磁盘空间/目标可写性；不写任何数据。
"""
import sys
import os
import json
import time
import shutil
import sqlite3
import traceback
from pathlib import Path

IS_WIN = sys.platform == 'win32'
STALE_LOCK_SECONDS = 24 * 3600
PHASE_WHITELIST = {'pending', 'restoring', 'verifying', 'reversing', 'done', 'failed'}

# 2026-10-26 三平台启动链路修复（与 apply 模板同构，禁止单边改）。
# 启动日志前置 + boot 痕迹 + 进程检测自免疫/封闭匹配/白盒/逃生门。
IS_PREFLIGHT = '--preflight' in sys.argv
BOOT_LOG = Path(__file__).resolve().parent / 'rollback-run.log'


def _sqlite_uri(p):
    """SQLite 只读 URI（2026-10-26 与 apply 同款）：路径含 ? #% 时百分号转义。"""
    from urllib.parse import quote
    return f"file:{quote(str(p).replace(chr(92), '/'), safe=':/')}?mode=ro&immutable=1"

# ---------------------------------------------------------------------------
# Windows 长路径防御（2026-10-24 实机缺陷回归；与 apply 模板同步维护）
# 换位后缀 .rb-incoming/.rb-old 本就是短名，但备份/恢复的内容树可能超过 260，
# 所有文件系统调用仍需经 wp() 包裹；裸 .exists()/.is_dir() 对 >260 一律
# 返回 False，判断必须走 _ex/_isd。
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
    p_file = Path(__file__).resolve().parent / 'rollback-params.json'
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
    defaults = {
        "phase": "pending",
        "backupPath": PARAMS['backupDir'],
        "startedAt": time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
        "doneItems": [],
        "skippedItems": [],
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
    # 启动日志前置（2026-10-26 与 apply 同款）：PARAMS 未就绪时写脚本同目录固定日志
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
            # setcbreak（非 setraw，2026-10-26）：保留 ISIG，Ctrl+C 可中止
            tty.setcbreak(fd)
            ch = sys.stdin.read(1)
            print(ch, flush=True)
            return ch
        finally:
            termios.tcsetattr(fd, termios.TCSADRAIN, old)
    except Exception:
        return None


def _strip_jsonc(text):
    import re
    t = re.sub(r'^\s*//.*$', '', text, flags=re.M)
    t = re.sub(r'/\*.*?\*/', '', t, flags=re.S)
    return t


# ---------------------------------------------------------------------------
# [1/5] 进程退出检测（2026-10-26 与 apply 同构：自免疫 + 封闭匹配 + 白盒 + 逃生门）
# ---------------------------------------------------------------------------
def list_processes():
    """收集 (pid, name_lower)，排除自身进程树；三平台同构（见 apply 模板注释）。"""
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
    """封闭匹配（与 apply 同款）：精确名 / w+'.exe' / w+' helper' 前缀。
    返回 [(pid, name)] 白盒详情。"""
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
    """逃生门（与 apply 同款）：只杀封闭匹配命中的 PID，逐项留痕。"""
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
    log("[1/5] 正在检测 TeleAgent 进程是否已退出...")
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
# [2/5] 文件占用检测（恢复目标目录）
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
    """占用探测（2026-10-26 平台语义澄清，与 apply 同款）：Windows 上有效；
    POSIX 恒返回 True，真实冲突由恢复期失败兜底。"""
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
    """（与 apply 同款语义）返回占用清单；扫描进度输出（preflight 下抑制）。"""
    locked = {}
    for root_s in PARAMS.get('occupancyRoots', []):
        # 长路径防御：迭代根 wp() 包裹（深工作空间占用文件裸 rglob 不可见→漏报）；
        # 展示路径用原 root 拼 rel，保持普通形式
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
                    rel = f.relative_to(root)
                    plain = Path(root_s) / rel
                    if plain.suffix.lower() in DOC_EXTS and not try_exclusive(f):
                        locked.setdefault(str(plain), hint_for(plain.name))
                except OSError:
                    continue
        except OSError:
            continue
    return [{"path": p, "hint": h} for p, h in sorted(locked.items())]


def wait_occupancy():
    log("[2/5] 正在检测恢复目标文件占用...")
    non_interactive = PARAMS.get('nonInteractive', False)
    while True:
        locked = detect_occupancy()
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
        log("      关闭后按任意键继续；按 Q 放弃")
        key = read_key()
        if key is None or key.strip().lower() == 'q':
            log("      已放弃（未写入任何数据）。")
            return False
        # 按键 → 立即重检（2026-10-26：去掉多线程自动重检，与 apply 同款）


# ---------------------------------------------------------------------------
# [3/5] 按计划恢复（事务性换位：备份内容落 incoming，与现有内容换位保留 .rb-old；
#       任一条目失败即中止，由 main 触发 do_reverse 全量反向回退，不留半回滚状态）
# ---------------------------------------------------------------------------
RB_OLD = '.rb-old'
RB_INCOMING = '.rb-incoming'


def _rm_path(p):
    """删除文件或目录（长路径包裹，>260 深树裸删必失败）；返回 OSError 或 None。"""
    try:
        if _isd(p) and not os.path.islink(wp(p)):
            shutil.rmtree(wp(p))
        elif _ex(p) or os.path.islink(wp(p)):
            os.remove(wp(p))
    except OSError as e:
        return e
    return None


def do_restore():
    log("[3/5] 正在按计划恢复到导入前状态...")
    done = set(STATE.get('doneItems', []))
    failure = None
    for act in PARAMS.get('restorePlan', []):
        if act['id'] in done:
            continue
        action = act['action']
        try:
            if action == 'cleanup':
                # 恢复 DB 前清理伴随文件：非空 -wal 先折叠进当前库（数据随换位
                # 保留在 .rb-old 一侧，无论最终恢复成功还是反向回退都不丢）
                dbs = sorted({t[:-4] for t in act['target'] if str(t).endswith('-wal')})
                folded, errs = normalize_db_sidefiles(dbs, "恢复前清理 DB 伴随文件")
                leftover = [t for t in act['target'] if _ex(t)]
                if errs or leftover:
                    raise OSError("; ".join([str(e) for e in errs] + leftover))
                STATE['doneItems'].append(act['id'])
                done.add(act['id'])
                log(f"      已清理 {act['id']}")
            elif action == 'restore':
                src = Path(act['from'])
                dst = Path(act['to'])
                if not _ex(src):
                    # 导入前该项本不存在（apply 备份时跳过）→ 无需恢复
                    if act['id'] not in STATE.get('skippedItems', []):
                        STATE['skippedItems'].append(act['id'])
                    STATE['doneItems'].append(act['id'])
                    done.add(act['id'])
                    save_state()
                    continue
                old = dst.with_name(dst.name + RB_OLD)
                incoming = dst.with_name(dst.name + RB_INCOMING)
                # 上次中断的半途换位自动修复：
                #   old 在、dst 不在 = 换位做了一半 → old 先放回原位重做
                if _ex(old) and not _ex(dst):
                    os.rename(wp(old), wp(dst))
                    log(f"      已修复半途换位残留：{old.name}")
                elif _ex(old) and _ex(dst):
                    # 换位已完成但断点没来得及落盘 → 补记（否则回退时找不到 old）
                    STATE.setdefault('oldByItem', {})[act['id']] = str(old)
                    STATE['doneItems'].append(act['id'])
                    done.add(act['id'])
                    save_state()
                    log(f"      已补记完成项断点：{act['id']}")
                    continue
                _rm_path(incoming)
                if _isd(src):
                    shutil.copytree(wp(src), wp(incoming))
                else:
                    os.makedirs(wp(dst.parent), exist_ok=True)
                    shutil.copy2(wp(src), wp(incoming))
                swapped = False
                try:
                    if _ex(dst):
                        os.rename(wp(dst), wp(old))
                        swapped = True
                    os.rename(wp(incoming), wp(dst))
                except OSError:
                    if swapped and _ex(old) and not _ex(dst):
                        os.rename(wp(old), wp(dst))   # 项内补偿：old 换回
                    _rm_path(incoming)
                    raise
                if swapped:
                    STATE.setdefault('oldByItem', {})[act['id']] = str(old)
                else:
                    STATE.setdefault('addedByRestore', []).append(act['id'])
                STATE['doneItems'].append(act['id'])
                done.add(act['id'])
                log(f"      已恢复 {act['id']}")
            elif action == 'remove':
                # 导入时新增的项：移入回收区（不硬删；失败回退时移回原位）
                target = Path(act['target'])
                if _ex(target):
                    rid = act['id'].replace(':', '__').replace('/', '_').replace('\\', '_')
                    dst_dir = Path(PARAMS['removedDir']) / rid
                    os.makedirs(wp(PARAMS['removedDir']), exist_ok=True)
                    if _ex(dst_dir):
                        shutil.rmtree(wp(dst_dir), ignore_errors=True)
                    shutil.move(wp(target), wp(dst_dir))
                    STATE.setdefault('removedByItem', {})[act['id']] = str(dst_dir)
                STATE['doneItems'].append(act['id'])
                done.add(act['id'])
                log(f"      已移除新增项 {act['id']}（进回收区）")
            save_state()
        except OSError as e:
            failure = {"id": act['id'], "action": action, "error": str(e)}
            # 失败收尾：清掉本项半成品 incoming（此时未换位：dst 未动、old 未
            # 占用——直接删安全；若失败发生在换位补偿后，incoming 已清理，此处空删）
            if action == 'restore':
                _t = Path(act['to'])
                _rm_path(_t.with_name(_t.name + RB_INCOMING))
            log(f"      ✗ 恢复失败：{act['id']}（{e}）")
            break
    if failure:
        STATE['failures'] = [failure]
        save_state()
        return False
    log("      恢复完成。")
    return True


# ---------------------------------------------------------------------------
# [4/5] 校验（回滚后必须能正常打开：DB 完整 + wal/shm 无残留 + 配置可解析）
# ---------------------------------------------------------------------------
def normalize_db_sidefiles(dbs, reason):
    """冻结态数据库伴随文件归一化：非空 -wal 先 checkpoint 折叠进主库
    （备份/恢复带回的可能是导入前真实数据，折叠才不丢）再删 -wal/-shm。
    仅在应用已确认完全退出后调用（脚本自包含，逻辑与 db_snapshot 同源）。
    返回 (folded_dbs, errors)。"""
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


def do_verify():
    log("[4/5] 正在校验回滚结果...")
    problems = []
    verify = PARAMS.get('verify', {})
    # 恢复后归一化必须先于残留检查：dir 型备份（scheduler/im-service 整目录）
    # 可能带回 wal/shm（历史备份带入），若不先折叠+清理，残留检查必失败且
    # 恢复计划无条目可清它 → 重跑永远失败的死局。折叠优先保数据。
    folded, norm_errors = normalize_db_sidefiles(verify.get('dbs', []), "回滚恢复后")
    for e in norm_errors:
        problems.append(f"库归一化失败: {e}")
    restored_ids = [i for i in STATE.get('doneItems', []) if not i.endswith(':wal-shm')]
    plan_by_id = {a['id']: a for a in PARAMS.get('restorePlan', [])}

    # 1) -wal/-shm 残留检查必须先于打开数据库：WAL 库即使用 mode=ro 打开也会
    #    创建 -wal/-shm（只读连接无权清理），先开后查会自证其罪导致校验必然失败
    for dbp in verify.get('dbs', []):
        for suffix in ('-wal', '-shm'):
            if Path(str(dbp) + suffix).is_file():
                problems.append(f"残留 {suffix} 未清理: {dbp}{suffix}")
    # 2) 数据库完整性（导入前不存在的不校验）；immutable=1 零文件副作用
    for dbp in verify.get('dbs', []):
        p = Path(dbp)
        if not p.is_file():
            continue
        try:
            conn = sqlite3.connect(_sqlite_uri(p), uri=True)
            result = [r[0] for r in conn.execute("PRAGMA integrity_check").fetchall()]
            conn.close()
            if result != ['ok']:
                problems.append(f"数据库校验失败: {p}（{'; '.join(result[:3])}）")
        except sqlite3.Error as e:
            problems.append(f"数据库无法读取: {p}（{e}）")
    # 3) 主配置可解析（容忍 // 注释）
    for jf in verify.get('jsoncFiles', []):
        p = Path(jf)
        if not p.is_file():
            continue
        try:
            json.loads(_strip_jsonc(p.read_text(encoding='utf-8', errors='replace')))
        except (OSError, ValueError) as e:
            problems.append(f"主配置无法解析: {p}（{e}）")
    # 4) 已恢复项确实回到原位
    for rid in restored_ids:
        act = plan_by_id.get(rid)
        if act and act['action'] == 'restore' and act['id'] not in STATE.get('skippedItems', []):
            if not _ex(act['to']):
                problems.append(f"已恢复项缺失: {act['to']}（{rid}）")
    if problems:
        for x in problems:
            log(f"      ✗ {x}")
        return False
    log("      校验通过。")
    return True


# ---------------------------------------------------------------------------
# 反向回退（事务性失败语义）：把本次运行已完成的 restore/remove 全部还原，
# 目标回到运行本脚本之前的状态（= 导入后已校验状态，可正常打开应用）。
# 幂等且可断点续跑：逐项回退、逐项落盘；phase=reversing 时重新双击继续。
# ---------------------------------------------------------------------------
def do_reverse():
    log("      正在自动回退本次回滚的全部改动（恢复到运行本脚本前状态）...")
    plan_by_id = {a['id']: a for a in PARAMS.get('restorePlan', [])}
    olds = STATE.setdefault('oldByItem', {})
    removed_map = STATE.setdefault('removedByItem', {})
    added = STATE.setdefault('addedByRestore', [])
    errors = []
    for item_id in reversed(list(STATE.get('doneItems', []))):
        act = plan_by_id.get(item_id)
        if act is None:
            continue
        try:
            if act['action'] == 'restore':
                dst = Path(act['to'])
                if item_id in olds:
                    oldp = Path(olds[item_id])
                    if _ex(oldp):
                        e = _rm_path(dst)
                        if e:
                            raise OSError(f"无法清掉已恢复内容 {dst}: {e}")
                        os.rename(wp(oldp), wp(dst))
                    else:
                        log(f"      ⚠ 回退：{item_id} 的保留份（.rb-old）缺失，目标保持现状")
                    olds.pop(item_id, None)
                elif item_id in added and _ex(dst):
                    e = _rm_path(dst)
                    if e:
                        raise OSError(f"无法移除回滚新增内容 {dst}: {e}")
                    added.remove(item_id)
            elif act['action'] == 'remove':
                src_p = removed_map.get(item_id)
                if src_p and _ex(src_p):
                    target = Path(act['target'])
                    if not _ex(target):
                        shutil.move(wp(src_p), wp(target))
                    removed_map.pop(item_id, None)
            # cleanup 条目无需回退：-wal 数据已折叠进随 old 换回的库
            STATE['doneItems'].remove(item_id)
            if item_id in STATE.get('skippedItems', []):
                STATE['skippedItems'].remove(item_id)
            save_state()
        except (OSError, ValueError) as e:
            errors.append({"id": item_id, "action": act['action'], "error": str(e)})
            log(f"      ✗ 回退失败：{item_id}（{e}）——关闭占用程序后重新双击本脚本继续回退")
    if errors:
        STATE['failures'] = errors
        save_state()
        return False
    STATE['doneItems'] = []
    STATE['skippedItems'] = []
    STATE['oldByItem'] = {}
    STATE['removedByItem'] = {}
    STATE['addedByRestore'] = []
    STATE['phase'] = 'pending'
    save_state()
    log("      已回到本次回滚运行前的状态；处理问题后可重新双击本脚本重试回滚。")
    return True


def cleanup_rb_olds():
    """成功收尾：删除各条目换位保留的 .rb-old（导入后内容，成功后不再需要）。"""
    n = 0
    for old in list((STATE.get('oldByItem') or {}).values()):
        if _rm_path(Path(old)) is None:
            n += 1
        else:
            log(f"      ⚠ 旧内容清理失败（可手动删除）：{old}")
    STATE['oldByItem'] = {}
    if n:
        log(f"      已清理 {n} 项换位保留的旧内容（.rb-old）")


# ---------------------------------------------------------------------------
# [5/5] 报告
# ---------------------------------------------------------------------------
def write_report(result, extra=None):
    notes = {
        "success": "已把目标设备恢复到本次导入前的状态；新增项在回收区（rollback-removed），"
                   "blob 合并不撤销（GUID 幂等无冲突）；设备类文件不参与回滚",
        "auto_reverted": "本次回滚未完成：目标设备已自动恢复到运行回滚脚本之前的状态"
                         "（导入后状态，可正常使用）；处理问题后可重新双击重试",
        "reversing_incomplete": "自动回退未完成（断点已保存）：关闭占用程序后重新双击本脚本继续回退，"
                                "目标当前处于中途，请勿启动 TeleAgent",
    }
    rep = {
        "rollbackTime": time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
        "backupDir": PARAMS['backupDir'],
        "result": result,
        "restoredItems": [i for i in STATE.get('doneItems', []) if not i.endswith(':wal-shm')],
        "skippedItems": STATE.get('skippedItems', []),
        "removedItems": [i for i in STATE.get('doneItems', [])],
        "failures": STATE.get('failures', []),
        "note": notes.get(result, ""),
    }
    if extra:
        rep.update(extra)
    try:
        Path(PARAMS['reportFile']).write_text(
            json.dumps(rep, ensure_ascii=False, indent=2), encoding='utf-8')
    except OSError as e:
        log(f"      ⚠ 回滚报告写入失败：{e}")


# ---------------------------------------------------------------------------
# --preflight 只读预检（不写任何数据、不改断点状态）
# ---------------------------------------------------------------------------
def _dir_size(p: Path):
    total = 0
    scanned = 0
    # 长路径防御：深树裸 rglob 不可见会低估空间需求
    for f in Path(wp(p)).rglob('*'):
        scanned += 1
        if not IS_PREFLIGHT and scanned % 2000 == 0:
            log(f"      …空间估算已扫描 {scanned} 项")
        try:
            if f.is_file():
                total += f.stat().st_size
        except OSError:
            pass
    return total


def _probe_writable(p: Path):
    """试探目录可写：临时建删一个探测文件（长路径包裹）。"""
    try:
        os.makedirs(wp(p), exist_ok=True)
        probe = p / f'.mi-probe-{os.getpid()}'
        Path(wp(probe)).write_text('x', encoding='utf-8')
        os.remove(wp(probe))
        return True
    except OSError:
        return False


def preflight():
    checks = []

    def add(name, ok, msg=""):
        checks.append({"name": name, "ok": bool(ok), "message": msg if not ok else ""})

    try:
        params = load_params()
    except (OSError, ValueError) as e:
        print(json.dumps({"ok": False, "errors": [f"参数文件无法读取: {e}"]},
                         ensure_ascii=False))
        sys.exit(1)
    # 1) Python 版本
    add("pythonVersion", sys.version_info >= (3, 9),
        f"Python 版本过低: {sys.version.split()[0]}（需 3.9+）")
    # 2) 断点状态
    s_file = Path(params['stateFile'])
    state = {}
    if s_file.is_file():
        try:
            state = json.loads(s_file.read_text(encoding='utf-8'))
        except (ValueError, OSError):
            state = {}
    ph = state.get('phase', 'pending')
    add("stateFile", ph in PHASE_WHITELIST or not state, f"断点状态非法: {ph}")
    add("rollbackDone", ph != 'done', "本次导入的回滚已执行完成，无需重复回滚")
    # 3) 备份目录存在
    backup = Path(params['backupDir'])
    add("backupExists", backup.is_dir(), f"备份目录不存在: {backup}")
    # 4) 恢复源存在（restore 项 from）：备份计划只含导入时已存在的项，
    #    缺失即备份内容被删/损坏，执行时该项会被跳过且无法恢复——预检阶段就要拦下
    missing_src = [a['from'] for a in params.get('restorePlan', [])
                   if a['action'] == 'restore' and not Path(a['from']).exists()]
    add("restoreSources", not missing_src,
        f"有 {len(missing_src)} 个备份恢复源缺失（备份目录可能被改动），"
        "执行时该项将跳过且无法恢复: " + "; ".join(missing_src[:3]))
    # 5) 目标可写性（恢复落位的父目录 + 回收区）
    un_writable = []
    for a in params.get('restorePlan', []):
        if a['action'] == 'restore':
            tp = Path(a['to'])
            base = tp if a.get('kind') == 'dir' else tp.parent
            if base.exists() and not _probe_writable(base):
                un_writable.append(str(base))
    removed_dir = Path(params['removedDir'])
    if not _probe_writable(removed_dir):
        un_writable.append(str(removed_dir))
    add("writableTargets", not un_writable, "以下恢复目标不可写: " + "; ".join(un_writable[:3]))
    # 6) 磁盘空间：事务性回滚同时容纳两部分——恢复内容 + .rb-old 保留份
    #    （回滚前旧内容，成功后才删，≈2×恢复大小）；路径不存在时向上找最近存在祖先探测
    need = sum(_dir_size(Path(a['from'])) for a in params.get('restorePlan', [])
               if a['action'] == 'restore' and Path(a['from']).exists())
    need *= 2
    low_disks = []
    seen_disks = set()
    for a in params.get('restorePlan', []):
        if a['action'] == 'restore':
            tp = Path(a['to'])
            drive = os.path.splitdrive(str(tp))[0] or str(tp)[:1]
            if drive in seen_disks:
                continue
            seen_disks.add(drive)
            probe = tp if not tp.suffix else tp.parent
            while not probe.exists() and probe.parent != probe:
                probe = probe.parent
            if shutil.disk_usage(str(probe)).free < need:
                low_disks.append(str(tp))
    add("diskSpaceRestore", not low_disks,
        f"恢复目标盘空间不足（含换位保留份约需 {need // 1024 // 1024}MB，即恢复内容的2倍）: "
        + "; ".join(low_disks[:3]))
    # 7) 占用提示（预检时被占用不算失败，正式执行会等待）
    occ = detect_occupancy()
    ok_all = all(c['ok'] for c in checks)
    out = {
        "ok": ok_all,
        "checks": checks,
        "occupiedFiles": len(occ),
        "teleagentRunning": bool(running_teleagent()),
    }
    print(json.dumps(out, ensure_ascii=False))
    sys.exit(0 if ok_all else 1)


# ---------------------------------------------------------------------------
def main():
    if '--preflight' in sys.argv[1:]:
        preflight()
        return
    # 启动日志前置（2026-10-26 与 apply 同款）：早期异常必留痕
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
        log("启动失败：rollback-params.json 无法读取（本脚本必须与 rollback-params.json 同目录）。")
        log(traceback.format_exc(limit=3))
        print("按任意键关闭。")
        read_key()
        return 1
    load_state()
    # boot 痕迹（独立字段，不污染断点语义）
    STATE['bootAt'] = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
    STATE['bootPhase'] = 'checking-process'
    save_state()
    try:
        if STATE.get('phase') == 'done':
            log("本次导入的回滚已完成，无需重复执行（如需再次导入请重新走导入流程）。")
            return
        log("TeleAgent 设备迁移 - 回滚到导入前状态")
        log(f"      备份目录：{PARAMS['backupDir']}")
        STATE['bootPhase'] = 'checking-occupancy'
        save_state()
        if not wait_process_exit():
            return
        if not wait_occupancy():
            return
        STATE['bootPhase'] = 'restoring'
        save_state()
        # 上次运行中断在自动回退阶段 → 直接续跑回退（不进入新恢复）
        if STATE.get('phase') == 'reversing':
            log("续跑：上次回滚中止于自动回退阶段，正在继续回退...")
            if not do_reverse():
                write_report('reversing_incomplete')
                log("[结果] 自动回退未完成（断点已保存）。关闭占用程序后重新双击本脚本继续回退。")
                return 1
            write_report('auto_reverted')
            log("[结果] 已完成回退：目标处于本次回滚运行之前的导入后状态（可正常使用）。")
            log("       处理此前的问题后，如仍想回滚可重新双击本脚本重试。")
            return 1
        STATE['phase'] = 'restoring'
        if STATE.get('startedAt') is None:
            STATE['startedAt'] = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
        save_state()
        if not do_restore():
            STATE['phase'] = 'reversing'
            save_state()
            log("      恢复中断 → 自动回退本次已完成的全部改动...")
            if not do_reverse():
                write_report('reversing_incomplete')
                log("[结果] 自动回退未完成（断点已保存）。关闭占用程序后重新双击本脚本继续回退；")
                log(f"       备份目录保留在 {PARAMS['backupDir']}。")
                return 1
            write_report('auto_reverted')
            log("[结果] 本次回滚未完成；目标已自动恢复到运行本脚本之前的状态（导入后状态，可正常使用）。")
            log(f"       处理失败原因后可重新双击重试。备份目录保留在 {PARAMS['backupDir']}。")
            return 1
        STATE['phase'] = 'verifying'
        STATE['bootPhase'] = 'verifying'
        save_state()
        if not do_verify():
            STATE['phase'] = 'reversing'
            save_state()
            log("      校验未通过 → 自动回退本次回滚的全部改动...")
            if not do_reverse():
                write_report('reversing_incomplete')
                log("[结果] 自动回退未完成（断点已保存）。关闭占用程序后重新双击本脚本继续回退。")
                return 1
            write_report('auto_reverted')
            log("[结果] 本次回滚未完成；目标已自动恢复到运行本脚本之前的状态（导入后状态，可正常使用）。")
            log(f"       处理校验问题后可重新双击重试。备份目录保留在 {PARAMS['backupDir']}。")
            return 1
        # 成功：清理换位保留的旧内容，落报告
        cleanup_rb_olds()
        STATE['phase'] = 'done'
        STATE['finishedAt'] = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
        save_state()
        write_report('success')
        log("[5/5] 回滚完成：目标设备已恢复到导入前状态。")
        log(f"      回滚报告：{PARAMS['reportFile']}")
        log("      导入时新增的文件在回收区（rollback-removed），确认不需要后可手动删除。")
        log("      现在可以打开 TeleAgent 检查。")
        return 0
    except Exception:
        log("发生未预期错误：")
        log(traceback.format_exc()[-1500:])
        # 未预期异常同样不留在半回滚状态：能回退就自动回退
        if STATE.get('phase') in ('restoring', 'verifying'):
            try:
                STATE['phase'] = 'reversing'
                save_state()
                log("      → 正在自动回退本次已完成的改动...")
                if do_reverse():
                    write_report('auto_reverted')
                    log("[结果] 已恢复到运行本脚本之前的状态（导入后状态，可正常使用）；"
                        "处理问题后可重新双击重试。")
                else:
                    write_report('reversing_incomplete')
            except Exception:
                log(traceback.format_exc()[-800:])
        else:
            try:
                STATE['phase'] = 'failed'
                save_state()
            except Exception:
                pass
        return 1


if __name__ == '__main__':
    try:
        sys.exit(main() or 0)
    except KeyboardInterrupt:
        log("已手动中止。已完成的换位保留断点（.rb-old 随项保留），重新双击本脚本续跑。")
        sys.exit(130)
    except Exception:
        log("发生未预期错误：")
        log(traceback.format_exc(limit=3))
        log("已完成的恢复项已记录；处理问题后重新双击本脚本断点续跑，")
        log(f"必要时可从备份目录手动恢复：{(PARAMS or {}).get('backupDir', '（见 rollback-params.json）')}。")
        if not (PARAMS or {}).get('nonInteractive', False):
            log("按任意键关闭。")
            read_key()
        sys.exit(1)
