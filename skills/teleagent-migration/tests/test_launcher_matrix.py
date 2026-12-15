# -*- coding: utf-8 -*-
"""
test_launcher_matrix.py —— 三平台启动链路矩阵测试（2026-10-26 修复配套）
运行：python test_launcher_matrix.py
覆盖：
  A. 进程匹配场景矩阵（模拟 ps/tasklist 输出注入 running_teleagent）
  B. 启动器模板三分支静态断言（实测链 / bash 3.2 / LF / 候选注入）
  C. 两模板同构关键帧 diff（apply 与 rollback 禁止单边改的回归闸）
  D. _sqlite_uri 百分号转义（? #% 中文 盘符 + 真实连接验证）
  E. _nc 平台感知（normcase 恒等缺陷修复）
  F. 占用检测锁标志降级（~$/.~lock. 随包迁移残留不再阻断）
  G. 生成器 self-test 联动（make_apply / make_rollback 全绿）
背景：TeleAgent-logs-20261025-174517 实机缺陷——mac 双击后脚本主流程从未启动
（state 恒 staging、startedAt null），Windows 分支测试全绿掩盖 POSIX 分支零覆盖。
"""
import sys
import os
import json
import sqlite3
import subprocess
import tempfile
import importlib.util
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent / 'scripts'
APPLY_TPL = SCRIPTS / 'templates' / 'apply_migration.template.py'
ROLLBACK_TPL = SCRIPTS / 'templates' / 'rollback.template.py'
sys.path.insert(0, str(SCRIPTS))

import common  # noqa: E402
import make_apply_script as mas  # noqa: E402
import make_rollback_script as mrs  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(
        f"{name} {('· ' + str(detail)) if detail and not cond else ''}")
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}"
          + (f"  ← detail: {detail}" if not cond else ""))


