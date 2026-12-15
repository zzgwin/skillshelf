# -*- coding: utf-8 -*-
"""
make_rollback_script.py —— 手动回滚脚本生成器（方案 13.2 同款机制）
导入第一段生成生效脚本时，同时生成本回滚脚本套件（模板固定逻辑，本生成器只注入参数）：
  <workDir>/rollback_migration.py      （模板复制的执行体，自包含）
  <workDir>/rollback-params.json       （恢复计划：restore/remove/cleanup 逐条，生成时从
                                        moves + backupPlan 推导好，模板只执行不推导）
  <workDir>/rollback-state.json        （初始断点 phase=pending）
  <workDir>/回滚迁移.bat|.command|.sh  （按当前平台生成入口启动器）
用户导入成功后想撤销：双击「回滚迁移」即可回到导入前状态，无需模型临场写脚本。
恢复计划含"恢复 DB 前清理 -wal/-shm"条目（旧 wal 配新 db 是"回滚后打不开"的元凶）。
"""
import sys
import os
import json
import stat
import shutil
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (emit, error_item, find_python_interpreter,
                    find_python_candidates, find_runtimes_pythons)

TEMPLATE = Path(__file__).resolve().parent / 'templates' / 'rollback.template.py'

# 2026-10-26 三平台启动链路统一（与 make_apply_script 同构，两模板禁止单边改）。
BAT_TEMPLATE = '''@echo off
chcp 65001 >nul
title TeleAgent 设备迁移 - 回滚到导入前（请先完全退出 TeleAgent）
cd /d "%~dp0"

rem 候选1：TeleAgent 内置常驻运行时（完全退出应用后仍在，最可靠）
set "PY={runtimes_py}"
if not "%PY%"=="" if exist "%PY%" (
  "%PY%" -c "import sys" >nul 2>&1
  if not errorlevel 1 goto run
)

rem 候选2：导入时解析到的 Python 绝对路径
set "PY={resolved_py}"
if exist "%PY%" (
  "%PY%" -c "import sys" >nul 2>&1
  if not errorlevel 1 goto run
)

rem 候选3：py launcher（逐项实测，非存在性判断）
py -3 -c "import sys" >nul 2>&1
if not errorlevel 1 (
  py -3 rollback_migration.py
  goto end
)

rem 候选4：系统 python
python -c "import sys" >nul 2>&1
if not errorlevel 1 (
  python rollback_migration.py
  goto end
)

echo [错误] 未找到可用的 Python（需要 3.9+）。已实测上述候选均不可用。
echo        请安装 Python 3.9+ 后重新运行本脚本，
echo        或把 TeleAgent 更新到本机安装版（会带内置 Python 运行时）。
pause
exit /b 1

:run
"%PY%" rollback_migration.py

:end
echo.
pause
'''

COMMAND_TEMPLATE = '''#!/bin/bash
# TeleAgent 设备迁移 - 回滚到导入前（请先完全退出 TeleAgent）
cd "$(dirname "$0")"

# 解释器实测链（三平台同构）：候选按「退出应用后仍存在」排序，逐项实测
# import sys，天然排除 CLT stub 等“存在但不可用”的假解释器。
CANDS=({py_candidates})
PY=""
for c in "${{CANDS[@]}}"; do
  if "$c" -c "import sys" >/dev/null 2>&1; then PY="$c"; break; fi
done
if [ -z "$PY" ]; then
  echo "[错误] 未找到可用的 Python 3.9+。已逐项实测下列候选，均不可用："
  for c in "${{CANDS[@]}}"; do
    if command -v "$c" >/dev/null 2>&1 || [ -x "$c" ]; then
      echo "  - $c（找得到但无法运行 Python 代码）"
    else
      echo "  - $c（未找到）"
    fi
  done
  echo "解决：安装 Python 3.9+ 后重新运行本脚本，或安装带内置运行时的 TeleAgent 版本。"
  read -p "按回车关闭..."
  exit 1
fi
"$PY" rollback_migration.py
echo ""
read -p "按回车关闭..."
'''


def safe_id(idstr):
    return idstr.replace(':', '__').replace('/', '_').replace('\\', '_')


