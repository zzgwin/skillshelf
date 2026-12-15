# -*- coding: utf-8 -*-
"""
db_snapshot.py —— SQLite 一致性处理（方案 6.4）
- backup API 热备份（写入并发下仍一致；不暂停服务，零接口）
- integrity_check（失败即中止，不以警告继续）
- 冻结库只读（connect_frozen / frozen=True）：迁移暂存/快照副本必须用
  immutable=1 打开——WAL 库用 mode=ro 打开也会创建 -wal/-shm（只读连接无权
  清理，实测 SQLite 3.50 亦如此），会把垃圾留给暂存区/目标机；活库严禁 immutable
- 伴随文件管理（fold_wal_into_db / sweep_known_dbs）：-wal/-shm/-journal 是
  活库运行时状态，绝不进迁移包；非空 wal 先 checkpoint 折叠（数据不丢）再删
- 可移植快照：按"已识别但未选中"的工作空间裁剪 session/todo/part/message，
  表清单运行时 sqlite_master 探测、禁止硬编码；directory 为空的 _SYS_MEMORY_*
  系统后台会话与未登记目录的普通会话必须保留（属账号核心数据）
- blob 引用提取：引用藏在 part.data JSON 内
- 路径重写：同一数据库事务内改写 session.directory / project.worktree（导入侧用）
"""
import sys
import json
import re
import sqlite3
import shutil
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import emit, error_item, BLOCKING, normalize_path, norm_key


class SnapshotError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


# 数据库伴随文件后缀（WAL / 共享内存 / 回滚日志）——活库运行时状态，绝不进迁移包
SIDE_SUFFIXES = ('-wal', '-shm', '-journal')


def connect_frozen(db_path):
    """只读打开"冻结库"（backup API 快照 / 迁移暂存副本 / 备份目录副本）。

    必须用 immutable=1 而非 mode=ro：WAL 模式库即使用 mode=ro 打开，SQLite 也会
    在库旁创建 -wal/-shm（只读连接无权在关闭时清理），垃圾会留在暂存区并被打进
    迁移包（2026-10-19 实机导出即此问题：包内出现 0 字节 wal + 32KB shm）。
    immutable=1 不建 wal-index、零文件副作用。
    严禁用于活库（应用可能并发写入）：immutable 会绕过锁读到撕裂数据。
    """
    return sqlite3.connect(f"file:{Path(db_path).as_posix()}?mode=ro&immutable=1", uri=True)


def backup_db(source_db: Path, dest_db: Path):
    """SQLite backup API 热备份。源库可被并发写入，产物为一致快照。"""
    dest_db.parent.mkdir(parents=True, exist_ok=True)
    src = sqlite3.connect(f"file:{source_db}?mode=ro", uri=True)
    try:
        dst = sqlite3.connect(str(dest_db))
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()
    # 快照库不携带 WAL 状态，独立可移植
    return dest_db


def integrity_check(db_path: Path, frozen=False):
    """PRAGMA integrity_check；返回 (ok, detail)。frozen=True 用于冻结库（零副作用）。"""
    conn = connect_frozen(db_path) if frozen \
        else sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        rows = conn.execute("PRAGMA integrity_check").fetchall()
        result = [r[0] for r in rows]
        return (result == ['ok']), "; ".join(result[:5])
    finally:
        conn.close()


