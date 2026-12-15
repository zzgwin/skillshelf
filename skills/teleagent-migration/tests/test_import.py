# -*- coding: utf-8 -*-
"""
test_import.py —— M3 导入链路端到端测试（假数据隔离，双环境）
运行：python test_import.py
流程：源假环境导出（全域+双工作空间）→ 目标假环境 parse/precheck/预览/确认页
      → 第一段导入（零目标写入验证）→ 运行生效脚本（测试模式）→ 目标状态断言
      → 第二次导入制造中段失败 → 自动回滚断言 → 导入报告
"""
import sys
import os
import json
import sqlite3
import tempfile
import subprocess
import shutil
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent / 'scripts'
sys.path.insert(0, str(SCRIPTS))
import fake_env  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  ← {detail}" if not cond else ""))


def run_cli(py_file, args, env_extra, timeout=300, stdin=None):
    env = dict(os.environ)
    env['PYTHONUTF8'] = '1'
    env.update(env_extra)
    r = subprocess.run([sys.executable, str(SCRIPTS / py_file)] + args,
                       capture_output=True, text=True, encoding='utf-8',
                       errors='replace', env=env, timeout=timeout, input=stdin)
    out = {}
    try:
        out = json.loads(r.stdout)
    except Exception:
        pass
    return r, out


