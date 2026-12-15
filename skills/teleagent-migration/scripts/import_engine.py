# -*- coding: utf-8 -*-
"""
import_engine.py —— 导入引擎（方案 七 章）
子命令：
  --parse <pkg>                      阶段1 只读解析（manifest/Owner/版本/平台，不解包）
  --precheck <pkg> [--workspace-paths ws=目标,...]  阶段2 预检（流式校验和/数据库/磁盘/
                                    路径问题/MCP·Skill 扫描，零目标写入）
  --import <pkg> --workspace-paths ... [--password-stdin] [--skip-credentials] --confirm
                                    阶段3-6 第一段：安全解包暂存→路径重写→暂存校验→
                                    凭据解密→备份计划→生成生效脚本（目标数据零写入）
  --report                           读取最近一次导入报告
第一段全部在隔离暂存区完成；生效第二段由「开始迁移.bat|.command|.sh」执行。
"""
import sys
import os
import io
import json
import time
import shutil
import zipfile
import sqlite3
import tempfile
import argparse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (emit, error_item, BLOCKING, RECOVERABLE, SKIPPABLE, INFO,
                    normalize_path, norm_key, is_within, read_json_file,
                    write_json_file, human_size, read_password_stdin, wp,
                    new_staging, cleanup_stale_staging, list_stale_staging,
                    IMPORT_STAGING_PREFIX)
import owner_paths as op
import package_builder as pb
import db_snapshot
import path_transformer as pt
import backup_manager as bm
import service_controller as sc
import credential_handler as ch
import make_apply_script
import make_rollback_script
from migration_crypto import sha256_bytes

CORE_DB_ENTRY = 'data/core/teleagent.db'
SAFETY_MARGIN = 200 * 1024 * 1024  # 200MB 安全余量


# ---------------------------------------------------------------------------
# 工具
# ---------------------------------------------------------------------------
def read_zip_json(zf, name):
    return json.loads(zf.read(name).decode('utf-8'))


def stream_entry_sha(zf, name):
    """流式读取 zip 条目计算 SHA-256（不落盘）。"""
    h256 = __import__('hashlib').sha256()
    size = 0
    with zf.open(name) as f:
        while True:
            b = f.read(1024 * 1024)
            if not b:
                break
            h256.update(b)
            size += len(b)
    return h256.hexdigest(), size


def parse_ws_paths_arg(arg):
    """'ws-a=/new/path,ws-b=/other' → {stableId: targetPath}。"""
    out = {}
    for part in (arg or '').split(','):
        part = part.strip()
        if not part or '=' not in part:
            continue
        k, v = part.split('=', 1)
        out[k.strip()] = v.strip()
    return out


def _is_redacted_credential(p: Path) -> bool:
    """判定包内凭据文件是否为"脱敏伪凭据"。
    redacted 导出不应再把脱敏版写进包；但对历史包（旧版曾把脱敏版写入包）或
    加密包选择 --skip-credentials 时，data/core/auth.json 可能是脱敏伪凭据。
    落到新机会被服务端解析成非法值导致应用打不开，须在生成 moves 前识别并跳过落位。"""
    if not p.is_file():
        return False
    try:
        text = p.read_text(encoding='utf-8')
    except (OSError, UnicodeDecodeError):
        return False
    if '__MIGRATION_REDACTED__' in text:
        return True
    try:
        d = json.loads(text)
    except ValueError:
        return False
    return isinstance(d, dict) and d.get('_migrationCredentialMode') == 'redacted'


# ---------------------------------------------------------------------------
# Skill 分层合并（系统自带不迁移 / 用户自装逐个落位 / 同名冲突用户选择）
# ---------------------------------------------------------------------------
SKILL_MGMT_DIRS = {'.backup', '.cache', '.locks', '.temp'}


def _dir_child_names(p):
    """目录下一级子目录名（排除技能管理目录 .backup/.cache/.locks/.temp）。"""
    try:
        if not p.is_dir():
            return set()
        return {c.name for c in p.iterdir()
                if c.is_dir() and c.name not in SKILL_MGMT_DIRS}
    except OSError:
        return set()


def parse_skill_conflicts_arg(arg):
    """'a=keep,b=overwrite' → {name: 'keep'|'overwrite'}；非法项忽略。"""
    out = {}
    for part in (arg or '').split(','):
        part = part.strip()
        if not part or '=' not in part:
            continue
        k, v = part.split('=', 1)
        if v.strip() in ('keep', 'overwrite'):
            out[k.strip()] = v.strip()
    return out


def compute_skill_plan(pkg_names, builtin_names, target_names, choices):
    """Skill 分层合并计划：
    - 系统自带（源 builtinSkills ∪ 目标应用自带名单）：不迁移，保留目标机随应用版本
    - 用户自装：新增到目标；与目标已有同名冲突按用户选择（默认 overwrite=以源机为准）
    - 目标独有用户 skill：保留不动
    返回 {add, overwrite, keep, conflicts, builtinSkipped, targetKept}"""
    pkg, builtin, target = set(pkg_names), set(builtin_names), set(target_names)
    user = pkg - builtin
    conflicts = sorted(user & target)
    overwrite, keep = [], []
    for n in conflicts:
        (keep if choices.get(n) == 'keep' else overwrite).append(n)
    return {
        "add": sorted(user - target),
        "overwrite": overwrite,
        "keep": keep,
        "conflicts": [{"name": n, "action": choices.get(n, 'overwrite')} for n in conflicts],
        "builtinSkipped": sorted(pkg & builtin),
        "targetKept": sorted(target - set(overwrite)),
    }


def refine_skill_backup_plan(plan, acc_cfg, overwrite_names):
    """skills 改为逐 skill 合并后，备份计划同步拆分：
    移除整目录项，仅备份"将被覆盖"的 skill 目录（id 与 moves 的 skill:<名> 对齐，回滚按 id 恢复）。"""
    out = [it for it in plan if it.get('id') != 'config-resources:skills']
    for name in sorted(overwrite_names):
        p = Path(acc_cfg) / 'skills' / name
        if p.is_dir():
            out.append({"id": f"skill:{name}", "source": str(p), "kind": "dir"})
    return out


def compute_config_overwrite(pkg_cfg, acc_cfg):
    """主配置（TeleAgent.jsonc）整体替换的知情清单：
    列出目标独有、将被覆盖丢失的条目（mcp / provider / permission）。用户已选整体替换方案。"""
    out = {"mcpLost": [], "providerLost": [], "permissionLost": []}
    tgt_path = Path(acc_cfg) / 'TeleAgent.jsonc'
    if not tgt_path.is_file() or not isinstance(pkg_cfg, dict):
        return out
    try:
        tgt = json.loads(strip_jsonc(tgt_path.read_text(encoding='utf-8', errors='replace')))
        if not isinstance(tgt, dict):
            return out
    except (OSError, ValueError):
        return out

    def _lost(sec, sub=None):
        t = tgt.get(sec) if sub is None else (tgt.get(sec) or {}).get(sub)
        p = pkg_cfg.get(sec) if sub is None else (pkg_cfg.get(sec) or {}).get(sub)
        if not isinstance(t, dict):
            return []
        pkeys = set(p.keys()) if isinstance(p, dict) else set()
        return sorted(k for k in t.keys() if k not in pkeys)

    out["mcpLost"] = sorted(set(_lost('mcp')) | set(_lost('mcpServers')))
    out["providerLost"] = _lost('provider')
    out["permissionLost"] = sorted(set(_lost('permission')) | set(_lost('permission', 'skill')))
    return out


def strip_jsonc(text):
    """JSONC 去 // 与 /* */ 注释（保守正则）。"""
    import re
    text = re.sub(r'^\s*//.*$', '', text, flags=re.M)
    text = re.sub(r'/\*.*?\*/', '', text, flags=re.S)
    return text


def check_owner_match(manifest):
    """源/目标账号一致性与 ownerKeyVersion。返回 (ok, message, info)。"""
    src = manifest.get('source', {})
    cur = op.get_owner_key_info()
    if not cur:
        return False, "目标设备未找到当前账号，请先登录 TeleAgent 并完成认领", None
    info = {
        "sourceTenantId": src.get('tenantId'), "sourceUserId": src.get('userId'),
        "targetTenantId": cur.get('tenantId'), "targetUserId": cur.get('userId'),
        "sourceOwnerLabel": f"{src.get('tenantId')}/{_mask(src.get('userId'))}",
        "targetOwnerLabel": op.masked_owner_label(cur),
        "ownerKeyVersion": src.get('ownerKeyVersion'),
    }
    if str(src.get('tenantId')) != str(cur.get('tenantId')) or \
            str(src.get('userId')) != str(cur.get('userId')):
        return False, "迁移包属于另一个 TeleAgent 账号，只能导入到同一账号（tenantId + userId 一致），已拒绝导入", info
    kv = str(src.get('ownerKeyVersion') or 'v1')
    if not kv.startswith('v1'):
        return False, f"迁移包 Owner Key 版本（{kv}）无法被当前版本识别，已拒绝导入", info
    return True, "", info


def _mask(uid):
    s = str(uid or '')
    return f"{s[:4]}...{s[-4:]}" if len(s) > 8 else s + '***'


def check_version_compat(manifest):
    """同大版本迁移格式兼容（方案 12.2）。"""
    v = str(manifest.get('migrationFormatVersion', ''))
    if not v.startswith('1.'):
        return False, f"迁移包格式版本 {v} 与当前版本（1.x）不兼容，已拒绝导入。" \
                      f"如需导入请联系支持获取版本转换器"
    return True, ""


