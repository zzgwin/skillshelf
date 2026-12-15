# -*- coding: utf-8 -*-
"""
owner_paths.py —— OwnerPaths 统一路径解析（方案 3.1/3.2）
铁律：所有路径解析必须经本模块，禁止任何模块自行拼接账号目录。
- 三平台运行时探测候选序列，不信任硬编码映射
- 环境变量覆盖（TELEAGENT_DATA_DIR / TELEAGENT_CONFIG_DIR）用于隔离测试
- 就绪判定：owner-scope-ready.json(status=ready) 且 owner-claim-journal.json(phase=completed)
  current-owner.json 实测无 status 字段，勿按 status 判断
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import emit, error_item, BLOCKING, read_json_file

# Windows 保留设备名（方案 7.4 文件系统兼容）
WINDOWS_RESERVED_NAMES = {
    'CON', 'PRN', 'AUX', 'NUL',
    *(f'COM{i}' for i in range(1, 10)),
    *(f'LPT{i}' for i in range(1, 10)),
}


class OwnerPathsError(Exception):
    def __init__(self, code, message, tried=None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.tried = tried or []


# ---------------------------------------------------------------------------
# 候选序列（方案 3.1；实测：三平台统一 XDG 风格，Windows 无 %LOCALAPPDATA%\TeleAgent 账号数据）
# ---------------------------------------------------------------------------
def _data_root_candidates():
    home = Path.home()
    if sys.platform == 'win32':
        return [
            home / '.local' / 'share' / 'TeleAgent',
            Path(os.environ.get('LOCALAPPDATA', '')) / 'TeleAgent' if os.environ.get('LOCALAPPDATA') else None,
        ]
    if sys.platform == 'darwin':
        return [
            home / '.local' / 'share' / 'TeleAgent',
            home / 'Library' / 'Application Support' / 'TeleAgent',
        ]
    xdg = os.environ.get('XDG_DATA_HOME')
    return [
        Path(xdg) / 'TeleAgent' if xdg else None,
        home / '.local' / 'share' / 'TeleAgent',
    ]


def _config_root_candidates():
    home = Path.home()
    if sys.platform == 'win32':
        return [
            home / '.config' / 'TeleAgent',
            Path(os.environ.get('APPDATA', '')) / 'TeleAgent' if os.environ.get('APPDATA') else None,
        ]
    if sys.platform == 'darwin':
        return [
            home / '.config' / 'TeleAgent',
            home / 'Library' / 'Application Support' / 'TeleAgent',
        ]
    xdg = os.environ.get('XDG_CONFIG_HOME')
    return [
        Path(xdg) / 'TeleAgent' if xdg else None,
        home / '.config' / 'TeleAgent',
    ]


def _derive_env_root(p: Path, require_owner_file: bool):
    """
    运行时兼容：TeleAgent 会在进程环境里把 TELEAGENT_DATA_DIR / TELEAGENT_CONFIG_DIR
    预置为账号级目录（<root>/users/<ownerDir>），而非数据/配置根。
    当 env 指向的目录其父级名为 users 且祖父是合法根时，自动推导出根目录返回；
    否则返回 None（交给候选探测或 strict 报错）。
    """
    try:
        if p.is_dir() and p.parent.name == 'users' and (p.parent.parent / 'users').is_dir():
            root = p.parent.parent
            if not require_owner_file or (root / 'current-owner.json').is_file():
                return root
    except Exception:
        pass
    return None


def get_data_root(env_override=True, strict=False):
    """<DataRoot>。命中条件：存在 current-owner.json 且存在 users/ 子目录。"""
    if env_override and os.environ.get('TELEAGENT_DATA_DIR'):
        p = Path(os.environ['TELEAGENT_DATA_DIR'])
        if p.is_dir() and (p / 'users').is_dir():
            return p
        derived = _derive_env_root(p, require_owner_file=True)
        if derived:
            return derived
        if strict:
            raise OwnerPathsError('DATA_ROOT_ENV_INVALID',
                                 '环境变量 TELEAGENT_DATA_DIR 指向的目录无效（缺少 users/ 子目录）',
                                 tried=[str(p)])
    tried = []
    for cand in _data_root_candidates():
        if cand is None:
            continue
        tried.append(str(cand))
        if cand.is_dir() and (cand / 'current-owner.json').is_file() and (cand / 'users').is_dir():
            return cand
    if strict:
        raise OwnerPathsError('DATA_ROOT_NOT_FOUND',
                              '未找到 TeleAgent 数据目录。请确认已在本设备登录过 TeleAgent（完成账号认领）后重试',
                              tried=tried)
    return None


def get_config_root(env_override=True, strict=False):
    """<ConfigRoot>。命中条件：存在 users/ 子目录。"""
    if env_override and os.environ.get('TELEAGENT_CONFIG_DIR'):
        p = Path(os.environ['TELEAGENT_CONFIG_DIR'])
        if p.is_dir() and (p / 'users').is_dir():
            return p
        derived = _derive_env_root(p, require_owner_file=False)
        if derived:
            return derived
        if strict:
            raise OwnerPathsError('CONFIG_ROOT_ENV_INVALID',
                                 '环境变量 TELEAGENT_CONFIG_DIR 指向的目录无效（缺少 users/ 子目录）',
                                 tried=[str(p)])
    tried = []
    for cand in _config_root_candidates():
        if cand is None:
            continue
        tried.append(str(cand))
        if cand.is_dir() and (cand / 'users').is_dir():
            return cand
    if strict:
        raise OwnerPathsError('CONFIG_ROOT_NOT_FOUND',
                              '未找到 TeleAgent 配置目录。请确认已在本设备登录过 TeleAgent 后重试',
                              tried=tried)
    return None


# ---------------------------------------------------------------------------
# Owner 定位与就绪判定（方案 2.3 零接口 / 6.2）
# ---------------------------------------------------------------------------
def read_current_owner(data_root=None):
    """读取 current-owner.json：{ownerDir, tenantId, userId, generation}（无 status 字段）。"""
    dr = Path(data_root) if data_root else get_data_root()
    if not dr:
        return None
    info = read_json_file(dr / 'current-owner.json')
    if not isinstance(info, dict):
        return None
    if not all(k in info for k in ('ownerDir', 'tenantId', 'userId')):
        return None
    return info


def get_owner_key_info(data_root=None):
    info = read_current_owner(data_root)
    if not info:
        return None
    return {
        "ownerKeyVersion": str(info.get('ownerDir', 'v1_x_x')).split('_', 1)[0] or "v1",
        "tenantId": str(info.get('tenantId', '')),
        "userId": str(info.get('userId', '')),
        "ownerDir": str(info.get('ownerDir', '')),
        "generation": info.get('generation'),
    }


def validate_owner_consistency(data_root=None):
    """Owner 指针自洽性：ownerDir == v1_<tenantId>_<userId>。返回 (ok, message)。"""
    info = read_current_owner(data_root)
    if not info:
        return False, "无法读取当前账号标识（current-owner.json 缺失或格式异常），请确认已登录 TeleAgent"
    expected = f"v1_{info['tenantId']}_{info['userId']}"
    if str(info['ownerDir']) != expected:
        return False, "账号标识与目录名不一致，请退出重新登录 TeleAgent 后重试"
    return True, ""


def is_owner_ready(data_root=None):
    """
    实测就绪判定：owner-scope-ready.json 为 ready 且 owner-claim-journal.json 为 completed。
    返回 (ready, reason)；ready=False 时 reason 为用户可执行的解决方式。
    """
    dr = Path(data_root) if data_root else get_data_root()
    if not dr:
        return False, "未找到 TeleAgent 数据目录，请先在本设备登录 TeleAgent"
    ready_file = read_json_file(dr / 'owner-scope-ready.json')
    if not isinstance(ready_file, dict) or ready_file.get('status') != 'ready':
        return False, "账号数据尚未就绪（隔离升级未完成），请先在 TeleAgent 应用内等待/完成升级"
    journal = read_json_file(dr / 'owner-claim-journal.json')
    if not isinstance(journal, dict) or journal.get('phase') != 'completed':
        return False, "账号认领未完成，请先在 TeleAgent 应用内完成认领"
    ok, msg = validate_owner_consistency(dr)
    if not ok:
        return False, msg
    return True, ""


def get_owner_dir(data_root=None):
    info = read_current_owner(data_root)
    return info['ownerDir'] if info else None


def get_account_data_root(data_root=None, strict=False):
    dr = Path(data_root) if data_root else get_data_root(strict=strict)
    owner = get_owner_dir(dr)
    if dr is None or owner is None:
        if strict:
            raise OwnerPathsError('OWNER_NOT_FOUND', '未找到当前账号，请先登录 TeleAgent')
        return None
    return dr / 'users' / owner


def get_account_config_root(config_root=None, data_root=None, strict=False):
    cr = Path(config_root) if config_root else get_config_root(strict=strict)
    owner = get_owner_dir(data_root)
    if cr is None or owner is None:
        if strict:
            raise OwnerPathsError('OWNER_NOT_FOUND', '未找到当前账号，请先登录 TeleAgent')
        return None
    return cr / 'users' / owner


# ---------------------------------------------------------------------------
# 派生路径
# ---------------------------------------------------------------------------
def get_default_workspace_dir(data_root=None):
    """默认工作空间：<DataRoot>/TeleAgent的工作空间/（实测嵌套于数据根内）。"""
    dr = Path(data_root) if data_root else get_data_root()
    if not dr:
        return None
    return dr / 'TeleAgent的工作空间'


def get_backup_base(data_root=None):
    """导入备份目录基址：<DataRoot>/migration-backups/<owner_dir>/<timestamp>/。"""
    dr = Path(data_root) if data_root else get_data_root()
    owner = get_owner_dir(dr)
    if not dr or not owner:
        return None
    return dr / 'migration-backups' / owner


# ---------------------------------------------------------------------------
# 应用安装目录 / 系统自带 skill 探测（分层迁移用：系统自带 skill 不迁移）
# ---------------------------------------------------------------------------
def _app_dir_candidates():
    """TeleAgent 应用安装目录候选序列（三平台 + TELEAGENT_APP_DIR 环境覆盖，测试可用）。"""
    out = []
    env = os.environ.get('TELEAGENT_APP_DIR')
    if env:
        out.append(Path(env))
    if sys.platform == 'win32':
        pf = os.environ.get('ProgramFiles', r'C:\Program Files')
        pf86 = os.environ.get('ProgramFiles(x86)', r'C:\Program Files (x86)')
        out += [Path(pf) / 'TeleAgent', Path(pf86) / 'TeleAgent',
                Path(os.environ.get('LOCALAPPDATA', '')) / 'Programs' / 'TeleAgent'
                if os.environ.get('LOCALAPPDATA') else None]
    elif sys.platform == 'darwin':
        out += [Path('/Applications/TeleAgent.app/Contents')]
    else:
        out += [Path('/opt/TeleAgent'), Path('/usr/lib/teleagent'),
                Path('/usr/share/teleagent'), Path('/usr/local/lib/teleagent')]
    return [p for p in out if p]


def _running_teleagent_path():
    """当前 TeleAgent 进程可执行文件路径（尽力探测；失败返回 None，绝不抛错）。"""
    try:
        import subprocess
        if sys.platform == 'win32':
            r = subprocess.run(
                ['powershell', '-NoProfile', '-Command',
                 '(Get-Process TeleAgent -ErrorAction SilentlyContinue | '
                 'Select-Object -First 1 -ExpandProperty Path)'],
                capture_output=True, text=True, timeout=10)
            lines = (r.stdout or '').strip().splitlines()
            return lines[0] if lines else None
        r = subprocess.run(
            ['sh', '-c',
             'for p in /proc/[0-9]*; do c=$(cat "$p/comm" 2>/dev/null); '
             '[ "$c" = "TeleAgent" ] && readlink -f "$p/exe" && break; done'],
            capture_output=True, text=True, timeout=10)
        out = (r.stdout or '').strip()
        return out.splitlines()[0] if out else None
    except Exception:
        return None


def get_builtin_skills_dir():
    """应用系统自带 skill 目录：实测为 <安装目录>/resources/skills（含 SKILL.md 的目录）。
    候选序列 + 进程路径双保险；探测不到返回 None（此时分层策略降级为全部迁移并警告）。"""
    for base in _app_dir_candidates():
        d = base / 'resources' / 'skills'
        if d.is_dir():
            return d
    exe = _running_teleagent_path()
    if exe:
        d = Path(exe).parent / 'resources' / 'skills'
        if d.is_dir():
            return d
    return None


def list_builtin_skills():
    """系统自带 skill 名单（目录名）。用于导入时识别"应用自带、保留目标机版本、不迁移"的 skill。"""
    d = get_builtin_skills_dir()
    if not d:
        return []
    try:
        return sorted(p.name for p in d.iterdir()
                      if p.is_dir() and not p.name.startswith('.'))
    except OSError:
        return []


def has_unclaimed_legacy_data(data_root=None):
    """
    旧版无主数据检测：数据根直下存在旧版账号数据（根级 teleagent.db 等），
    且当前账号就绪文件缺失/未就绪 → 认为存在未认领旧数据，阻断引导。
    """
    dr = Path(data_root) if data_root else get_data_root()
    if not dr:
        return False
    legacy_markers = [dr / 'teleagent.db']
    has_legacy = any(m.exists() for m in legacy_markers)
    if not has_legacy:
        return False
    ready_file = read_json_file(dr / 'owner-scope-ready.json')
    return not (isinstance(ready_file, dict) and ready_file.get('status') == 'ready')


def masked_owner_label(info=None):
    """账号脱敏标识（确认页展示）：tenantId 原样 + userId 前后各 4 位。"""
    if info is None:
        info = get_owner_key_info()
    if not info:
        return "(未知账号)"
    uid = info.get('userId', '')
    if len(uid) > 8:
        uid_mask = f"{uid[:4]}...{uid[-4:]}"
    else:
        uid_mask = uid[:4] + '***' if uid else '***'
    return f"{info.get('tenantId','?')}/{uid_mask}"


# ---------------------------------------------------------------------------
# CLI 自检入口（调试/测试用）
# ---------------------------------------------------------------------------
if __name__ == '__main__':
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('--strict', action='store_true')
    ap.add_argument('--probe-only', action='store_true', help='仅输出探测候选，不做就绪判定')
    args = ap.parse_args()
    try:
        dr = get_data_root(strict=args.strict and not args.probe_only)
        cr = get_config_root(strict=args.strict and not args.probe_only)
        owner = get_owner_key_info(dr) if dr else None
        data = {
            "dataRoot": str(dr) if dr else None,
            "configRoot": str(cr) if cr else None,
            "owner": owner,
            "accountDataRoot": str(get_account_data_root(dr)) if dr and owner else None,
            "accountConfigRoot": str(get_account_config_root(cr, dr)) if cr and owner else None,
            "defaultWorkspaceDir": str(get_default_workspace_dir(dr)) if dr else None,
            "ownerReady": is_owner_ready(dr)[0] if dr and not args.probe_only else None,
            "ownerLabel": masked_owner_label(owner) if owner else None,
            "legacyDataPresent": has_unclaimed_legacy_data(dr) if dr else False,
            "dataRootCandidates": [str(c) for c in _data_root_candidates() if c],
            "configRootCandidates": [str(c) for c in _config_root_candidates() if c],
        }
        emit(data, ok=True)
    except OwnerPathsError as e:
        emit({"tried": e.tried}, errors=[error_item(e.code, e.message, BLOCKING)])