def main():
    tmp = Path(tempfile.mkdtemp(prefix='mig-test-import-'))
    src_info = fake_env.build_fake_env(tmp / 'envSrc')
    tgt_info = fake_env.build_fake_env(tmp / 'envTgt')
    # 目标环境清掉 WPS 锁标志（模拟用户已关闭全部文档）
    for lk in Path(tgt_info['defaultWorkspace']).glob('~$*'):
        lk.unlink()
    for lk in Path(tgt_info['externalWorkspace']).glob('~$*'):
        lk.unlink()
    src_env = {'TELEAGENT_DATA_DIR': src_info['dataRoot'],
               'TELEAGENT_CONFIG_DIR': src_info['configRoot'],
               'TELEAGENT_APP_DIR': src_info['appDir']}
    tgt_env = {'TELEAGENT_DATA_DIR': tgt_info['dataRoot'],
               'TELEAGENT_CONFIG_DIR': tgt_info['configRoot'],
               'TELEAGENT_APP_DIR': tgt_info['appDir'],
               'MIGRATION_TEST_MODE': '1',
               'MIGRATION_TEST_PROCESS_NAMES': 'NoSuchProcessXYZ'}
    print(f"== 源: {src_info['root']}\n== 目标: {tgt_info['root']}")

    # 脱敏伪凭据识别（旧包兼容兜底：redacted 旧包/加密包 skip-credentials 携带脱敏占位，
    # 导入生成 moves 前必须识别并跳过落位，否则新机服务端读取非法值打不开）
    import import_engine as ie
    _probe = tmp / 'cred-probe'
    _probe.mkdir(exist_ok=True)
    _rp = _probe / 'auth.json'
    _rp.write_text(json.dumps({"providers": {"a": {"apiKey": "__MIGRATION_REDACTED__"}},
                               "_migrationCredentialMode": "redacted",
                               "_migrationHint": "x"}), encoding='utf-8')
    check("识别脱敏伪凭据（含占位/迁移标记）", ie._is_redacted_credential(_rp) is True)
    _rp.write_text(json.dumps({"providers": {"a": {"apiKey": "REAL-KEY-1"}}}), encoding='utf-8')
    check("识别真实凭据（不误判）", ie._is_redacted_credential(_rp) is False)
    check("文件不存在返回 False", ie._is_redacted_credential(_probe / 'none.json') is False)

    # 源环境加区分标记
    src_ws = Path(src_info['defaultWorkspace'])
    (src_ws / 'SOURCE-MARKER.md').write_text('src', encoding='utf-8')
    (Path(src_info['accountDataRoot']) / 'memory' / 'MEMORY-SOURCE.md').write_text('src-mem', encoding='utf-8')
    # 目标环境加区分标记（数据库标题 + 工作空间标记）
    tgt_ws = Path(tgt_info['defaultWorkspace'])
    (tgt_ws / 'TARGET-MARKER.md').write_text('tgt', encoding='utf-8')
    tgt_ext = Path(tgt_info['externalWorkspace'])
    tgt_ext.mkdir(parents=True, exist_ok=True)
    # 目标独有用户 skill（导入后必须保留）；目标 builtin-demo 写成目标版（验证不被源覆盖）
    _ts = Path(tgt_info['accountConfigRoot']) / 'skills'
    (_ts / 'tgt-only-skill').mkdir(parents=True, exist_ok=True)
    (_ts / 'tgt-only-skill' / 'SKILL.md').write_text('# tgt-only（目标独有）', encoding='utf-8')
    (_ts / 'builtin-demo' / 'SKILL.md').write_text('# builtin-demo（TARGET 版，应保留）', encoding='utf-8')
    (_ts / 'user-extra' / 'SKILL.md').write_text('# user-extra（TARGET 版）', encoding='utf-8')
    conn = sqlite3.connect(tgt_info['db'])
    conn.execute("UPDATE session SET title='TARGET-CHANGED' WHERE id='ses-ws-default-1'")
    conn.commit()
    conn.close()

    # ------------------------------------------------------------------
    print("== 1. 源环境导出（全默认域 + 默认/外部工作空间）")
    r, sc = run_cli('export_engine.py', ['--scan'], src_env)
    default_id = next(w['stableId'] for w in sc['data']['workspaces'] if w['type'] == 'default')
    ext_id = next(w['stableId'] for w in sc['data']['workspaces'] if w['name'] == '外部项目A')
    domains_arg = 'core,config-resources,experts,memory,scheduler,im-service'
    r, ex = run_cli('export_engine.py',
                    ['--export', '--domains', domains_arg,
                     '--workspaces', f'{default_id},{ext_id}',
                     '--credential-mode', 'redacted',
                     '--output-dir', str(tmp / 'out')], src_env)
    check("导出 ok", ex.get('ok') is True, r.stdout[-600:])
    pkg = Path(ex['data']['packagePath'])

    # ------------------------------------------------------------------
    print("== 2. 目标环境 parse / precheck / 预览页 / 确认页")
    r, ps = run_cli('import_engine.py', ['--parse', str(pkg)], tgt_env)
    check("parse ok", ps.get('ok') is True, r.stdout[-500:])
    check("账号一致", ps.get('data', {}).get('ownerMatch') is True)

    tgt_ext_path = str(tmp / 'envTgt-target' / '外部项目A')
    ws_args = f'{default_id}={tgt_ws},{ext_id}={tgt_ext_path}'
    r, pc = run_cli('import_engine.py', ['--precheck', str(pkg),
                                         '--workspace-paths', ws_args], tgt_env)
    check("precheck ok", pc.get('ok') is True,
          json.dumps(pc.get('errors', []), ensure_ascii=False)[:400] + r.stdout[-300:])
    sp = pc.get('data', {}).get('skillPlan', {})
    check("skillPlan：系统自带跳过", sp.get('builtinSkipped') == ['builtin-demo'], sp)
    check("skillPlan：同名冲突识别（默认以源机为准）",
          {c['name'] for c in sp.get('conflicts', [])} == {'test-skill', 'user-extra'}
          and all(c['action'] == 'overwrite' for c in sp.get('conflicts', [])), sp)
    check("skillPlan：目标独有保留", 'tgt-only-skill' in sp.get('targetKept', []), sp)
    co = pc.get('data', {}).get('configOverwrite', {})
    check("主配置知情清单（目标独有条目列出）", isinstance(co, dict), co)
    r, pc_k = run_cli('import_engine.py', ['--precheck', str(pkg),
                                            '--workspace-paths', ws_args,
                                            '--skill-conflicts', 'test-skill=keep'], tgt_env)
    spk = pc_k.get('data', {}).get('skillPlan', {})
    check("skill-conflicts 生效（test-skill=keep 保留目标版）",
          any(c['name'] == 'test-skill' and c['action'] == 'keep'
              for c in spk.get('conflicts', []))
          and 'test-skill' in spk.get('keep', [])
          and 'user-extra' in spk.get('overwrite', []), spk.get('conflicts'))

    r, pv = run_cli('import_wizard.py', ['--preview-page', '--package', str(pkg),
                                         '--workspace-paths', ws_args], tgt_env)
    check("预览页 ok", pv.get('ok') is True,
          json.dumps(pv.get('errors', []), ensure_ascii=False)[:300])
    page = pv.get('data', {})
    check("预览页含不合并告知", '不会' in page.get('3_noMerge', '') and '合并' in page.get('3_noMerge', ''))
    check("预览页含 skill 合并计划", 'plan' in page.get('5b_skillMerge', {})
          and 'builtin-demo' in page.get('5b_skillMerge', {}).get('plan', {}).get('builtinSkipped', []))
    check("预览页含主配置知情清单", 'lost' in page.get('6c_configOverwrite', {}))
    check("预览页两段式说明", '第一段' in page.get('9_twoSegments', ''))
    check("预览页会话不保留提示", '不再保留' in page.get('10_sessionLoss', '') or '不保留' in page.get('10_sessionLoss', ''))

    r, fc = run_cli('import_wizard.py', ['--final-confirm', '--package', str(pkg),
                                         '--workspace-paths', ws_args], tgt_env)
    check("最终确认页 ok", fc.get('ok') is True,
          json.dumps(fc.get('errors', []), ensure_ascii=False)[:300])
    fcd = fc.get('data', {})
    check("确认页含替换警告", any('整体替换' in w for w in fcd.get('replaceWarning', [])))

    # ------------------------------------------------------------------
    print("== 3. 第一段导入（目标零写入验证）")
    tgt_db_before = Path(tgt_info['db']).read_bytes()
    r, imp = run_cli('import_engine.py',
                     ['--import', '--package', str(pkg),
                      '--workspace-paths', ws_args, '--confirm'], tgt_env)
    check("第一段导入 ok", imp.get('ok') is True,
          json.dumps(imp.get('errors', []), ensure_ascii=False)[:500] + r.stdout[-300:])
    if not imp.get('ok'):
        _report_fail()
        return 1
    d = imp['data']
    check("生效脚本生成", Path(d['applyScript']).is_file())
    launcher = Path(d['launcher'])
    check("启动器生成（开始迁移）", launcher.is_file() and launcher.name.startswith('开始迁移'))
    check("目标DB未被修改（零写入）", Path(tgt_info['db']).read_bytes() == tgt_db_before)
    check("目标工作空间未被修改", (tgt_ws / 'TARGET-MARKER.md').is_file())

    # 断点状态 phase=staging
    state = json.loads(Path(d['stateFile']).read_text(encoding='utf-8'))
    check("migration-state phase=staging", state.get('phase') == 'staging')

    # params 无密码
    params = json.loads((launcher.parent / 'apply-params.json').read_text(encoding='utf-8'))
    check("params 不含密码", 'password' not in json.dumps(params).lower())
    mv_ids = [m['id'] for m in params.get('moves', [])]
    check("skills 逐个落位（无整目录替换）",
          'skill:test-skill' in mv_ids and 'skill:user-extra' in mv_ids
          and 'skill:builtin-demo' not in mv_ids
          and 'config-resources:skills' not in mv_ids, mv_ids)
    check("备份计划含被覆盖 skill（回滚可恢复）",
          {it['id'] for it in params.get('backupPlan', [])} >= {'skill:test-skill', 'skill:user-extra'})
    check("回滚脚本已生成", Path(d.get('rollbackScript', '')).is_file()
          and Path(d.get('rollbackLauncher', '')).is_file())

    # ------------------------------------------------------------------
    print("== 4. 只读预检（--preflight，在正式执行前验证交付脚本可跑）")
    ar_pf = subprocess.run([sys.executable, d['applyScript'], '--preflight'],
                           capture_output=True, text=True, encoding='utf-8',
                           errors='replace', cwd=str(launcher.parent), timeout=300,
                           env={**os.environ, 'PYTHONUTF8': '1'})
    try:
        pf = json.loads(ar_pf.stdout)
    except Exception:
        pf = {}
    check("preflight 通过（exit 0 且 ok）",
          ar_pf.returncode == 0 and pf.get('ok') is True,
          (ar_pf.stdout + ar_pf.stderr)[-500:])
    check("preflight 检查项齐全",
          {c['name'] for c in pf.get('checks', [])} >=
          {'pythonVersion', 'paramsFile', 'stateFile', 'stagingDir', 'movesSources',
           'rollbackCoverage', 'diskSpaceBackup', 'diskSpaceReplace', 'writableTargets',
           'backupSourcesReadable'})
    check("preflight 无进程检查项（预检时应用运行属预期，已移除）",
          'appRunning' not in {c['name'] for c in pf.get('checks', [])})
    state_pf = json.loads(Path(d['stateFile']).read_text(encoding='utf-8'))
    check("preflight 未改断点状态（仍 staging）", state_pf.get('phase') == 'staging')
    check("preflight 未写目标数据（DB 不变）",
          Path(tgt_info['db']).read_bytes() == tgt_db_before)

    # ------------------------------------------------------------------
    print("== 5. 运行生效脚本（测试模式：假进程名 + 非交互）")
    ar = subprocess.run([sys.executable, d['applyScript']], capture_output=True,
                        text=True, encoding='utf-8', errors='replace',
                        cwd=str(launcher.parent), timeout=600,
                        env={**os.environ, 'PYTHONUTF8': '1'})
    log_text = ar.stdout + ar.stderr
    check("生效脚本 exit 0", ar.returncode == 0, log_text[-800:])

    state = json.loads(Path(d['stateFile']).read_text(encoding='utf-8'))
    check("state phase=done", state.get('phase') == 'done')

    # ------------------------------------------------------------------
    print("== 6. 目标状态断言")
    conn = sqlite3.connect(tgt_info['db'])
    rows = dict(conn.execute("SELECT id, title FROM session").fetchall())
    dirs = dict(conn.execute("SELECT id, directory FROM session").fetchall())
    conn.close()
    check("目标DB已替换（标题来自源）", rows.get('ses-ws-default-1') == '默认空间任务1', rows.get('ses-ws-default-1'))
    check("系统会话随库迁移", '_SYS_MEMORY_maint_1' in rows)
    check("pending 会话保留（随核心数据）", 'ses-pending-1' in rows)
    check("session.directory 已重写为目标默认空间",
          dirs.get('ses-ws-default-1') == str(tgt_ws), dirs.get('ses-ws-default-1'))
    check("外部工作空间会话 directory 已重写",
          dirs.get('ses-ws-ext-1') == tgt_ext_path, dirs.get('ses-ws-ext-1'))

    check("默认空间文件替换（SOURCE-MARKER）", (tgt_ws / 'SOURCE-MARKER.md').is_file())
    check("默认空间旧文件清除（TARGET-MARKER 消失）", not (tgt_ws / 'TARGET-MARKER.md').is_file())
    check("外部工作空间文件落位", (Path(tgt_ext_path) / '外部文档.md').is_file())
    check("记忆迁移（MEMORY-SOURCE）",
          (Path(tgt_info['accountDataRoot']) / 'memory' / 'MEMORY-SOURCE.md').is_file())

    auth = json.loads((Path(tgt_info['accountDataRoot']) / 'auth.json').read_text(encoding='utf-8'))
    check("redacted 导入不落伪凭据（目标凭据保留，无迁移占位）",
          '__MIGRATION_REDACTED__' not in json.dumps(auth)
          and auth.get('_migrationCredentialMode') != 'redacted',
          json.dumps(auth, ensure_ascii=False)[:150])

    check("blob 落位根级 blob_storage",
          (Path(tgt_info['dataRoot']) / 'blob_storage' / src_info['blobGuid'] / 'attachment.png').is_file())
    check("无 .mig-old 残留", not list(Path(tgt_info['dataRoot']).rglob('*.mig-old*')))
    check("暂存区已清理", not Path(params['stagingDir']).exists())

    smeta = json.loads((Path(tgt_info['accountDataRoot']) / 'skills-metadata.json').read_text(encoding='utf-8'))
    loc = smeta.get('test-skill', {}).get('location', '')
    check("skills-metadata location 已重写", str(src_info['accountConfigRoot']) not in loc
          and str(tgt_info['accountConfigRoot']) in loc, loc)

    sds = json.loads((Path(tgt_info['accountDataRoot']) / 'scheduler' / 'scheduler-daemon-state.json').read_text(encoding='utf-8'))
    check("scheduler dbPath 指向目标", sds.get('dbPath') == str(Path(tgt_info['accountDataRoot']) / 'scheduler' / 'scheduler.db'))

    # skill 分层合并生效结果
    _tgt_skills = Path(tgt_info['accountConfigRoot']) / 'skills'
    _ts_md = (_tgt_skills / 'test-skill' / 'SKILL.md').read_text(encoding='utf-8')
    check("skill 分层：同名以源版覆盖", str(src_info['accountConfigRoot']) in _ts_md, _ts_md[:100])
    check("skill 分层：系统自带保留目标版",
          'TARGET 版' in (_tgt_skills / 'builtin-demo' / 'SKILL.md').read_text(encoding='utf-8'))
    check("skill 分层：目标独有保留", (_tgt_skills / 'tgt-only-skill' / 'SKILL.md').is_file())
    _ue_md = (_tgt_skills / 'user-extra' / 'SKILL.md').read_text(encoding='utf-8')
    check("skill 分层：冲突覆盖生效（user-extra 回到源版）",
          '用户自装' in _ue_md and 'TARGET 版' not in _ue_md, _ue_md[:80])

    rep_path = Path(d['backupDir']) / 'import-report.json'
    check("导入报告写入备份目录", rep_path.is_file())
    if rep_path.is_file():
        rep = json.loads(rep_path.read_text(encoding='utf-8'))
        check("报告 result=success", rep.get('result') == 'success')
        check("报告无明文凭据", 'FAKE-PROVIDER-KEY' not in rep_path.read_text(encoding='utf-8'))

    r, rpt = run_cli('import_engine.py', ['--report'], tgt_env)
    check("--report 可读", rpt.get('ok') is True and rpt.get('data', {}).get('report', {}).get('result') == 'success')

    # ------------------------------------------------------------------
    print("== 6b. 回滚脚本端到端（导入成功后撤销，回到导入前）")
    rb_py = Path(d['rollbackScript'])
    rb_dir = rb_py.parent
    ar_rb_pf = subprocess.run([sys.executable, str(rb_py), '--preflight'],
                              capture_output=True, text=True, encoding='utf-8',
                              errors='replace', timeout=300,
                              env={**os.environ, 'PYTHONUTF8': '1'})
    try:
        rb_pf = json.loads(ar_rb_pf.stdout)
    except Exception:
        rb_pf = {}
    check("回滚 preflight 通过", ar_rb_pf.returncode == 0 and rb_pf.get('ok') is True,
          (ar_rb_pf.stdout + ar_rb_pf.stderr)[-400:])
    ar_rb = subprocess.run([sys.executable, str(rb_py)], capture_output=True,
                           text=True, encoding='utf-8', errors='replace',
                           cwd=str(rb_dir), timeout=600,
                           env={**os.environ, 'PYTHONUTF8': '1'})
    check("回滚脚本 exit 0", ar_rb.returncode == 0, (ar_rb.stdout + ar_rb.stderr)[-800:])
    if ar_rb.returncode == 0:
        conn = sqlite3.connect(tgt_info['db'])
        t_back = conn.execute("SELECT title FROM session WHERE id='ses-ws-default-1'").fetchone()[0]
        conn.close()
        check("回滚后 DB 回到导入前（标题恢复 TARGET-CHANGED）", t_back == 'TARGET-CHANGED', t_back)
        check("回滚后 -wal/-shm 无残留",
              not Path(str(tgt_info['db']) + '-wal').exists()
              and not Path(str(tgt_info['db']) + '-shm').exists())
        _ts_md2 = (_tgt_skills / 'test-skill' / 'SKILL.md').read_text(encoding='utf-8')
        check("回滚后 skill 恢复目标版", str(tgt_info['accountConfigRoot']) in _ts_md2, _ts_md2[:100])
        check("回滚后目标独有 skill 仍在", (_tgt_skills / 'tgt-only-skill' / 'SKILL.md').is_file())
        rb_state = json.loads((rb_dir / 'rollback-state.json').read_text(encoding='utf-8'))
        check("回滚断点 phase=done", rb_state.get('phase') == 'done', rb_state.get('phase'))
        rb_rep = json.loads((Path(d['backupDir']) / 'rollback-report.json').read_text(encoding='utf-8'))
        check("回滚报告 result=success", rb_rep.get('result') == 'success',
              json.dumps(rb_rep, ensure_ascii=False)[:200])

    # ------------------------------------------------------------------
    print("== 6c. WAL 活库全链路（实机 2026-10-19 缺陷回归：包不携带 wal/shm + 校验不自毁）")
    srcW = fake_env.build_fake_env(tmp / 'envSrcW')
    tgtW = fake_env.build_fake_env(tmp / 'envTgtW')
    for _info in (srcW, tgtW):
        for lk in Path(_info['defaultWorkspace']).glob('~$*'):
            lk.unlink()
        for lk in Path(_info['externalWorkspace']).glob('~$*'):
            lk.unlink()
    srcW_env = {'TELEAGENT_DATA_DIR': srcW['dataRoot'],
                'TELEAGENT_CONFIG_DIR': srcW['configRoot'],
                'TELEAGENT_APP_DIR': srcW['appDir']}
    tgtW_env = {'TELEAGENT_DATA_DIR': tgtW['dataRoot'],
                'TELEAGENT_CONFIG_DIR': tgtW['configRoot'],
                'TELEAGENT_APP_DIR': tgtW['appDir'],
                'MIGRATION_TEST_MODE': '1',
                'MIGRATION_TEST_PROCESS_NAMES': 'NoSuchProcessXYZ'}
    # 源 core 库转 WAL 活库：连接保持打开、wal 含未落盘数据（模拟应用运行中导出）
    live = sqlite3.connect(srcW['db'])
    live.execute('PRAGMA journal_mode=wal')
    live.execute('PRAGMA wal_autocheckpoint=0')
    live.execute("INSERT INTO session VALUES ('ses-wal-live','global',NULL,'ses-wal-live',"
                 "NULL,'WAL未落盘','1',NULL,'2026-10-19T00:00:00Z','2026-10-19T00:00:00Z',NULL)")
    live.commit()
    r, scw = run_cli('export_engine.py', ['--scan'], srcW_env)
    wss = scw['data']['workspaces']
    dw_id = next(w['stableId'] for w in wss if w['type'] == 'default')
    ew_id = next(w['stableId'] for w in wss if w['name'] == '外部项目A')
    r, exw = run_cli('export_engine.py',
                     ['--export', '--domains', domains_arg,
                      '--workspaces', f'{dw_id},{ew_id}',
                      '--credential-mode', 'redacted',
                      '--output-dir', str(tmp / 'outW')], srcW_env)
    check("WAL 活库导出 ok", exw.get('ok') is True, r.stdout[-500:])
    pkgW = Path(exw['data']['packagePath'])
    with zipfile.ZipFile(pkgW) as zf:
        sideW = [n for n in zf.namelist()
                 if n.startswith(('data/core/', 'data/scheduler/', 'data/im-service/'))
                 and n.endswith(('-wal', '-shm', '-journal'))]
    check("新导出包不携带 wal/shm", not sideW, sideW)
    live.close()

    # --- 旧版缺陷包兼容：手工构造“旧导出包”（im-service 主库 + 真实数据 wal + shm）---
    inj = tmp / 'injectedW'
    with zipfile.ZipFile(pkgW) as zf:
        zf.extractall(inj)
    tw = inj / 'data' / 'im-service' / 'im-service.db'
    tc = sqlite3.connect(tw)
    tc.execute('PRAGMA journal_mode=wal')
    tc.execute('PRAGMA wal_autocheckpoint=0')
    tc.execute("INSERT INTO message VALUES ('im-wal-injected','ch-1','注入的wal消息','2026-10-19')")
    tc.commit()          # 数据只进 wal 未落盘 → 旧版导出正是这种形态进包
    # 连接保持打开：主库+wal+shm 三件套原样进包（与旧版整目录 raw 拷贝一致）
    import package_builder as pb
    pb.build_checksums(inj)
    inj_pkg = pb.compress_package(inj, tmp / 'outInj')
    tc.close()

    tgtW_ws = Path(tgtW['defaultWorkspace'])
    tgtW_ext = str(tmp / 'envTgtW-target' / '外部项目A')
    ws_argsW = f'{dw_id}={tgtW_ws},{ew_id}={tgtW_ext}'
    r, impW = run_cli('import_engine.py',
                      ['--import', '--package', str(inj_pkg),
                       '--workspace-paths', ws_argsW, '--confirm'], tgtW_env)
    check("旧版缺陷包导入第一段 ok（归一化后不阻断）", impW.get('ok') is True,
          json.dumps(impW.get('errors', []), ensure_ascii=False)[:400] + r.stdout[-300:])
    if impW.get('ok'):
        dW = impW['data']
        paramsW = json.loads((Path(dW['launcher']).parent / 'apply-params.json').read_text(encoding='utf-8'))
        norm = (paramsW.get('reportPrelude') or {}).get('dbNormalized')
        # 注：折叠时连接干净关闭会连带删除 wal+shm，故动作清单至少含 wal 一条
        check("报告记录包内 DB 归一化动作", isinstance(norm, list) and len(norm) >= 1, norm)
        check("归一化折叠了真实 wal 数据（foldedBytes>0）",
              any(a.get('foldedBytes', 0) > 0 for a in (norm or [])), norm)
        stage_im = Path(paramsW['stagingDir']) / 'data' / 'im-service'
        check("暂存区伴随文件已清理",
              not (stage_im / 'im-service.db-wal').exists()
              and not (stage_im / 'im-service.db-shm').exists())
        arW = subprocess.run([sys.executable, dW['applyScript']], capture_output=True,
                             text=True, encoding='utf-8', errors='replace',
                             cwd=str(Path(dW['launcher']).parent), timeout=600,
                             env={**os.environ, 'PYTHONUTF8': '1'})
        logW = arW.stdout + arW.stderr
        check("WAL 包生效脚本 exit 0（校验不自毁）", arW.returncode == 0, logW[-800:])
        if arW.returncode == 0:
            accW = Path(tgtW['accountDataRoot'])
            for _dbp in (accW / 'teleagent.db', accW / 'scheduler' / 'scheduler.db',
                         accW / 'im-service' / 'im-service.db'):
                check(f"目标无伴随文件残留: {_dbp.name}",
                      not Path(str(_dbp) + '-wal').exists()
                      and not Path(str(_dbp) + '-shm').exists())
            conn = sqlite3.connect(accW / 'im-service' / 'im-service.db')
            got_injected = conn.execute(
                "SELECT COUNT(*) FROM message WHERE id='im-wal-injected'").fetchone()[0] == 1
            conn.close()
            check("注入 wal 的真实数据已折叠进目标库", got_injected)
            conn = sqlite3.connect(accW / 'teleagent.db')
            got_live = conn.execute(
                "SELECT COUNT(*) FROM session WHERE id='ses-wal-live'").fetchone()[0] == 1
            conn.close()
            check("源活库未落盘会话已迁移到目标", got_live)

    # ------------------------------------------------------------------
    print("== 6d. 回滚链路 WAL 防护（崩溃态备份归一化 + 回滚数据完整 + 历史备份死局）")
    tgtR_info = fake_env.build_fake_env(tmp / 'envTgtR')
    for lk in Path(tgtR_info['defaultWorkspace']).glob('~$*'):
        lk.unlink()
    for lk in Path(tgtR_info['externalWorkspace']).glob('~$*'):
        lk.unlink()
    tgtR_env = {'TELEAGENT_DATA_DIR': tgtR_info['dataRoot'],
                'TELEAGENT_CONFIG_DIR': tgtR_info['configRoot'],
                'TELEAGENT_APP_DIR': tgtR_info['appDir'],
                'MIGRATION_TEST_MODE': '1',
                'MIGRATION_TEST_PROCESS_NAMES': 'NoSuchProcessXYZ'}
    # 子进程硬退出构造"崩溃残留"：WAL 态 + wal 内有已提交未落盘数据（不 close）
    crash_child = tmp / 'crash_child.py'
    crash_child.write_text(
        "import sqlite3, os, sys, json\n"
        "db, stmts = sys.argv[1], json.load(open(sys.argv[2], encoding='utf-8'))\n"
        "c = sqlite3.connect(db)\n"
        "c.execute('PRAGMA journal_mode=wal')\n"
        "c.execute('PRAGMA wal_autocheckpoint=0')\n"
        "for s in stmts:\n"
        "    c.execute(s)\n"
        "c.commit()\n"
        "os._exit(0)\n", encoding='utf-8')

    def crash_write(db, stmts):
        f = tmp / f'crash-{Path(db).name}.json'
        f.write_text(json.dumps(stmts), encoding='utf-8')
        subprocess.run([sys.executable, str(crash_child), str(db), str(f)],
                       check=True, timeout=60)

    accR = Path(tgtR_info['accountDataRoot'])
    crash_write(tgtR_info['db'],
                ["UPDATE session SET title='CRASH-PENDING' WHERE id='ses-ws-default-1'"])
    crash_write(accR / 'im-service' / 'im-service.db',
                ["INSERT INTO message VALUES ('im-crash','ch-1','崩溃未落盘消息','2026-10-19')"])
    check("目标侧崩溃态 wal 存在（teleagent.db 与 im-service.db）",
          Path(str(tgtR_info['db']) + '-wal').stat().st_size > 0
          and Path(str(accR / 'im-service' / 'im-service.db') + '-wal').stat().st_size > 0)

    tgtR_ws = Path(tgtR_info['defaultWorkspace'])
    tgtR_ext = str(tmp / 'envTgtR-target' / '外部项目A')
    ws_argsR = f'{default_id}={tgtR_ws},{ext_id}={tgtR_ext}'
    r, impR = run_cli('import_engine.py', ['--import', '--package', str(pkg),
                                           '--workspace-paths', ws_argsR, '--confirm'], tgtR_env)
    check("崩溃态目标导入第一段 ok", impR.get('ok') is True, r.stdout[-400:])
    if impR.get('ok'):
        dR = impR['data']
        arR = subprocess.run([sys.executable, dR['applyScript']], capture_output=True,
                             text=True, encoding='utf-8', errors='replace',
                             cwd=str(Path(dR['launcher']).parent), timeout=600,
                             env={**os.environ, 'PYTHONUTF8': '1'})
        logR = arR.stdout + arR.stderr
        check("崩溃态目标生效脚本 exit 0", arR.returncode == 0, logR[-800:])
        backupR = Path(dR['backupDir'])
        side_in_backup = [str(p) for p in backupR.rglob('*')
                          if p.name.endswith(('-wal', '-shm'))]
        check("备份目录零 -wal/-shm（备份前归一化生效）", not side_in_backup, side_in_backup[:3])
        # 回滚：崩溃态 wal 数据必须完整回到恢复库
        rb_py = Path(dR['rollbackScript'])
        ar_rbR = subprocess.run([sys.executable, str(rb_py)], capture_output=True,
                                text=True, encoding='utf-8', errors='replace',
                                cwd=str(rb_py.parent), timeout=600,
                                env={**os.environ, 'PYTHONUTF8': '1'})
        rb_log = ar_rbR.stdout + ar_rbR.stderr
        check("崩溃态回滚 exit 0", ar_rbR.returncode == 0, rb_log[-800:])
        if ar_rbR.returncode == 0:
            conn = sqlite3.connect(tgtR_info['db'])
            t_back = conn.execute("SELECT title FROM session WHERE id='ses-ws-default-1'").fetchone()[0]
            conn.close()
            check("回滚后崩溃 wal 数据已并入恢复库（CRASH-PENDING）", t_back == 'CRASH-PENDING', t_back)
            conn = sqlite3.connect(accR / 'im-service' / 'im-service.db')
            crash_msg = conn.execute(
                "SELECT COUNT(*) FROM message WHERE id='im-crash'").fetchone()[0] == 1
            conn.close()
            check("回滚后 im-service 崩溃 wal 数据并入", crash_msg)
            check("回滚后三库无 wal/shm 残留",
                  not any(Path(str(p) + s).is_file() for p in
                          (Path(tgtR_info['db']), accR / 'scheduler' / 'scheduler.db',
                           accR / 'im-service' / 'im-service.db')
                          for s in ('-wal', '-shm')))

        # --- 历史备份死局：备份目录注入"主库+真实wal+shm"三件套（旧版 dir 备份形态）---
        r, impR2 = run_cli('import_engine.py', ['--import', '--package', str(pkg),
                                                '--workspace-paths', ws_argsR, '--confirm'], tgtR_env)
        check("第二次导入 ok", impR2.get('ok') is True, r.stdout[-300:])
        if impR2.get('ok'):
            dR2 = impR2['data']
            arR2 = subprocess.run([sys.executable, dR2['applyScript']], capture_output=True,
                                  text=True, encoding='utf-8', errors='replace',
                                  timeout=600, cwd=str(Path(dR2['launcher']).parent),
                                  env={**os.environ, 'PYTHONUTF8': '1'})
            check("第二次生效脚本 exit 0", arR2.returncode == 0,
                  (arR2.stdout + arR2.stderr)[-500:])
            # 造一个带未落盘数据的三件套库，覆盖进备份目录的 im-service 整目录备份
            inj_db = tmp / 'deadlock-lib' / 'im-service.db'
            inj_db.parent.mkdir(parents=True, exist_ok=True)
            crash_write(inj_db, [
                "CREATE TABLE message (id TEXT PRIMARY KEY, channel_id TEXT, content TEXT, time TEXT)",
                "INSERT INTO message VALUES ('im-deadlock','ch-1','历史备份注入wal','2026-10-19')"])
            inj_dst = Path(dR2['backupDir']) / 'im-service__im-service'
            inj_dst.mkdir(parents=True, exist_ok=True)
            for suf in ('', '-wal', '-shm'):
                src_f = Path(str(inj_db) + suf)
                if src_f.is_file():
                    shutil.copy2(src_f, inj_dst / src_f.name)
            rb2 = Path(dR2['rollbackScript'])
            ar_rb2 = subprocess.run([sys.executable, str(rb2)], capture_output=True,
                                    text=True, encoding='utf-8', errors='replace',
                                    cwd=str(rb2.parent), timeout=600,
                                    env={**os.environ, 'PYTHONUTF8': '1'})
            rb2_log = ar_rb2.stdout + ar_rb2.stderr
            check("历史备份死局已修复（回滚 exit 0）", ar_rb2.returncode == 0, rb2_log[-800:])
            if ar_rb2.returncode == 0:
                conn = sqlite3.connect(accR / 'im-service' / 'im-service.db')
                inj = conn.execute(
                    "SELECT COUNT(*) FROM message WHERE id='im-deadlock'").fetchone()[0] == 1
                conn.close()
                check("注入 wal 数据已折叠进恢复库", inj)
                check("死局场景无 wal/shm 残留",
                      not Path(str(accR / 'im-service' / 'im-service.db') + '-wal').exists()
                      and not Path(str(accR / 'im-service' / 'im-service.db') + '-shm').exists())

    # ------------------------------------------------------------------
    print("== 6e. 回滚失败自动回退到运行前状态（事务性换位 + 反向回退）")
    # tgt 在 6b 已回滚到导入前状态 → 重新导入+生效，制造"导入后状态"
    r, impT = run_cli('import_engine.py',
                      ['--import', '--package', str(pkg),
                       '--workspace-paths', ws_args, '--confirm'], tgt_env)
    check("6e 重新导入 ok", impT.get('ok') is True, r.stdout[-400:])
    if impT.get('ok'):
        dT = impT['data']
        arT = subprocess.run([sys.executable, dT['applyScript']], capture_output=True,
                             text=True, encoding='utf-8', errors='replace',
                             cwd=str(Path(dT['launcher']).parent), timeout=600,
                             env={**os.environ, 'PYTHONUTF8': '1'})
        check("6e 生效脚本 exit 0", arT.returncode == 0, (arT.stdout + arT.stderr)[-500:])
        conn = sqlite3.connect(tgt_info['db'])
        pre_rb_title = conn.execute(
            "SELECT title FROM session WHERE id='ses-ws-default-1'").fetchone()[0]
        conn.close()
        check("6e 回滚前为导入后状态", pre_rb_title == '默认空间任务1', pre_rb_title)

        # 锁定备份里的 memory 文件制造恢复失败（Windows: msvcrt 字节锁）
        lock_path = Path(dT['backupDir']) / 'memory__memory' / 'MEMORY.md'
        check("6e 锁目标文件存在于备份", lock_path.is_file(), str(lock_path))
        lock_fd, lock_ok = None, False
        if lock_path.is_file():
            if os.name == 'nt':
                import msvcrt
                lock_fd = os.open(str(lock_path), os.O_RDONLY)
                msvcrt.locking(lock_fd, msvcrt.LK_NBLCK, 1)
                lock_ok = True
            else:
                os.chmod(lock_path, 0o000)
                lock_ok = os.geteuid() != 0
        check("6e 已制造文件锁（失败注入就绪）", lock_ok)
        try:
            rbT = Path(dT['rollbackScript'])
            ar_rbT = subprocess.run([sys.executable, str(rbT)], capture_output=True,
                                    text=True, encoding='utf-8', errors='replace',
                                    cwd=str(rbT.parent), timeout=600,
                                    env={**os.environ, 'PYTHONUTF8': '1'})
            rbT_log = ar_rbT.stdout + ar_rbT.stderr
            check("6e 失败回滚 exit 1（未完成）", ar_rbT.returncode == 1, rbT_log[-600:])
            repT = json.loads((Path(dT['backupDir']) / 'rollback-report.json').read_text(encoding='utf-8'))
            check("6e 报告 result=auto_reverted", repT.get('result') == 'auto_reverted', repT.get('result'))
            stateT = json.loads((Path(dT['stateFile']).parent / 'rollback-state.json').read_text(encoding='utf-8'))
            check("6e 断点回到 pending（可重跑）", stateT.get('phase') == 'pending', stateT.get('phase'))
            # 目标应回到运行回滚脚本前 = 导入后状态
            conn = sqlite3.connect(tgt_info['db'])
            t_after = conn.execute(
                "SELECT title FROM session WHERE id='ses-ws-default-1'").fetchone()[0]
            conn.close()
            check("6e DB 换回导入后内容（换位回退成功）", t_after == '默认空间任务1', t_after)
            check("6e workspace 保持导入后内容",
                  (tgt_ws / 'SOURCE-MARKER.md').is_file()
                  and not (tgt_ws / 'TARGET-MARKER.md').is_file())
            check("6e memory 保持导入后内容（MEMORY-SOURCE 仍在）",
                  (Path(tgt_info['accountDataRoot']) / 'memory' / 'MEMORY-SOURCE.md').is_file())
            # 无换位残留、无 wal/shm 残留
            residue = [str(p) for root in (tgt_info['accountDataRoot'], tgt_info['accountConfigRoot'],
                                           tgt_info['defaultWorkspace'])
                       for p in Path(root).rglob('*.rb-old*')] + \
                      [str(p) for root in (tgt_info['accountDataRoot'], tgt_info['accountConfigRoot'],
                                           tgt_info['defaultWorkspace'])
                       for p in Path(root).rglob('*.rb-incoming*')]
            check("6e 无 .rb-old/.rb-incoming 残留", not residue, residue[:3])
            check("6e 三库无 wal/shm 残留",
                  not any(Path(str(p) + s).is_file() for p in
                          (tgt_info['db'], Path(tgt_info['accountDataRoot']) / 'scheduler' / 'scheduler.db',
                           Path(tgt_info['accountDataRoot']) / 'im-service' / 'im-service.db')
                          for s in ('-wal', '-shm')))
        finally:
            if lock_fd is not None:
                import msvcrt
                msvcrt.locking(lock_fd, msvcrt.LK_UNLCK, 1)
                os.close(lock_fd)
            elif not os.name == 'nt':
                try:
                    os.chmod(lock_path, 0o644)
                except OSError:
                    pass
        # 解锁后重跑 → 回滚成功，真正回到导入前
        if impT.get('ok'):
            rbT2 = Path(dT['rollbackScript'])
            ar_rbT2 = subprocess.run([sys.executable, str(rbT2)], capture_output=True,
                                     text=True, encoding='utf-8', errors='replace',
                                     cwd=str(rbT2.parent), timeout=600,
                                     env={**os.environ, 'PYTHONUTF8': '1'})
            check("6e 解锁后重跑回滚 exit 0", ar_rbT2.returncode == 0,
                  (ar_rbT2.stdout + ar_rbT2.stderr)[-600:])
            if ar_rbT2.returncode == 0:
                conn = sqlite3.connect(tgt_info['db'])
                t_final = conn.execute(
                    "SELECT title FROM session WHERE id='ses-ws-default-1'").fetchone()[0]
                conn.close()
                check("6e 重跑后回到导入前（TARGET-CHANGED）", t_final == 'TARGET-CHANGED', t_final)
                check("6e 重跑后 memory 回到导入前（MEMORY-SOURCE 消失）",
                      not (Path(tgt_info['accountDataRoot']) / 'memory' / 'MEMORY-SOURCE.md').is_file())
                repT2 = json.loads((Path(dT['backupDir']) / 'rollback-report.json').read_text(encoding='utf-8'))
                check("6e 重跑报告 result=success", repT2.get('result') == 'success', repT2.get('result'))
                stateT2 = json.loads((Path(dT['stateFile']).parent / 'rollback-state.json').read_text(encoding='utf-8'))
                check("6e 重跑后断点 done", stateT2.get('phase') == 'done', stateT2.get('phase'))
                residue2 = [str(p) for root in (tgt_info['accountDataRoot'], tgt_info['accountConfigRoot'],
                                                tgt_info['defaultWorkspace'])
                            for p in Path(root).rglob('*.rb-old*')]
                check("6e 成功后无 .rb-old 残留（收尾清理生效）", not residue2, residue2[:3])

    # ------------------------------------------------------------------
    print("== 7. 失败自动回滚（第二环境：中段失败）")
    tgt2_info = fake_env.build_fake_env(tmp / 'envTgt2')
    for lk in Path(tgt2_info['defaultWorkspace']).glob('~$*'):
        lk.unlink()
    tgt2_env = {'TELEAGENT_DATA_DIR': tgt2_info['dataRoot'],
                'TELEAGENT_CONFIG_DIR': tgt2_info['configRoot'],
                'TELEAGENT_APP_DIR': tgt2_info['appDir'],
                'MIGRATION_TEST_MODE': '1',
                'MIGRATION_TEST_PROCESS_NAMES': 'NoSuchProcessXYZ'}
    tgt2_ws = Path(tgt2_info['defaultWorkspace'])
    tgt2_ext = str(tmp / 'envTgt2-target' / '外部项目A')
    ws_args2 = f'{default_id}={tgt2_ws},{ext_id}={tgt2_ext}'
    r, imp2 = run_cli('import_engine.py',
                      ['--import', '--package', str(pkg),
                       '--workspace-paths', ws_args2, '--confirm'], tgt2_env)
    check("第二次导入 ok", imp2.get('ok') is True, r.stdout[-400:])
    if imp2.get('ok'):
        d2 = imp2['data']
        params2 = json.loads((Path(d2['launcher']).parent / 'apply-params.json').read_text(encoding='utf-8'))