def check_owner_ready_target():
    ready, reason = op.is_owner_ready()
    if not ready:
        return False, reason
    ok, msg = op.validate_owner_consistency()
    if not ok:
        return False, msg
    return True, ""


# ---------------------------------------------------------------------------
# 阶段 1：--parse（只读解析）
# ---------------------------------------------------------------------------
def cmd_parse(args):
    pkg = Path(args.package)
    if not pkg.is_file():
        emit({}, errors=[error_item('PKG_NOT_FOUND', f"迁移包不存在: {pkg}", BLOCKING)])
        return
    try:
        with zipfile.ZipFile(pkg) as zf:
            bad = zf.testzip()
            if bad:
                raise zipfile.BadZipFile(f"损坏条目: {bad}")
            manifest = read_zip_json(zf, 'manifest.json')
            # 【防"错密码也通过"】标记加密但无 secrets.enc（历史缺陷包）必须在此识破，
            # 否则 parse 告诉用户"要输密码"，导入却跳过校验——输什么密码都"通过"
            has_secret = 'secrets.enc' in zf.namelist()
    except (zipfile.BadZipFile, KeyError, ValueError):
        emit({}, errors=[error_item('PKG_INVALID', "迁移包损坏或缺少 manifest.json，无法导入", BLOCKING)])
        return

    errors, warnings = [], []
    ok, msg, owner_info = check_owner_match(manifest)
    if not ok:
        errors.append(error_item('OWNER_MISMATCH', msg, BLOCKING))
    ok, msg = check_version_compat(manifest)
    if not ok:
        errors.append(error_item('VERSION_INCOMPAT', msg, BLOCKING))

    domains = [d['name'] for d in manifest.get('dataDomains', []) if d.get('present')]
    workspaces = manifest.get('workspaces', [])
    credential_mode = manifest.get('credentialMode', 'redacted')
    if credential_mode == 'encrypted':
        if has_secret:
            warnings.append(error_item(
                'ENCRYPTED_PACKAGE',
                "该迁移包含加密凭据区（secrets.enc），执行导入时需要输入迁移密码", INFO))
        else:
            warnings.append(error_item(
                'ENCRYPTED_PKG_NO_SECRET',
                "该包标记为加密凭据模式，但包内没有加密凭据区（secrets.enc）：导入不需要迁移密码，"
                "凭据也不会随包迁移，导入后请重新填写模型密钥或完成授权", INFO))

    emit({
        "packagePath": str(pkg),
        "packageSize": human_size(pkg.stat().st_size),
        "exportTime": manifest.get('exportTime'),
        "sourcePlatform": manifest.get('source', {}).get('platform'),
        "crossPlatform": manifest.get('source', {}).get('platform') != sys.platform,
        "ownerMatch": not any(e['code'] == 'OWNER_MISMATCH' for e in errors),
        "ownerInfo": owner_info,
        "domainsInPackage": domains,
        "workspaces": [
            {"stableId": w['stableId'], "name": w['name'], "type": w['type'],
             "sourcePath": w['sourcePath'], "fileCount": w.get('fileCount'),
             "fileTotalSize": human_size(w.get('fileTotalSize', 0)),
             "taskCount": w.get('taskCount')}
            for w in workspaces],
        "unselectedWorkspaceCount": manifest.get('unselectedWorkspaceCount', 0),
        "credentialMode": credential_mode,
        "blobMovedCount": len(manifest.get('blobs', {}).get('moved', [])),
    }, ok=not errors, errors=errors, warnings=warnings)


