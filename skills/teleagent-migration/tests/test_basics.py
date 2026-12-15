# -*- coding: utf-8 -*-
"""
test_basics.py —— M1 基础层单测（假数据隔离环境）
运行：python test_basics.py
覆盖：fake_env 构造 / owner_paths 探测与就绪判定 / 排除模式 / 打包安全校验 / 占用检测
"""
import sys
import os
import json
import tempfile
import subprocess
import shutil
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent / 'scripts'
sys.path.insert(0, str(SCRIPTS))

import fake_env  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(f"{name} {('· ' + str(detail)) if detail and not cond else ''}")
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ← {detail}" if not cond else ""))


def run_cli(py_file, args, env_extra=None, timeout=120):
    env = dict(os.environ)
    env['PYTHONUTF8'] = '1'
    if env_extra:
        env.update(env_extra)
    r = subprocess.run([sys.executable, str(SCRIPTS / py_file)] + args,
                       capture_output=True, text=True, encoding='utf-8',
                       errors='replace', env=env, timeout=timeout)
    out = {}
    if r.stdout.strip():
        try:
            out = json.loads(r.stdout)
        except Exception:
            # CLI 可能在 JSON 前打印了非 JSON 行：取第一个 '{' 到最后一个 '}' 之间
            s, e = r.stdout.find('{'), r.stdout.rfind('}')
            if 0 <= s < e:
                try:
                    out = json.loads(r.stdout[s:e + 1])
                except Exception:
                    pass
    return r, out