def load_template(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


# ---------------------------------------------------------------------------
def group_a_process_matrix():
    print("== A. 进程匹配场景矩阵（模拟注入，2026-10-26 封闭匹配修复回归）")
    mod = load_template(APPLY_TPL, 'apply_tpl_a')
    cases = [
        # (名称, 注入进程表 [(pid,name)], processNames, 期望命中数, 说明)
        ("A1 Helper残留命中",
         [(501, '/applications/teleagent.app/contents/macos/teleagent helper (gpu)'),
          (501, 'teleagent helper (gpu)'),   # list_processes 对完整路径补的 basename 形态
          (502, 'teleagent helper (gpu)')],
         ['TeleAgent'], 2, "完整路径形态不匹配（防误伤面回归）、basename 补充形态命中"),
        ("A2 ucomm截断形态",
         [(503, 'teleagent helper')], ['TeleAgent'], 1, "ucomm ≤16 字符截断仍以 helper 前缀命中"),
        ("A3 Windows精确名",
         [(504, 'teleagent.exe')], ['TeleAgent'], 1, "tasklist 精确名+exe 形态"),
        ("A4 路径含teleagent字样的python不误伤",
         [(505, '/users/dev/.local/share/teleagent/runtimes/python/bin/python'),
          (506, 'python')], ['TeleAgent'], 0, "裸 startswith 已废除（S5 场景）"),
        ("A5 前缀相似不越界",
         [(507, 'teleagentservice')], ['TeleAgent'], 0, "teleagent后面直接跟字母不命中"),
        ("A6 空串白名单免疫",
         [(508, 'explorer')], ['TeleAgent', ''], 0, "空串过滤后不产生 startswith('') 恒真"),
        ("A7 命中去重",
         [(509, 'teleagent'), (509, 'teleagent')], ['TeleAgent'], 1, "同 (pid,name) 去重"),
    ]
    for name, procs, want, expect, note in cases:
        mod.list_processes = lambda p=procs: list(p)
        mod.PARAMS = {'processNames': want}
        hits = mod.running_teleagent()
        check(name, len(hits) == expect, f"expect {expect} got {len(hits)}: {hits}（{note}）")
    # A8 自身进程排除（真实 tasklist 调用：当前 python 进程树不得出现在结果里）
    mod2 = load_template(APPLY_TPL, 'apply_tpl_a2')
    real = mod2.list_processes()
    self_pid = os.getpid()
    check("A8 自身进程树排除(真实调用)",
          all(pid not in (self_pid, os.getppid()) for pid, _ in real),
          f"self={self_pid} 出现在真实进程表")
    # A9 白盒详情含 PID
    mod.list_processes = lambda: [(777, 'teleagent helper (renderer)')]
    mod.PARAMS = {'processNames': ['TeleAgent']}
    hits = mod.running_teleagent()
    check("A9 白盒返回(pid,name)",
          hits and hits[0][0] == 777 and 'helper' in hits[0][1], f"got {hits}")


# ---------------------------------------------------------------------------
def group_b_launcher_templates():
    print("== B. 启动器模板三分支静态断言（实测链修复回归）")
    for gen_name, tpl_obj in (('apply', mas.COMMAND_TEMPLATE), ('rollback', mrs.COMMAND_TEMPLATE)):
        t = tpl_obj
        check(f"B1 {gen_name}·COMMAND 实测链", 'CANDS=(' in t and '-c "import sys"' in t,
              "缺实测链结构")
        check(f"B2 {gen_name}·COMMAND 封闭候选迭代", '${{CANDS[@]}}' in t, "缺数组迭代")
        check(f"B3 {gen_name}·COMMAND 无存在性单点判断", '[ ! -x' not in t,
              "仍存在旧版存在性判断")
        check(f"B4 {gen_name}·COMMAND bash3.2 安全",
              'declare -A' not in t and '[[' not in t, "含 bash4 特性")
        check(f"B5 {gen_name}·COMMAND 失败白盒", '未找到可用的 Python' in t and 'command -v' in t,
              "失败清单无白盒")
        bt = mas.BAT_TEMPLATE if gen_name == 'apply' else mrs.BAT_TEMPLATE
        check(f"B6 {gen_name}·BAT runtimes 候选段",
              'set "PY={runtimes_py}"' in bt and bt.count('-c "import sys"') >= 3,
              "缺 runtimes 候选或实测不足 3 处")
        check(f"B7 {gen_name}·BAT goto 结构完整",
              ':run' in bt and 'goto run' in bt and 'goto end' in bt, "goto 流程破坏")
    # B8 候选链顺序纪律（find_python_candidates：runtimes > 非临时 self > 临时 > PATH）
    with tempfile.TemporaryDirectory(prefix='lmc-b8-') as td:
        fake_runtimes = Path(td) / 'runtimes' / 'python' / 'bin'
        fake_runtimes.mkdir(parents=True)
        py = fake_runtimes / 'python3'
        py.write_text('#!/bin/sh\n', encoding='utf-8')
        cands = common.find_python_candidates(data_root=td)
        check("B8 runtimes 候选置首",
              cands and str(py) in cands[0], f"got {cands[:3]}")
        check("B9 PATH 兜底在列",
              ('py' in cands or 'python3' in cands) and ('python' in cands), f"got {cands}")
        check("B10 自身解释器在列", (sys.executable or '') in cands, f"self={sys.executable}")
    # B11 临时形态判定
    check("B11 临时形态判定(/var/folders)",
          common._is_transient_python_path('/var/folders/xx/xx/T/_MEI12345/python'),
          "mac PyInstaller 临时形态未识别")
    check("B12 临时形态判定(_MEI)",
          common._is_transient_python_path(r'C:\Users\u\AppData\Local\Temp\_MEI123\python.exe'),
          "win PyInstaller 临时形态未识别")
    check("B13 常驻形态不误判",
          not common._is_transient_python_path(
              r'C:\Users\u\.local\share\TeleAgent\runtimes\python\python.exe'),
          "runtimes 常驻路径被误判临时")
    check("B14 空路径判临时", common._is_transient_python_path(''), "空路径应视为临时")


# ---------------------------------------------------------------------------
def group_c_template_parity():
    print("== C. 两模板同构关键帧 diff（apply/rollback 成对落地回归闸）")
    apply_text = APPLY_TPL.read_text(encoding='utf-8')
    rb_text = ROLLBACK_TPL.read_text(encoding='utf-8')
    # 同构关键帧：2026-10-26 修复的每个语义点在两模板中必须同时存在
    frames = [
        ("setcbreak 保留 ISIG", 'tty.setcbreak(fd)'),
        ("无 setraw 残留", None),  # 特判：两文件都不得含 setraw
        ("进程封闭匹配 helper 形态", "startswith(w + ' helper')"),
        ("进程白盒 (pid,name)", 'def list_processes'),
        ("逃生门", 'def _kill_teleagent_residuals'),
        ("BOOT_LOG 前置", 'BOOT_LOG'),
        ("bootAt 痕迹", "'bootAt'"),
        ("sqlite URI 转义", 'def _sqlite_uri'),
        ("read_key 容错", 'def read_key'),
    ]
    for label, needle in frames:
        if needle is None:
            check(f"C·{label}",
                  'tty.setraw' not in apply_text and 'tty.setraw' not in rb_text,
                  "两模板中仍有 setraw 残留")
        else:
            check(f"C·{label}", needle in apply_text and needle in rb_text,
                  f"'{needle}' 未在两模板同时出现（单边改）")
    # 生成器同构：make_apply 与 make_rollback 的 COMMAND 模板结构一致
    check("C·生成器 COMMAND 同构",
          'CANDS=(' in mas.COMMAND_TEMPLATE and 'CANDS=(' in mrs.COMMAND_TEMPLATE
          and mas.COMMAND_TEMPLATE.split('CANDS=')[1][:120] ==
          mrs.COMMAND_TEMPLATE.split('CANDS=')[1][:120],
          "两生成器 COMMAND_TEMPLATE 探测链结构不一致")
    # 复审回归（2026-10-26）：--report 远读 apply-run.log 依赖报告携带 workDir/stateFile
    # 键（首次实现因报告缺键致 runLogTail 恒空，此断言防再次丢失）
    check("C·报告携带 workDir/stateFile 键",
          '"workDir": PARAMS.get' in apply_text and '"stateFile": PARAMS.get' in apply_text,
          "write_report 缺 workDir/stateFile 键，--report 回读将失效")
    # 复审回归：逃生门杀进程后必须留 2 秒窗口（SIGKILL 后 zombie 仍会短暂出现在 ps）
    check("C·逃生门 zombie 窗口",
          'time.sleep(2)' in apply_text.split('def _kill_teleagent_residuals')[1].split('def wait_process_exit')[0]
          or 'time.sleep(2)' in apply_text.split('_kill_teleagent_residuals(running_teleagent())')[1][:200],
          "按 Y 杀进程后未留窗口")
    check("C·rollback 逃生门 zombie 窗口",
          'time.sleep(2)' in rb_text.split('_kill_teleagent_residuals(running_teleagent())')[1][:200],
          "rollback 按 Y 杀进程后未留窗口")


# ---------------------------------------------------------------------------
def group_d_sqlite_uri():
    print("== D. _sqlite_uri 百分号转义（路径含 ? #% 时防截断误报）")
    mod = load_template(APPLY_TPL, 'apply_tpl_d')
    mod_rb = load_template(ROLLBACK_TPL, 'rb_tpl_d')
    # D1 危险字符路径：构造真实 db 放在含 # % 的目录里（Windows 文件名禁 ? ，
    # ? 场景用字符串断言覆盖），两模板的 URI 都能连上
    with tempfile.TemporaryDirectory(prefix='lmc-d1-') as td:
        sub = Path(td) / 'a#b%c'
        sub.mkdir()
        db = sub / 'data#1%2.db'
        con = sqlite3.connect(str(db))
        con.execute('CREATE TABLE t(v TEXT)')
        con.commit()
        con.close()
        for m in (mod, mod_rb):
            uri = m._sqlite_uri(db)
            ok_conn = False
            try:
                c = sqlite3.connect(uri, uri=True)
                c.execute('SELECT 1').fetchall()
                c.close()
                ok_conn = True
            except sqlite3.Error:
                ok_conn = False
            check(f"D1 危险字符真实连接({'apply' if m is mod else 'rollback'})",
                  ok_conn and '%23' in uri and '%25' in uri, f"uri={uri}")
    # D1b ? 字符串断言（Windows 无法建含 ? 目录，验证转义层即可）
    u_q = mod._sqlite_uri('/opt/x?y/t.db')
    check("D1b ? 转义", '%3F' in u_q, f"uri={u_q}")
    u_h = mod._sqlite_uri('/opt/x#y/t.db')
    check("D1c # 转义", '%23' in u_h, f"uri={u_h}")
    u_p = mod._sqlite_uri('/opt/x%y/t.db')
    check("D1d % 转义", '%25' in u_p, f"uri={u_p}")
    # D2 中文路径
    with tempfile.TemporaryDirectory(prefix='lmc-中文目录-') as td:
        db = Path(td) / '数据库.db'
        con = sqlite3.connect(str(db))
        con.execute('CREATE TABLE t(v TEXT)')
        con.commit()
        con.close()
        uri = mod._sqlite_uri(db)
        try:
            c = sqlite3.connect(uri, uri=True)
            c.execute('SELECT 1').fetchall()
            c.close()
            ok = True
        except sqlite3.Error:
            ok = False
        check("D2 中文路径连接", ok, f"uri={uri}")
    # D3 Windows 盘符反斜杠形态
    uri = mod._sqlite_uri(r'C:\Users\u\teleagent.db')
    check("D3 盘符反斜杠归一",
          uri.startswith('file:C:/Users/u/teleagent.db') or
          uri.startswith('file:///C:/') or 'C%3A' in uri or ':C:' in uri, f"uri={uri}")


# ---------------------------------------------------------------------------
def group_e_nc_platform():
    print("== E. _nc 平台感知（mac 折叠 / linux 原样）")
    mod = load_template(APPLY_TPL, 'apply_tpl_e')
    a = mod._nc(r'C:\Users\U\Data\X.db')
    b = mod._nc(r'C:\Users\u\data\x.db')
    check("E1 Windows 折叠小写", a == b, f"{a} != {b}")
    # linux 语义：模拟 darwin/linux 分支行为靠源码断言（本机无法切平台）
    src = APPLY_TPL.read_text(encoding='utf-8')
    check("E2 _nc 平台分叉存在",
          "sys.platform == 'darwin'" in src and ('.lower()' in src.split('def _nc')[1][:400]),
          "_nc 缺 darwin 分支")
    gen_src = (SCRIPTS / 'make_rollback_script.py').read_text(encoding='utf-8')
    check("E3 生成器 _nc 同款分叉",
          "sys.platform in ('win32', 'darwin')" in gen_src, "生成器 _nc 未同步")


# ---------------------------------------------------------------------------
def group_f_lock_downgrade():
    print("== F. 占用检测锁标志降级（随包迁移残留不再阻断）")
    mod = load_template(APPLY_TPL, 'apply_tpl_f')
    with tempfile.TemporaryDirectory(prefix='lmc-f-') as td:
        root = Path(td)
        # 24h 内的 Office 锁标志 → migrated 提示，不进 locked
        (root / '~$report.docx').write_text('lock', encoding='utf-8')
        (root / '.~lock.sheet.xlsx#').write_text('lock', encoding='utf-8')
        # 超 24h 的 → stale
        old = root / '~$ancient.docx'
        old.write_text('lock', encoding='utf-8')
        os.utime(old, (time.time() - 25 * 3600,) * 2)
        # 普通文档（未占用）→ 不进 locked
        (root / 'plan.docx').write_text('doc', encoding='utf-8')
        mod.PARAMS = {'occupancyRoots': [str(root)]}
        locked, stale, migrated = mod.detect_occupancy()
        check("F1 锁标志降级为提示", len(migrated) == 2, f"migrated={migrated}")
        check("F2 陈旧锁标志仍走 stale", len(stale) == 1, f"stale={stale}")
        check("F3 未占用文档不阻断", len(locked) == 0, f"locked={locked}")
        check("F4 旧版 ~$ 关联文档名逻辑已废除",
              not any('report' in it['path'] for it in locked), f"locked={locked}")


# ---------------------------------------------------------------------------
def group_g_selftest():
    print("== G. 生成器 self-test 联动")
    for name, script in (('make_apply', 'make_apply_script.py'),
                         ('make_rollback', 'make_rollback_script.py')):
        r = subprocess.run([sys.executable, str(SCRIPTS / script), '--self-test'],
                           capture_output=True, timeout=120)
        ok = False
        try:
            out = json.loads(r.stdout)
            ok = bool(out.get('ok')) and r.returncode == 0
        except (ValueError, AttributeError):
            ok = False
        check(f"G1 {name} self-test 全绿", ok,
              f"rc={r.returncode} out={r.stdout[:200]!r} err={r.stderr[:200]!r}")


# ---------------------------------------------------------------------------
def main():
    groups = [group_a_process_matrix, group_b_launcher_templates,
              group_c_template_parity, group_d_sqlite_uri, group_e_nc_platform,
              group_f_lock_downgrade, group_g_selftest]
    for g in groups:
        try:
            g()
        except Exception as e:
            import traceback
            traceback.print_exc()
            FAIL.append(f"{g.__name__} 异常: {e}")
    total = len(PASS) + len(FAIL)
    print(f"\n== 汇总: {len(PASS)}/{total} 通过" + (f"，失败 {len(FAIL)} 项" if FAIL else ""))
    if FAIL:
        for x in FAIL:
            print(f"  FAIL: {x}")
        sys.exit(1)
    sys.exit(0)


if __name__ == '__main__':
    import time  # noqa: E402  (group_f 使用)
    main()