# ---------------------------------------------------------------------------
# 阶段 2：--precheck（流式校验，零解包零目标写入）
# ---------------------------------------------------------------------------
def cmd_precheck(args, return_data=False):
    pkg = Path(args.package)
    if not pkg.is_file():
        result = ({}, [error_item('PKG_NOT_FOUND', f"迁移包不存在: {pkg}", BLOCKING)], [])
        if return_data:
            return result
        emit({}, errors=result[1])
        return result
    errors, warnings, infos = [], [], []

    ready, reason = check_owner_ready_target()
    if not ready:
        errors.append(error_item('TARGET_NOT_READY', reason, BLOCKING))
        result = ({}, errors, warnings + infos)
        if return_data:
            return result
        emit({}, errors=errors)
        return result

    try:
        with zipfile.ZipFile(pkg) as zf:
            manifest = read_zip_json(zf, 'manifest.json')
            checksums = read_zip_json(zf, 'checksums.json')
    except (zipfile.BadZipFile, KeyError, ValueError):
        errors.append(error_item('PKG_INVALID', "迁移包损坏或缺少元数据文件", BLOCKING))
        result = ({}, errors, warnings + infos)
        if return_data:
            return result
        emit({}, errors=errors)
        return result

    ok, msg, owner_info = check_owner_match(manifest)
    if not ok:
        errors.append(error_item('OWNER_MISMATCH', msg, BLOCKING))
    ok, msg = check_version_compat(manifest)
    if not ok:
        errors.append(error_item('VERSION_INCOMPAT', msg, BLOCKING))

    # --- 流式校验和 ---
    with zipfile.ZipFile(pkg) as zf:
        names = set(zf.namelist())
        declared = set(checksums.keys()) - {'checksums.json'}
        missing = declared - names
        if missing:
            errors.append(error_item('FILE_MISSING',
                                     f"迁移包内容与校验清单不一致（缺 {len(missing)} 个文件），导入被拒绝", BLOCKING))
        bad = []
        total_uncompressed = 0
        for name in sorted(declared & names):
            sha, size = stream_entry_sha(zf, name)
            meta = checksums.get(name, {})
            total_uncompressed += size
            if meta.get('sha256') != sha or meta.get('size') != size:
                bad.append(name)
        if bad:
            errors.append(error_item('CHECKSUM_MISMATCH',
                                     f"有 {len(bad)} 个文件校验失败（包被改动或损坏），导入被拒绝", BLOCKING))

        # --- 数据库一致性（流式解出 DB 到临时文件）---
        db_ok = True
        if CORE_DB_ENTRY in names and not errors:
            fd, tmp_name = tempfile.mkstemp(suffix='.db')
            os.close(fd)
            tmp_db = Path(tmp_name)
            try:
                with zf.open(CORE_DB_ENTRY) as srcf, open(tmp_db, 'wb') as dstf:
                    shutil.copyfileobj(srcf, dstf)
                okc, detail = db_snapshot.integrity_check(tmp_db, frozen=True)
                if not okc:
                    db_ok = False
                    errors.append(error_item('DB_INTEGRITY',
                                             f"迁移包内会话数据库未通过完整性校验（{detail}），导入被拒绝", BLOCKING))
            finally:
                tmp_db.unlink(missing_ok=True)

        # --- 配置可解析性（抽查）---
        for probe in ('data/config-resources/skills-metadata.json',
                      'data/experts/experts-metadata.json'):
            if probe in names:
                try:
                    data = json.loads(zf.read(probe).decode('utf-8'))
                    assert isinstance(data, dict)
                except (ValueError, AssertionError):
                    errors.append(error_item('CONFIG_INVALID',
                                             f"迁移包内配置文件无法解析: {probe}", BLOCKING))

        # --- MCP / Skill 路径扫描 ---
        mcp_findings, skill_findings = [], []
        if 'data/config-resources/TeleAgent.jsonc' in names:
            try:
                cfg = json.loads(strip_jsonc(zf.read('data/config-resources/TeleAgent.jsonc').decode('utf-8')))
                mcp_findings = pt.scan_mcp_paths(cfg)
            except ValueError:
                warnings.append(error_item('CONFIG_PARSE_WARN',
                                           "迁移包内主配置（TeleAgent.jsonc）格式异常，导入后请检查", SKIPPABLE))
        for f in mcp_findings:
            warnings.append(error_item('MCP_PATH', f["message"] + "；无法识别时导入后需修正", SKIPPABLE))

        # --- 包内 skill 名单与主配置（skill 分层合并 + 主配置知情清单用）---
        pkg_cfg = {}
        if 'data/config-resources/TeleAgent.jsonc' in names:
            try:
                _c = json.loads(strip_jsonc(zf.read('data/config-resources/TeleAgent.jsonc').decode('utf-8')))
                pkg_cfg = _c if isinstance(_c, dict) else {}
            except ValueError:
                pkg_cfg = {}
        pkg_skill_names = set()
        for n in names:
            if n.startswith('data/config-resources/skills/'):
                seg = n[len('data/config-resources/skills/'):].split('/', 1)[0]
                if seg and seg not in SKILL_MGMT_DIRS:
                    pkg_skill_names.add(seg)

        # --- 工作空间目标路径规划 ---
    ws_input = parse_ws_paths_arg(args.workspace_paths)
    workspaces = manifest.get('workspaces', [])
    target_default_ws = op.get_default_workspace_dir()
    dr_for_plan = op.get_data_root(strict=True)
    msrc = manifest.get('source', {})
    ws_plan, path_issues, occupied_list = [], [], []
    existing_targets = {w['stableId']: ws_input.get(w['stableId']) for w in workspaces}
    for i, w in enumerate(workspaces):
        suggested, why = pt.suggest_workspace_target(
            w['sourcePath'], w.get('sourcePlatform') or msrc.get('platform'),
            sys.platform,
            default_ws_dir=target_default_ws if w.get('type') == 'default' else None,
            source_default_ws=msrc.get('defaultWorkspacePath'),
            source_home=msrc.get('sourceHome') or pt.derive_source_home(msrc.get('dataRoot')),
            target_home=str(Path.home()),
            source_data_root=msrc.get('dataRoot'),
            target_data_root=str(dr_for_plan))
        target = ws_input.get(w['stableId']) or suggested
        if ws_input.get(w['stableId']):
            source_of_confirm = "用户指定"
        else:
            source_of_confirm = "系统建议"
        issues = pt.detect_path_issues(
            w['sourcePath'], target,
            existing_targets={k: v for k, v in existing_targets.items() if k != w['stableId'] and v},
            target_platform=sys.platform) if target else [{"type": "noTarget", "message": "未指定目标路径"}]
        # 路径问题分流（方案 9.4 三选一）：
        #  - occupied（目标目录非空）：需用户确认选项（新目录/备份后替换/取消），不作为错误，
        #    确认选替换后由 AI 加 --accept-occupied 放行；
        #  - 默认工作空间 occupied 属预期（整体替换策略），降为提示；
        #  - 其他（盘符缺失/保留名/非法字符/长路径/非目录）为硬性问题 → 错误
        for iss in issues:
            if iss['type'] == 'occupied':
                if w.get('type') == 'default':
                    infos.append(error_item(
                        'DEFAULT_WS_REPLACE',
                        f"默认工作空间将整体替换（现有内容会先备份）：{target}", INFO))
                else:
                    occupied_list.append({
                        "stableId": w['stableId'], "name": w['name'], "targetPath": target,
                        "message": iss['message'],
                        "options": ["指定新目标目录", "备份后整体替换（--accept-occupied）", "取消该工作空间"],
                    })
            else:
                path_issues.append({"stableId": w['stableId'], "name": w['name'], **iss})
        ws_plan.append({
            "stableId": w['stableId'], "name": w['name'], "type": w.get('type'),
            "sourcePath": w['sourcePath'], "suggestedTarget": suggested,
            "targetPath": target, "targetSource": source_of_confirm,
            "fileCount": w.get('fileCount'), "fileTotalSize": w.get('fileTotalSize', 0),
            "taskCount": w.get('taskCount'),
        })
    for iss in path_issues:
        errors.append(error_item(
            'PATH_ISSUE',
            f"工作空间「{iss['name']}」目标路径需确认：{iss['message']}。"
            f"请指定新目录 / 选择备份后整体替换 / 取消该工作空间", RECOVERABLE,
            hint={"stableId": iss['stableId']}))

    # --- 磁盘空间 ---
    acc_data = op.get_account_data_root(strict=True)
    acc_cfg = op.get_account_config_root(data_root=None, strict=True)
    selected_domains = [d['name'] for d in manifest.get('dataDomains', []) if d.get('present')]
    ws_targets = [{"stableId": w['stableId'], "targetPath": w['targetPath']} for w in ws_plan]
    plan = bm.build_backup_plan(selected_domains, ws_targets, acc_data, acc_cfg)

    # --- Skill 分层合并计划（系统自带不迁；用户自装新增；同名冲突按用户选择，默认覆盖）---
    builtin_names = set((manifest.get('source', {}) or {}).get('builtinSkills') or []) \
        | set(op.list_builtin_skills())
    if 'config-resources' in selected_domains and not builtin_names:
        warnings.append(error_item(
            'BUILTIN_SKILLS_UNKNOWN',
            "未能探测 TeleAgent 应用安装目录（resources/skills），无法区分系统自带 skill，"
            "包内 skill 将全部迁移；如需排除系统自带请设置环境变量 TELEAGENT_APP_DIR 后重试", SKIPPABLE))
    target_skill_names = _dir_child_names(acc_cfg / 'skills')
    choices = parse_skill_conflicts_arg(getattr(args, 'skill_conflicts', None))
    skill_plan = compute_skill_plan(pkg_skill_names, builtin_names, target_skill_names, choices)
    # skills 整目录替换改为逐 skill 合并后，备份估算同步按"将被覆盖的 skill"计算
    plan = refine_skill_backup_plan(plan, acc_cfg, skill_plan['overwrite'])

    # --- 主配置整体替换知情清单（用户已选方案 A：目标独有条目列出，替换前知情）---
    config_overwrite = compute_config_overwrite(pkg_cfg, acc_cfg)

    backup_est = bm.estimate_backup_size(plan)
    need_staging = total_uncompressed
    tmp_free = shutil.disk_usage(tempfile.gettempdir()).free
    acc_free = shutil.disk_usage(str(acc_data)).free
    if tmp_free < need_staging + SAFETY_MARGIN:
        errors.append(error_item('DISK_SPACE',
                                 f"暂存盘空间不足（需要约 {human_size(need_staging + SAFETY_MARGIN)}，"
                                 f"可用 {human_size(tmp_free)}），请清理临时目录后重试", BLOCKING))
    if acc_free < backup_est + SAFETY_MARGIN:
        errors.append(error_item('DISK_SPACE',
                                 f"账号数据盘空间不足（备份需约 {human_size(backup_est)}，"
                                 f"可用 {human_size(acc_free)}），请清理后重试", BLOCKING))

    data = {
        "packagePath": str(pkg),
        "ownerInfo": owner_info,
        "domainsInPackage": selected_domains,
        "workspacePlan": ws_plan,
        "pathIssues": path_issues,
        "occupiedWorkspaces": occupied_list,
        "backupPlanSize": human_size(backup_est),
        "backupPlanItems": len(plan),
        "stagingNeeded": human_size(need_staging),
        "mcpFindings": mcp_findings,
        "skillPlan": skill_plan,
        "configOverwrite": config_overwrite,
        "dbIntegrityOk": db_ok,
        "dbSchemaVersion": manifest.get('dbSchemaVersion', ''),
        "precheckErrors": errors,
    }
    if return_data:
        return (data, errors, warnings + infos)
    if occupied_list and not getattr(args, 'accept_occupied', False):
        warnings.append(error_item(
            'OCCUPIED_NEED_CONFIRM',
            f"有 {len(occupied_list)} 个工作空间的目标目录已存在非空内容，需用户选择："
            "① 换一个新目录（--workspace-paths 重新指定）② 备份后整体替换（确认后加 --accept-occupied）"
            "③ 取消该工作空间导入", RECOVERABLE,
            hint=occupied_list))
    emit(data, ok=not errors, errors=errors, warnings=warnings + infos)


# ---------------------------------------------------------------------------
# 阶段 3-6：--import（第一段执行）
# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# 阶段 1.5：--verify-password（加密包密码快检，不解压整包）
# ---------------------------------------------------------------------------
def cmd_verify_password(args):
    """加密包导入前 1 秒密码快检（2026-10-26 问题1方案A）。

    背景（TeleAgent-logs-20261024-154450）：导入流程中密码校验发生在
    全量解压+校验和+备份计划构建之后（cmd_import 第 ~200 行），
    错一次密码要白付一整轮解压，重试还得再付一轮（GB 级包 = 数分钟）。
    本模式只从包内单独读出几 KB 的 secrets.enc 跑一次 PBKDF2 派生+解密
    （600k 迭代实测 ≈0.2s），密码对了才值得进入正式导入。

    只读模式：不解压、零写入、不触碰目标数据，任意目录可直接跑。
    注意：快检通过 ≠ 免除正式导入中的解密校验——cmd_import 的
    DECRYPT_FAILED 兜底保持原样（双防线，防两步之间包被替换的极端情形）。
    """
    pkg = Path(args.package)
    if not pkg.is_file():
        emit({}, errors=[error_item('PKG_NOT_FOUND', f"迁移包不存在: {pkg}", BLOCKING)])
        return
    try:
        with zipfile.ZipFile(pkg) as zf:
            # 不做全量 testzip（GB 包 CRC 扫描要几十秒，快检就不再“快”了）；
            # 包完整性是 --parse（步骤1）的职责，本模式只读 manifest 与
            # secrets.enc 两类小成员，zip 损坏时它们读取会抛 BadZipFile
            manifest = read_zip_json(zf, 'manifest.json')
            blob = zf.read('secrets.enc') if 'secrets.enc' in zf.namelist() else None
    except (zipfile.BadZipFile, KeyError, ValueError):
        emit({}, errors=[error_item('PKG_INVALID', "迁移包损坏或缺少 manifest.json，无法校验密码", BLOCKING)])
        return

    credential_mode = manifest.get('credentialMode', 'redacted')
    if credential_mode != 'encrypted' or blob is None:
        # 与 --parse 对 encrypted-no-secret 的判定口径一致：无需密码，如实告知
        emit({"credentialMode": credential_mode, "passwordCheck": "not-needed"},
             warnings=[error_item(
                 'NO_PASSWORD_NEEDED',
                 "该包不需要迁移密码：包内没有加密凭据区（secrets.enc），"
                 "凭据未随包迁移，导入后在新设备重新填写模型密钥/完成授权；无需快检", INFO)])
        return

    if not args.password_stdin:
        emit({}, errors=[error_item(
            'PASSWORD_REQUIRED',
            "快检需要迁移密码：加 --password-stdin（密码经 stdin 传入，不出现在命令行）", RECOVERABLE)])
        return
    password = read_password_stdin()
    if not password:
        emit({}, errors=[error_item(
            'PASSWORD_REQUIRED',
            "未从 stdin 读到密码（60s 超时或空输入）；请重试并经 stdin 传入迁移密码",
            RECOVERABLE)])
        return
    try:
        ch.decrypt_credentials(blob, password)
        del password
    except ch.CredentialError:
        emit({}, errors=[error_item(
            'DECRYPT_FAILED',
            "迁移密码错误或加密数据被改动（快检 1 秒内失败：未解压整包、目标数据未修改）。"
            "请重新提供密码；忘记密码可 --skip-credentials 导入（凭据不恢复）或取消", RECOVERABLE)])
        return
    emit({
        "credentialMode": credential_mode,
        "passwordCheck": "verified",
        "message": "迁移密码正确（快检通过，约 1 秒），可执行正式导入",
    })