def validate_params(params: dict):
    """源头结构校验（fail-fast）：restorePlan 必须逐条结构合法、id 唯一。
    恢复计划在生成处把关，不让坏参数流到执行脚本。"""
    errors = []
    plan = params.get('restorePlan')
    if not isinstance(plan, list) or not plan:
        errors.append("restorePlan 必须为非空列表")
    else:
        seen = set()
        for i, act in enumerate(plan):
            if not isinstance(act, dict):
                errors.append(f"restorePlan[{i}] 不是对象")
                continue
            action = act.get('action')
            if action not in ('restore', 'remove', 'cleanup'):
                errors.append(f"restorePlan[{i}] action 非法: {action}")
                continue
            if not act.get('id'):
                errors.append(f"restorePlan[{i}] 缺少 id")
            elif act['id'] in seen:
                errors.append(f"restorePlan id 重复: {act['id']}")
            seen.add(act.get('id'))
            if action == 'restore' and not (act.get('from') and act.get('to') and act.get('kind')):
                errors.append(f"restorePlan[{i}]（restore）缺少 from/to/kind")
            if action == 'remove' and not act.get('target'):
                errors.append(f"restorePlan[{i}]（remove）缺少 target")
            if action == 'cleanup' and not act.get('target'):
                errors.append(f"restorePlan[{i}]（cleanup）缺少 target")
    verify = params.get('verify')
    if not isinstance(verify, dict) or not isinstance(verify.get('dbs'), list):
        errors.append("verify.dbs 必须为列表")
    for k in ('backupDir', 'stateFile', 'removedDir', 'logFile'):
        if not params.get(k):
            errors.append(f"缺少必填参数 {k}")
    if errors:
        raise ValueError("rollback-params 结构校验失败: " + "; ".join(errors[:8]))


def build_rollback_params(apply_params: dict):
    """从导入生效参数推导回滚参数（生成时算好，模板只执行）。
    - restore：id 命中备份计划 → 从备份还原到原位置（含 id 漂移时按路径兜底匹配）
    - remove：导入前目标不存在（新增项）→ 移入回收区不硬删
    - cleanup：恢复 DB 前先清目标侧 -wal/-shm（回滚后打不开的元凶防护）
    - merge（blob 合并）不参与回滚：GUID 全局唯一幂等，残留无冲突风险"""
    moves = apply_params.get('moves', [])
    backup_plan = apply_params.get('backupPlan', [])
    backup_dir = str(apply_params['backupDir'])
    work_dir = Path(apply_params['workDir'])

    def _nc(p):
        # 2026-10-26 平台感知：os.path.normcase 在 POSIX 恒等，mac（APFS 大小写
        # 不敏感）上大小写漂移会漏配；与模板 _nc 同款语义（生成器跑在目标机）
        s = os.path.abspath(str(p))
        return s.lower() if sys.platform in ('win32', 'darwin') else s

    plan_by_id = {it['id']: it for it in backup_plan}
    plan_by_src = {_nc(it['source']): it for it in backup_plan if it.get('source')}

    restore_plan = []
    for mv in moves:
        if mv.get('kind') == 'cleanup' or mv.get('merge'):
            continue
        item = plan_by_id.get(mv['id'])
        if item is None:
            hit = plan_by_src.get(_nc(mv['to']))   # id 漂移兜底：目标命中备份原位则按还原处理，防误删
            if hit is not None:
                item = hit
        if item is not None:
            restore_plan.append({
                "action": "restore", "id": mv['id'],
                "from": str(Path(backup_dir) / safe_id(item['id'])),
                "to": item['source'], "kind": item['kind'],
            })
        else:
            restore_plan.append({
                "action": "remove", "id": mv['id'],
                "target": mv['to'], "kind": mv['kind'],
            })

    # 恢复/移除 DB 前插入 -wal/-shm 清理条目（排在对应 DB 条目之前）：
    # restore 型——旧 wal 配回滚后的 db 会打不开；remove 型——db 移回收区后残留 wal/shm
    # 会让下次启动误恢复，且 verify 无条目可清 → 死局。两类都必须前置清理。
    out, seen_db = [], set()
    for act in restore_plan:
        p = act.get('to') or act.get('target') or ''
        base = os.path.basename(str(p))
        if base in ('teleagent.db', 'scheduler.db', 'im-service.db') and p not in seen_db:
            out.append({"action": "cleanup", "id": act['id'] + ':wal-shm',
                        "target": [str(p) + '-wal', str(p) + '-shm'], "kind": "cleanup"})
            seen_db.add(p)
        out.append(act)

    # 占用检测根：还原目标的目录（dir 项）或父目录（file 项），去重
    occ = set()
    for act in out:
        if act['action'] == 'restore':
            t = Path(act['to'])
            occ.add(str(t) if act.get('kind') == 'dir' else str(t.parent))
        elif act['action'] == 'remove':
            occ.add(str(Path(act['target']).parent))

    jsonc_files = [act['to'] for act in out
                   if act['action'] == 'restore' and act['id'] == 'config-resources:TeleAgent.jsonc']

    return {
        "version": 1,
        "generatedAt": time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
        "nonInteractive": bool(apply_params.get('nonInteractive')),
        "processNames": apply_params.get('processNames', []),
        "processWaitTimeoutSec": apply_params.get('processWaitTimeoutSec', 120),
        "occupancyRoots": sorted(occ),
        "backupDir": backup_dir,
        "workDir": str(work_dir),
        "removedDir": str(work_dir / 'rollback-removed'),
        "stateFile": str(work_dir / 'rollback-state.json'),
        "logFile": str(work_dir / 'rollback-run.log'),
        "restorePlan": out,
        "verify": {
            "dbs": list(apply_params.get('dbVerify', [])),
            "jsoncFiles": jsonc_files,
        },
        "reportFile": str(Path(backup_dir) / 'rollback-report.json'),
    }


