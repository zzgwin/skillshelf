# -*- coding: utf-8 -*-
"""
test_residue.py —— 路径残留终检与 DB 改写全覆盖（2026-10-23 缺陷修复回归）
运行：python test_residue.py
覆盖：
  A. scheduler/im-service 整库漏改回归（replace_text_paths_all_tables 双形态+转义）
  B. teleagent.db 豁免边界（part/message 不改；todo/permission 等功能表改）
  C. apply 模板 do_residue_verify（残留红灯 / 豁免计数 / .bak 清理 / junction 探测）
  D. LIKE 转义防误报（anchor 含 '_' 不当通配符）
  E. discover_sqlite_files 动态发现 + 改动文件全量可编译
  G. 改写/终检锚点对称（2026-10-26 27163 残留复盘：sourceHome 功能补锚 /
     长锚点优先防劫持 / 大小写变体收敛 / A 级隔离不受污染）
  H. 终检时序 + 换位暂存豁免（2026-10-26 xinan 二次导入实机：scheduler.mo-
     <ts> 暂存旧库被终检误报红灯——先清后检 / 形态豁免+留痕 / 去重 / 精确性）
背景：xinan 测试机实测——scheduler.jobs.project_path 5 条任务落地后仍指旧机全部失效；
teleagent-wal.bak 542 处旧路径未清理；演练 junction 桥接把残留伪装成可用。
"""
import sys
import os
import json
import sqlite3
import tempfile
import importlib.util
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent / 'scripts'
TEMPLATE = SCRIPTS / 'templates' / 'apply_migration.template.py'
sys.path.insert(0, str(SCRIPTS))

import db_snapshot          # noqa: E402
import path_transformer as pt  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(
        f"{name} {('· ' + str(detail)) if detail and not cond else ''}")
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}"
          + (f"  ← detail: {detail}" if not cond else ""))


OLD_ROOT = r"C:\Users\oldmachine\.local\share\TeleAgent"
NEW_ROOT = r"C:\Users\newmachine\.local\share\TeleAgent"
OLD_HOME = r"C:\Users\oldmachine"
OLD_WS = OLD_ROOT + r"\TeleAgent的工作空间"  # 故意带空格，压转义用例


def make_db(path, schema_sql, rows):
    con = sqlite3.connect(path)
    con.executescript(schema_sql)
    for sql, args in rows:
        con.execute(sql, args)
    con.commit()
    con.close()


# ---------------------------------------------------------------------------
def group_a_scheduler():
    print("== A. scheduler 整库漏改回归（project_path / prompt 双形态）")
    tmp = Path(tempfile.mkdtemp(prefix='res-a-'))
    db = tmp / 'scheduler.db'
    esc_old = OLD_ROOT.replace('\\', '\\\\')
    esc_new = NEW_ROOT.replace('\\', '\\\\')
    make_db(db, """
        CREATE TABLE jobs (id TEXT PRIMARY KEY, name TEXT, prompt TEXT,
                           project_path TEXT, enabled INTEGER);
        CREATE TABLE job_runs (run_id TEXT, out TEXT);
    """, [
        ("INSERT INTO jobs VALUES (?,?,?,?,1)",
         ('j1', '评审', f'start: python "{esc_old}\\\\x.py"', OLD_WS)),
        ("INSERT INTO jobs VALUES (?,?,?,?,1)",
         ('j2', '日报', '汇总', OLD_ROOT.replace('\\', '/') + '/ws')),
        ("INSERT INTO jobs VALUES (?,?,?,?,0)",
         ('j3', '已停用', 'clean', r'D:\no-anchor-path')),
        ("INSERT INTO job_runs VALUES (?,?)",
         ('r1', f'history {OLD_ROOT}/.temp/log')),
    ])
    m = {OLD_ROOT: NEW_ROOT, OLD_ROOT.replace('\\', '/'): NEW_ROOT.replace('\\', '/')}
    n = db_snapshot.replace_text_paths_all_tables(db, m)
    con = sqlite3.connect(db)
    rows = con.execute("SELECT id, prompt, project_path FROM jobs ORDER BY id").fetchall()
    run_out = con.execute("SELECT out FROM job_runs").fetchone()[0]
    con.close()
    check("A1 j1 project_path 已改写", 'newmachine' in rows[0][2], rows[0][2])
    check("A2 j1 prompt 转义形态已改写", esc_new in rows[0][1]
          and esc_old not in rows[0][1], rows[0][1][:80])
    check("A3 j2 正斜杠形态已改写", 'newmachine' in rows[1][2], rows[1][2])
    check("A4 无锚点行不被误改", rows[2][2] == r'D:\no-anchor-path', rows[2][2])
    check("A5 job_runs 非名单表同样覆盖", 'newmachine' in run_out, run_out[:60])