def _audit_landing_depth(moves, warn_len=250):
    """审计 moves 的最终落位路径深度（长路径纪律配套，知情不阻断）。

    dir 项经 wp() 深走源树算每个文件的最终落位长度（裸 os.walk 看不见
    >260 的深成员）；file 项直查目标路径。返回 (最深长度, 超限文件数, 最深路径)。
    本技能生成的脚本全程 \\?\\ 长路径不受限，但资源管理器等未开启长路径的
    第三方应用可能无法访问这些文件，故出 PATH_DEPTH_INFO 告知（不阻断）。"""
    max_len, over, deepest = 0, 0, ''
    for mv_it in moves:
        if mv_it.get('kind') != 'dir':
            L = len(str(mv_it.get('to', '')))
            if L > max_len:
                max_len, deepest = L, str(mv_it.get('to', ''))
            if L >= warn_len:
                over += 1
            continue
        src_root = wp(mv_it.get('from', ''))
        dst_base = str(mv_it.get('to', ''))
        if not Path(src_root).is_dir():
            continue
        for dirpath, _dirs, files in os.walk(src_root):
            rel = dirpath[len(src_root):].lstrip('\\')
            for name in files:
                full = dst_base + (('\\' + rel + '\\') if rel else '\\') + name
                L = len(full)
                if L > max_len:
                    max_len, deepest = L, full
                if L >= warn_len:
                    over += 1
    return max_len, over, deepest