def list_tables(db_path, frozen=False):
    conn = connect_frozen(db_path) if frozen \
        else sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        return {r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
    finally:
        conn.close()


def count_scheduler_jobs(db_path):
    """统计 scheduler.db 的定时任务条数（导出端 scan 用，读的是"活库"）。

    ⚠️ 活库纪律：connect_frozen（immutable=1）严禁用于活库（应用/daemon 可能并发
    写，immutable 绕过锁会读到撕裂数据，2026-10-19 技能已立此规则）。因此这里用
    普通连接 + PRAGMA query_only=ON 执行纯 SELECT，不持写锁、不影响 daemon；
    WAL 库可能短暂使用/创建 .shm（正常伴随文件，导出整目录拷贝清扫流程会处理）。

    表名兼容：实机为 jobs（复数，2026-10-23 实测），历史/测试库为 job（单数）。
    统计口径：total=任务表全部行数；enabled=enabled=1 行数（表无 enabled 列时为
    None，调用方按"无法区分启用态"用 total 兜底）。
    任何异常（库不存在/损坏/无任务表）→ 返回 {"total": None, "enabled": None}，
    调用方降级展示，绝不崩扫描流程。
    """
    import sqlite3 as _sq
    if not db_path or not Path(db_path).is_file():
        return {"total": None, "enabled": None}
    try:
        conn = _sq.connect(str(db_path))
        try:
            conn.execute("PRAGMA query_only=ON")
            tables = {r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
            jt = next((t for t in ('jobs', 'job') if t in tables), None)
            if not jt:
                return {"total": None, "enabled": None}
            total = conn.execute(f"SELECT COUNT(*) FROM \"{jt}\"").fetchone()[0]
            cols = {r[1] for r in conn.execute(f"PRAGMA table_info(\"{jt}\")")}
            enabled = None
            if 'enabled' in cols:
                enabled = conn.execute(
                    f"SELECT COUNT(*) FROM \"{jt}\" WHERE enabled=1").fetchone()[0]
            return {"total": int(total), "enabled": enabled}
        finally:
            conn.close()
    except _sq.Error:
        return {"total": None, "enabled": None}


def create_portable_snapshot(source_db: Path, dest_db: Path, unselected_ws_roots, warn=None):
    """
    可移植快照（方案 6.4.2）：
    1) backup API 热备份到 dest_db
    2) 清除"已识别但未选中"工作空间的 session（directory = ? OR LIKE 前缀）
       → 按 session_id 级联清理 todo/part/message（表存在才执行）
       → VACUUM 回收空间 → 引用完整性校验
    注意：directory 为空/NULL 的 _SYS_MEMORY_* 会话与未登记目录的普通会话保留。
    """
    warn = warn or (lambda *a: None)
    tables = list_tables(source_db)
    if 'session' not in tables:
        raise SnapshotError('NO_SESSION_TABLE', '数据库缺少会话表，无法生成可移植快照')
    backup_db(source_db, dest_db)
    conn = sqlite3.connect(str(dest_db))
    try:
        for root in unselected_ws_roots:
            norm = normalize_path(root)
            # DB 中 directory 可能以任意分隔符形态存储（Windows 实测为反斜杠），
            # 一律经 replace 规范化为正斜杠后比较：根目录相等 OR 子路径前缀
            like = norm.replace('%', r'\%').replace('_', r'\_') + '/%'
            conn.execute(
                "DELETE FROM session WHERE replace(replace(directory,'\\','/'),'//','/') = ? "
                "OR replace(replace(directory,'\\','/'),'//','/') LIKE ? ESCAPE '\\'",
                (norm, like))
        # 级联清理（表清单运行时探测）
        if 'todo' in tables:
            conn.execute("DELETE FROM todo WHERE session_id NOT IN (SELECT id FROM session)")
        if 'part' in tables:
            conn.execute("DELETE FROM part WHERE session_id NOT IN (SELECT id FROM session)")
        if 'message' in tables:
            conn.execute("DELETE FROM message WHERE session_id NOT IN (SELECT id FROM session)")
        conn.commit()
        conn.execute("VACUUM")
        conn.commit()
    finally:
        conn.close()
    ok, detail = integrity_check(dest_db, frozen=True)
    if not ok:
        raise SnapshotError('INTEGRITY_FAIL', f'快照完整性校验失败: {detail}')
    verify_referential_integrity(dest_db, tables)
    return dest_db


# ---------------------------------------------------------------------------
# 伴随文件管理（-wal/-shm/-journal 不出户：先折叠真实数据，再删运行时状态）
# ---------------------------------------------------------------------------
def fold_wal_into_db(db_path, warn=None):
    """把冻结库同名 -wal 中的未落盘事务 checkpoint 折叠进主库（数据不丢）。
    仅用于迁移暂存/快照副本，严禁用于活库。返回 (folded_bytes, error)。"""
    warn = warn or (lambda *a: None)
    wal = Path(str(db_path) + '-wal')
    if not wal.is_file() or wal.stat().st_size == 0:
        return 0, None
    folded = wal.stat().st_size
    try:
        conn = sqlite3.connect(str(db_path))
        try:
            conn.execute('PRAGMA wal_checkpoint(TRUNCATE)')
            conn.commit()
        finally:
            conn.close()
    except sqlite3.Error as e:
        return 0, f"{db_path}: {e}"
    if folded:
        warn(f"已把 {folded} 字节未落盘数据折叠进主库: {db_path}")
    return folded, None


def clean_db_sidefiles(db_path, fold=True, warn=None):
    """删除冻结库旁的 -wal/-shm/-journal。fold=True 时非空 wal 先折叠防丢数据。
    返回 (actions, errors)；actions: [{'file', 'foldedBytes'}]。"""
    warn = warn or (lambda *a: None)
    actions, errors = [], []
    for suffix in SIDE_SUFFIXES:
        p = Path(str(db_path) + suffix)
        if not p.is_file():
            continue
        folded = 0
        if fold and suffix == '-wal':
            folded, err = fold_wal_into_db(db_path, warn)
            if err:
                errors.append(f"wal 折叠失败: {err}")
                continue
        try:
            # missing_ok：折叠时连接干净关闭可能已连带删除 wal/shm
            p.unlink(missing_ok=True)
            actions.append({"file": str(p), "foldedBytes": folded})
        except OSError as e:
            errors.append(f"删除失败 {p}: {e}")
    return actions, errors


def sweep_known_dbs(data_dir, db_rels, fold=True, warn=None):
    """迁移暂存区已知数据库伴随文件清扫（导出打包前 / 导入解包后调用）。

    db_rels: 相对 data_dir 的 DB 路径列表（如 ['core/teleagent.db', ...]）。
    历史缺陷双保险：①快照后的只读校验会在暂存区创建空 wal/shm；②整目录
    raw 拷贝会把活库 wal/shm 打进包（含真实未落盘数据）。迁移包必须自包含、
    不携带任何 WAL 运行时状态，此处统一折叠+删除，失败由调用方阻断。
    返回 (actions, errors)。"""
    warn = warn or (lambda *a: None)
    actions, errors = [], []
    for rel in db_rels:
        db = Path(data_dir) / rel
        if not db.is_file():
            continue
        a, e = clean_db_sidefiles(db, fold=fold, warn=warn)
        actions += a
        errors += e
    return actions, errors


def verify_referential_integrity(db_path, tables=None):
    """引用完整性校验：todo/part/message 的 session_id 必须在 session 表内；
    悬空孤儿记录顺带清理。"""
    tables = tables or list_tables(db_path)
    conn = sqlite3.connect(str(db_path))
    try:
        for t in ('todo', 'part', 'message'):
            if t in tables:
                conn.execute(f"DELETE FROM {t} WHERE session_id NOT IN (SELECT id FROM session)")
        conn.commit()
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# blob 引用提取（校准表 §6：引用藏在 part.data JSON 内）
# ---------------------------------------------------------------------------
def _find_blob_ids(obj, found):
    """递归遍历 JSON 提取 blob 引用（blobId / blob_id / blobStorageId / guid）。"""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k.lower() in ('blobid', 'blob_id', 'blobstorageid', 'blobstorageid_') and isinstance(v, str) and v:
                found.add(v)
            else:
                _find_blob_ids(v, found)
    elif isinstance(obj, list):
        for it in obj:
            _find_blob_ids(it, found)


def extract_blob_references(db_path, frozen=False):
    """
    解析 part.data JSON 提取 blob GUID 引用。
    返回 {guid: [session_id, ...]}（引用该 blob 的会话列表）。
    frozen=True 用于冻结库（零副作用，不创建 -wal/-shm）。
    """
    tables = list_tables(db_path, frozen=frozen)
    refs = {}
    if 'part' not in tables:
        return refs
    conn = connect_frozen(db_path) if frozen \
        else sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        rows = conn.execute("SELECT session_id, data FROM part").fetchall()
    finally:
        conn.close()
    for session_id, data in rows:
        if not data:
            continue
        try:
            obj = json.loads(data)
        except (ValueError, TypeError):
            continue
        found = set()
        _find_blob_ids(obj, found)
        for guid in found:
            refs.setdefault(guid, set()).add(session_id)
    return {g: sorted(s) for g, s in refs.items()}


# ---------------------------------------------------------------------------
# 路径重写（导入侧，同一数据库事务内；方案 9.2）
# ---------------------------------------------------------------------------
def rewrite_session_paths(db_path, path_map, tables=None):
    """
    在同一事务内改写 session.directory / project.worktree。
    path_map: {normalized_old: new}（工作空间目标路径映射；可含功能通道的
    源家目录补锚——由 apply_db_rewrites 保证历史正文通道不受污染）。
    返回重写行数。

    2026-10-26 修订（27163 残留复盘：session.directory 9 行终检红）。
    锚点迭代改长锚点优先：同图并存“源家目录”与其下的工作区时，短的家目录
    锚先跑会吞掉用户显式指定的目标（工作区迁 D 盘被改写进目标家目录，
    劫持），排序后长锚点（更精确）先行。
    匹配键改 _nk 小写比较：终检 LIKE 对 ASCII 不区分大小写，小写盘符/
    大小写变体此前“终检检出但改写大小写敏感改不掉”（旧版已知限制，红灯
    不可自动收敛）；通道与终检形态对齐后该限制消除。
    尾巴分隔符归一到 new 的主分隔符（值层 _relayout_to_sep 同约定）：
    new 反斜杠而尾巴保持源正斜杠会出 "D:\\ws/x" 混合形态。
    """
    tables = tables if tables is not None else list_tables(db_path)
    if 'session' not in tables:
        return 0
    pairs = []
    for old, new in (path_map or {}).items():
        if not old or not new:
            continue
        old_norm = normalize_path(old)
        if old_norm:
            pairs.append((old_norm, new))
    pairs.sort(key=lambda kv: -len(kv[0]))
    rewritten = 0
    conn = sqlite3.connect(str(db_path))
    try:
        conn.execute("BEGIN")
        for old_norm, new in pairs:
            old_nk = _nk(old_norm)
            cur = conn.execute(
                "SELECT id, directory FROM session")
            for sid, directory in cur.fetchall():
                if not directory:
                    continue
                d = normalize_path(directory)
                if not d:
                    continue
                dk = _nk(d)
                if dk == old_nk or dk.startswith(old_nk + '/'):
                    tail = d[len(old_norm):]
                    if tail and tail.startswith('/') and chr(92) in str(new):
                        tail = tail.replace('/', chr(92))
                    conn.execute(
                        "UPDATE session SET directory = ? WHERE id = ?",
                        (new + tail, sid))
                    rewritten += 1
        if 'project' in tables:
            for old_norm, new in pairs:
                old_nk = _nk(old_norm)
                for pid, wt in conn.execute(
                        "SELECT id, worktree FROM project").fetchall():
                    if not wt:
                        continue
                    w = normalize_path(wt)
                    if not w:
                        continue
                    wk = _nk(w)
                    if wk == old_nk or wk.startswith(old_nk + '/'):
                        tail = w[len(old_norm):]
                        if tail and tail.startswith('/') and chr(92) in str(new):
                            tail = tail.replace('/', chr(92))
                        conn.execute(
                            "UPDATE project SET worktree = ? WHERE id = ?",
                            (new + tail, pid))
        conn.commit()
    finally:
        conn.close()
    return rewritten


def replace_text_paths_in_db(db_path, path_map):
    """
    对 DB 中文本字段（session.title 等不处理；仅处理 part.data 内的绝对路径引用）
    做源路径前缀替换。保守实现：只替换可识别的源工作空间/账号根前缀。
    返回替换计数。
    """
    tables = list_tables(db_path)
    count = 0
    if 'part' not in tables:
        return count
    conn = sqlite3.connect(str(db_path))
    try:
        rows = conn.execute("SELECT rowid, data FROM part WHERE data LIKE '%/%' OR data LIKE '%\\%'").fetchall()
        for rowid, data in rows:
            if not data:
                continue
            new_data = data
            for old, new in path_map.items():
                new_data = new_data.replace(old, new).replace(
                    old.replace('/', '\\'), new.replace('/', '\\'))
            if new_data != data:
                conn.execute("UPDATE part SET data = ? WHERE rowid = ?", (new_data, rowid))
                count += 1
        conn.commit()
    finally:
        conn.close()
    return count


def _ci_replace(text, old, new):
    """大小写不敏感子串替换（保持与终检 LIKE 同域：SQLite LIKE 对 ASCII
    不区分大小写——改写通道若只做大小写敏感替换，小写盘符/混合大小写
    变体会“终检检出但改不掉”，红灯永久不可收敛）。
    old 经 re.escape 按字面量匹配；new 中的反斜杠按字面量替换（转义防
    反向引用误读）。返回替换后文本。"""
    return re.sub(re.escape(old), new.replace('\\', '\\\\'),
                  text, flags=re.IGNORECASE)


def replace_text_paths_all_tables(db_path, path_map, exclude_tables=()):
    """
    通用全表 TEXT 列路径前缀替换（非 core 库专用：scheduler / im-service）。

    与 replace_text_paths_in_db（part 表专用）的区别：本函数扫全部表的全部
    TEXT 列——scheduler.jobs.project_path / jobs.prompt 等功能字段没有固定
    表-列名单，全表扫是通用机制（2026-10-23 整库漏改修复，实测残留：五条
    jobs 落地新机后 project_path 仍指旧机、任务全部失效）。这两个库没有
    part/message 历史会话正文，不涉及“A 级历史隔离”豁免（该豁免仅适用于
    teleagent.db 的 part/message 表）。

    path_map：{旧: 新}，键支持任意形态（原样反斜杠 / 正斜杠规范化自动补
    齐双形态），并同时替换 JSON 转义双反斜杠形态（防 prompt 内嵌带转义
    路径漏网）。exclude_tables：豁免表（teleagent.db 的 part/message 历史
    会话正文，A 级历史隔离）。返回命中的行修改计数。

    2026-10-26 修订（终检对称律）：· 锚点迭代改长锚点优先——同图并存
    “源家目录锚”与其下的工作区/账号根锚时，短锚点先跑会截胡长锚点的尾巴
    （劫持）；· 替换改 _ci_replace 大小写不敏感——与终检 LIKE 同域，
    c:/Users/… 等大小写变体不再“检出但改不掉”。历史正文豁免表仍不改。
    """
    exclude = set(exclude_tables or ())
    flat = {}
    for old, new in path_map.items():
        if not old or not isinstance(old, str) or not new:
            continue
        old_n, new_n = normalize_path(old), normalize_path(new)
        if old_n and new_n and _nk(old_n) != _nk(new_n):
            flat[old_n] = new_n
            if str(old) != old_n:
                flat[str(old)] = str(new)
    if not flat:
        return 0
    # 长锚点优先（同 rewrite_session_paths）：防短锚点截胡长锚点尾巴
    pairs = sorted(flat.items(), key=lambda kv: -len(kv[0]))
    count = 0
    conn = sqlite3.connect(str(db_path))
    try:
        tables = [r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")]
        for t in tables:
            if t in exclude:
                continue  # 历史会话正文豁免（A 级隔离，不改写）
            try:
                cols = [r[1] for r in conn.execute(f'PRAGMA table_info("{t}")')]
                for col in cols:
                    rows = conn.execute(
                        f'SELECT rowid, "{col}" FROM "{t}" '
                        f'WHERE "{col}" IS NOT NULL AND '
                        f'("{col}" LIKE ? OR "{col}" LIKE ?)',
                        ('%/%', '%\\%')).fetchall()
                    for rid, val in rows:
                        if not isinstance(val, str):
                            continue
                        out = val
                        for o, n in pairs:
                            out = _ci_replace(out, o, n)
                            if chr(92) in o:  # JSON 转义双反斜杠形态同步替换
                                out = _ci_replace(
                                    out,
                                    o.replace(chr(92), chr(92) * 2),
                                    n.replace(chr(92), chr(92) * 2))
                        if out != val:
                            conn.execute(
                                f'UPDATE "{t}" SET "{col}" = ? WHERE rowid = ?',
                                (out, rid))
                            count += 1
            except sqlite3.OperationalError:
                # WITHOUT ROWID 表（SELECT rowid 不可用）/ 虚拟表（FTS 等）/
                # 异常 schema：安全跳过该表，不让单表拖垮整库改写
                continue
        conn.commit()
    finally:
        conn.close()
    return count


def _nk(s):
    """小写化比较键（分隔符归一）——与 path_transformer.norm_key 同语义。
    独立小函数防交叉 import（path_transformer 引用本模块，反向引用成环）。"""
    return (s or '').lower().replace('\\', '/')


def discover_sqlite_files(root):
    """
    数据树内 SQLite 库动态发现（文件头 'SQLite format 3\\x00' 识别）。

    用途：导入后终检审计——静态名单（teleagent.db / scheduler.db /
    im-service.db）之外，应用侧未来新增库（如本机实测出现的 DIPS）名字
    漂移时仍能被覆盖检查。**只用于审计发现，不用于改写**（改写仍按已知
    清单，防对陌生库结构误伤）。返回 [Path...]。
    """
    found = []
    head = b'SQLite format 3\x00'
    for p in Path(root).rglob('*'):
        if not p.is_file():
            continue
        try:
            if p.stat().st_size < 100:
                continue
            with open(p, 'rb') as f:
                if f.read(16) == head:
                    found.append(p)
        except OSError:
            continue
    return found


if __name__ == '__main__':
    # 自检：构造微型库 → 快照裁剪 → blob 提取 → 路径重写
    import tempfile
    tmp = Path(tempfile.mkdtemp(prefix='dbs-selftest-'))
    try:
        db = tmp / 't.db'
        conn = sqlite3.connect(db)
        conn.executescript("""
        CREATE TABLE session (id TEXT PRIMARY KEY, directory TEXT, title TEXT, workspace_id TEXT, project_id TEXT);
        CREATE TABLE message (id TEXT PRIMARY KEY, session_id TEXT, role TEXT, content TEXT, time_created TEXT);
        CREATE TABLE part (id TEXT PRIMARY KEY, session_id TEXT, message_id TEXT, type TEXT, data TEXT);
        CREATE TABLE todo (id TEXT PRIMARY KEY, session_id TEXT, content TEXT, status TEXT, priority TEXT, position INTEGER);
        CREATE TABLE project (id TEXT PRIMARY KEY, worktree TEXT, vcs TEXT, name TEXT);
        """)
        ws1 = str(tmp / 'ws1').replace('\\', '/')
        ws2 = str(tmp / 'ws2').replace('\\', '/')
        ins = "INSERT INTO session VALUES (?,?,?,?,?)"
        conn.execute(ins, ("sys-1", None, "系统会话", None, None))
        conn.execute(ins, ("a-1", ws1, "WS1任务", None, None))
        conn.execute(ins, ("b-1", ws2, "WS2任务", None, None))
        conn.execute(ins, ("pending-1", str(tmp / '未登记'), "未登记", None, None))
        conn.execute("INSERT INTO message VALUES ('m1','a-1','user','hi','t')")
        conn.execute("INSERT INTO part VALUES ('p1','a-1','m1','blob',?)",
                     (json.dumps({"type": "blob", "blobId": "G-1"}),))
        conn.execute("INSERT INTO todo VALUES ('t1','b-1','todo','pending','n',1)")
        conn.commit(); conn.close()
        # 裁剪掉 ws2
        snap = tmp / 'snap.db'
        create_portable_snapshot(db, snap, [ws2])
        conn = sqlite3.connect(snap)
        ids = sorted(r[0] for r in conn.execute("SELECT id FROM session"))
        todos = conn.execute("SELECT COUNT(*) FROM todo").fetchone()[0]
        conn.close()
        # blob 提取
        refs = extract_blob_references(snap, frozen=True)
        # 路径重写
        n = rewrite_session_paths(snap, {ws1: '/NEW/WS1'})
        conn = sqlite3.connect(snap)
        a1 = conn.execute("SELECT directory FROM session WHERE id='a-1'").fetchone()[0]
        conn.close()
        base_ok = (ids == ['a-1', 'pending-1', 'sys-1'] and todos == 0
                   and refs == {"G-1": ["a-1"]} and n == 1 and a1 == '/NEW/WS1')

        # --- 冻结读 + 伴随文件清扫自检（2026-10-19 实机导入缺陷回归）---
        # 1) WAL 活库：模拟应用运行中（连接保持打开），wal 含未落盘数据
        wal_db = tmp / 'live' / 'teleagent.db'
        wal_db.parent.mkdir(parents=True, exist_ok=True)
        live = sqlite3.connect(wal_db)
        live.execute('PRAGMA journal_mode=wal')
        live.execute('PRAGMA wal_autocheckpoint=0')
        live.execute('CREATE TABLE msg(content TEXT)')
        live.execute("INSERT INTO msg VALUES ('wal-only-row')")
        live.commit()
        live_wal = Path(str(wal_db) + '-wal')
        frozen_clean = True
        if live_wal.is_file() and live_wal.stat().st_size > 0:
            # 2) 快照后冻结读：不得创建任何伴随文件（mode=ro 会创建，immutable 不会）
            probe = tmp / 'probe' / 'p.db'
            probe.parent.mkdir(parents=True, exist_ok=True)
            backup_db(wal_db, probe)
            c = connect_frozen(probe)
            c.execute('PRAGMA integrity_check').fetchall()
            c.close()
            frozen_clean = not Path(str(probe) + '-wal').exists() \
                and not Path(str(probe) + '-shm').exists()
            # 3) 扫描折叠：非空 wal 的数据必须并入主库，伴随文件全删
            stage = tmp / 'stage'
            stage.mkdir(parents=True, exist_ok=True)
            for suf in ('', '-wal', '-shm'):
                src_f = Path(str(wal_db) + suf)
                if src_f.is_file():
                    shutil.copy2(src_f, stage / src_f.name)
            actions, errs = sweep_known_dbs(stage, ['teleagent.db'])
            conn = sqlite3.connect(stage / 'teleagent.db')
            has_row = conn.execute(
                "SELECT COUNT(*) FROM msg WHERE content='wal-only-row'").fetchone()[0] == 1
            conn.close()
            sweep_ok = (not errs and actions
                        and not Path(str(stage / 'teleagent.db') + '-wal').exists()
                        and not Path(str(stage / 'teleagent.db') + '-shm').exists()
                        and has_row)
        else:  # 某些构建下 wal 未生成：仅验证 frozen 读不产生副作用
            probe = tmp / 'probe' / 'p.db'
            probe.parent.mkdir(parents=True, exist_ok=True)
            backup_db(wal_db, probe)
            c = connect_frozen(probe)
            c.execute('PRAGMA integrity_check').fetchall()
            c.close()
            frozen_clean = not Path(str(probe) + '-wal').exists() \
                and not Path(str(probe) + '-shm').exists()
            sweep_ok = True
        live.close()
        emit({
            "keptSessions": ids,           # 期望: sys-1, a-1, pending-1（未登记保留）
            "cascadeTodoCleaned": todos == 0,  # b-1 被裁剪，其 todo 级联清理
            "blobRefs": refs == {"G-1": ["a-1"]},
            "pathRewritten": n == 1 and a1 == '/NEW/WS1',
            "frozenReadNoSidefiles": frozen_clean,
            "sweepFoldsAndCleans": sweep_ok,
        }, ok=(base_ok and frozen_clean and sweep_ok))
    except SnapshotError as e:
        emit({}, errors=[error_item(e.code, e.message, BLOCKING)])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