def group_b_exempt():
    print("== B. teleagent 豁免边界（A 级历史隔离 vs 功能表）")
    tmp = Path(tempfile.mkdtemp(prefix='res-b-'))
    db = tmp / 'teleagent.db'
    make_db(db, """
        CREATE TABLE session (id TEXT, directory TEXT);
        CREATE TABLE part (id TEXT, data TEXT);
        CREATE TABLE message (id TEXT, data TEXT);
        CREATE TABLE todo (id TEXT, content TEXT);
        CREATE TABLE permission (id TEXT, ctx TEXT);
    """, [
        ("INSERT INTO session VALUES ('s1', ?)", (OLD_WS,)),
        # part 两条：dataRoot 内路径（设计内改写，路径可用）与
        # 家目录独有路径（A 级隔离：sourceHome 不进 db_map，不改）
        ("INSERT INTO part VALUES ('p1', ?)", (f'history {OLD_WS}/.temp/x',)),
        ("INSERT INTO part VALUES ('p2', ?)", (f'ref {OLD_HOME}\\Documents\\r.docx',)),
        ("INSERT INTO message VALUES ('m1', ?)", (f'hist {OLD_HOME}\\Notes\\n.txt',)),
        ("INSERT INTO todo VALUES ('t1', ?)", (f'待办 {OLD_WS}/a',)),
        ("INSERT INTO permission VALUES ('pm1', ?)", (f'perm {OLD_ROOT}/cmd',)),
    ])
    m = {OLD_ROOT: NEW_ROOT,
         OLD_ROOT.replace('\\', '/'): NEW_ROOT.replace('\\', '/')}
    ws = {OLD_WS: NEW_ROOT + r"\TeleAgent的工作空间"}
    n = pt.apply_db_rewrites(db, m, ws)
    con = sqlite3.connect(db)
    dirs = con.execute("SELECT directory FROM session").fetchall()
    p1 = con.execute("SELECT data FROM part WHERE id='p1'").fetchone()[0]
    p2 = con.execute("SELECT data FROM part WHERE id='p2'").fetchone()[0]
    md = con.execute("SELECT data FROM message").fetchone()[0]
    td = con.execute("SELECT content FROM todo").fetchone()[0]
    pm = con.execute("SELECT ctx FROM permission").fetchone()[0]
    con.close()
    check("B1 session.directory 改写（ws_map）", 'newmachine' in dirs[0][0], dirs[0][0])
    check("B2 part.data 的 dataRoot 前缀改写（设计内路径可用）",
          'newmachine' in p1, p1[:60])
    check("B3-1 part.data 家目录独有路径豁免（A 级隔离）",
          'oldmachine' in p2 and 'newmachine' not in p2, p2[:60])
    check("B3-2 message.data 家目录独有路径豁免",
          'oldmachine' in md and 'newmachine' not in md, md[:60])
    check("B4 todo.content 功能表改写", 'newmachine' in td, td[:60])
    check("B5 permission 功能表改写", 'newmachine' in pm, pm[:60])


def load_template():
    spec = importlib.util.spec_from_file_location('tpl_test', TEMPLATE)
    tpl = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tpl)
    return tpl