def cmd_import(args):
    pkg = Path(args.package)
    if not pkg.is_file():
        emit({}, errors=[error_item('PKG_NOT_FOUND', f"迁移包不存在: {pkg}", BLOCKING)])
        return
    errors, warnings = [], []

    # 旧暂存区告知+清理（中断恢复承诺：发现残留时告知用户；超 24h 自动清理）
    cleanup_stale_staging(IMPORT_STAGING_PREFIX)
    stale_found = list_stale_staging(IMPORT_STAGING_PREFIX)
    if stale_found:
        warnings.append(error_item(
            'STALE_STAGING_FOUND',
            f"发现 {len(stale_found)} 个近期导入暂存目录残留（可能是上次导入中断留下，"
            f"不影响本次导入，占用临时空间约 {human_size(sum(s['sizeBytes'] for s in stale_found))}）；"
            "超过 24 小时后自动清理，也可手动删除",
            INFO, hint=[s['path'] for s in stale_found[:5]]))

    ready, reason = check_owner_ready_target()
    if not ready:
        emit({}, errors=[error_item('TARGET_NOT_READY', reason, BLOCKING)])
        return
    dr = op.get_data_root(strict=True)
    acc_data = op.get_account_data_root(dr, strict=True)
    acc_cfg = op.get_account_config_root(data_root=dr, strict=True)

    # --- 安全解包到隔离暂存区 ---
    try:
        staging, manifest = pb.extract_package_securely(pkg)
    except pb.PackageSecurityError as e:
        emit({}, errors=[error_item(e.code, e.message, BLOCKING, hint=e.items)])
        return

    ok, msg, owner_info = check_owner_match(manifest)
    if not ok:
        shutil.rmtree(wp(staging), ignore_errors=True)
        emit({}, errors=[error_item('OWNER_MISMATCH', msg, BLOCKING)])
        return
    ok, msg = check_version_compat(manifest)
    if not ok:
        shutil.rmtree(wp(staging), ignore_errors=True)
        emit({}, errors=[error_item('VERSION_INCOMPAT', msg, BLOCKING)])
        return

    data_dir = staging / 'data'
    src = manifest.get('source', {})

    # --- 暂存区数据库归一化（兼容历史包，2026-10-19 实机导入缺陷回归）---
    # 旧版导出包可能携带活库 -wal/-shm（im-service 曾带入 2MB 真实未落盘数据）
    # 或快照期垃圾残留（0 字节 wal + shm）。迁移包必须自包含：
    # 先把非空 wal checkpoint 折叠进主库（数据不丢），再删除全部伴随文件——
    # 否则整目录替换会把它们带到目标机，且校验阶段“残留 wal/shm”必失败
    _db_rels = ['core/teleagent.db', 'scheduler/scheduler.db', 'im-service/im-service.db']
    norm_actions, norm_errors = db_snapshot.sweep_known_dbs(data_dir, _db_rels)
    if norm_actions:
        warnings.append(error_item(
            'DB_NORMALIZED',
            f"已归一化包内数据库：清理 {len(norm_actions)} 个伴随文件（-wal/-shm/-journal，"
            f"共 {sum(a.get('foldedBytes', 0) for a in norm_actions)} 字节未落盘数据已折叠进主库）",
            INFO, hint=[a['file'] for a in norm_actions[:5]]))
    if norm_errors:
        shutil.rmtree(wp(staging), ignore_errors=True)
        emit({}, errors=[error_item(
            'DB_NORMALIZE_FAIL',
            f"迁移包内数据库伴随文件处理失败（{norm_errors[0]}），"
            "导入未执行、目标数据未修改；请重新导出迁移包后重试", BLOCKING)])
        return

    # --- 工作空间目标确认（--workspace-paths 必须覆盖全部歧义项）---
    ws_input = parse_ws_paths_arg(args.workspace_paths)
    workspaces = manifest.get('workspaces', [])
    ws_map = {}       # {源工作空间根: 目标根}（DB 路径重写）
    ws_plan = []
    target_default_ws = op.get_default_workspace_dir()
    for w in workspaces:
        target = ws_input.get(w['stableId'])
        if not target:
            suggested, _ = pt.suggest_workspace_target(
                w['sourcePath'], w.get('sourcePlatform') or src.get('platform'),
                sys.platform,
                default_ws_dir=target_default_ws if w.get('type') == 'default' else None,
                source_default_ws=src.get('defaultWorkspacePath'),
                source_home=src.get('sourceHome') or pt.derive_source_home(src.get('dataRoot')),
                target_home=str(Path.home()),
                source_data_root=src.get('dataRoot'),
                target_data_root=str(dr))
            target = suggested
        if not target:
            shutil.rmtree(wp(staging), ignore_errors=True)
            errors.append(error_item('WS_NO_TARGET',
                                     f"工作空间「{w['name']}」未确认目标路径，导入未执行（目标数据未修改）", RECOVERABLE))
            emit({}, errors=errors)
            return
        issues = pt.detect_path_issues(w['sourcePath'], target, target_platform=sys.platform)
        hard = [i for i in issues if i['type'] in
                ('noDrive', 'driveMissing', 'reservedName', 'illegalChar', 'longPath', 'notDir')]
        occupied = [i for i in issues if i['type'] == 'occupied']
        # occupied 确认门槛：默认空间属预期替换；外部空间必须用户显式确认
        # （--accept-occupied），否则阻断——不允许绕过确认直接替换非空目录
        if occupied and w.get('type') != 'default' and not args.accept_occupied:
            shutil.rmtree(wp(staging), ignore_errors=True)
            emit({}, errors=[error_item(
                'OCCUPIED_NOT_CONFIRMED',
                f"工作空间「{w['name']}」的目标目录已存在非空内容（{target}），需要用户确认后才能继续："
                "① 换新目录（重新指定 --workspace-paths）② 确认【备份后整体替换】后加 --accept-occupied 重跑 "
                "③ 取消该工作空间（重新导出时取消勾选或换包）。当前未执行导入，目标数据未修改", RECOVERABLE)])
            return
        # occupied 处理方式：默认空间=整体替换；外部空间需用户指定 target=新目录 或已确认替换
        ws_map[w['sourcePath']] = target
        ws_plan.append({"stableId": w['stableId'], "name": w['name'],
                        "type": w.get('type'), "sourcePath": w['sourcePath'],
                        "targetPath": target,
                        "conflictHandling": ("备份后整体替换" if occupied else "无冲突"),
                        "fileCount": w.get('fileCount'),
                        "fileTotalSize": w.get('fileTotalSize', 0),
                        "taskCount": w.get('taskCount')})
        if hard:
            shutil.rmtree(wp(staging), ignore_errors=True)
            errors.append(error_item(
                'WS_PATH_HARD',
                f"工作空间「{w['name']}」目标路径存在无法通过确认解决的问题"
                f"（{'; '.join(i['message'] for i in hard)}）。请在源设备修正后重新导出，或取消该工作空间导入", BLOCKING))
            emit({}, errors=errors)
            return

    # --- 阶段 4：格式转换与绝对路径重写（暂存区内）---
    # 双映射 A 级隔离（2026-10-19 修订）：
    #   config_map 含 sourceHome（仅限定位类文件/jsonc）；db_map 只含账号/设备根
    #   锚点，dataRoot 映射设备数据根本体 dr（不得用账号根 parent 凑，治 runtimes
    #   错映到 users 层）；DB(part.data 历史)绝不受 sourceHome 改写
    config_map, db_map = pt.build_auto_rewrite_map(
        manifest, acc_data, acc_cfg, device_data_root=dr,
        target_home=str(Path.home()),
        source_home=src.get('sourceHome') or pt.derive_source_home(src.get('dataRoot')))
    fixed, broken, audit = pt.apply_json_rewrites(
        data_dir, config_map=config_map, db_map=db_map, ws_map=ws_map,
        target_cfg_root=acc_cfg,
        source_platform=src.get('platform') or sys.platform,
        target_platform=sys.platform)
    # 功能字段补锚（2026-10-26 终检对称律）：终检 anchors 含 sourceHome，而
    # db_map（A 级隔离）与 ws_map（只含已随包工作区）均不吃源家目录——源家
    # 目录下、非随包工作区的功能路径落进“改不中但终检报红”死区（27163 实测：
    # session.directory 9 行 + jobs.project_path 1 行）。func_extra 只喂功能表
    # 通道，part.data 历史正文禁入不变；同用户名跨机恒等场景返回空 dict。
    func_extra = pt.build_functional_extra(
        src.get('sourceHome') or pt.derive_source_home(src.get('dataRoot')),
        str(Path.home()))
    db_path = data_dir / 'core' / 'teleagent.db'
    db_rewrites = 0
    if db_path.is_file():
        # DB 通道用 db_map：历史会话正文（part.data）不接受 sourceHome 改写；
        # functional_extra 仅进功能表通道（session/project/todo 等重建+全表扫）
        db_rewrites = pt.apply_db_rewrites(db_path, db_map, ws_map,
                                           functional_extra=func_extra)
    # 2026-10-23 整库漏改修复（实测：scheduler.jobs.project_path/prompt 落地后
    # 仍指旧机，定时任务在目标机全部失效）：scheduler / im-service 此前整库
    # 未进 DB 改写管道——只重生了 daemon-state 的 dbPath。与 core 同走
    # db_map + ws_map + 功能补锚 func_extra（jobs.project_path 恰为工作区根时
    # ws_map 精确命中；源家目录下非工作区路径由 func_extra 兜底）。
    # A 级历史隔离同步延伸到两库（2026-10-23 二轮复审补）：历史记录表不改写
    # ——scheduler.job_runs（任务运行历史）与 im-service.im_message（IM 聊天
    # 历史，实机实测存在该表）与 teleagent part/message 同级豁免；功能表
    # （jobs / im_channel_profile）照常改写。
    extra_db_rewrites = {}
    _extra_excl = {'scheduler/scheduler.db': ('job_runs',),
                   'im-service/im-service.db': ('im_message',)}
    for _extra_rel in ('scheduler/scheduler.db', 'im-service/im-service.db'):
        _extra_db = data_dir / _extra_rel
        if _extra_db.is_file():
            _n = db_snapshot.replace_text_paths_all_tables(
                _extra_db, {**func_extra, **db_map, **ws_map},
                exclude_tables=_extra_excl[_extra_rel])
            db_rewrites += _n
            if _n:
                extra_db_rewrites[_extra_rel] = _n
    audit_summary = {
        "residuals": len(audit.get('residuals', [])),
        "residualFiles": [r.get('file') for r in audit.get('residuals', [])[:15]],
        "mixedSeparators": len(audit.get('mixedSeparators', [])),
        "postCheck": len(audit.get('postCheck', [])),
        "postCheckItems": audit.get('postCheck', [])[:30],
        "removed": len(audit.get('removed', [])),
        "removedItems": audit.get('removed', [])[:30],
        "skipped": len(audit.get('skipped', [])),
        "skippedItems": audit.get('skipped', [])[:30],
    }

    # scheduler-daemon-state：dbPath 指向最终目标位置
    sds = data_dir / 'scheduler' / 'scheduler-daemon-state.json'
    if sds.is_file():
        d = read_json_file(sds) or {}
        d['dbPath'] = str(acc_data / 'scheduler' / 'scheduler.db')
        write_json_file(sds, d)

    # --- 阶段 5：暂存校验 ---
    okc, detail = (True, "")
    if db_path.is_file():
        okc, detail = db_snapshot.integrity_check(db_path, frozen=True)
        if not okc:
            shutil.rmtree(wp(staging), ignore_errors=True)
            emit({}, errors=[error_item('DB_INTEGRITY',
                                        f"暂存数据库未通过完整性校验（{detail}），导入未执行，目标数据未修改", BLOCKING)])
            return
    # 工作空间文件数对账
    for w in ws_plan:
        ws_files = data_dir / 'workspaces' / w['stableId'] / 'files'
        _ws_dir_p = Path(wp(ws_files))
        actual = sum(1 for f in _ws_dir_p.rglob('*') if f.is_file()) if _ws_dir_p.is_dir() else 0
        expected = w.get('fileCount') or 0
        if actual != expected:
            warnings.append(error_item(
                'WS_COUNT_DRIFT',
                f"工作空间「{w['name']}」文件数与清单不一致（清单 {expected}，实际 {actual}），已按实际导入", SKIPPABLE))

    # --- 凭据处理 ---
    credential_mode = manifest.get('credentialMode', 'redacted')
    credential_status = "redacted（导入后需重新填写或授权）"
    secrets_enc = staging / 'secrets.enc'
    if credential_mode == 'encrypted' and not secrets_enc.is_file():
        # 【防"错密码也通过"】历史缺陷包：manifest 标 encrypted 但包内无加密区。
        # 老实告知后继续导入（数据本身完好），绝不静默装作没事——原实现静默跳过
        # 整个密码校验块，用户输任何密码都"通过"，输错密码也发现不了凭据没迁上
        warnings.append(error_item(
            'ENCRYPTED_PKG_NO_SECRET',
            "该包标记为加密凭据模式，但包内没有加密凭据区（secrets.enc）：本次不校验"
            "迁移密码，凭据不会随包迁移，导入后请重新填写模型密钥或完成授权", INFO))
        credential_status = "encrypted-no-secret（包内无加密凭据区，未校验密码，凭据需导入后重新填写或授权）"
    if credential_mode == 'encrypted' and secrets_enc.is_file():
        if args.skip_credentials:
            credential_status = "skipped（用户选择不恢复凭据，导入后需重新填写或授权）"
        else:
            password = None
            if args.password_stdin:
                password = read_password_stdin()
            if not password:
                shutil.rmtree(wp(staging), ignore_errors=True)
                emit({}, errors=[error_item(
                    'PASSWORD_REQUIRED',
                    "该迁移包为加密凭据模式，需要迁移密码（经 stdin 传入）。"
                    "若忘记密码可选择【不恢复凭据继续导入】（加 --skip-credentials）或取消导入", RECOVERABLE)])
                return
            try:
                creds = ch.decrypt_credentials(secrets_enc.read_bytes(), password)
                del password
                for name in (ch.CREDENTIAL_FILE, ch.MCP_CREDENTIAL_FILE):
                    if name in creds:
                        write_json_file(data_dir / 'core' / name, creds[name])
                credential_status = "encrypted-restored（凭据已恢复，请导入后验证可用性）"
            except ch.CredentialError:
                shutil.rmtree(wp(staging), ignore_errors=True)
                emit({}, errors=[error_item(
                    'DECRYPT_FAILED',
                    "迁移密码错误或加密数据被改动，凭据不恢复。可选择【不恢复凭据继续导入】"
                    "（重新执行并加 --skip-credentials）或取消导入（目标数据未修改）", RECOVERABLE)])
                return

    # --- 脱敏伪凭据识别（生成 moves 前）：包内若是脱敏占位凭据，绝不落位到目标，
    #     否则服务端启动读取非法值打不开。覆盖：历史 redacted 包 + 加密包 skip-credentials。
    skip_cred_files = []
    for _cf in (ch.CREDENTIAL_FILE, ch.MCP_CREDENTIAL_FILE):
        if _is_redacted_credential(data_dir / 'core' / _cf):
            skip_cred_files.append(_cf)
    if skip_cred_files:
        warnings.append(error_item(
            'CREDENTIALS_SKIPPED',
            f"迁移包内 {', '.join(skip_cred_files)} 为脱敏占位内容，已跳过落位"
            "（凭据文件不随包迁移）。导入完成后请在新设备重新填写模型密钥或完成授权",
            INFO))

    # --- 备份计划 / 替换清单 / 校验清单 ---
    selected_domains = [d['name'] for d in manifest.get('dataDomains', []) if d.get('present')]
    ws_targets = [{"stableId": w['stableId'], "targetPath": w['targetPath']} for w in ws_plan]
    backup_plan = bm.build_backup_plan(selected_domains, ws_targets, acc_data, acc_cfg)

    # --- Skill 分层合并（系统自带不迁；用户自装逐个落位；同名冲突按用户选择）---
    builtin_names = set(src.get('builtinSkills') or []) | set(op.list_builtin_skills())
    pkg_skill_names = _dir_child_names(data_dir / 'config-resources' / 'skills')
    target_skill_names = _dir_child_names(acc_cfg / 'skills')
    choices = parse_skill_conflicts_arg(getattr(args, 'skill_conflicts', None))
    skill_plan = compute_skill_plan(pkg_skill_names, builtin_names, target_skill_names, choices)
    if 'config-resources' in selected_domains and not builtin_names:
        warnings.append(error_item(
            'BUILTIN_SKILLS_UNKNOWN',
            "未能探测 TeleAgent 应用安装目录（resources/skills），无法区分系统自带 skill，"
            "包内 skill 将全部迁移；如需排除系统自带请设置环境变量 TELEAGENT_APP_DIR 后重试", SKIPPABLE))
    # skills 从整目录替换改为逐 skill 后，备份计划同步拆分：只备份将被覆盖的 skill 目录
    backup_plan = refine_skill_backup_plan(backup_plan, acc_cfg, skill_plan['overwrite'])

    # 归一化后防回归清扫：格式转换/路径重写阶段可能再次产生伴随文件
    # （读写连接关闭时的清理在 Windows 有被杀软/索引器卡掉的竞态），
    # moves 生成前再扫一遍兜底，仍失败则阻断导入
    _re_sweep, _re_errors = db_snapshot.sweep_known_dbs(data_dir, _db_rels, fold=False)
    if _re_sweep:
        warnings.append(error_item('DB_SIDEFILES_SWEPT',
                                   f"已清理暂存区 {len(_re_sweep)} 个数据库伴随文件", INFO))
    if _re_errors:
        shutil.rmtree(wp(staging), ignore_errors=True)
        emit({}, errors=[error_item(
            'DB_NORMALIZE_FAIL',
            f"暂存区数据库伴随文件清理失败（{_re_errors[0]}），导入未执行、目标数据未修改", BLOCKING)])
        return

    moves = []
    blob_root = dr / 'blob_storage'

    def m(mid, frm, to, kind, merge=False):
        moves.append({"id": mid, "from": str(frm), "to": str(to),
                      "kind": kind, **({"merge": True} if merge else {})})

    if 'core' in selected_domains:
        m('core:teleagent.db-wal', '', acc_data / 'teleagent.db-wal', 'cleanup')
        m('core:teleagent.db-shm', '', acc_data / 'teleagent.db-shm', 'cleanup')
        if (data_dir / 'core' / 'teleagent.db').is_file():
            m('core:teleagent.db', data_dir / 'core' / 'teleagent.db', acc_data / 'teleagent.db', 'file')
        for d in ('storage', 'tool-output', 'state'):
            if (data_dir / 'core' / d).is_dir():
                m(f'core:{d}', data_dir / 'core' / d, acc_data / d, 'dir')
        for f in ('auth.json', 'mcp-auth.json'):
            if f in skip_cred_files:
                continue  # 脱敏伪凭据不落位（服务端会解析失败），见上方 CREDENTIALS_SKIPPED
            if (data_dir / 'core' / f).is_file():
                m(f'core:{f}', data_dir / 'core' / f, acc_data / f, 'file')
        for gd in (data_dir / 'core' / 'blobs').glob('*') if (data_dir / 'core' / 'blobs').is_dir() else []:
            m(f'core:blob:{gd.name}', gd, blob_root / gd.name, 'dir', merge=True)
    # 替换项 id 与 backup_manager.build_backup_plan 的 id 保持完全一致（域名全名前缀），
    # 否则自动回滚按 id 交叉查备份时会把已备份项误判为"新增"直接删除目标（数据丢失）。
    if 'config-resources' in selected_domains:
        if (data_dir / 'config-resources' / 'TeleAgent.jsonc').is_file():
            m('config-resources:TeleAgent.jsonc', data_dir / 'config-resources' / 'TeleAgent.jsonc',
              acc_cfg / 'TeleAgent.jsonc', 'file')
        # skills：逐 skill 合并落位（不再整目录替换）——系统自带保留目标应用版；
        # 新机独有用户 skill 保留不动；同名冲突按用户选择（默认以源机为准覆盖）
        pkg_skills_dir = data_dir / 'config-resources' / 'skills'
        for name in sorted(set(skill_plan['add']) | set(skill_plan['overwrite'])):
            m(f'skill:{name}', pkg_skills_dir / name, acc_cfg / 'skills' / name, 'dir')
        for d in ('plugins', 'tools', 'extension-deps'):
            if (data_dir / 'config-resources' / d).is_dir():
                m(f'config-resources:{d}', data_dir / 'config-resources' / d, acc_cfg / d, 'dir')
        for f in ('model-catalog.json', 'user-agent-config.json', 'skills-metadata.json'):
            if (data_dir / 'config-resources' / f).is_file():
                m(f'config-resources:{f}', data_dir / 'config-resources' / f, acc_data / f, 'file')
    if 'experts' in selected_domains:
        if (data_dir / 'experts' / 'experts').is_dir():
            m('experts:experts', data_dir / 'experts' / 'experts', acc_cfg / 'experts', 'dir')
        if (data_dir / 'experts' / 'expert-avatars').is_dir():
            m('experts:expert-avatars', data_dir / 'experts' / 'expert-avatars',
              acc_cfg / 'expert-avatars', 'dir')
        for f in ('experts-metadata.json', 'experts-sessions.json'):
            if (data_dir / 'experts' / f).is_file():
                m(f'experts:{f}', data_dir / 'experts' / f, acc_data / f, 'file')
    if 'memory' in selected_domains and (data_dir / 'memory').is_dir():
        m('memory:memory', data_dir / 'memory', acc_data / 'memory', 'dir')
    if 'scheduler' in selected_domains and (data_dir / 'scheduler').is_dir():
        m('scheduler:scheduler', data_dir / 'scheduler', acc_data / 'scheduler', 'dir')
    if 'im-service' in selected_domains and (data_dir / 'im-service').is_dir():
        m('im-service:im-service', data_dir / 'im-service', acc_data / 'im-service', 'dir')

    # 工作空间（最后一个大块，先于 ui-state）
    for w in ws_plan:
        ws_files = data_dir / 'workspaces' / w['stableId'] / 'files'
        if ws_files.is_dir():
            m(f"workspace:{w['stableId']}", ws_files, Path(w['targetPath']), 'dir')
        ws_blobs = data_dir / 'workspaces' / w['stableId'] / 'blobs'
        if ws_blobs.is_dir():
            for gd in ws_blobs.glob('*'):
                m(f"workspace:{w['stableId']}:blob:{gd.name}", gd, blob_root / gd.name, 'dir', merge=True)

    # 未知项追加（目标已存在同名文件时必须先备份——整体替换原则，不裸覆盖）
    # 长路径防御：深项遍历经 wp()，但 moves/备份记录保持普通路径
    unk = data_dir / 'unknown'
    unk_p = Path(wp(unk))
    if unk_p.is_dir():
        for item in unk_p.rglob('*'):
            if item.is_file():
                rel = item.relative_to(unk_p)
                m(f"unknown:{rel.as_posix()}", unk / rel, acc_data / rel, 'file')
                if Path(wp(acc_data / rel)).exists():
                    backup_plan.append({"id": f"unknown:{rel.as_posix()}",
                                        "source": str(acc_data / rel), "kind": "file"})

    # ui-state（最后，文件级落位）
    if 'ui-state' in selected_domains:
        ui_dir = data_dir / 'ui-state'
        if (ui_dir / 'onboarding.json').is_file():
            m('ui-state:onboarding.json', ui_dir / 'onboarding.json', acc_data / 'onboarding.json', 'file')
        if (ui_dir / 'skills-dismissed-updates.json').is_file():
            m('ui-state:skills-dismissed-updates.json', ui_dir / 'skills-dismissed-updates.json',
              acc_data / 'skills-dismissed-updates.json', 'file')
        if (ui_dir / 'session-status.json').is_file():
            m('ui-state:state/session-status.json', ui_dir / 'session-status.json',
              acc_data / 'state' / 'session-status.json', 'file')
        if (ui_dir / 'deleted-session-ids.json').is_file():
            m('ui-state:state/deleted-session-ids.json', ui_dir / 'deleted-session-ids.json',
              acc_data / 'state' / 'deleted-session-ids.json', 'file')

    # 校验清单
    db_verify, dir_verify = [], []
    if (data_dir / 'core' / 'teleagent.db').is_file():
        db_verify.append(str(acc_data / 'teleagent.db'))
    if 'scheduler' in selected_domains and (data_dir / 'scheduler' / 'scheduler.db').is_file():
        db_verify.append(str(acc_data / 'scheduler' / 'scheduler.db'))
    if 'im-service' in selected_domains and (data_dir / 'im-service' / 'im-service.db').is_file():
        db_verify.append(str(acc_data / 'im-service' / 'im-service.db'))
    for w in ws_plan:
        expected = max(1, int(w.get('fileCount') or 1))
        dir_verify.append({"path": w['targetPath'], "minFiles": expected})

    # 定时任务双设备风险（读暂存 scheduler.db）
    enabled_jobs = []
    sdb = data_dir / 'scheduler' / 'scheduler.db'
    if sdb.is_file():
        try:
            conn = db_snapshot.connect_frozen(sdb)
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            # 2026-10-23 修复：实机表名为 jobs（复数），旧代码查 'job' 永不命中，
            # 导致 JOBS_STAY_ENABLED 警告从未生效过。
            _jt = None
            for _cand in ('jobs', 'job'):
                if _cand in tables:
                    _jt = _cand
                    break
            if _jt:
                cols = {r[1] for r in conn.execute(f"PRAGMA table_info({_jt})")}
                if 'enabled' in cols:
                    enabled_jobs = [r[0] for r in conn.execute(
                        f"SELECT name FROM {_jt} WHERE enabled=1").fetchall()]
            conn.close()
        except sqlite3.Error:
            pass
    if enabled_jobs:
        warnings.append(error_item(
            'JOBS_STAY_ENABLED',
            f"导入后将保持启用的定时任务 {len(enabled_jobs)} 个"
            f"（{', '.join(enabled_jobs[:5])}{'...' if len(enabled_jobs) > 5 else ''}），"
            "可能在目标设备继续执行；若源设备仍启用，请关闭其中一台避免重复执行", INFO))

    # --- 阶段 6：生成生效脚本（workDir 在 DataRoot 下，与账号同卷便于 rename）---
    ts = time.strftime('%Y%m%d-%H%M%S')
    work_dir = dr / 'migration-work' / ts
    backup_dir = bm.new_backup_dir(dr)
    from migration_crypto import sha256_file
    # --- 路径残留终检参数（2026-10-23；模板 do_residue_verify 消费）---
    # anchors = 源侧四类根的多形态（原样 + 正斜杠）；probe 恒等场景（同用户名
    # 跨机）不传入，防把自己家目录判成残留；scanRoot 限账号数据根——
    # 不扫设备层/工作区（用户文件里的库含旧路径属正常，不属导入残留）。
    residue_anchors = []
    for _base in (src.get('dataRoot'), src.get('accountDataRoot'),
                  src.get('accountConfigRoot')):
        if _base:
            residue_anchors += [str(_base), str(_base).replace('\\', '/')]
    for w in ws_plan:
        residue_anchors += [str(w['sourcePath']),
                            str(w['sourcePath']).replace('\\', '/')]
    _sh_src = src.get('sourceHome') or pt.derive_source_home(src.get('dataRoot'))
    if _sh_src and str(Path.home()) != _sh_src:
        residue_anchors += [str(_sh_src), str(_sh_src).replace('\\', '/')]
    _residue_text_files = [str(acc_cfg / f) for f in (
        'TeleAgent.jsonc', 'skills-metadata.json', 'experts-metadata.json',
        'model-catalog.json', 'user-agent-config.json')] + \
        [str(acc_data / f) for f in (
            'skills-metadata.json', 'experts-metadata.json')] + \
        [str(acc_data / 'scheduler' / 'scheduler-daemon-state.json')]
    # 注：experts-sessions.json 是专家会话历史记录（A 级隔离同类）——含旧机
    # 家目录引用属设计内行为，不进红灯清单（二轮复审修正，防正式导入误报）
    _residue_probes = [x for x in (
        _sh_src if _sh_src and str(Path.home()) != _sh_src else None,
        src.get('dataRoot') if src.get('dataRoot') and str(dr) != src.get('dataRoot') else None
    ) if x]
    params = {
        "version": 1,
        "generatedAt": time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
        "nonInteractive": bool(os.environ.get('MIGRATION_TEST_MODE') == '1'),
        "processNames": (os.environ['MIGRATION_TEST_PROCESS_NAMES'].split(',')
                         if os.environ.get('MIGRATION_TEST_PROCESS_NAMES')
                         else sc.TELEAGENT_PROCESS_NAMES),
        "processWaitTimeoutSec": 120,
        "occupancyRoots": [w['targetPath'] for w in ws_plan] + [str(acc_data / 'tool-output')],
        "stagingDir": str(staging),
        "workDir": str(work_dir),
        "stateFile": str(work_dir / 'migration-state.json'),
        "backupDir": str(backup_dir),
        "backupPlan": backup_plan,
        "moves": moves,
        "dbVerify": db_verify,
        "dirVerify": dir_verify,
        "residueAnchors": residue_anchors,
        "residueScanRoot": str(acc_data),
        "residueScanSkipDirs": ['tool-output', 'log', 'logs',
                                'playwright-mcp', 'blob_storage'],
        "residueDeviceRoot": str(dr),
        "residueExemptTables": {
            "teleagent.db": ["part", "message"],
            "scheduler/scheduler.db": ["job_runs"],
            "im-service/im-service.db": ["im_message"]},
        "residueTextFiles": _residue_text_files,
        "residueProbes": _residue_probes,
        "pathAudit": audit.get('postCheck', []),
        "pathAuditSkipped": audit.get('skipped', []),
        "pathAuditRemoved": audit.get('removed', []),
        "manifestChecksum": f"sha256:{sha256_file(pkg)}",
        "reportPrelude": {
            "importTime": time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
            "ownerLabel": op.masked_owner_label(),
            "sourceOwnerLabel": owner_info.get('sourceOwnerLabel') if owner_info else None,
            "ownerMatch": True,
            "replacedDomains": selected_domains,
            "workspaces": ws_plan,
            "credentialMode": credential_mode,
            "credentialStatus": credential_status,
            "pathRewrites": {"autoFixed": fixed[:50], "needsManual": broken[:50],
                             "dbRewrites": db_rewrites, "dbRewritesByDb": extra_db_rewrites,
                             "audit": audit_summary},
            "credentialSkipped": skip_cred_files,
            "dbNormalized": norm_actions,
            "skillMerge": skill_plan,
            "rollbackScript": str(work_dir / 'rollback_migration.py'),
            "enabledJobs": enabled_jobs,
            "sourcePackage": str(pkg),
        },
        "finalReminders": [
            "重启后请检查模型与 Skill 配置是否可用",
            "凭据文件不随包迁移：模型密钥/授权需在新设备重新填写；MCP 命令路径失效项见导入报告",
            "请确认各工作空间文件可在目标路径正常访问",
        ] + (["IM 渠道如显示未连接属预期，需重新授权"] if 'im-service' in selected_domains else []),
        "logFile": str(work_dir / 'apply-run.log'),
    }
    # --- 长路径落位审计（2026-10-24 实机缺陷同因；知情不阻断）---
    # 最终落位 ≥250 字符的文件：脚本自身长路径模式可正常落位，但未开启
    # 长路径的第三方应用（资源管理器等）可能无法访问，提前告知用户
    _max_len, _over, _deepest = _audit_landing_depth(moves)
    if _over:
        warnings.append(error_item(
            'PATH_DEPTH_INFO',
            f"导入数据中有 {_over} 个文件最终路径 ≥250 字符（最深 {_max_len} 字符）。"
            "迁移脚本本身支持任意长度（长路径模式），但资源管理器等未开启长路径的"
            "软件可能无法访问这些文件；如遇访问问题可缩短工作空间/目标路径后重导",
            INFO, hint=[_deepest]))
    try:
        files = make_apply_script.generate(work_dir, params, data_root=dr)
    except ValueError as e:
        # 源头结构校验失败：不产出任何生效脚本，按 JSON errors 上报（不裸崩）
        shutil.rmtree(wp(staging), ignore_errors=True)
        emit({}, errors=[error_item('PARAMS_INVALID', f"生效脚本参数校验失败: {e}", BLOCKING)])
        return

    # --- 阶段 6b：同步生成回滚脚本（用户想撤销导入时双击即用，模板固定逻辑不临场写）---
    rollback_params = {}
    try:
        rollback_params = make_rollback_script.build_rollback_params(params)
        rollback_files = make_rollback_script.generate(work_dir, rollback_params, data_root=dr)
    except ValueError as e:
        shutil.rmtree(wp(staging), ignore_errors=True)
        emit({}, errors=[error_item('ROLLBACK_PARAMS_INVALID', f"回滚脚本参数校验失败: {e}", BLOCKING)])
        return

    # --- 第一道防线：预占用检测（告知用户退出前先关哪些文件）---
    pre_occupied = []
    for root in params['occupancyRoots']:
        occ = sc.detect_workspace_occupancy(Path(root))
        pre_occupied += occ['lockedFiles']
    if pre_occupied:
        warnings.append(error_item(
            'PRE_OCCUPIED',
            "以下文件当前被其他程序占用，退出 TeleAgent 前请先关闭（否则第二阶段会等待）：",
            INFO, hint=[it['path'] for it in pre_occupied[:15]]))

    emit({
        "applyScript": str(work_dir / 'apply_migration.py'),
        "launcher": str(next(f for f in files if f.name.startswith('开始迁移'))),
        "rollbackScript": str(work_dir / 'rollback_migration.py'),
        "rollbackLauncher": str(next(f for f in rollback_files if f.name.startswith('回滚迁移'))),
        "restorePlanItems": len(rollback_params.get('restorePlan', [])),
        "stateFile": params['stateFile'],
        "backupDir": str(backup_dir),
        "backupPlanItems": len(backup_plan),
        "backupEstimate": human_size(bm.estimate_backup_size(backup_plan)),
        "moveItems": len(moves),
        "dbVerify": db_verify,
        "workspacePlan": ws_plan,
        "credentialStatus": credential_status,
        "pathRewrites": {"autoFixed": len(fixed), "needsManual": len(broken),
                          "manualItems": broken[:10], "dbRewrites": db_rewrites,
                          "audit": audit_summary},
        "credentialSkipped": skip_cred_files,
        "enabledJobsAfterImport": enabled_jobs,
        "instructions": [
            "1. 先运行只读预检：python apply_migration.py --preflight（AI 代跑），检查项全部通过后再继续",
            "2. 关闭预检/占用提示中列出的文件（如有）",
            # 2026-10-26 平台化退出话术：原 Windows 托盘话术对 mac/Linux 用户是错误心智
            # （mac 点窗口红叉不算退出），是实机“按 R 永远过不去”卡死的诱因之一
            ("3. 完全退出 TeleAgent（Windows：含系统托盘图标）" if sys.platform == 'win32'
             else "3. 完全退出 TeleAgent（macOS：⌘Q 退出，点窗口红叉不算退出）" if sys.platform == 'darwin'
             else "3. 完全退出 TeleAgent（Linux：含系统托盘）"),
            f"4. 双击运行：{next(f for f in files if f.name.startswith('开始迁移')).name}（位于 {work_dir}）",
            "5. 脚本完成替换并校验后，自行打开 TeleAgent 查看结果",
            f"6. 如需撤销导入回到导入前：双击 {next(f for f in rollback_files if f.name.startswith('回滚迁移')).name}（位于 {work_dir}，需先退出 TeleAgent）",
            "7. 若双击后报“TeleAgent 相关进程仍在运行”且反复出现：按 Y 可结束残留进程后继续（脚本内逃生门）",
            "注意：执行导入的当前会话记录不保留（随旧数据进入备份目录）；关闭脚本窗口=安全取消，可重新双击断点续跑",
            "注意：若双击脚本无任何窗口/报错，请把 migration-work 目录下的 apply-run.log 发给 AI（脚本每次启动都会留痕）",
        ],
    }, ok=True, warnings=warnings)