def main():
    tmp = Path(tempfile.mkdtemp(prefix='mig-test-basics-'))
    env_info = fake_env.build_fake_env(tmp / 'envA')
    print(f"== 假环境: {env_info['root']}")

    # ------------------------------------------------------------------
    print("== fake_env 结构断言")
    check("控制文件齐全",
          all((Path(env_info['dataRoot']) / f).is_file() for f in
              ('current-owner.json', 'owner-scope-ready.json', 'owner-claim-journal.json')))
    check("8 张表存在", (lambda: _tables(env_info['db']) == 8)())
    check("默认工作空间存在", Path(env_info['defaultWorkspace']).is_dir())

    # ------------------------------------------------------------------
    print("== owner_paths 探测（环境变量覆盖 → 候选探测）")
    env_extra = {'TELEAGENT_DATA_DIR': env_info['dataRoot'],
                 'TELEAGENT_CONFIG_DIR': env_info['configRoot']}
    r, out = run_cli('owner_paths.py', [], env_extra)
    check("探测 CLI ok", out.get('ok') is True, r.stdout[-300:] + r.stderr[-300:])
    d = out.get('data', {})
    check("dataRoot 命中", d.get('dataRoot') == env_info['dataRoot'], d.get('dataRoot'))
    check("accountDataRoot 正确", d.get('accountDataRoot') == env_info['accountDataRoot'])
    check("ownerReady=True", d.get('ownerReady') is True)
    check("脱敏标识非空", bool(d.get('ownerLabel')))
    check("无旧版无主数据", d.get('legacyDataPresent') is False)

    # 运行时兼容：env 可能被预置为账号级目录（<root>/users/<owner>），应自动推导出根
    acct_data_dir = Path(env_info['dataRoot']) / 'users' / env_info['ownerDir']
    acct_cfg_dir = Path(env_info['configRoot']) / 'users' / env_info['ownerDir']
    r_acct, out_acct = run_cli('owner_paths.py', ['--strict'], {
        'TELEAGENT_DATA_DIR': str(acct_data_dir),
        'TELEAGENT_CONFIG_DIR': str(acct_cfg_dir)})
    d_acct = out_acct.get('data', {})
    check("env 指向账号目录时推导出数据根",
          d_acct.get('dataRoot') == env_info['dataRoot'], d_acct.get('dataRoot'))
    check("env 指向账号目录时推导出配置根",
          d_acct.get('configRoot') == env_info['configRoot'], d_acct.get('configRoot'))
    check("账号目录推导后 accountDataRoot 仍正确",
          d_acct.get('accountDataRoot') == env_info['accountDataRoot'], d_acct.get('accountDataRoot'))

    # 环境变量未设置时（候选序列）——本机真实环境可能命中真实 DataRoot，
    # 此处仅验证不崩溃，路径值不强断言
    r2, out2 = run_cli('owner_paths.py', ['--probe-only'])
    check("无环境变量探测不崩溃", out2.get('ok') is True, r2.stderr[-200:])

    # owner_paths 库级断言（未就绪/不自洽负例）
    import importlib
    op = importlib.import_module('owner_paths')
    check("read_current_owner 正常", op.read_current_owner(env_info['dataRoot'])['ownerDir'] == env_info['ownerDir'])
    # 构造不自洽 owner
    bad = fake_env.build_fake_env(tmp / 'envBad')
    with open(Path(bad['dataRoot']) / 'current-owner.json', 'w', encoding='utf-8') as f:
        json.dump({"ownerDir": "v1_public_otheruser", "tenantId": "public",
                   "userId": "testuser123456", "generation": 1}, f)
    ok, msg = op.validate_owner_consistency(bad['dataRoot'])
    check("Owner 不自洽被识别", ok is False, msg)
    # 未就绪：删 ready 文件
    os.remove(Path(env_info['dataRoot']) / 'owner-scope-ready.json')
    ready, reason = op.is_owner_ready(env_info['dataRoot'])
    check("未就绪被识别（含解决方式）", ready is False and '升级' in reason, reason)
    # 恢复
    with open(Path(env_info['dataRoot']) / 'owner-scope-ready.json', 'w', encoding='utf-8') as f:
        json.dump({"version": 1, "status": "ready"}, f)

    # ------------------------------------------------------------------
    print("== 排除模式（方案 4.3 / 8.1）")
    import common
    check("副本文件识别", common.is_copy_or_backup_file("scheduler - 副本.db")
          and common.is_copy_or_backup_file("x_副本.db") and common.is_copy_or_backup_file("x.bak"))
    check("正常文件不误伤", not common.is_copy_or_backup_file("scheduler.db"))
    check("树排除 .temp", common.tree_should_exclude(Path(".temp/a.txt")))
    check("树排除 __pycache__", common.tree_should_exclude(Path("sub/__pycache__/x.pyc")))
    check("树排除 WPS 锁", common.tree_should_exclude(Path("~$doc.docx")))
    check("树不误伤普通文件", not common.tree_should_exclude(Path("data/报告.docx")))
    check("is_within 嵌套判定", common.is_within(env_info['nestedWorkspace'], env_info['defaultWorkspace'])
          and not common.is_within(env_info['defaultWorkspace'], env_info['nestedWorkspace']))

    # ------------------------------------------------------------------
    print("== package_builder 安全校验（不可信输入）")
    import zipfile
    import package_builder as pb
    # 构造带路径穿越的恶意包
    evil = tmp / 'evil.zip'
    with zipfile.ZipFile(evil, 'w') as zf:
        zf.writestr('manifest.json', json.dumps({"migrationFormatVersion": "1.0.0"}))
        zf.writestr('checksums.json', '{}')
        zf.writestr('../escape.txt', 'evil')
    try:
        pb.extract_package_securely(evil)
        check("路径穿越包被拒绝", False, "未抛出异常")
    except pb.PackageSecurityError as e:
        check("路径穿越包被拒绝", e.code == 'UNSAFE_PATH', e.code)
    # 篡改包：正常构造后改一个文件
    good_stage = pb.new_staging('pb-test-')
    (good_stage / 'data').mkdir(parents=True)
    (good_stage / 'data' / 'a.txt').write_text('v1', encoding='utf-8')
    pb.build_checksums(good_stage)
    shutil.copy(good_stage / 'manifest.json', good_stage.parent / 'noop') if (good_stage / 'manifest.json').exists() else None
    (good_stage / 'manifest.json').write_text('{"migrationFormatVersion": "1.0.0"}', encoding='utf-8')
    good_pkg = pb.compress_package(good_stage, tmp)
    # 解压后篡改再重打包（checksums 不匹配）
    tamper_stage = pb.new_staging('pb-tamper-')
    with zipfile.ZipFile(good_pkg) as zf:
        zf.extractall(tamper_stage)
    (tamper_stage / 'data' / 'a.txt').write_text('tampered', encoding='utf-8')
    tamper_pkg = tmp / 'tampered.zip'
    with zipfile.ZipFile(tamper_pkg, 'w') as zf:
        for f in tamper_stage.rglob('*'):
            if f.is_file():
                zf.write(f, f.relative_to(tamper_stage).as_posix())
    try:
        pb.extract_package_securely(tamper_pkg)
        check("篡改包被拒绝", False, "未抛出异常")
    except pb.PackageSecurityError as e:
        check("篡改包被拒绝", e.code in ('CHECKSUM_MISMATCH', 'FILE_MISSING'), e.code)
    # 正常包通过
    stage_ok, mani_ok = pb.extract_package_securely(good_pkg)
    check("正常包通过安全校验", mani_ok.get('migrationFormatVersion') == '1.0.0')

    # ------------------------------------------------------------------
    print("== db_snapshot 冻结读 / 伴随文件清扫（wal/shm 不出户，2026-10-19 缺陷回归）")
    import sqlite3
    import db_snapshot as dbs
    wtmp = tmp / 'walcase'
    wtmp.mkdir(parents=True, exist_ok=True)
    # WAL 活库：连接保持打开（模拟应用运行中），wal 含未落盘数据
    wdb = wtmp / 'teleagent.db'
    lc = sqlite3.connect(wdb)
    lc.execute('PRAGMA journal_mode=wal')
    lc.execute('PRAGMA wal_autocheckpoint=0')
    lc.execute('CREATE TABLE msg(content TEXT)')
    lc.execute("INSERT INTO msg VALUES ('wal-only-row')")
    lc.commit()
    # 冻结读：backup API 快照 + connect_frozen 校验，不产生任何伴随文件
    probe = wtmp / 'probe.db'
    dbs.backup_db(wdb, probe)
    pc = dbs.connect_frozen(probe)
    pc.execute('PRAGMA integrity_check').fetchall()
    pc.close()
    check("connect_frozen 冻结读零伴随文件",
          not Path(str(probe) + '-wal').exists() and not Path(str(probe) + '-shm').exists())
    # 扫描折叠：模拟旧版导出包（主库 + 真实数据 wal + shm 三件套）
    stage = wtmp / 'stage'
    stage.mkdir()
    for suf in ('', '-wal', '-shm'):
        f = Path(str(wdb) + suf)
        if f.is_file():
            shutil.copy2(f, stage / f.name)
    actions, errs = dbs.sweep_known_dbs(stage, ['teleagent.db'])
    conn = sqlite3.connect(stage / 'teleagent.db')
    folded = conn.execute(
        "SELECT COUNT(*) FROM msg WHERE content='wal-only-row'").fetchone()[0] == 1
    conn.close()
    check("sweep 折叠非空 wal 数据进主库", folded and not errs, f"{errs}")
    check("sweep 后 wal/shm 全清",
          not Path(str(stage / 'teleagent.db') + '-wal').exists()
          and not Path(str(stage / 'teleagent.db') + '-shm').exists())
    # 0 字节垃圾 wal + shm（快照期残留形态）：直接清理不误报
    junk = wtmp / 'junk'
    junk.mkdir()
    shutil.copy2(probe, junk / 'teleagent.db')
    (junk / 'teleagent.db-wal').write_bytes(b'')
    (junk / 'teleagent.db-shm').write_bytes(b'\x00' * 32768)
    ja, je = dbs.sweep_known_dbs(junk, ['teleagent.db'])
    check("0 字节垃圾 wal/shm 直接清理", not je and len(ja) == 2
          and not (junk / 'teleagent.db-wal').exists()
          and not (junk / 'teleagent.db-shm').exists(), f"{je}")
    lc.close()

    # ------------------------------------------------------------------
    print("== 占用检测 / 进程检测")
    import service_controller as sc
    occ = sc.detect_workspace_occupancy(Path(env_info['defaultWorkspace']))
    check("WPS 锁标志被识别", "~$项目方案.docx" in occ['lockMarkers'], occ)
    running = sc.list_running_teleagent_processes()
    check("进程枚举返回列表", isinstance(running, list))

    # ------------------------------------------------------------------
    print(f"\n== 结果: {len(PASS)} PASS / {len(FAIL)} FAIL")
    if FAIL:
        for f in FAIL:
            print("  ✗", f)
    return 1 if FAIL else 0


def _tables(db_path):
    import sqlite3
    conn = sqlite3.connect(db_path)
    n = conn.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='table'").fetchone()[0]
    conn.close()
    return n


if __name__ == '__main__':
    sys.exit(main())