def group_c_template():
    print("== C. apply 模板 do_residue_verify（终检四场景）")
    tmp = Path(tempfile.mkdtemp(prefix='res-c-'))
    good_db = tmp / 'good.db'
    bad_db = tmp / 'scheduler.db'
    make_db(good_db,
            "CREATE TABLE t (id TEXT, v TEXT);",
            [("INSERT INTO t VALUES ('1','clean')", ())])
    make_db(bad_db,
            "CREATE TABLE jobs (id TEXT, project_path TEXT);",
            [("INSERT INTO jobs VALUES ('j9', ?)", (OLD_WS,))])
    # 豁免库：teleagent.db 的 part 含旧路径（应计数不红灯）
    tel = tmp / 'teleagent.db'
    make_db(tel, "CREATE TABLE part (id TEXT, data TEXT);",
            [("INSERT INTO part VALUES ('p1', ?)", (f'hist {OLD_WS}/z',))])
    # .bak 残留
    bak = tmp / 'teleagent.db-wal.bak'
    bak.write_bytes(b'stale backup ' * 10)
    # probe 存在（junction/旧根检测）
    probe_dir = tmp / 'ghost_root'
    probe_dir.mkdir()
    # 文本配置残留
    cfg = tmp / 'TeleAgent.jsonc'
    cfg.write_text(f'{{ "somePath": "{OLD_ROOT}\\\\x" }}', encoding='utf-8')
    cfg_clean = tmp / 'skills-metadata.json'
    cfg_clean.write_text('{}', encoding='utf-8')

    tpl = load_template()
    anchors = [OLD_ROOT, OLD_ROOT.replace('\\', '/'), OLD_WS,
               OLD_WS.replace('\\', '/')]
    tpl.PARAMS = {
        "residueAnchors": anchors,
        "residueScanRoot": str(tmp),
        "residueExemptTables": {"teleagent.db": ["part"]},
        "residueTextFiles": [str(cfg), str(cfg_clean)],
        "residueProbes": [str(probe_dir)],
    }
    tpl.STATE = {}
    tpl.save_state = lambda: None
    logs = []
    tpl.log = logs.append
    problems = tpl.do_residue_verify()
    joined = '\n'.join(problems)
    check("C1 jobs 功能残留红灯", any('scheduler.db' in p and 'jobs' in p for p in problems),
          problems)
    check("C2 干净库不报", not any('good.db' in p for p in problems), problems)
    check("C3 part 豁免计数", any('teleagent.db:part' in e
                                  for e in tpl.STATE['residueCheck']['exempted']),
          tpl.STATE['residueCheck'].get('exempted'))
    check("C4 .bak 白名单清理", 'teleagent.db-wal.bak' in
          tpl.STATE['residueCheck']['cleanedBackups'] and not bak.exists(),
          tpl.STATE['residueCheck']['cleanedBackups'])
    check("C5 旧根/junction 红灯", any('ghost_root' in p for p in problems), problems)
    check("C6 配置残留红灯", any('配置残留' in p and 'TeleAgent.jsonc' in p
                                 for p in problems), problems)
    check("C7 红灯不空但通过态可分辨", isinstance(problems, list) and len(problems) == 3,
          problems)
    # 场景：全干净通过
    tmp2 = Path(tempfile.mkdtemp(prefix='res-c2-'))
    make_db(tmp2 / 'only.db', "CREATE TABLE t (v TEXT);",
            [("INSERT INTO t VALUES ('ok')", ())])
    tpl.PARAMS = {"residueAnchors": anchors, "residueScanRoot": str(tmp2),
                  "residueExemptTables": {}, "residueTextFiles": [], "residueProbes": []}
    tpl.STATE = {}
    problems2 = tpl.do_residue_verify()
    check("C8 全干净场景通过", problems2 == [], problems2)
    check("C9 通过日志含终检通过", any('路径残留终检通过' in x for x in logs), logs[-3:])