# ---------------------------------------------------------------------------
# --report
# ---------------------------------------------------------------------------
def cmd_report(args):
    base = bm.backup_base_dir()
    reports = sorted(base.glob('*/import-report.json')) if base else []
    if not reports:
        emit({}, errors=[error_item('NO_REPORT', "尚未找到任何导入报告（未执行过导入或首次未完成）", BLOCKING)])
        return
    latest = reports[-1]
    data = read_json_file(latest)
    if not data:
        emit({}, errors=[error_item('REPORT_CORRUPT', "导入报告无法读取", BLOCKING)])
        return
    # 2026-10-26 远程定性能力：回读第二段执行日志尾部——用户在应用里跑一次
    # --report，AI 即可看到 mac/Linux 现场第二段到底发生了什么（boot 痕迹、
    # 进程检测白盒清单、探测报错），不再依赖用户手动导日志包。
    # 候选顺序（复审修正：apply-run.log 在 migration-work/ 下，不在备份目录）：
    # 报告 workDir → 报告 stateFile 同目录 → 备份目录兜底；旧版报告无键 → 空
    run_log_tail = []
    candidates = []
    if data.get('workDir'):
        candidates.append(Path(data['workDir']) / 'apply-run.log')
    if data.get('stateFile'):
        candidates.append(Path(data['stateFile']).parent / 'apply-run.log')
    candidates.append(Path(latest).parent / 'apply-run.log')
    for candidate in candidates:
        if Path(candidate).is_file():
            try:
                lines = Path(candidate).read_text(encoding='utf-8', errors='replace').splitlines()
                run_log_tail = lines[-30:]
            except OSError:
                pass
            break
    emit({"reportPath": str(latest), "report": data,
          "runLogTail": run_log_tail}, ok=True)


