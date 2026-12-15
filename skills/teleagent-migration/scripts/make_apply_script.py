# -*- coding: utf-8 -*-
"""
make_apply_script.py —— 生效脚本生成器（方案 13.2 / 7.1 阶段6）
按预置模板 + 本次导入实际参数生成：
  <workDir>/apply_migration.py     （模板复制的执行体，自包含）
  <workDir>/apply-params.json      （本次导入实例参数，不含密码）
  <workDir>/开始迁移.bat|.command|.sh（按当前平台生成入口启动器）
  <workDir>/migration-state.json   （初始断点状态，phase=staging）
固定逻辑全部在模板内（进程退出检测、占用检测、备份、原子替换、校验、断点续跑）；
本生成器只注入参数。启动器内置 Python 解释器探测链：
  生成时已解析的解释器绝对路径 → py -3 / python3 / python → TeleAgent 内置运行时。
"""
import sys
import os
import json
import stat
import shutil
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (emit, error_item, BLOCKING, find_python_interpreter,
                    find_python_candidates, find_runtimes_pythons)

TEMPLATE = Path(__file__).resolve().parent / 'templates' / 'apply_migration.template.py'

# 2026-10-26 三平台启动链路统一（TeleAgent-logs-20261025-174517 实机缺陷）。
# 纪律：三平台启动器语义必须同构——候选逐项【实测】`import sys`，
# 不做纯存在性判断（/usr/bin/python3 是 CLT stub，存在但跑不了代码；
# 临时形态路径应用退出后失效）；失败时白盒列出各候选结果。
# POSIX 模板按 bash 3.2 方言写（macOS 系统 bash），不依赖 bash 4 特性。
BAT_TEMPLATE = '''@echo off
chcp 65001 >nul
title TeleAgent 设备迁移 - 第二阶段（请先完全退出 TeleAgent）
cd /d "%~dp0"

rem 候选1：TeleAgent 内置常驻运行时（完全退出应用后仍在，最可靠）
set "PY={runtimes_py}"
if not "%PY%"=="" if exist "%PY%" (
  "%PY%" -c "import sys" >nul 2>&1
  if not errorlevel 1 goto run
)

rem 候选2：生成时解析到的 Python 绝对路径
set "PY={resolved_py}"
if exist "%PY%" (
  "%PY%" -c "import sys" >nul 2>&1
  if not errorlevel 1 goto run
)

rem 候选3：py launcher（逐项实测，非存在性判断）
py -3 -c "import sys" >nul 2>&1
if not errorlevel 1 (
  py -3 apply_migration.py
  goto end
)

rem 候选4：系统 python
python -c "import sys" >nul 2>&1
if not errorlevel 1 (
  python apply_migration.py
  goto end
)

echo [错误] 未找到可用的 Python（需要 3.9+）。已实测上述候选均不可用。
echo        请安装 Python 3.9+ 后重新运行本脚本，
echo        或把 TeleAgent 更新到本机安装版（会带内置 Python 运行时）。
pause
exit /b 1

:run
"%PY%" apply_migration.py

:end
echo.
pause
'''

COMMAND_TEMPLATE = '''#!/bin/bash
# TeleAgent 设备迁移 - 第二阶段（请先完全退出 TeleAgent）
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
"$PY" apply_migration.py
echo ""
read -p "按回车关闭..."
'''