def generate(work_dir: Path, params: dict, data_root=None):
    """生成回滚脚本全套文件。返回文件清单。"""
    validate_params(params)
    work_dir = Path(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)

    # 1) 执行体（模板复制，零改动）
    rollback_py = work_dir / 'rollback_migration.py'
    shutil.copyfile(TEMPLATE, rollback_py)

    # 2) 实例参数
    params_file = work_dir / 'rollback-params.json'
    params_file.write_text(json.dumps(params, ensure_ascii=False, indent=2),
                           encoding='utf-8')

    # 3) 初始断点状态（phase=pending）
    state_file = Path(params['stateFile'])
    state_file.parent.mkdir(parents=True, exist_ok=True)
    if not state_file.exists():
        state_file.write_text(json.dumps({
            "phase": "pending",
            "backupPath": params['backupDir'],
            "startedAt": None,
        }, ensure_ascii=False, indent=2), encoding='utf-8')

    # 4) 启动器（按当前平台；三平台同构实测语义，与 make_apply_script 同款）
    resolved = find_python_interpreter(data_root)
    candidates = [c for c in find_python_candidates(data_root) if c]
    runtimes_first = find_runtimes_pythons(data_root)
    files = [rollback_py, params_file, state_file]
    if sys.platform == 'win32':
        bat = work_dir / '回滚迁移.bat'
        bat.write_text(BAT_TEMPLATE.format(
            resolved_py=resolved,
            runtimes_py=(runtimes_first[0] if runtimes_first else '')),
            encoding='utf-8', newline='\r\n')
        files.append(bat)
    else:
        sh = work_dir / ('回滚迁移.command' if sys.platform == 'darwin' else '回滚迁移.sh')
        # newline='\n'：POSIX 启动器必须 LF 行尾（三平台同构纪律）
        quoted = ' '.join(f'"{c}"' for c in candidates) or '"python3"'
        sh.write_text(COMMAND_TEMPLATE.format(py_candidates=quoted),
                       encoding='utf-8', newline='\n')
        st = os.stat(sh)
        os.chmod(sh, st.st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        files.append(sh)
    return files


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('--self-test', action='store_true')
    args = ap.parse_args()
    if args.self_test:
        import tempfile
        tmp = Path(tempfile.mkdtemp(prefix='make-rollback-selftest-'))
        try:
            apply_params = {
                "nonInteractive": True,
                "processNames": ["DefinitelyNotRunning123"],
                "processWaitTimeoutSec": 120,
                "backupDir": str(tmp / 'backup'),
                "workDir": str(tmp / 'work'),
                "stateFile": str(tmp / 'work' / 'migration-state.json'),
                "stagingDir": str(tmp / 'staging'),
                "dbVerify": [str(tmp / 'acc' / 'teleagent.db')],
                "moves": [
                    {"id": "core:teleagent.db-wal", "from": "", "to": str(tmp / 'acc' / 'teleagent.db-wal'), "kind": "cleanup"},
                    {"id": "core:teleagent.db", "from": "s", "to": str(tmp / 'acc' / 'teleagent.db'), "kind": "file"},
                    {"id": "core:storage", "from": "s", "to": str(tmp / 'acc' / 'storage'), "kind": "dir"},
                    {"id": "memory:memory", "from": "s", "to": str(tmp / 'acc' / 'memory'), "kind": "dir"},
                    {"id": "skill:new-one", "from": "s", "to": str(tmp / 'cfg' / 'skills' / 'new-one'), "kind": "dir"},
                    {"id": "core:blob:G1", "from": "s", "to": str(tmp / 'blob' / 'G1'), "kind": "dir", "merge": True},
                ],
                "backupPlan": [
                    {"id": "core:teleagent.db", "source": str(tmp / 'acc' / 'teleagent.db'), "kind": "file"},
                    {"id": "core:storage", "source": str(tmp / 'acc' / 'storage'), "kind": "dir"},
                    {"id": "memory:memory", "source": str(tmp / 'acc' / 'memory'), "kind": "dir"},
                ],
            }
            rp = build_rollback_params(apply_params)
            checks = {
                "walShmCleanupBeforeDbRestore": any(
                    a['action'] == 'cleanup' and a['id'] == 'core:teleagent.db:wal-shm'
                    for a in rp['restorePlan']),
                "cleanupOrderedBeforeRestore": next(
                    i for i, a in enumerate(rp['restorePlan']) if a['id'] == 'core:teleagent.db:wal-shm'
                ) < next(i for i, a in enumerate(rp['restorePlan']) if a['id'] == 'core:teleagent.db'),
                "restoreFromBackupPath": all(
                    a['from'].startswith(str(tmp / 'backup')) for a in rp['restorePlan']
                    if a['action'] == 'restore'),
                "addedItemMarkedRemove": any(
                    a['action'] == 'remove' and a['id'] == 'skill:new-one'
                    for a in rp['restorePlan']),
                "blobMergeExcluded": not any(a['id'] == 'core:blob:G1' for a in rp['restorePlan']),
                "walCleanupMovesExcluded": not any(a['id'] == 'core:teleagent.db-wal' for a in rp['restorePlan']),
            }
            files = generate(tmp / 'work', rp)
            checks['rollback_generated'] = (tmp / 'work' / 'rollback_migration.py').is_file()
            checks['params_no_password'] = 'password' not in \
                (tmp / 'work' / 'rollback-params.json').read_text(encoding='utf-8').lower()
            checks['state_pending'] = json.loads(
                (tmp / 'work' / 'rollback-state.json').read_text(encoding='utf-8'))['phase'] == 'pending'
            checks['launcher_generated'] = any(f.name.startswith('回滚迁移') for f in files)
            # 启动器实测链断言（2026-10-26 三平台同构；与 apply 侧同款）
            launcher_text = ''
            for f in files:
                if f.name.endswith(('.bat', '.command', '.sh')):
                    launcher_text = f.read_text(encoding='utf-8')
            checks['launcher_probe_chain'] = ('-c "import sys"' in launcher_text
                                              and ('CANDS=(' in launcher_text
                                                   or 'goto run' in launcher_text))
            if not sys.platform == 'win32':
                checks['launcher_lf_only'] = '\r' not in launcher_text
                checks['launcher_shebang'] = launcher_text.startswith('#!/bin/bash')
            import py_compile
            try:
                py_compile.compile(str(tmp / 'work' / 'rollback_migration.py'), doraise=True)
                checks['template_compiles'] = True
            except py_compile.PyCompileError as e:
                checks['template_compiles'] = False
                checks['_err'] = str(e)[:200]
            checks['preflight_supported'] = '--preflight' in \
                (tmp / 'work' / 'rollback_migration.py').read_text(encoding='utf-8')
            # 反向：坏参数（action 非法 / id 重复）必须被拒绝
            bad = dict(rp)
            bad['restorePlan'] = [{"action": "restoreX", "id": "a", "from": "f", "to": "t", "kind": "file"},
                                  {"action": "remove", "id": "a", "target": "x"}]
            try:
                generate(tmp / 'work-bad', bad)
                checks['bad_params_rejected'] = False
            except ValueError:
                checks['bad_params_rejected'] = True
            emit(checks, ok=all(checks.values()))
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == '__main__':
    main()
