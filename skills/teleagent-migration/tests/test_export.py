# -*- coding: utf-8 -*-
"""
test_export.py —— M2 导出链路端到端测试（假数据隔离）
运行：python test_export.py
覆盖：precheck → scan → 确认页 → 导出（多域+多工作空间+裁剪+脱敏+blob）→ 包结构断言
"""
import sys
import os
import json
import sqlite3
import tempfile
import subprocess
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
                       errors='replace', env=env, timeout=timeout,
                       input=stdin)
    out = {}
    try:
        out = json.loads(r.stdout)
    except Exception:
        pass
    return r, out


def main():
    tmp = Path(tempfile.mkdtemp(prefix='mig-test-export-'))
    env_info = fake_env.build_fake_env(tmp / 'envA')
    env_extra = {'TELEAGENT_DATA_DIR': env_info['dataRoot'],
                 'TELEAGENT_CONFIG_DIR': env_info['configRoot'],
                 'TELEAGENT_APP_DIR': env_info['appDir']}
    out_dir = tmp / 'out'
    print(f"== 假环境: {env_info['root']}")

    # ------------------------------------------------------------------
    print("== precheck / scan")
    r, pc = run_cli('export_engine.py', ['--precheck'], env_extra)
    check("precheck ok", pc.get('ok') is True, r.stdout[-300:])
    r, sc = run_cli('export_engine.py', ['--scan'], env_extra)
    check("scan ok", sc.get('ok') is True, r.stdout[-500:])
    wss = sc['data']['workspaces']
    default_id = next(w['stableId'] for w in wss if w['type'] == 'default')
    ext_id = next(w['stableId'] for w in wss if w['name'] == '外部项目A')
    check("存在 pending 待确认会话", len(sc['data']['pendingSessions']) == 1,
          sc['data']['pendingSessions'])
    check("未知项被列出", any(u['name'] == 'unknown-feature-data'
                              for u in sc['data']['unknownItems']))
    sched0 = sc['data']['domains']['scheduler']
    check("scheduler jobCount 存在（fake_env 默认 1 条 job）", sched0.get('jobCount') == 1, sched0)
    check("scheduler note 写明任务数", '含 1 个定时任务' in sched0.get('note', ''), sched0.get('note'))
    check("scan 顶层 hasCredentials=true（fake_env 有 auth.json）",
          sc['data'].get('hasCredentials') is True, sc['data'].get('hasCredentials'))

    # ------------------------------------------------------------------
    print("== 确认页")
    domains_arg = 'core,config-resources,experts,memory,scheduler,im-service'
    r, cp = run_cli('export_wizard.py',
                    ['--confirm-page', '--domains', domains_arg,
                     '--workspaces', f'{default_id},{ext_id}',
                     '--credential-mode', 'redacted'], env_extra)
    check("确认页 ok", cp.get('ok') is True, r.stdout[-400:])
    page = cp.get('data', {})
    check("确认页含 9 项", all(k in page for k in
          ('1_sourceAccount', '2_selectedDomains', '3_allWorkspaces',
           '4_selectedWorkspaces', '5_sameAccountOnly', '6_replaceNotMerge',
           '7_workspaceAtomic', '8_credentialMode', '9_dualDeviceJobs')))
    check("双设备提醒在场", '重复执行' in page.get('9_dualDeviceJobs', ''))
    dsel = page.get('2b_defaultSelection', {})
    check("确认页含默认选中域", dsel.get('defaultSelectedDomains') ==
          ['config-resources', 'core', 'experts', 'im-service', 'memory', 'scheduler']
          and dsel.get('defaultUnselectedDomains') == ['ui-state'], dsel)
    check("确认页含当前选择", dsel.get('currentSelection') ==
          ['config-resources', 'core', 'experts', 'im-service', 'memory', 'scheduler'], dsel)
    sched_dom = next(d for d in page.get('2_selectedDomains', [])
                     if d.get('domain') == 'scheduler')
    check("确认页 scheduler 透传 jobCount", sched_dom.get('jobCount') == 1, sched_dom)
    check("⑨ 双设备提醒含真实任务数", '1 个定时任务' in page.get('9_dualDeviceJobs', ''),
          page.get('9_dualDeviceJobs'))
    # 有凭据（fake_env 默认有 auth.json）时 encrypted 确认页正常生成
    r, cp_enc = run_cli('export_wizard.py',
                        ['--confirm-page', '--domains', domains_arg,
                         '--workspaces', f'{default_id},{ext_id}',
                         '--credential-mode', 'encrypted'], env_extra)
    check("有凭据机器 encrypted 确认页 ok", cp_enc.get('ok') is True,
          r.stdout[-300:])

    # ------------------------------------------------------------------
    print("== 导出（redacted，多域 + 默认/外部工作空间）")
    r, ex = run_cli('export_engine.py',
                    ['--export', '--domains', domains_arg,
                     '--workspaces', f'{default_id},{ext_id}',
                     '--credential-mode', 'redacted',
                     '--output-dir', str(out_dir)], env_extra)
    check("导出 ok", ex.get('ok') is True, r.stdout[-800:] + r.stderr[-400:])
    pkg = Path(ex['data']['packagePath'])
    check("包文件存在", pkg.is_file())

    # ------------------------------------------------------------------
    print("== 包结构断言")
    with zipfile.ZipFile(pkg) as zf:
        names = set(zf.namelist())

        def has(n):
            return n in names

        # manifest / checksums / 报告
        check("manifest.json", has('manifest.json'))
        check("checksums.json", has('checksums.json'))
        check("reports/export-summary.json", has('reports/export-summary.json'))
        mani = json.loads(zf.read('manifest.json'))
        check("manifest 记录 owner", mani['source']['ownerDir'] == env_info['ownerDir'])
        check("manifest 记录源机系统自带 skill 名单",
              mani['source'].get('builtinSkills') == ['builtin-demo'],
              mani['source'].get('builtinSkills'))
        check("manifest 记录 sourceHome", bool(mani['source'].get('sourceHome')))
        summ = json.loads(zf.read('reports/export-summary.json'))
        check("导出报告含 schedulerJobCount=1", summ.get('schedulerJobCount') == 1,
              summ.get('schedulerJobCount'))
        check("包内含账号 skills（分层判定在导入侧）",
              has('data/config-resources/skills/test-skill/SKILL.md')
              and has('data/config-resources/skills/builtin-demo/SKILL.md')
              and has('data/config-resources/skills/user-extra/SKILL.md'))
        check("manifest 格式版本", mani['migrationFormatVersion'] == '1.0.0')
        check("manifest 凭据模式 redacted", mani['credentialMode'] == 'redacted')
        check("manifest 工作空间 2 个", len(mani['workspaces']) == 2)
        check("manifest 未选空间数=2(子项目+未登记)",
              mani['unselectedWorkspaceCount'] == 2, mani.get('unselectedWorkspaceCount'))

        # 数据域
        check("core DB 在包内", has('data/core/teleagent.db'))
        check("storage 迁移", has('data/core/storage/session_diff/diff-1.json'))
        check("state 排除 powershell-temp",
              not any('powershell-temp' in n for n in names))
        check("config: TeleAgent.jsonc", has('data/config-resources/TeleAgent.jsonc'))
        check("config: skills 管理目录排除",
              not any('.backup/' in n or '/.cache/' in n for n in names))
        check("experts 三处", has('data/experts/experts-metadata.json')
              and has('data/experts/experts/experts/industry-research-controller/SKILL.md'.replace('experts/experts/', 'experts/'))
              )
        check("memory 迁移", has('data/memory/MEMORY.md'))
        check("scheduler 迁移", has('data/scheduler/scheduler.db'))
        check("scheduler 副本排除", not any('副本' in n for n in names))
        check("im-service 迁移", has('data/im-service/im-service.db'))
        check("ui-state 未选不迁", not any('ui-state' in n for n in names))
        check("登录 token 不迁", not any('app-auth' in n for n in names))
        check("设备缓存不迁", not any('Cache/' in n for n in names))
        check("根级 node_modules 不迁", not any('node_modules' in n for n in names))
        check("未知项默认不迁", not any('unknown-feature-data' in n for n in names))

        # redacted（默认）导出：凭据文件不进包、不落位
        # （脱敏伪凭据落到新机会被服务端解析成非法值导致应用打不开，故默认不带）
        check("redacted 包内无 auth.json（凭据不随包迁移）", not has('data/core/auth.json'))
        check("redacted 包内无 mcp-auth.json", not has('data/core/mcp-auth.json'))
        check("无 secrets.enc（redacted 模式）", not has('secrets.enc'))

        # 工作空间 key（后续断言用）
        default_key = mani['workspaces'][0]['stableId'] if mani['workspaces'][0]['name'].startswith('TeleAgent') else mani['workspaces'][1]['stableId']
        ext_key = next(w['stableId'] for w in mani['workspaces'] if w['name'] == '外部项目A')

        # blob：引用会话绑定选中工作空间 → 随工作空间单元迁移（校准表 §6 归属策略）
        check("blob 随工作空间迁移",
              has(f"data/workspaces/{default_key}/blobs/{env_info['blobGuid']}/attachment.png"))

        # 工作空间
        check("ws 文件树迁移", has(f'data/workspaces/{default_key}/files/项目方案.docx'))
        check("ws 树排除 .temp/~$ 锁",
              not any('.temp/' in n or '~$' in n for n in names if n.startswith(f'data/workspaces/{default_key}/files/')))
        check("ws 嵌套子项目文件随父空间",
              has(f'data/workspaces/{default_key}/files/子项目/子项目文档.md'))
        check("ws 任务快照", has(f'data/workspaces/{default_key}/tasks/sessions.json'))
        ts = json.loads(zf.read(f'data/workspaces/{default_key}/tasks/sessions.json'))
        # 嵌套子空间（子项目）的会话 directory 落在默认空间内，文件随父空间、任务也随父空间 → 3
        check("默认空间任务数=3（含嵌套子空间）", ts['taskCount'] == 3, ts)

        # 裁剪断言（导出选中：默认 + 外部A；未选：子项目(嵌套保留)、未登记(pending 保留)）
        with zf.open('data/core/teleagent.db') as f:
            db_bytes = f.read()
        dbp = tmp / 'check.db'
        dbp.write_bytes(db_bytes)
        conn = sqlite3.connect(dbp)
        ids = sorted(r[0] for r in conn.execute("SELECT id FROM session"))
        conn.close()
        expected = sorted(['_SYS_MEMORY_maint_1', '_SYS_MEMORY_maint_2',
                           'ses-ws-default-1', 'ses-ws-default-2', 'ses-ws-nested',
                           'ses-ws-ext-1', 'ses-ws-ext-2', 'ses-pending-1'])
        check("裁剪正确（系统+默认+嵌套保留+外部A+pending，全保留）", ids == expected,
              f"实际: {ids}")
        check("外部工作空间文件", has(f'data/workspaces/{ext_key}/files/外部文档.md'))

    # ------------------------------------------------------------------
    print("== 导出报告")
    r, rep = run_cli('export_wizard.py', ['--report', '--package', str(pkg)], env_extra)
    check("报告渲染 ok", rep.get('ok') is True, r.stdout[-300:])
    check("报告透传 schedulerJobCount", rep['data'].get('schedulerJobCount') == 1,
          rep['data'].get('schedulerJobCount'))

    # ------------------------------------------------------------------
    print("== 加密导出回环")
    r, ex2 = run_cli('export_engine.py',
                     ['--export', '--domains', 'core,memory',
                      '--workspaces', default_id,
                      '--credential-mode', 'encrypted',
                      '--password-stdin', '--output-dir', str(out_dir / 'enc')],
                     env_extra, timeout=300, stdin='test-pw-123\n')
    check("加密导出 ok", ex2.get('ok') is True, r.stdout[-600:])
    if ex2.get('ok'):
        pkg2 = Path(ex2['data']['packagePath'])
        with zipfile.ZipFile(pkg2) as zf:
            check("secrets.enc 存在", 'secrets.enc' in zf.namelist())
            enc_auth = json.loads(zf.read('data/core/auth.json'))
            check("加密模式下 auth.json 仍为脱敏版",
                  'FAKE-PROVIDER-KEY' not in json.dumps(enc_auth))
            blob2 = zf.read('secrets.enc')
            sys.path.insert(0, str(SCRIPTS))
            import credential_handler as ch
            try:
                creds = ch.decrypt_credentials(blob2, 'wrong-password')
                check("错误密码解密被拒", False)
            except ch.CredentialError:
                check("错误密码解密被拒", True)
            creds = ch.decrypt_credentials(blob2, 'test-pw-123')
            check("正确密码解密成功", creds.get('auth.json', {}).get('providers', {})
                  .get('deepseek', {}).get('apiKey') == 'FAKE-PROVIDER-KEY-1')

    # ------------------------------------------------------------------
    print("== 加密导出但源机无凭据文件（2026-10-23 加固：不再警告降级，直接阻断）")
    # 历史链：2026-10-22 修"谎标 encrypted/密码不校验"（事后纠错）；2026-10-23 修
    # "用户选加密设密码后被告知密码未使用"（27163 案）——无凭据时不提供加密选项，
    # confirm-page 与 export 对 encrypted+无凭据一律 BLOCKING 阻断。
    (Path(env_info['accountDataRoot']) / 'auth.json').unlink()  # 模拟源机无凭据文件
    r, sc_nc = run_cli('export_engine.py', ['--scan'], env_extra)
    check("无凭据机器 scan 输出 hasCredentials=false",
          sc_nc.get('data', {}).get('hasCredentials') is False,
          sc_nc.get('data', {}).get('hasCredentials'))
    r, cp_nc = run_cli('export_wizard.py',
                       ['--confirm-page', '--domains', 'core,memory',
                        '--workspaces', default_id,
                        '--credential-mode', 'encrypted'], env_extra)
    check("无凭据机器确认页 encrypted 被阻断",
          cp_nc.get('ok') is False and
          any(e.get('code') == 'NO_CREDENTIALS_TO_ENCRYPT' for e in cp_nc.get('errors', [])),
          cp_nc.get('errors'))
    r, ex_nocred = run_cli('export_engine.py',
                           ['--export', '--domains', 'core,memory',
                            '--workspaces', default_id,
                            '--credential-mode', 'encrypted', '--password-stdin',
                            '--output-dir', str(out_dir / 'nocred')],
                           env_extra, timeout=300, stdin='pw-not-used\n')
    _blocked = (ex_nocred.get('ok') is False
                and any(e.get('code') == 'NO_CREDENTIALS_TO_ENCRYPT'
                        for e in ex_nocred.get('errors', [])))
    _nocred_out = Path(out_dir / 'nocred')
    _no_zip = not list(_nocred_out.glob('*.zip')) if _nocred_out.exists() else True
    check("无凭据机器 export encrypted 被阻断（不生成包）", _blocked and _no_zip,
          ex_nocred.get('errors'))
    # 恢复假凭据文件，不污染后续用例
    fake_env._w(Path(env_info['accountDataRoot']) / 'auth.json',
                {"providers": {"deepseek": {"apiKey": "FAKE-PROVIDER-KEY-1"},
                               "baidu": {"apiKey": "FAKE-PROVIDER-KEY-2"}}})

    # ------------------------------------------------------------------
    print("== 裁剪用例（只选默认工作空间 → 外部A 的会话/文件不得进包）")
    r, ex3 = run_cli('export_engine.py',
                     ['--export', '--domains', 'core,memory',
                      '--workspaces', default_id,
                      '--credential-mode', 'redacted',
                      '--output-dir', str(out_dir / 'trim')], env_extra)
    check("裁剪导出 ok", ex3.get('ok') is True, r.stdout[-500:])
    if ex3.get('ok'):
        pkg3 = Path(ex3['data']['packagePath'])
        with zipfile.ZipFile(pkg3) as zf:
            names3 = set(zf.namelist())
            dbp3 = tmp / 'check3.db'
            dbp3.write_bytes(zf.read('data/core/teleagent.db'))
            conn = sqlite3.connect(dbp3)
            ids3 = sorted(row[0] for row in conn.execute("SELECT id FROM session").fetchall())
            conn.close()
            # 外部项目A 未选：其根会话+子会话必须被裁剪（含 directory==空间根 的反斜杠存储形态）
            check("未选空间的根会话被裁剪", 'ses-ws-ext-1' not in ids3, ids3)
            check("未选空间的第二会话被裁剪", 'ses-ws-ext-2' not in ids3, ids3)
            check("选中空间会话保留", 'ses-ws-default-1' in ids3 and 'ses-ws-nested' in ids3)
            check("系统/pending 会话保留", '_SYS_MEMORY_maint_1' in ids3 and 'ses-pending-1' in ids3)
            check("未选空间文件不进包", not any('外部项目A' in n or '外部文档' in n for n in names3))
            mani3 = json.loads(zf.read('manifest.json'))
            check("manifest 记录 schema 版本", bool(mani3.get('dbSchemaVersion')),
                  mani3.get('dbSchemaVersion'))

    # ------------------------------------------------------------------
    print("== WAL 活库导出（数据库写入中导出：包不携带 wal/shm，数据零丢失）")
    # 模拟应用运行中：core/im-service 转 WAL 模式、保持连接打开、wal 含未落盘数据。
    # 实机缺陷回归（2026-10-19）：旧代码包内出现 0 字节 wal+shm（快照后 ro 校验
    # 产生）与 2MB 真实 im-service wal（整目录 raw 拷贝带入），导入必失败回滚
    acc = Path(env_info['accountDataRoot'])
    live_conns = []
    for dbp, stmt in ((Path(env_info['db']),
                       "INSERT INTO session VALUES ('ses-wal-live','global',NULL,'ses-wal-live',"
                       "NULL,'WAL未落盘会话','1',NULL,'2026-10-19T00:00:00Z','2026-10-19T00:00:00Z',NULL)"),
                      (acc / 'im-service' / 'im-service.db',
                       "INSERT INTO message VALUES ('im-wal-1','ch-1','wal未落盘消息','2026-10-19')")):
        c = sqlite3.connect(dbp)
        c.execute('PRAGMA journal_mode=wal')
        c.execute('PRAGMA wal_autocheckpoint=0')
        c.execute(stmt)
        c.commit()
        live_conns.append(c)
    check("源库存在未落盘 wal（活库状态成立）",
          all(Path(str(p) + '-wal').is_file() and Path(str(p) + '-wal').stat().st_size > 0
              for p in (Path(env_info['db']), acc / 'im-service' / 'im-service.db')))
    r, ex4 = run_cli('export_engine.py',
                     ['--export', '--domains', domains_arg,
                      '--workspaces', f'{default_id},{ext_id}',
                      '--credential-mode', 'redacted',
                      '--output-dir', str(out_dir / 'wal')], env_extra, timeout=300)
    check("WAL 活库导出 ok", ex4.get('ok') is True, r.stdout[-600:])
    if ex4.get('ok'):
        pkg4 = Path(ex4['data']['packagePath'])
        with zipfile.ZipFile(pkg4) as zf:
            names4 = zf.namelist()
            side = [n for n in names4
                    if n.startswith(('data/core/', 'data/scheduler/', 'data/im-service/'))
                    and n.endswith(('-wal', '-shm', '-journal'))]
            check("包内三库域无任何 -wal/-shm/-journal", not side, side)
            # backup API 快照已折叠 wal 数据：包内主库自包含可直接读
            dbp4 = tmp / 'wal-core.db'
            dbp4.write_bytes(zf.read('data/core/teleagent.db'))
            conn = sqlite3.connect(dbp4)
            has_live = conn.execute(
                "SELECT COUNT(*) FROM session WHERE id='ses-wal-live'").fetchone()[0] == 1
            conn.close()
            check("core 活库未落盘会话已并入包内主库", has_live)
            idb4 = tmp / 'wal-im.db'
            idb4.write_bytes(zf.read('data/im-service/im-service.db'))
            conn = sqlite3.connect(idb4)
            has_im = conn.execute(
                "SELECT COUNT(*) FROM message WHERE id='im-wal-1'").fetchone()[0] == 1
            conn.close()
            check("im-service 活库未落盘消息已并入包内主库", has_im)
            sweep_note = json.loads(
                zf.read('reports/export-summary.json')).get('dbSidefilesSwept')
            check("导出报告记录伴随文件清扫字段", isinstance(sweep_note, list), sweep_note)
    for c in live_conns:
        c.close()

    # ------------------------------------------------------------------
    print("== 定时任务计数回归（2026-10-23 导出误导案：本地 0 个任务不得显示\"存在\"）")
    # 场景：jobs 复数表（实机形态）0 条 / 2 条 / 损坏库；断言 scan、确认页⑨、db_snapshot 单测
    import db_snapshot
    envB = fake_env.build_fake_env(tmp / 'envB')
    envB_extra = {'TELEAGENT_DATA_DIR': envB['dataRoot'],
                  'TELEAGENT_CONFIG_DIR': envB['configRoot'],
                  'TELEAGENT_APP_DIR': envB['appDir']}
    accB = Path(envB['accountDataRoot'])
    sdbB = accB / 'scheduler' / 'scheduler.db'

    # —— B1: jobs（复数）0 条 = 27163 用户真实场景 ——
    sdbB.unlink()
    conn = sqlite3.connect(sdbB)
    conn.executescript("""
    CREATE TABLE jobs (id TEXT PRIMARY KEY, name TEXT, cron TEXT, enabled INTEGER,
        workspace_path TEXT, project_path TEXT);
    CREATE TABLE job_runs (id TEXT PRIMARY KEY, job_id TEXT, status TEXT, time TEXT);
    """)
    conn.commit(); conn.close()
    r, scB = run_cli('export_engine.py', ['--scan'], envB_extra)
    schedB = scB['data']['domains']['scheduler']
    check("B1 0 任务: jobCount=0", schedB.get('jobCount') == 0, schedB)
    check("B1 0 任务: note 如实写 0 个", '定时任务 0 个' in schedB.get('note', ''),
          schedB.get('note'))
    r, cpB = run_cli('export_wizard.py',
                     ['--confirm-page', '--domains', 'scheduler',
                      '--credential-mode', 'redacted'], envB_extra)
    nineB = cpB['data']['9_dualDeviceJobs']
    check("B1 0 任务: ⑨ 无重复执行风险", '无重复执行风险' in nineB, nineB)
    check("B1 0 任务: ⑨ 无重复执行警示", '同一任务可能在两台设备重复执行' not in nineB, nineB)

    # —— B2 jobs 2 条（1 启用 1 停用）——
    conn = sqlite3.connect(sdbB)
    conn.executescript("""
    DELETE FROM jobs;
    INSERT INTO jobs VALUES ('job-1','每日报告','0 9 * * *',1,'','');
    INSERT INTO jobs VALUES ('job-2','周报','0 10 * * *',0,'','');
    """)
    conn.commit(); conn.close()
    r, scB2 = run_cli('export_engine.py', ['--scan'], envB_extra)
    schedB2 = scB2['data']['domains']['scheduler']
    check("B2 2 条任务: jobCount=2", schedB2.get('jobCount') == 2, schedB2)
    check("B2 2 条任务: note 含 2 个", '含 2 个定时任务' in schedB2.get('note', ''),
          schedB2.get('note'))
    r, cpB2 = run_cli('export_wizard.py',
                      ['--confirm-page', '--domains', 'scheduler',
                       '--credential-mode', 'redacted'], envB_extra)
    check("B2 ⑨ 含任务数与警示", '2 个定时任务' in cpB2.get('data', {}).get('9_dualDeviceJobs', ''),
          cpB2.get('data', {}).get('9_dualDeviceJobs'))

    # —— B3 损坏文件：jobCount=None，⑨ 保守警示不编数 ——
    sdbB.write_bytes(b'NOT-A-SQLITE-FILE')
    r, scB3 = run_cli('export_engine.py', ['--scan'], envB_extra)
    schedB3 = scB3['data']['domains']['scheduler']
    check("B3 损坏: jobCount=None", schedB3.get('jobCount') is None, schedB3)
    r, cpB3 = run_cli('export_wizard.py',
                      ['--confirm-page', '--domains', 'scheduler',
                       '--credential-mode', 'redacted'], envB_extra)
    nineB3 = cpB3.get('data', {}).get('9_dualDeviceJobs', '')
    check("B3 损坏: ⑨ 保守警示不编数字", '未知' in nineB3 and '个定时任务' not in nineB3, nineB3)

    # —— B4 未选 scheduler 域：⑨ 为空 ——
    r, cpB4 = run_cli('export_wizard.py',
                      ['--confirm-page', '--domains', 'core,memory',
                       '--credential-mode', 'redacted'], envB_extra)
    check("B4 未选 scheduler: ⑨ 为空", cpB4.get('data', {}).get('9_dualDeviceJobs') == '',
          cpB4.get('data', {}).get('9_dualDeviceJobs'))

    # —— B5 db_snapshot.count_scheduler_jobs 单测（表名兼容/不存在）——
    st = db_snapshot.count_scheduler_jobs(sdbB)  # 当前是损坏文件
    check("B5 损坏文件: total=None", st.get('total') is None, st)
    st = db_snapshot.count_scheduler_jobs(accB / 'scheduler' / 'no-such.db')
    check("B5 不存在: total=None", st.get('total') is None, st)
    # 单数表 job（fake_env 形态）
    st = db_snapshot.count_scheduler_jobs(Path(env_info['accountDataRoot']) / 'scheduler' / 'scheduler.db')
    check("B5 单数表 job: total=1/enabled=1", st.get('total') == 1 and st.get('enabled') == 1, st)
    # 复数表 jobs + 无 enabled 列（sdbB 当前是 B3 的损坏文件，先重建库）
    sdbB.unlink()
    conn = sqlite3.connect(sdbB)
    conn.executescript("CREATE TABLE jobs (id TEXT PRIMARY KEY, name TEXT); INSERT INTO jobs VALUES ('j1','x');")
    conn.commit(); conn.close()
    st = db_snapshot.count_scheduler_jobs(sdbB)
    check("B5 复数表无 enabled: total=1/enabled=None",
          st.get('total') == 1 and st.get('enabled') is None, st)
    # 无任务表（重建纯净库：只有 other 表）
    sdbB.unlink()
    conn = sqlite3.connect(sdbB)
    conn.executescript("CREATE TABLE other (id TEXT PRIMARY KEY);")
    conn.commit(); conn.close()
    st = db_snapshot.count_scheduler_jobs(sdbB)
    check("B5 无任务表: total=None", st.get('total') is None, st)

    print(f"\n== 结果: {len(PASS)} PASS / {len(FAIL)} FAIL")
    if FAIL:
        for f in FAIL:
            print("  ✗", f)
    return 1 if FAIL else 0


if __name__ == '__main__':
    sys.exit(main())