def group_d_like_escape():
    print("== D. LIKE 转义防误报（'_' 不当通配符）")
    tmp = Path(tempfile.mkdtemp(prefix='res-d-'))
    db = tmp / 'esc.db'
    make_db(db, "CREATE TABLE t (v TEXT);",
            [("INSERT INTO t VALUES (?)", ('C:\\Users\\oldXmachine\\data 类似串',)),
             ("INSERT INTO t VALUES (?)", ('C:\\Users\\old_machine\\data 真命中',))])
    con = sqlite3.connect(db)
    # anchor 含下划线 old_machine：不转义时 '_' 吞掉 X 差异，两行全中（误报）
    anchor = r"C:\Users\old_machine\data"
    raw = con.execute("SELECT COUNT(*) FROM t WHERE v LIKE ?",
                      ('%' + anchor + '%',)).fetchone()[0]
    tpl = load_template()
    esc_anchor = tpl._like_escape(anchor)
    esc_clause = "SELECT COUNT(*) FROM t WHERE v LIKE ? ESCAPE '\\'"
    escaped = con.execute(esc_clause, ('%' + esc_anchor + '%',)).fetchone()[0]
    con.close()
    check("D1 原始 LIKE 确有通配误报前提（应命中 2）", raw == 2, raw)
    check("D2 转义后只命中真路径（应命中 1）", escaped == 1, escaped)


def group_e_compile():
    print("== E. 库发现 + 改动文件全量编译")
    tmp = Path(tempfile.mkdtemp(prefix='res-e-'))
    make_db(tmp / 'a.db', "CREATE TABLE t (v TEXT);",
            [("INSERT INTO t VALUES ('x')", ())])
    make_db(tmp / 'renamed-no-ext', "CREATE TABLE t (v TEXT);",
            [("INSERT INTO t VALUES ('x')", ())])
    (tmp / 'not-db.txt').write_text('SQLite format 3\x00fake'.encode(
        'utf-8', 'replace').decode('utf-8'), encoding='utf-8')
    found = {p.name for p in db_snapshot.discover_sqlite_files(tmp)}
    check("E1 SQLite 头识别（含无扩展名）", found == {'a.db', 'renamed-no-ext'}, found)
    check("E2 路径残留终检纪律写入 SKILL.md",
          '路径残留终检' in (SCRIPTS.parent / 'SKILL.md').read_text(encoding='utf-8'),
          'SKILL.md 未包含纪律条目')
    import py_compile
    ok = True
    for f in ('import_engine.py', 'path_transformer.py', 'db_snapshot.py',
              'templates/apply_migration.template.py'):
        try:
            py_compile.compile(str(SCRIPTS / f), doraise=True)
        except py_compile.PyCompileError as e:
            ok = False
            check(f"E3 编译 {f}", False, str(e)[:120])
    check("E3 四文件全量可编译", ok)