def validate_params(params: dict):
    """源头结构校验（fail-fast）：moves/backupPlan 必须结构合法、id 唯一。
    数据质量在生成处把关，不让坏参数流到执行脚本；预检只做轻量必填复核。"""
    errors = []
    moves = params.get('moves')
    if not isinstance(moves, list):
        errors.append("moves 必须为列表")
    else:
        seen = set()
        for i, m in enumerate(moves):
            if not isinstance(m, dict):
                errors.append(f"moves[{i}] 不是对象")
                continue
            # cleanup 项（如替换 DB 前删 -wal/-shm）无源，不要求 from
            req = ('id', 'to', 'kind') if m.get('kind') == 'cleanup' \
                else ('id', 'from', 'to', 'kind')
            for k in req:
                if not m.get(k):
                    errors.append(f"moves[{i}] 缺少字段 {k}")
            if m.get('kind') not in ('file', 'dir', 'cleanup'):
                errors.append(f"moves[{i}] kind 非法: {m.get('kind')}")
            mid = m.get('id')
            if mid in seen:
                errors.append(f"moves id 重复: {mid}")
            seen.add(mid)
    plan = params.get('backupPlan')
    if not isinstance(plan, list):
        errors.append("backupPlan 必须为列表")
    else:
        seen = set()
        for i, it in enumerate(plan):
            if not isinstance(it, dict):
                errors.append(f"backupPlan[{i}] 不是对象")
                continue
            for k in ('id', 'source', 'kind'):
                if not it.get(k):
                    errors.append(f"backupPlan[{i}] 缺少字段 {k}")
            pid = it.get('id')
            if pid in seen:
                errors.append(f"backupPlan id 重复: {pid}")
            seen.add(pid)
    for k in ('stagingDir', 'backupDir', 'stateFile'):
        if not params.get(k):
            errors.append(f"缺少必填参数 {k}")
    # pathAudit 可选（2026-10-19 新增：路径落地核验清单）；给了就必须结构合法
    pa = params.get('pathAudit')
    if pa is not None:
        if not isinstance(pa, list):
            errors.append("pathAudit 必须为列表")
        else:
            for i, e in enumerate(pa):
                if not isinstance(e, dict) or not e.get('path'):
                    errors.append(f"pathAudit[{i}] 缺少 path 字段")
    # pathAuditSkipped/pathAuditRemoved 可选（2026-10-19 第四轮：非本地路径跳过 /
    # 未随包死条目对齐剔除的留痕清单）；给了就必须为对象列表
    for _k in ('pathAuditSkipped', 'pathAuditRemoved'):
        _v = params.get(_k)
        if _v is not None:
            if not isinstance(_v, list):
                errors.append(f"{_k} 必须为列表")
            else:
                for i, e in enumerate(_v):
                    if not isinstance(e, dict):
                        errors.append(f"{_k}[{i}] 必须为对象")
    if errors:
        raise ValueError("apply-params 结构校验失败: " + "; ".join(errors[:8]))