# ---------------------------------------------------------------------------
# --rollback <备份目录>（手动撤销：用户导入成功后想恢复导入前状态）
# 复用备份目录内 backup-plan.json + 各安全名备份，一键恢复到原始位置。
# ---------------------------------------------------------------------------
def cmd_rollback(args):
    backup_dir = Path(args.rollback)
    if not backup_dir.is_dir():
        emit({}, errors=[error_item('ROLLBACK_BACKUP_MISSING',
                                    f"未找到备份目录: {backup_dir}。请传入导入报告中 backupPath 指向的目录", BLOCKING)])
        return
    plan = read_json_file(backup_dir / 'backup-plan.json')
    if not isinstance(plan, dict) or 'plan' not in plan:
        emit({}, errors=[error_item('ROLLBACK_PLAN_MISSING',
                                    f"备份目录缺少 backup-plan.json（{backup_dir}），无法回滚", BLOCKING)])
        return

    # 1) 进程退出检测（回滚需替换目标数据，不能在应用运行时进行）
    running = sc.list_running_teleagent_processes()
    if running:
        emit({}, errors=[error_item('ROLLBACK_APP_RUNNING',
                                    f"TeleAgent 仍在运行（{', '.join(running)}），请先完全退出应用后再回滚，"
                                    "否则可能损坏数据", BLOCKING)])
        return

    # 1.5) 恢复前清理目标侧已知 DB 的 -wal/-shm：file 型恢复只覆盖主库，
    #      残留的旧 wal 配恢复回来的 db 会让应用打不开（经典"回滚后打不开"元凶）；
    #      fold=True 把目标态 wal 数据折进主库再删（该数据将被回滚覆盖，等价安全丢弃）
    db_paths = []
    for item in (plan.get('plan') or []):
        src = Path(item.get('source', ''))
        if item.get('kind') == 'file' and src.name in ('teleagent.db', 'scheduler.db', 'im-service.db'):
            db_paths.append(src)
        elif item.get('kind') == 'dir' and src.name in ('scheduler', 'im-service'):
            db_paths.append(src / (src.name + '.db'))
    swept, sweep_errors = [], []
    for dbp in db_paths:
        acts, errs = db_snapshot.clean_db_sidefiles(dbp, fold=True)
        swept += acts
        sweep_errors += errs
    if sweep_errors:
        emit({}, errors=[error_item(
            'ROLLBACK_SIDEFILE_FAIL',
            f"目标侧数据库伴随文件清理失败（{'；'.join(sweep_errors[:2])}），"
            "未执行回滚、目标数据未修改；请手动删除对应 -wal/-shm 后重试", BLOCKING)])
        return

    # 2) 执行恢复（backup_manager.restore_backup 复用）
    result = bm.restore_backup(backup_dir)
    ok = not result['failed']

    # 2.5) 恢复后校验：库可读且完整 + 无伴随文件残留（历史备份 dir 型可能带回 wal/shm，
    #      归一化折叠保数据后清理，与回滚模板同逻辑）
    db_problems = []
    for dbp in db_paths:
        if not dbp.is_file():
            continue
        acts, errs = db_snapshot.clean_db_sidefiles(dbp, fold=True)
        if acts:
            swept += acts
        if errs:
            db_problems += errs
        try:
            okc, detail = db_snapshot.integrity_check(dbp, frozen=True)
            if not okc:
                db_problems.append(f"{dbp}: {detail}")
        except sqlite3.Error as e:
            db_problems.append(f"{dbp}: {e}")
        for suffix in ('-wal', '-shm'):
            if Path(str(dbp) + suffix).is_file():
                db_problems.append(f"残留 {suffix}: {dbp}{suffix}")
    if db_problems:
        ok = False
        result['failed'].extend([{"id": "verify", "error": p} for p in db_problems])

    # 3) 写回滚报告
    rollback_report = {
        "rollbackTime": time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
        "backupDir": str(backup_dir),
        "restored": result['restored'],
        "failed": result['failed'],
        "dbSidefilesSwept": swept,
        "result": "success" if ok else "partial",
        "note": "已把目标设备恢复到本次导入前的状态（从导入备份恢复）；设备类文件不参与回滚",
    }
    write_json_file(backup_dir / 'rollback-report.json', rollback_report)

    emit({"backupDir": str(backup_dir), "restoredCount": len(result['restored']),
          "failed": result['failed'], "rollbackReport": str(backup_dir / 'rollback-report.json')},
         ok=ok,
         errors=[] if ok else [error_item('ROLLBACK_PARTIAL',
                                          f"部分项未能恢复（{len(result['failed'])} 项），详情见回滚报告；"
                                          f"备份仍保留在 {backup_dir} 可手动恢复", BLOCKING)])