def group_f_round2():
    print("== F. 二轮复审修复（skip dirs / 设备根浅扫 / 坏文件不崩 / relpath 豁免 / WITHOUT ROWID）")
    tmp = Path(tempfile.mkdtemp(prefix='res-f-'))
    acc = tmp / 'users' / 'acc1'
    acc.mkdir(parents=True)
    sched = acc / 'scheduler'
    sched.mkdir()
    make_db(sched / 'scheduler.db', """
        CREATE TABLE jobs (id TEXT, project_path TEXT);
        CREATE TABLE job_runs (run_id TEXT, out TEXT);
    """, [
        ("INSERT INTO jobs VALUES ('j1', ?)", (OLD_WS,)),
        ("INSERT INTO job_runs VALUES ('r1', ?)", (f'hist {OLD_WS}/log',)),
    ])
    (acc / 'tool-output').mkdir()
    make_db(acc / 'tool-output' / 'copy.db',
            "CREATE TABLE jobs (id TEXT, project_path TEXT);",
            [("INSERT INTO jobs VALUES ('x', ?)", (OLD_WS,))])
    bad = acc / 'corrupt.db'
    bad.write_bytes(b'SQLite format 3\x00' + b'\x00' * 200)
    dev = tmp / 'device'
    dev.mkdir()
    make_db(dev / 'DIPS', "CREATE TABLE cfg (v TEXT);",
            [("INSERT INTO cfg VALUES (?)", (OLD_ROOT + '/x',))])
    bkd = dev / 'migration-backups'
    bkd.mkdir()
    make_db(bkd / 'old-copy.db', "CREATE TABLE cfg (v TEXT);",
            [("INSERT INTO cfg VALUES (?)", (OLD_ROOT + '/y',))])

    tpl = load_template()
    tpl.PARAMS = {
        "residueAnchors": [OLD_ROOT, OLD_ROOT.replace('\\', '/')],
        "residueScanRoot": str(acc),
        "residueScanSkipDirs": ['tool-output'],
        "residueDeviceRoot": str(dev),
        "residueExemptTables": {"scheduler/scheduler.db": ["job_runs"]},
        "residueTextFiles": [], "residueProbes": [],
    }
    tpl.STATE = {}
    tpl.save_state = lambda: None
    logs = []
    tpl.log = logs.append
    problems = tpl.do_residue_verify()
    check("F1 skip dir 未扫 tool-output", not any('tool-output' in p for p in problems), problems)
    check("F2 设备根浅扫发现 DIPS 红灯", any('DIPS' in p for p in problems), problems)
    check("F3 设备根不递归（备份目录不扫）", not any('migration-backups' in p for p in problems), problems)
    check("F4 job_runs 历史豁免（relpath 键）",
          any('scheduler/scheduler.db:job_runs' in e
              for e in tpl.STATE['residueCheck']['exempted']),
          tpl.STATE['residueCheck'].get('exempted'))
    check("F5 jobs 功能表仍红灯", any('scheduler/scheduler.db jobs' in p for p in problems), problems)
    check("F6 坏库不崩且记 unreadable",
          not any('corrupt' in p for p in problems)
          and any('corrupt' in u for u in tpl.STATE['residueCheck']['unreadable']),
          tpl.STATE['residueCheck'].get('unreadable'))
    # 旧版参数（无键）明示跳过
    tpl.PARAMS = {}
    tpl.STATE = {}
    problems_old = tpl.do_residue_verify()
    check("F7 旧版参数明示跳过", problems_old == []
          and any('跳过' in x for x in logs), logs[-2:])

    # WITHOUT ROWID 表不崩 + 正常表照改
    db2 = tmp / 'worid.db'
    make_db(db2, """
        CREATE TABLE wr (a TEXT PRIMARY KEY, b TEXT) WITHOUT ROWID;
        CREATE TABLE ok_t (id INTEGER PRIMARY KEY, v TEXT);
    """, [
        ("INSERT INTO wr VALUES ('k1', ?)", (OLD_ROOT + "/a",)),
        ("INSERT INTO ok_t VALUES (1, ?)", (OLD_ROOT + "/b",)),
    ])
    db_snapshot.replace_text_paths_all_tables(db2, {OLD_ROOT: NEW_ROOT})
    con = sqlite3.connect(db2)
    wr = con.execute("SELECT b FROM wr WHERE a='k1'").fetchone()[0]
    ok = con.execute("SELECT v FROM ok_t").fetchone()[0]
    con.close()
    check("F8 WITHOUT ROWID 表安全跳过不崩", 'oldmachine' in wr, wr)
    check("F9 同库正常表照常改写", 'newmachine' in ok, ok)

    src_text = (SCRIPTS / 'import_engine.py').read_text(encoding='utf-8')
    seg = src_text[src_text.find('_residue_text_files'):
                   src_text.find('scheduler-daemon-state')]
    check("F10 experts-sessions 不在残留文本清单", 'experts-sessions' not in seg, seg[:160])
    check("F11 skipDirs/deviceRoot 参数已注入",
          'residueScanSkipDirs' in src_text and 'residueDeviceRoot' in src_text, '')