def generate(work_dir: Path, params: dict, data_root=None):
    """生成生效脚本全套文件。返回文件清单。"""
    validate_params(params)
    work_dir = Path(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)

    # 1) 执行体（模板复制，零改动）
    apply_py = work_dir / 'apply_migration.py'
    shutil.copyfile(TEMPLATE, apply_py)

    # 2) 实例参数（不含密码）
    params_file = work_dir / 'apply-params.json'
    params_file.write_text(json.dumps(params, ensure_ascii=False, indent=2),
                           encoding='utf-8')

    # 3) 初始断点状态（phase=staging，第二段脚本首跑时读取）
    state_file = Path(params['stateFile'])
    state_file.parent.mkdir(parents=True, exist_ok=True)
    if not state_file.exists():
        state_file.write_text(json.dumps({
            "phase": "staging",
            "backupPath": params['backupDir'],
            "stagingPath": params['stagingDir'],
            "startedAt": None,
            "manifestChecksum": params.get('manifestChecksum'),
        }, ensure_ascii=False, indent=2), encoding='utf-8')

    # 4) 启动器（按当前平台；三平台同构实测语义，见模板注释）
    resolved = find_python_interpreter(data_root)
    candidates = [c for c in find_python_candidates(data_root) if c]
    runtimes_first = find_runtimes_pythons(data_root)
    files = [apply_py, params_file, state_file]
    if sys.platform == 'win32':
        bat = work_dir / '开始迁移.bat'
        bat.write_text(BAT_TEMPLATE.format(
            resolved_py=resolved,
            runtimes_py=(runtimes_first[0] if runtimes_first else '')),
            encoding='utf-8', newline='\r\n')
        files.append(bat)
    else:
        sh = work_dir / ('开始迁移.command' if sys.platform == 'darwin' else '开始迁移.sh')
        # newline='\n'：三平台同构纪律——POSIX 启动器必须 LF 行尾，
        # 防 Windows 生成场景（跨机生成/测试）携带 CRLF 导致 bash 无法解析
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
    ap.add_argument('--work-dir')
    ap.add_argument('--params-file', help='参数 JSON 文件（自测试用）')
    args = ap.parse_args()
    if args.self_test:
        import tempfile
        tmp = Path(tempfile.mkdtemp(prefix='make-apply-selftest-'))
        try:
            params = {
                "version": 1,
                "nonInteractive": True,
                "processNames": ["DefinitelyNotRunning123"],
                "occupancyRoots": [],
                "stagingDir": str(tmp / 'staging'),
                "workDir": str(tmp / 'work'),
                "stateFile": str(tmp / 'work' / 'migration-state.json'),
                "backupDir": str(tmp / 'backup'),
                "backupPlan": [],
                "moves": [],
                "dbVerify": [],
                "dirVerify": [],
                "pathAudit": [{"path": str(tmp / 'work' / 'demo-落点.md'),
                               "label": "demo", "reason": "自测"}],
                "reportPrelude": {},
                "finalReminders": [],
                "logFile": str(tmp / 'work' / 'apply-run.log'),
            }
            files = generate(tmp / 'work', params)
            bat_text = ''
            cmd_text = ''
            for f in files:
                if f.suffix == '.bat':
                    bat_text = f.read_text(encoding='utf-8')
                if f.name.endswith(('.command', '.sh')):
                    cmd_text = f.read_text(encoding='utf-8')
            checks = {
                "apply_migration_generated": (tmp / 'work' / 'apply_migration.py').is_file(),
                "params_no_password": 'password' not in (tmp / 'work' / 'apply-params.json').read_text(encoding='utf-8').lower(),
                "state_phase_staging": json.loads((tmp / 'work' / 'migration-state.json').read_text(encoding='utf-8'))['phase'] == 'staging',
                "launcher_generated": any(f.name.startswith('开始迁移') for f in files),
            }
            # Windows 启动器语法断言：候选探测互不覆盖、值含空格不被引号整体包裹
            if sys.platform == 'win32':
                checks['bat_goto_flow'] = (':run' in bat_text and 'goto run' in bat_text
                                           and 'goto end' in bat_text)
                checks['bat_no_quoted_fallback_var'] = (
                    'set "PY=py -3"' not in bat_text and 'set "PY=python"' not in bat_text)
                checks['bat_candidates'] = ('py -3 apply_migration.py' in bat_text
                                            and 'python apply_migration.py' in bat_text)
                # 三平台同构实测链：runtimes 候选段 + resolved 候选都实测 import sys
                checks['bat_runtimes_candidate'] = 'set "PY=' in bat_text and bat_text.count('-c "import sys"') >= 3
            else:
                checks['bat_goto_flow'] = True
                checks['bat_no_quoted_fallback_var'] = True
                checks['bat_candidates'] = True
                # POSIX 启动器实测链断言（2026-10-26 新增；此前非 win32 分支零断言）
                checks['cmd_probe_chain'] = ('CANDS=(' in cmd_text
                                              and '-c "import sys"' in cmd_text
                                              and '"${CANDS[@]}"' in cmd_text)
                checks['cmd_no_existence_only'] = ('[ ! -x' not in cmd_text)
                checks['cmd_lf_only'] = '\r' not in cmd_text
                checks['cmd_shebang'] = cmd_text.startswith('#!/bin/bash')
                # 候选注入数量 ≥3（runtimes/当前解释器/PATH 兜底至少各一）
                import re as _re
                checks['cmd_candidates_injected'] = len(
                    _re.findall(r'"[^"]+"', cmd_text.split('CANDS=(', 1)[1].split(')', 1)[0])) >= 3
                # bash 3.2 方言静态检查：不依赖关联数组/[[ ]]/declare -A
                checks['cmd_bash32_safe'] = ('declare -A' not in cmd_text
                                            and '[[' not in cmd_text)
            # 模板语法可编译 + 支持只读预检
            import py_compile
            try:
                py_compile.compile(str(tmp / 'work' / 'apply_migration.py'), doraise=True)
                checks['template_compiles'] = True
            except py_compile.PyCompileError as e:
                checks['template_compiles'] = False
                checks['_err'] = str(e)[:200]
            checks['preflight_supported'] = '--preflight' in (tmp / 'work' / 'apply_migration.py').read_text(encoding='utf-8')
            # 反向：坏参数（id 重复 / 字段缺失）必须在生成处被拒绝（源头 fail-fast）
            bad = dict(params)
            bad['moves'] = [{"id": "x:1", "from": "a", "to": "b", "kind": "file"},
                            {"id": "x:1", "from": "c", "to": "d", "kind": "dir"}]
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