# ---------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description='TeleAgent 设备迁移技能 · 导入引擎')
    ap.add_argument('pkg', nargs='?', help='迁移包路径（位置参数，也可用 --package）')
    ap.add_argument('--parse', action='store_true')
    ap.add_argument('--verify-password', action='store_true',
                    help='密码快检：只读包内 secrets.enc 试解（约1秒，不解压零写入），'
                         '密码正确再进入正式导入；需配合 --password-stdin')
    ap.add_argument('--precheck', action='store_true')
    ap.add_argument('--import', dest='do_import', action='store_true')
    ap.add_argument('--report', action='store_true')
    ap.add_argument('--package')
    ap.add_argument('--workspace-paths', help='ws-stableId=目标路径,多个逗号分隔')
    ap.add_argument('--skill-conflicts',
                    help='同名 skill 冲突逐项选择：名字=keep|overwrite，多个逗号分隔；'
                         '未指定的同名冲突默认 overwrite（以源机为准覆盖）')
    ap.add_argument('--password-stdin', action='store_true')
    ap.add_argument('--skip-credentials', action='store_true')
    ap.add_argument('--accept-occupied', action='store_true',
                    help='用户已确认对目标非空目录【备份后整体替换】后传入；未传时外部空间 occupied 阻断')
    ap.add_argument('--confirm', action='store_true', help='最终确认（必须显式传入才执行导入）')
    ap.add_argument('--rollback', metavar='备份目录',
                    help='手动撤销：把导入备份恢复到导入前状态（需先退出 TeleAgent）')
    args = ap.parse_args()
    if args.pkg and not args.package:
        args.package = args.pkg
    if args.rollback:
        cmd_rollback(args)
    elif args.parse:
        if not args.package:
            emit({}, errors=[error_item('NO_PACKAGE', "需要 --package", BLOCKING)])
            return
        cmd_parse(args)
    elif args.verify_password:
        if not args.package:
            emit({}, errors=[error_item('NO_PACKAGE', "需要 --package", BLOCKING)])
            return
        cmd_verify_password(args)
    elif args.precheck:
        if not args.package:
            emit({}, errors=[error_item('NO_PACKAGE', "需要 --package", BLOCKING)])
            return
        cmd_precheck(args)
    elif args.do_import:
        if not args.package:
            emit({}, errors=[error_item('NO_PACKAGE', "需要 --package", BLOCKING)])
            return
        if not args.confirm:
            emit({}, errors=[error_item('NOT_CONFIRMED',
                                        "导入需用户最终确认后由 AI 加 --confirm 执行", BLOCKING)])
            return
        cmd_import(args)
    elif args.report:
        cmd_report(args)
    else:
        emit({"usage": "--parse --package <zip> | --verify-password --package <zip> [--password-stdin] "
                       "| --precheck --package <zip> [--workspace-paths ...] "
                       "| --import --package <zip> --workspace-paths ... [--password-stdin] "
                       "[--skip-credentials] --confirm | --rollback <备份目录> | --report"}, ok=False)


if __name__ == '__main__':
    main()