def group_g_symmetry():
    print("== G. 改写/终检锚点对称（sourceHome 功能补锚 / 长锚点优先 / 大小写收敛）")
    tmp = Path(tempfile.mkdtemp(prefix='res-g-'))
    NEW_HOME = r"C:\Users\newmachine"
    OLD_PROJ = OLD_HOME + r"\Documents\proj"   # 源家目录下、非随包工作区（截图 9+1 行场景）
    OLD_WS2 = OLD_HOME + r"\ws"                 # 随包工作区（家目录内，用户改迁 D 盘）
    NEW_WS_D = r"D:\ws"
    OLD_ACC = OLD_ROOT + r"\users\v1_x"
    NEW_ACC = NEW_ROOT + r"\users\v1_x"
    func_extra = pt.build_functional_extra(OLD_HOME, NEW_HOME)
    check("G0 func_extra 非恒等场景产出家目录映射", func_extra == {OLD_HOME: NEW_HOME}, func_extra)

    # --- core 库：session.directory / project.worktree / todo（功能通道）
    #             vs part.data（A 级历史隔离，sourceHome 禁入不变）
    db = tmp / 'teleagent.db'
    make_db(db, """
        CREATE TABLE session (id TEXT, directory TEXT);
        CREATE TABLE project (id TEXT, worktree TEXT);
        CREATE TABLE part (id TEXT, data TEXT);
        CREATE TABLE todo (id TEXT, content TEXT);
    """, [
        ("INSERT INTO session VALUES ('s1', ?)", (OLD_PROJ + r'\src',)),
        ("INSERT INTO session VALUES ('s2', ?)", (OLD_WS2 + r'\x',)),
        ("INSERT INTO project VALUES ('p1', ?)", (OLD_PROJ,)),
        ("INSERT INTO part VALUES ('p1', ?)",
         (json.dumps({"cmd": OLD_PROJ + r"\run.bat"}),)),
        ("INSERT INTO todo VALUES ('t1', ?)", ('打开 ' + OLD_PROJ,)),
    ])
    pt.apply_db_rewrites(db, {OLD_ACC: NEW_ACC}, {OLD_WS2: NEW_WS_D},
                         functional_extra=func_extra)
    con = sqlite3.connect(db)
    s1 = con.execute("SELECT directory FROM session WHERE id='s1'").fetchone()[0]
    s2 = con.execute("SELECT directory FROM session WHERE id='s2'").fetchone()[0]
    p1 = con.execute("SELECT worktree FROM project WHERE id='p1'").fetchone()[0]
    pdata = con.execute("SELECT data FROM part WHERE id='p1'").fetchone()[0]
    todo = con.execute("SELECT content FROM todo WHERE id='t1'").fetchone()[0]
    con.close()
    check("G1 家目录非工作区 session.directory 收敛（尾巴分隔符归一）",
          s1 == NEW_HOME + r"\Documents\proj\src", s1)
    check("G2 显式工作区(D盘)不被家目录短锚劫持",
          s2 == NEW_WS_D + r"\x", s2)
    check("G3 project.worktree 同规则收敛",
          p1 == NEW_HOME + r"\Documents\proj", p1)
    esc_proj = OLD_PROJ.replace('\\', '\\\\')
    check("G4 part.data 历史正文不受 sourceHome 污染",
          esc_proj in pdata and 'newmachine' not in pdata, pdata[:90])
    check("G5 todo 功能字段家目录锚收敛",
          'newmachine' in todo and 'oldmachine' not in todo, todo)

    # --- scheduler 库：jobs.project_path 家目录非工作区 + 大小写变体收敛 + 劫持
    sdb = tmp / 'scheduler.db'
    make_db(sdb, """
        CREATE TABLE jobs (id TEXT PRIMARY KEY, project_path TEXT, prompt TEXT);
        CREATE TABLE job_runs (id TEXT, out TEXT);
    """, [
        ("INSERT INTO jobs VALUES ('j1', ?, '')", (OLD_PROJ,)),
        ("INSERT INTO jobs VALUES ('j2', ?, '')",
         ('c:' + OLD_PROJ[2:].replace('\\', '/'),)),
        ("INSERT INTO jobs VALUES ('j3', ?, '')", (OLD_WS2 + r'\x',)),
        ("INSERT INTO job_runs VALUES ('r1', ?)", ('history ' + OLD_PROJ,)),
    ])
    db_snapshot.replace_text_paths_all_tables(
        sdb, {**func_extra, OLD_ACC: NEW_ACC, OLD_WS2: NEW_WS_D},
        exclude_tables=('job_runs',))
    con = sqlite3.connect(sdb)
    jobs = dict(con.execute("SELECT id, project_path FROM jobs").fetchall())
    run_out = con.execute("SELECT out FROM job_runs").fetchone()[0]
    con.close()
    check("G6 jobs.project_path 家目录锚收敛（截囁 1 行场景）",
          jobs['j1'] == NEW_HOME + r"\Documents\proj", jobs['j1'])
    check("G7 小写盘符/正斜杠变体收敛（与终检 LIKE 同域）",
          jobs['j2'] == NEW_HOME.replace('\\', '/') + '/Documents/proj', jobs['j2'])
    check("G8 工作区目标(D盘)不被家目录锚劫持（长锚点优先）",
          jobs['j3'] == NEW_WS_D + r"\x", jobs['j3'])
    check("G9 job_runs 历史豁免（家目录锚不改历史）",
          'oldmachine' in run_out, run_out[:60])

    # --- 恒等与防空锚
    fe_same = pt.build_functional_extra(r"C:\Users\xinan", r"C:\Users\xinan")
    fe_case = pt.build_functional_extra(r"C:\Users\xinan", r"c:\users\xinan")
    check("G10 恒等/同用户名跨机 → 空 dict（防小写形态无限替换）",
          fe_same == {} and (fe_case == {} if sys.platform == 'win32' else True),
          (fe_same, fe_case))
    check("G11 源/目标缺失 → 空 dict",
          pt.build_functional_extra(None, r"C:\Users\y") == {}
          and pt.build_functional_extra(r"C:\Users\y", None) == {}, '')