# 回归防误删：对每个"目标原本存在、已被备份"的可替换项（非 cleanup/merge），
        # 其 moves id 必须命中备份计划；否则自动回滚会把它误判为\"新增\"直接删除目标
        # （数据丢失，见 P0 修复）。目标原本不存在（新增项）不要求命中备份计划。
        plan_ids2 = {it['id'] for it in params2.get('backupPlan', [])}
        plan_srcs2 = {os.path.normcase(os.path.abspath(it['source']))
                      for it in params2.get('backupPlan', [])}
        unmapped = [m['id'] for m in params2.get('moves', [])
                    if m.get('kind') not in ('cleanup',) and not m.get('merge')
                    and os.path.normcase(os.path.abspath(m['to'])) in plan_srcs2
                    and m['id'] not in plan_ids2]
        check("已备份目标项的回滚 id 命中备份计划（无误删风险）", not unmapped, unmapped)
        # 反向预检：备份计划缺失某个"既有替换目标"（回滚会把它当新增删除）→ 预检应提前发现
        pfile2 = Path(d2['launcher']).parent / 'apply-params.json'
        pf_raw = json.loads(pfile2.read_text(encoding='utf-8'))
        plan_path = {os.path.normcase(os.path.abspath(it['source'])): it
                     for it in pf_raw.get('backupPlan', [])}
        cov_victim = None
        for m in pf_raw.get('moves', []):
            if m.get('kind') in ('cleanup',) or m.get('merge'):
                continue
            src_key = os.path.normcase(os.path.abspath(m['to']))
            if src_key in plan_path and Path(m['to']).exists():
                cov_victim = (m, src_key)
                break
        if cov_victim:
            m, src_key = cov_victim
            removed = plan_path[src_key]
            pf_raw['backupPlan'] = [it for it in pf_raw.get('backupPlan', [])
                                    if it is not removed]
            pfile2.write_text(json.dumps(pf_raw, ensure_ascii=False, indent=2), encoding='utf-8')
            ar_pf3 = subprocess.run([sys.executable, d2['applyScript'], '--preflight'],
                                    capture_output=True, text=True, encoding='utf-8',
                                    errors='replace', cwd=str(Path(d2['launcher']).parent),
                                    timeout=300, env={**os.environ, 'PYTHONUTF8': '1'})
            try:
                pf3 = json.loads(ar_pf3.stdout)
            except Exception:
                pf3 = {}
            check("preflight 能发现回滚覆盖缺失（rollbackCoverage 失败）",
                  ar_pf3.returncode == 1 and pf3.get('ok') is False
                  and any(c.get('name') == 'rollbackCoverage' and not c.get('ok')
                          for c in pf3.get('checks', [])),
                  (ar_pf3.stdout + ar_pf3.stderr)[-400:])
            # 恢复参数文件，避免影响后续"中段失败→自动回滚"测试
            pfile2.write_text(json.dumps(params2, ensure_ascii=False, indent=2), encoding='utf-8')
        tgt2_db_before = Path(tgt2_info['db']).read_bytes()
        # 制造中段失败：删除暂存区 memory（替换会失败）
        shutil.rmtree(Path(params2['stagingDir']) / 'data' / 'memory', ignore_errors=True)
        # 反向预检：交付脚本应能在正式执行前发现替换源缺失（exit 1 + 检查项失败）
        ar_pf2 = subprocess.run([sys.executable, d2['applyScript'], '--preflight'],
                                capture_output=True, text=True, encoding='utf-8',
                                errors='replace', cwd=str(Path(d2['launcher']).parent),
                                timeout=300, env={**os.environ, 'PYTHONUTF8': '1'})
        try:
            pf2 = json.loads(ar_pf2.stdout)
        except Exception:
            pf2 = {}
        check("preflight 能提前发现替换源缺失",
              ar_pf2.returncode == 1 and pf2.get('ok') is False
              and any(c.get('name') == 'movesSources' and not c.get('ok')
                      for c in pf2.get('checks', [])),
              (ar_pf2.stdout + ar_pf2.stderr)[-400:])
        ar2 = subprocess.run([sys.executable, d2['applyScript']], capture_output=True,
                             text=True, encoding='utf-8', errors='replace',
                             cwd=str(Path(d2['launcher']).parent), timeout=600,
                             env={**os.environ, 'PYTHONUTF8': '1'})
        check("失败脚本 exit 1", ar2.returncode == 1, (ar2.stdout + ar2.stderr)[-500:])
        state2 = json.loads(Path(d2['stateFile']).read_text(encoding='utf-8'))
        check("state phase=rolled_back", state2.get('phase') == 'rolled_back', state2.get('phase'))
        check("目标DB回滚为原内容", Path(tgt2_info['db']).read_bytes() == tgt2_db_before)
        # 旧文件恢复断言（cfg:/ws:/ui: 前缀统一后应恢复而非误删）
        check("默认工作空间旧文件恢复（工作笔记.md）",
              (tgt2_ws / '工作笔记.md').is_file())
        check("目标 config 技能目录恢复（skills/test-skill）",
              (Path(tgt2_info['accountConfigRoot']) / 'skills' / 'test-skill' / 'SKILL.md').is_file())
        check("目标主配置恢复（TeleAgent.jsonc）",
              (Path(tgt2_info['accountConfigRoot']) / 'TeleAgent.jsonc').is_file())
        check("目标空间未残留新文件", not (tgt2_ws / 'SOURCE-MARKER.md').is_file())
        rep2 = Path(d2['backupDir']) / 'import-report.json'
        check("回滚报告落盘", rep2.is_file() and
              json.loads(rep2.read_text(encoding='utf-8')).get('result') == 'rolled_back')

    # ------------------------------------------------------------------
    print("== 8. 加密凭据包导入端到端（stdin 密码 → 目标恢复真实 Key）")
    r, ex4 = run_cli('export_engine.py',
                     ['--export', '--domains', 'core,memory',
                      '--workspaces', default_id,
                      '--credential-mode', 'encrypted', '--password-stdin',
                      '--output-dir', str(tmp / 'out-enc')], src_env, stdin='enc-pw-456\n')
    check("加密包导出 ok", ex4.get('ok') is True, r.stdout[-400:])
    if ex4.get('ok'):
        pkg4 = Path(ex4['data']['packagePath'])
        tgt3_info = fake_env.build_fake_env(tmp / 'envTgt3')
        for lk in Path(tgt3_info['defaultWorkspace']).glob('~$*'):
            lk.unlink()
        tgt3_env = {'TELEAGENT_DATA_DIR': tgt3_info['dataRoot'],
                    'TELEAGENT_CONFIG_DIR': tgt3_info['configRoot'],
                    'TELEAGENT_APP_DIR': tgt3_info['appDir'],
                    'MIGRATION_TEST_MODE': '1',
                    'MIGRATION_TEST_PROCESS_NAMES': 'NoSuchProcessXYZ'}
        ws_args3 = f'{default_id}={tgt3_info["defaultWorkspace"]}'
        # 错误密码 → recoverable 拒绝
        r, imp_bad = run_cli('import_engine.py',
                             ['--import', '--package', str(pkg4),
                              '--workspace-paths', ws_args3,
                              '--password-stdin', '--confirm'], tgt3_env, stdin='wrong-pw\n')
        check("错误密码被拒（可重试）",
              imp_bad.get('ok') is False and imp_bad['errors'][0]['code'] == 'DECRYPT_FAILED',
              json.dumps(imp_bad.get('errors', []), ensure_ascii=False)[:200])
        # --verify-password 快检（2026-10-26 问题1方案A）：不解压整包、零写入，
        # 正式导入前的秒级密码验证 —— 错密码当场拦截，不再白付整轮解压
        r, vf_bad = run_cli('import_engine.py',
                            ['--verify-password', '--package', str(pkg4),
                             '--password-stdin'], tgt3_env, stdin='wrong-pw\n')
        check("快检：错误密码拦为 DECRYPT_FAILED 且 exit 1",
              r.returncode == 1 and vf_bad.get('ok') is False
              and vf_bad['errors'][0]['code'] == 'DECRYPT_FAILED',
              (r.stdout + r.stderr)[-300:])
        r, vf_ok = run_cli('import_engine.py',
                           ['--verify-password', '--package', str(pkg4),
                            '--password-stdin'], tgt3_env, stdin='enc-pw-456\n')
        check("快检：正确密码通过且标记 verified",
              r.returncode == 0 and vf_ok.get('ok') is True
              and vf_ok.get('data', {}).get('passwordCheck') == 'verified',
              (r.stdout + r.stderr)[-300:])
        # 未带 --password-stdin：要求密码而非裸挂
        r, vf_nopw = run_cli('import_engine.py',
                             ['--verify-password', '--package', str(pkg4)], tgt3_env)
        check("快检：未传密码报 PASSWORD_REQUIRED（recoverable）",
              vf_nopw.get('ok') is False
              and vf_nopw['errors'][0]['code'] == 'PASSWORD_REQUIRED'
              and vf_nopw['errors'][0]['level'] == 'recoverable',
              (r.stdout + r.stderr)[-300:])
        # 快检零写入承诺：目标数据根目录无 migration-work（正式导入才会创建）
        check("快检零目标写入（无 migration-work）",
              not (Path(tgt3_info['dataRoot']) / 'migration-work').exists(),
              "意外出现 migration-work")
        # 脱敏包：无需密码，不视为失败
        r, vf_plain = run_cli('import_engine.py',
                              ['--verify-password', '--package', str(pkg)], tgt3_env)
        check("快检：脱敏包提示无需密码（NO_PASSWORD_NEEDED）",
              r.returncode == 0 and vf_plain.get('ok') is True
              and any(w.get('code') == 'NO_PASSWORD_NEEDED'
                      for w in vf_plain.get('warnings', [])),
              (r.stdout + r.stderr)[-300:])
        # 损坏包：快检报 PKG_INVALID（无 testzip 下仍能从成员读取失败识别）
        bad_pkg = tmp / 'corrupt-pkg.zip'
        bad_pkg.write_bytes(b'PK\x03\x04' + b'\x00' * 64)
        r, vf_corrupt = run_cli('import_engine.py',
                                ['--verify-password', '--package', str(bad_pkg),
                                 '--password-stdin'], tgt3_env, stdin='x\n')
        check("快检：损坏包报 PKG_INVALID",
              vf_corrupt.get('ok') is False
              and vf_corrupt['errors'][0]['code'] == 'PKG_INVALID',
              (r.stdout + r.stderr)[-300:])
        # 正确密码 → 恢复
        r, imp4 = run_cli('import_engine.py',
                          ['--import', '--package', str(pkg4),
                           '--workspace-paths', ws_args3,
                           '--password-stdin', '--confirm'], tgt3_env, stdin='enc-pw-456\n')
        check("加密导入第一段 ok", imp4.get('ok') is True, r.stdout[-400:])
        if imp4.get('ok'):
            ar4 = subprocess.run([sys.executable, imp4['data']['applyScript']],
                                 capture_output=True, text=True, encoding='utf-8',
                                 errors='replace', cwd=str(Path(imp4['data']['launcher']).parent),
                                 timeout=600, env={**os.environ, 'PYTHONUTF8': '1'})
            check("加密生效脚本 exit 0", ar4.returncode == 0, (ar4.stdout + ar4.stderr)[-500:])
            auth3 = json.loads((Path(tgt3_info['accountDataRoot']) / 'auth.json').read_text(encoding='utf-8'))
            check("目标恢复真实凭据（加密模式）",
                  auth3.get('providers', {}).get('deepseek', {}).get('apiKey') == 'FAKE-PROVIDER-KEY-1',
                  json.dumps(auth3, ensure_ascii=False)[:150])
            # 加密包 + 用户选择【跳过凭据恢复】（--skip-credentials）：包内脱敏占位 auth.json
            # 必须识别为伪凭据并跳过落位，不能盖到目标（服务端读非法值打不开）
            tgt4_info = fake_env.build_fake_env(tmp / 'envTgt4')
            for lk in Path(tgt4_info['defaultWorkspace']).glob('~$*'):
                lk.unlink()
            tgt4_env = {'TELEAGENT_DATA_DIR': tgt4_info['dataRoot'],
                        'TELEAGENT_CONFIG_DIR': tgt4_info['configRoot'],
                        'TELEAGENT_APP_DIR': tgt4_info['appDir'],
                        'MIGRATION_TEST_MODE': '1',
                        'MIGRATION_TEST_PROCESS_NAMES': 'NoSuchProcessXYZ'}
            ws_args4 = f'{default_id}={tgt4_info["defaultWorkspace"]}'
            r, imp_skip = run_cli('import_engine.py',
                                  ['--import', '--package', str(pkg4),
                                   '--workspace-paths', ws_args4,
                                   '--skip-credentials', '--confirm'], tgt4_env)
            check("skip-credentials 导入第一段 ok", imp_skip.get('ok') is True, r.stdout[-400:])
            if imp_skip.get('ok'):
                auth4 = json.loads((Path(tgt4_info['accountDataRoot']) / 'auth.json').read_text(encoding='utf-8'))
                check("skip-credentials 不落脱敏伪凭据（目标凭据保留）",
                      '__MIGRATION_REDACTED__' not in json.dumps(auth4)
                      and auth4.get('_migrationCredentialMode') != 'redacted',
                      json.dumps(auth4, ensure_ascii=False)[:150])
                check("导入输出标记 credentialSkipped", 'credentialSkipped' in imp_skip.get('data', {}))

    # ------------------------------------------------------------------
    print("== 8b. 旧缺陷包防御：manifest 标 encrypted 但包内无 secrets.enc")
    # 历史（2026-10-22 用户反馈）：导出端 creds 为空仍标 encrypted，导入端静默
    # 跳过密码校验——输错密码也"通过"。导出端已改标 redacted（见 test_export）；
    # 本段验证导入端防御纵深：对存量旧包如实告知，不再假装凭据在包里。
    if ex4.get('ok'):
        import hashlib as _hl
        pkg5 = tmp / 'legacy-no-secret.zip'
        with zipfile.ZipFile(pkg4) as zin:
            entries = {n: zin.read(n) for n in zin.namelist() if n != 'secrets.enc'}
        entries['manifest.json'] = json.dumps(
            json.loads(entries['manifest.json']), ensure_ascii=False).encode('utf-8')
        cs5 = {k: v for k, v in json.loads(entries['checksums.json']).items()
               if k != 'secrets.enc'}
        cs5.pop('checksums.json', None)  # 导入端不校验 checksums 自身条目
        cs5['manifest.json'] = {
            "sha256": _hl.sha256(entries['manifest.json']).hexdigest(),
            "size": len(entries['manifest.json'])}
        entries['checksums.json'] = json.dumps(cs5, ensure_ascii=False, indent=2).encode('utf-8')
        with zipfile.ZipFile(pkg5, 'w', zipfile.ZIP_DEFLATED) as zout:
            for n, b in entries.items():
                zout.writestr(n, b)
        tgt5_info = fake_env.build_fake_env(tmp / 'envTgt5')
        for lk in Path(tgt5_info['defaultWorkspace']).glob('~$*'):
            lk.unlink()
        tgt5_env = {'TELEAGENT_DATA_DIR': tgt5_info['dataRoot'],
                    'TELEAGENT_CONFIG_DIR': tgt5_info['configRoot'],
                    'TELEAGENT_APP_DIR': tgt5_info['appDir'],
                    'MIGRATION_TEST_MODE': '1',
                    'MIGRATION_TEST_PROCESS_NAMES': 'NoSuchProcessXYZ'}
        ws_args5 = f'{default_id}={tgt5_info["defaultWorkspace"]}'
        r, ps5 = run_cli('import_engine.py', ['--parse', str(pkg5)], tgt5_env)
        check("parse 告知无需密码（ENCRYPTED_PKG_NO_SECRET）",
              any(w.get('code') == 'ENCRYPTED_PKG_NO_SECRET'
                  for w in ps5.get('warnings', [])),
              json.dumps(ps5.get('warnings', []), ensure_ascii=False)[:200])
        r, imp5 = run_cli('import_engine.py',
                          ['--import', '--package', str(pkg5),
                           '--workspace-paths', ws_args5,
                           '--password-stdin', '--confirm'], tgt5_env,
                          timeout=300, stdin='whatever-wrong-pw\n')
        check("旧缺陷包导入 ok（数据迁移本身正常）", imp5.get('ok') is True,
              (r.stdout or '')[-400:])
        check("credentialStatus 如实（encrypted-no-secret 开头）",
              (imp5.get('data', {}) or {})
              .get('credentialStatus', '').startswith('encrypted-no-secret'),
              (imp5.get('data', {}) or {}).get('credentialStatus', ''))
        check("导入警告 ENCRYPTED_PKG_NO_SECRET",
              any(w.get('code') == 'ENCRYPTED_PKG_NO_SECRET'
                  for w in imp5.get('warnings', [])),
              json.dumps(imp5.get('warnings', []), ensure_ascii=False)[:200])

    # ------------------------------------------------------------------
    print("== 9. occupied 确认通路（外部空间目标非空）")
    occupied_dir = tmp / '已占用目录'
    occupied_dir.mkdir(exist_ok=True)
    (occupied_dir / '原有文件.txt').write_text('old', encoding='utf-8')
    ws_args_occ = f'{default_id}={tgt_info["defaultWorkspace"]},{ext_id}={occupied_dir}'
    r, pc_occ = run_cli('import_engine.py',
                        [str(pkg), '--precheck', '--workspace-paths', ws_args_occ], tgt_env)
    check("precheck occupied 列表化（不再当错误卡死）",
          pc_occ.get('ok') is True and len(pc_occ['data'].get('occupiedWorkspaces', [])) == 1,
          json.dumps(pc_occ.get('data', {}).get('occupiedWorkspaces', []), ensure_ascii=False)[:200])
    r, fc_occ = run_cli('import_wizard.py',
                        ['--final-confirm', '--package', str(pkg),
                         '--workspace-paths', ws_args_occ], tgt_env)
    check("final-confirm 可生成（死锁已修）", fc_occ.get('ok') is True,
          json.dumps(fc_occ.get('errors', []), ensure_ascii=False)[:200])
    r, fc_occ2 = run_cli('import_wizard.py',
                         ['--final-confirm', '--package', str(pkg),
                          '--workspace-paths', ws_args_occ, '--accept-occupied'], tgt_env)
    check("accept 后确认页显示整体替换", fc_occ2.get('ok') is True
          and fc_occ2['data'].get('occupiedConfirmed') is True)
    r, imp_occ = run_cli('import_engine.py',
                         ['--import', '--package', str(pkg),
                          '--workspace-paths', ws_args_occ, '--confirm'], tgt_env)
    check("导入未确认 occupied 被阻断",
          imp_occ.get('ok') is False and imp_occ['errors'][0]['code'] == 'OCCUPIED_NOT_CONFIRMED',
          json.dumps(imp_occ.get('errors', []), ensure_ascii=False)[:200])

    # ------------------------------------------------------------------
    print("== 10. 手动手动撤销回滚（--rollback）")
    # 用已完成导入的 tgt（第5步）数据：记录导入后状态 → 执行 --rollback → 应恢复导入前
    # 导入前已在 tgt_info 里改过标题（TARGET-CHANGED），导入后被替换成源标题（默认空间任务1）
    # 这里在备份目录执行 --rollback（用 d 里的 backupDir）
    ar_rb = subprocess.run([sys.executable, str(SCRIPTS / 'import_engine.py'),
                            '--rollback', d['backupDir']],
                           capture_output=True, text=True, encoding='utf-8',
                           errors='replace', timeout=120,
                           env={**os.environ, **tgt_env, 'PYTHONUTF8': '1'})
    rb = json.loads(ar_rb.stdout) if ar_rb.stdout.strip() else {}
    # 注：本机正在运行真实 TeleAgent，回滚会被"应用在运行"拦截（安全兜底）；
    # 因此断言：要么正常执行（ok），要么被运行中拦截（ROLLBACK_APP_RUNNING）——两者都是合法行为
    check("rollback 可执行（成功或按运行中安全拦截）",
          (rb.get('ok') is True)
          or any(e.get('code') == 'ROLLBACK_APP_RUNNING' for e in rb.get('errors', [])),
          (ar_rb.stdout + ar_rb.stderr)[-400:])

    # ------------------------------------------------------------------
    print("== 11. 长路径深包 MAX_PATH>260 端到端（2026-10-24 实机缺陷回归）")
    # 复刻实机两跤：①导入解压在 %TEMP% 长 staging 前缀下失败，②apply 换位
    # .mig-incoming-<长ts> 后缀把 241 字符深目录顶到 270。修复=wp() 长路径 +
    # .mi-/.mo- 短后缀 + 旧版 .mig-* 残留兼容清理 + PATH_DEPTH_INFO 审计。
    # 深树构造自校准：逐层加目录直至最深文件路径 >262（envSrc/envTgt6 前缀
    # 等长，目标最深落位必然同 >260），确保真实测到边界而非碰巧。
    from common import wp as _wp

    def _mk_deep_tree(cfg_root, expert):
        base = cfg_root / 'experts' / 'experts' / expert
        d = base
        while len(str(d / 'level-xxxxxxxx' / 'f.bin')) <= 300:
            d = d / 'level-xxxxxxxx'
        Path(_wp(d)).mkdir(parents=True, exist_ok=True)
        Path(_wp(d / 'f.bin')).write_bytes(b'DEEP-DATA')
        return d / 'f.bin'

    src_exp_root = Path(src_info['accountConfigRoot']) / 'experts' / 'experts'
    src_deep_file = _mk_deep_tree(Path(src_info['accountConfigRoot']), 'deep-expert')
    # 深工作空间文件（dir_verify 深树计数回归：修复前裸 rglob 少算 1 个 →
    # 导入成功却报"目录内容异常"被强制回滚；本文件就是那次误判的最小复现）
    wsd = Path(src_info['defaultWorkspace'])
    wd = wsd
    while len(str(wd / 'level-xxxxxxxx' / 'w.bin')) <= 300:
        wd = wd / 'level-xxxxxxxx'
    Path(_wp(wd)).mkdir(parents=True, exist_ok=True)
    Path(_wp(wd / 'w.bin')).write_bytes(b'WS-DEEP')
    tgt6_info = fake_env.build_fake_env(tmp / 'envTgt6')
    for lk in Path(tgt6_info['defaultWorkspace']).glob('~$*'):
        lk.unlink()
    tgt6_env = {'TELEAGENT_DATA_DIR': tgt6_info['dataRoot'],
                'TELEAGENT_CONFIG_DIR': tgt6_info['configRoot'],
                'TELEAGENT_APP_DIR': tgt6_info['appDir'],
                'MIGRATION_TEST_MODE': '1',
                'MIGRATION_TEST_PROCESS_NAMES': 'NoSuchProcessXYZ'}
    tgt6_deep_file = Path(tgt6_info['accountConfigRoot']) / 'experts' / 'experts' / \
        src_deep_file.relative_to(src_exp_root)
    check("11 前置：目标深文件路径 >260（自校准）",
          len(str(tgt6_deep_file)) > 260, f"{len(str(tgt6_deep_file))} 字符")

    r, ex_dp = run_cli('export_engine.py',
                       ['--export', '--domains', 'experts',
                        '--workspaces', default_id,
                        '--credential-mode', 'redacted',
                        '--output-dir', str(tmp / 'out-deep')], src_env)
    check("11 深树导出 ok（导出侧长路径）", ex_dp.get('ok') is True, r.stdout[-400:])
    if ex_dp.get('ok'):
        pkg_dp = Path(ex_dp['data']['packagePath'])
        with zipfile.ZipFile(pkg_dp) as zf:
            names = zf.namelist()
        check("11 深成员入包", any('deep-expert' in n for n in names), f"{len(names)} 项")
        ws_args6 = f'{default_id}={tgt6_info["defaultWorkspace"]}'
        # 预置旧版脚本失败遗留 .mig-old-<ts> 残留（内含深子文件，裸 rmtree 清不掉）
        legacy = Path(tgt6_info['accountConfigRoot']) / 'experts.mig-old-20261024-153154'
        Path(_wp(legacy / 'keep.txt')).parent.mkdir(parents=True, exist_ok=True)
        Path(_wp(legacy / 'keep.txt')).write_bytes(b'legacy-old')
        # 导入第一段：默认 %TEMP% 长 staging 前缀（实机第一跤场景）
        r, imp_dp = run_cli('import_engine.py',
                            ['--import', '--package', str(pkg_dp),
                             '--workspace-paths', ws_args6, '--confirm'], tgt6_env)
        check("11 深包导入第一段 ok（解压长路径）", imp_dp.get('ok') is True,
              (r.stdout + r.stderr)[-500:])
        check("11 深落位审计 PATH_DEPTH_INFO",
              any(w.get('code') == 'PATH_DEPTH_INFO' for w in imp_dp.get('warnings', [])),
              json.dumps(imp_dp.get('warnings', []), ensure_ascii=False)[:250])
        if imp_dp.get('ok'):
            d6 = imp_dp['data']
            apply_src = Path(d6['applyScript']).read_text(encoding='utf-8')
            check("11 apply 短后缀已生效（.mi- 且无旧换位长后缀）",
                  "MI_IN = '.mi-'" in apply_src and '.mig-incoming-{ts}' not in apply_src, "")
            # 正式执行前先跑只读预检（生产流程 5.5 步；能抓住预检阶段的裸判断误报）
            pf6 = subprocess.run([sys.executable, d6['applyScript'], '--preflight'],
                                 capture_output=True, text=True, encoding='utf-8',
                                 errors='replace', timeout=300,
                                 env={**os.environ, 'PYTHONUTF8': '1'})
            try:
                pf6_data = json.loads(pf6.stdout)
            except Exception:
                pf6_data = {}
            check("11 深包 apply preflight 通过（movesSources/磁盘/回滚覆盖无深路径误报）",
                  pf6.returncode == 0 and pf6_data.get('ok') is True
                  and any(c.get('name') == 'movesSources' and c.get('ok')
                          for c in pf6_data.get('checks', [])),
                  (pf6.stdout + pf6.stderr)[-400:])
            ar6 = subprocess.run([sys.executable, d6['applyScript']],
                                 capture_output=True, text=True, encoding='utf-8',
                                 errors='replace', cwd=str(Path(d6['launcher']).parent),
                                 timeout=600, env={**os.environ, 'PYTHONUTF8': '1'})
            check("11 深树 apply exit 0（换位长路径+短后缀）", ar6.returncode == 0,
                  (ar6.stdout + ar6.stderr)[-500:])
            if ar6.returncode == 0:
                cfg6 = Path(tgt6_info['accountConfigRoot'])
                check("11 目标深文件已落位（>260，wp 访问且内容一致）",
                      Path(_wp(tgt6_deep_file)).is_file()
                      and Path(_wp(tgt6_deep_file)).read_bytes() == b'DEEP-DATA')
                check("11 深工作空间文件已落位且通过 dir_verify 计数（未误判回滚）",
                      Path(_wp(Path(tgt6_info['defaultWorkspace']) / wd.relative_to(wsd) / 'w.bin')).is_file()
                      and Path(_wp(Path(tgt6_info['defaultWorkspace']) / wd.relative_to(wsd) / 'w.bin')).read_bytes() == b'WS-DEEP')
                residue = [p.name for p in Path(_wp(cfg6)).glob('experts.*')]
                check("11 无换位残留（experts.mi-*/.mo-*/.mig-*）", not residue, str(residue))
                check("11 旧版 .mig-old-* 残留被兼容清理", not Path(_wp(legacy)).exists())
                rr6 = subprocess.run([sys.executable, d6['rollbackScript']],
                                     capture_output=True, text=True, encoding='utf-8',
                                     errors='replace', cwd=str(Path(d6['launcher']).parent),
                                     timeout=600, env={**os.environ, 'PYTHONUTF8': '1'})
                check("11 深树回滚 exit 0（remove 深树 wp 搬运）", rr6.returncode == 0,
                      (rr6.stdout + rr6.stderr)[-500:])
                check("11 回滚后深文件清除（目标恢复导入前）",
                      not Path(_wp(tgt6_deep_file)).exists())

    _report_fail()
    return 1 if FAIL else 0


def _report_fail():
    print(f"\n== 结果: {len(PASS)} PASS / {len(FAIL)} FAIL")
    for f in FAIL:
        print("  ✗", f)


if __name__ == '__main__':
    sys.exit(main())