def group_h_switch_residue():
    print("== H. 终检时序 + 换位暂存豁免（2026-10-26 xinan .mo- 误报复盘）")
    tmp = Path(tempfile.mkdtemp(prefix='res-h-'))
    acc = tmp / 'acc'
    acc.mkdir()
    # 落位干净库（本次包内数据已改写到新路径——终检应零命中）
    sched = acc / 'scheduler'
    sched.mkdir()
    make_db(sched / 'scheduler.db',
            "CREATE TABLE jobs (id TEXT, project_path TEXT);",
            [("INSERT INTO jobs VALUES ('j1', ?)", (NEW_ROOT + '/ws',))])
    # .mo- 换位暂存（实机场景：上一轮旧版导入落地残留被本次换出，
    # jobs.prompt/project_path 均含旧机路径）
    mo = acc / 'scheduler.mo-20261026175632'
    mo.mkdir()
    make_db(mo / 'scheduler.db',
            "CREATE TABLE jobs (id TEXT, prompt TEXT, project_path TEXT);",
            [("INSERT INTO jobs VALUES ('j1', ?, ?)",
              ('run ' + OLD_WS, OLD_WS))])
    # file 型 .mi-tmp 中转残留（带 SQLite 头 + 旧路径，不豁免必进发现清单）
    make_db(acc / 'teleagent.db.mi-tmp', "CREATE TABLE t (v TEXT);",
            [("INSERT INTO t VALUES (?)", (OLD_ROOT + '/x',))])
    # 旧版 .mig-old-* 暂存
    mig = acc / 'im-service.mig-old-20261020120000'
    mig.mkdir()
    make_db(mig / 'im.db', "CREATE TABLE t (v TEXT);",
            [("INSERT INTO t VALUES (?)", (OLD_ROOT + '/y',))])

    tpl = load_template()
    tpl.PARAMS = {
        "residueAnchors": [OLD_ROOT, OLD_ROOT.replace('\\', '/'),
                           OLD_WS, OLD_WS.replace('\\', '/')],
        "residueScanRoot": str(acc), "residueExemptTables": {},
        "residueTextFiles": [], "residueProbes": [],
    }
    tpl.STATE = {}
    tpl.save_state = lambda: None
    logs = []
    tpl.log = logs.append
    problems = tpl.do_residue_verify()
    check("H1 .mo- 暂存库不红灯（实机误报场景收敛）",
          not any('.mo-' in p for p in problems), problems)
    check("H2 .mi-tmp/.mig-old- 暂存不红灯",
          not any('.mi-tmp' in p or '.mig-old-' in p for p in problems), problems)
    check("H3 落位干净库零误伤（problems 恰空）", problems == [], problems)
    sr = tpl.STATE['residueCheck'].get('switchResidue', [])
    check("H4 暂存留痕去重收录（3 项）",
          len(sr) == 3 and 'scheduler.mo-20261026175632' in sr
          and 'teleagent.db.mi-tmp' in sr
          and 'im-service.mig-old-20261020120000' in sr, sr)
    check("H5 留痕提示日志输出（不红灯）",
          any('换位暂存' in x for x in logs), logs[-4:])

    # 豁免精确性：非 14 位时间戳形态不豁免（防用户目录误伤）
    tmp2 = Path(tempfile.mkdtemp(prefix='res-h2-'))
    normal = tmp2 / 'data.mo-2024'
    normal.mkdir()
    make_db(normal / 'user.db', "CREATE TABLE t (v TEXT);",
            [("INSERT INTO t VALUES (?)", (OLD_ROOT + '/z',))])
    tpl.STATE = {}
    tpl.PARAMS = {**tpl.PARAMS, "residueScanRoot": str(tmp2)}
    problems2 = tpl.do_residue_verify()
    check("H6 非精确形态不豁免（data.mo-2024 照常红灯）",
          len(problems2) == 1 and 'user.db' in problems2[0], problems2)

    # A 时序源码断言：main 中 cleanup_switch_residue() 先于 do_residue_verify()
    src = TEMPLATE.read_text(encoding='utf-8')
    main_seg = src[src.find('def main():'):]
    i_clean = main_seg.find('cleanup_switch_residue()')
    i_residue = main_seg.find('do_residue_verify()')
    check("H7 main 时序：换位清理先于终检",
          0 < i_clean < i_residue, (i_clean, i_residue))

    # 形态判定矩阵
    isr = tpl._is_switch_residue_name
    check("H8 形态判定矩阵（命中/不命中各边界）",
          isr('scheduler.mo-20261026175632') and isr('x.mi-20260101010101')
          and isr('teleagent.db.mi-tmp') and isr('a.mig-tmp')
          and isr('a.mig-old-20261019') and isr('a.mig-incoming-20261019')
          and not isr('data.mo-2024') and not isr('demo')
          and not isr('scheduler') and not isr('mo-20261026175632'), '')

    # cleanup 返回值 + 实删（复用 tmp 内仍在盘的暂存；终检只豁免不删）
    tpl.PARAMS = {"moves": [
        {"id": "sched", "from": str(sched), "to": str(sched), "kind": "dir"},
        {"id": "tel", "from": "x", "to": str(acc / 'teleagent.db'),
         "kind": "file"},
    ]}
    removed = tpl.cleanup_switch_residue()
    check("H9 cleanup 删除 .mo- 暂存并返回计数",
          not mo.exists() and 'scheduler.mo-20261026175632' in removed, removed)
    check("H10 cleanup 删除 .mi-tmp 文件残留",
          not (acc / 'teleagent.db.mi-tmp').exists()
          and 'teleagent.db.mi-tmp' in removed, removed)


def main():
    group_a_scheduler()
    group_b_exempt()
    group_c_template()
    group_d_like_escape()
    group_e_compile()
    group_f_round2()
    group_g_symmetry()
    group_h_switch_residue()
    print(f"\n== 结果: {len(PASS)} PASS / {len(FAIL)} FAIL")
    if FAIL:
        for f in FAIL:
            print("  ✗", f)
    return 1 if FAIL else 0


if __name__ == '__main__':
    sys.exit(main())
