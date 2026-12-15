# -*- coding: utf-8 -*-
"""
export_engine.py —— 导出引擎（方案 6 章）
子命令：
  --precheck                前置校验（就绪/Owner 自洽/旧版无主数据/活动会话清单）
  --scan                    扫描数据域与工作空间，输出清单 JSON（含未知项/风险提示）
  --export                  执行导出（热备份→裁剪快照→复制→凭据→打包→自校验）
  --report --package <zip>  读取导出报告
零接口：全程不暂停服务（SQLite backup API 热备份）；
所有操作在隔离暂存区完成，中断不留半成品、不影响源数据。
"""
import sys
import os
import json
import time
import shutil
import sqlite3
import argparse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import (emit, error_item, BLOCKING, RECOVERABLE, SKIPPABLE, INFO,
                    normalize_path, norm_key, is_within, same_path,
                    new_staging, cleanup_stale_staging, list_stale_staging,
                    stable_copy, human_size, wp,
                    is_copy_or_backup_file, tree_should_exclude,
                    read_json_file, write_json_file,
                    EXPORT_STAGING_PREFIX, MIGRATION_FORMAT_VERSION)
import owner_paths as op
import db_snapshot
import workspace_binder as wb
import credential_handler as ch
import package_builder as pb
from migration_crypto import sha256_file

# ---------------------------------------------------------------------------
# 数据域定义（方案 4.1 / 校准表 §2；ui-state 默认不选）
# ---------------------------------------------------------------------------
DOMAIN_KEYS = ["core", "config-resources", "experts", "memory",
               "scheduler", "im-service", "ui-state"]
DEFAULT_SELECTED = {k: True for k in DOMAIN_KEYS}
DEFAULT_SELECTED["ui-state"] = False  # 页面状态域默认不选中（方案 4.1）

CFG_SKILL_MGMT_EXCLUDE = {'.backup', '.cache', '.locks', '.temp'}
STATE_EXCLUDE_DIRS = {'powershell-temp'}

# 账号数据根下已识别的顶层条目（用于未知项检测）
KNOWN_DATA_TOP = {
    'teleagent.db', 'teleagent.db-wal', 'teleagent.db-shm',
    'storage', 'tool-output', 'state', 'memory', 'scheduler', 'im-service',
    'auth.json', 'mcp-auth.json', 'experts-metadata.json', 'experts-sessions.json',
    'model-catalog.json', 'user-agent-config.json', 'skills-metadata.json',
    'onboarding.json', 'skills-dismissed-updates.json',
}
# 账号数据根/配置根下明确排除的运行时/设备类（方案 4.3）
EXCLUDE_DATA_TOP = {'log', 'logs', 'js-log', 'app-auth', '.migration',
                    'runtimes', 'bin', 'super-agent.pid'}
EXCLUDE_CFG_TOP = {'node_modules', 'log', 'logs', 'js-log',
                   'package.json', 'package-lock.json', '.migration'}

# 活动会话窗口（分钟）：time_updated 距今近于该值视为可能活跃，交 AI 过滤当前会话
ACTIVE_WINDOW_MIN = 30
# 冻结后与扫描预估差异阈值（方案 6.3）
DRIFT_RATIO = 0.20
DRIFT_MIN_BYTES = 10 * 1024 * 1024


# ---------------------------------------------------------------------------
# 辅助
# ---------------------------------------------------------------------------
def _dir_stats(root: Path, skip=None):
    """递归统计：文件数、总大小。skip(rel) 为 True 的跳过。
    长路径防御：遍历根经 wp() 包裹（>260 深文件裸 rglob 不可见会漏计）。"""
    count, total = 0, 0
    r = Path(wp(root))
    if not r.exists():
        return 0, 0
    for f in r.rglob('*'):
        try:
            if not f.is_file():
                continue
            if skip and skip(f.relative_to(r)):
                continue
            count += 1
            total += f.stat().st_size
        except OSError:
            pass
    return count, total


def _ws_risk_scan(root: Path):
    """工作空间风险扫描：超长路径/符号链接逃逸/大小写冲突（方案 6.3）。
    长路径防御：遍历根经 wp() 包裹；长度判断与符号链接判定用普通路径。"""
    risks = []
    seen = {}
    root_p = Path(wp(root))
    if not root_p.is_dir():
        return risks
    for p in root_p.rglob('*'):
        rel = p.relative_to(root_p)
        if sys.platform == 'win32' and len(str(root / rel)) > 240:
            risks.append({"type": "longPath", "item": str(rel)})
        if p.is_symlink():
            try:
                target = (root / rel).resolve()
                if not is_within(target, root):
                    risks.append({"type": "symlinkEscape",
                                  "item": str(rel), "target": str(target)})
            except OSError:
                risks.append({"type": "symlinkBroken", "item": str(rel)})
        low = str(rel).lower()
        if low in seen and seen[low] != str(rel):
            risks.append({"type": "caseCollision",
                          "items": [seen[low], str(rel)]})
        seen.setdefault(low, str(rel))
        if len(risks) > 50:
            break
    return risks


def stable_id(root_path: str) -> str:
    import hashlib
    return "ws-" + hashlib.sha256(norm_key(root_path).encode('utf-8')).hexdigest()[:8]


# ---------------------------------------------------------------------------
# precheck（方案 6.2）
# ---------------------------------------------------------------------------
def cmd_precheck():
    warnings_list, errors = [], []
    dr = op.get_data_root()
    if not dr:
        emit({}, errors=[error_item('DATA_ROOT_NOT_FOUND',
                                     '未找到 TeleAgent 数据目录，请先登录并完成账号认领', BLOCKING)])
        return
    ready, reason = op.is_owner_ready(dr)
    if not ready:
        errors.append(error_item('OWNER_NOT_READY', reason, BLOCKING))
    ok, msg = op.validate_owner_consistency(dr)
    if not ok:
        errors.append(error_item('OWNER_INCONSISTENT', msg, BLOCKING))
    if op.has_unclaimed_legacy_data(dr):
        errors.append(error_item('LEGACY_DATA',
                                 '存在未认领的旧版数据，请先在应用内完成认领或清理', BLOCKING))
    # 活动会话清单（豁免当前会话由 AI 在对话层过滤；方案 6.2 第 4 条）
    active = []
    acc = op.get_account_data_root(dr)
    dbp = acc / 'teleagent.db' if acc else None
    if dbp and dbp.is_file():
        try:
            cutoff = time.strftime('%Y-%m-%dT%H:%M:%S', time.gmtime(time.time() - ACTIVE_WINDOW_MIN * 60))
            conn = sqlite3.connect(f"file:{dbp}?mode=ro", uri=True)
            rows = conn.execute(
                "SELECT id, title, time_updated FROM session "
                "WHERE directory IS NOT NULL AND directory != '' "
                "AND id NOT LIKE '_SYS_MEMORY_%' AND time_updated >= ? ORDER BY time_updated DESC",
                (cutoff,)).fetchall()
            conn.close()
            active = [{"id": r[0], "title": r[1] or r[0], "lastUpdated": r[2]} for r in rows]
        except sqlite3.Error:
            warnings_list.append(error_item(
                'ACTIVE_CHECK_SKIPPED', '未能读取会话活跃状态（数据库读取失败），跳过该项检查', SKIPPABLE))
    if not errors:
        warnings_list.append(error_item(
            'ACTIVE_SESSIONS_HINT',
            f'发现 {len(active)} 个近期活跃会话；其中包含当前正在对话的会话（请由 AI 过滤），其余请先结束',
            INFO, hint=active))
    emit({
        "ownerLabel": op.masked_owner_label(),
        "activeSessions": active,
        "activeWindowMin": ACTIVE_WINDOW_MIN,
    }, ok=not errors, errors=errors, warnings=warnings_list)


# ---------------------------------------------------------------------------
# scan（方案 6.3 / 8.3）
# ---------------------------------------------------------------------------
def scan_domains(acc_data: Path, acc_cfg: Path):
    domains = {}

    def add(name, present, count, size, note=None):
        domains[name] = {"present": present, "fileCount": count,
                         "totalSize": size, "defaultSelected": DEFAULT_SELECTED[name],
                         **({"note": note} if note else {})}

    # core
    core_files = []
    for f in ('teleagent.db', 'teleagent.db-wal', 'teleagent.db-shm'):
        if (acc_data / f).is_file():
            core_files.append(f)
    c1, s1 = _dir_stats(acc_data / 'storage')
    c2, s2 = _dir_stats(acc_data / 'tool-output')
    c3, s3 = _dir_stats(acc_data / 'state', skip=lambda rel: rel.parts[0] in STATE_EXCLUDE_DIRS)
    core_present = bool(core_files) or (c1 + c2 + c3) > 0
    core_db_missing = not (acc_data / 'teleagent.db').is_file()
    add('core', core_present, (c1 + c2 + c3) + len(core_files),
        s1 + s2 + s3 + sum((acc_data / f).stat().st_size for f in core_files if (acc_data / f).is_file()),
        note='会话数据库缺失' if core_db_missing else None)

    # config-resources
    cfg_items = [acc_cfg / 'TeleAgent.jsonc', acc_cfg / 'skills', acc_cfg / 'plugins',
                 acc_cfg / 'tools', acc_cfg / 'extension-deps']
    data_items = [acc_data / 'model-catalog.json', acc_data / 'user-agent-config.json',
                  acc_data / 'skills-metadata.json']
    cc = cs = 0
    for p in cfg_items + data_items:
        if p.is_dir():
            n, s = _dir_stats(p, skip=_cfg_skills_skip if p.name == 'skills' else None)
            cc += n
            cs += s
        elif p.is_file():
            cc += 1
            cs += p.stat().st_size
    add('config-resources', cc > 0, cc, cs,
        note='tools/extension-deps 不存在，按"存在才迁"跳过'
        if not (acc_cfg / 'tools').exists() and not (acc_cfg / 'extension-deps').exists() else None)

    # experts（三处，存在才迁）
    ex_items = [acc_cfg / 'experts', acc_cfg / 'expert-avatars',
                acc_data / 'experts-metadata.json', acc_data / 'experts-sessions.json']
    ec, es = 0, 0
    present_parts = []
    for p in ex_items:
        if p.is_dir():
            n, s = _dir_stats(p)
            ec += n
            es += s
            present_parts.append(p.name)
        elif p.is_file():
            ec += 1
            es += p.stat().st_size
            present_parts.append(p.name)
    add('experts', ec > 0, ec, es,
        note=f"存在: {', '.join(present_parts)}" if present_parts else "本账号未安装专家包")

    # memory / scheduler / im-service
    for name, folder, skip in (('memory', 'memory', None),
                               ('scheduler', 'scheduler', lambda rel: is_copy_or_backup_file(rel.name)),
                               ('im-service', 'im-service', None)):
        n, s = _dir_stats(acc_data / folder, skip=skip)
        note = '目录不存在' if not (acc_data / folder).is_dir() else None
        add(name, (acc_data / folder).is_dir(), n, s, note=note)
        # scheduler 补充任务数（present=目录存在 ≠ 有任务；任务数为 0 也要如实展示）
        if name == 'scheduler':
            job_count = None
            sched_db = acc_data / 'scheduler' / 'scheduler.db'
            if sched_db.is_file():
                stats = db_snapshot.count_scheduler_jobs(sched_db)
                job_count = stats['total'] if stats else None
                if job_count is not None:
                    note = (f"含 {job_count} 个定时任务" if job_count > 0
                            else "定时任务 0 个（仅调度器目录/状态文件随迁）")
                    domains[name]['note'] = note
            # 字段恒在（None 表示无法读取/无任务表），AI 渲染不得编造数字
            domains[name]['jobCount'] = job_count

    # ui-state（账号级 JSON 白名单）
    ui_files = ['onboarding.json', 'skills-dismissed-updates.json',
                'state/session-status.json', 'state/deleted-session-ids.json']
    uc, us = 0, 0
    for f in ui_files:
        p = acc_data / f
        if p.is_file():
            uc += 1
            us += p.stat().st_size
    add('ui-state', uc > 0, uc, us)

    # 未知项检测（已确认策略：列出+默认不迁，AI 对话追加确认）
    unknown = []
    if acc_data.is_dir():
        for child in sorted(acc_data.iterdir()):
            name = child.name
            if name in KNOWN_DATA_TOP or name in EXCLUDE_DATA_TOP:
                continue
            if is_copy_or_backup_file(name):
                continue
            unknown.append({"path": str(child), "name": name,
                            "isDir": child.is_dir()})
    return domains, unknown


def _unknown_items_not_migrated(acc_data: Path, acc_cfg: Path, extra_paths):
    """报告未迁移的未知项：全部未知项减去已追加项（始终返回，避免追加部分后其余项不再披露）。"""
    extra_names = {p.split('/')[0].split('\\')[0] for p in extra_paths}
    return [u['name'] for u in scan_domains(acc_data, acc_cfg)[1]
            if u['name'] not in extra_names]


def _cfg_skills_skip(rel: Path):
    return rel.parts[0] in CFG_SKILL_MGMT_EXCLUDE or is_copy_or_backup_file(rel.name)


def scan_workspaces(dr: Path, acc_data: Path):
    dbp = acc_data / 'teleagent.db'
    if not dbp.is_file():
        return [], [], {}
    default_ws = op.get_default_workspace_dir(dr)
    wss = wb.load_workspaces(dbp, default_ws)
    analysis = wb.analyze_bindings(dbp, wss)
    statuses = {s['key']: s['status'] for s in wb.binding_status(wss, analysis)}
    out = []
    for ws in wss:
        root = Path(ws['rootPath'])
        fc, fs = _dir_stats(root, skip=tree_should_exclude)
        # 实际将进包的任务数
        sess = analysis['workspaceSessions'].get(ws['key'], [])
        risks = _ws_risk_scan(root) if root.is_dir() else [{"type": "inaccessible", "item": str(root)}]
        out.append({
            "stableId": stable_id(ws['rootPath']),
            "name": ws['name'],
            "type": ws['type'],
            "rootPath": ws['rootPath'],
            "missing": ws.get('missing', False),
            "fileCount": fc,
            "fileTotalSize": fs,
            "taskCount": len(sess),
            "bindingStatus": statuses.get(ws['key'], '无法访问'),
            "risks": risks[:10],
        })
    blob_refs = db_snapshot.extract_blob_references(dbp)
    return out, analysis['pendingSessions'], blob_refs


def cmd_scan():
    warnings_list = []
    dr = op.get_data_root(strict=True)
    acc_data = op.get_account_data_root(dr, strict=True)
    acc_cfg = op.get_account_config_root(data_root=dr, strict=True)

    domains, unknown = scan_domains(acc_data, acc_cfg)
    workspaces, pending, blob_refs = scan_workspaces(dr, acc_data)
    if unknown:
        warnings_list.append(error_item(
            'UNKNOWN_ITEMS',
            f"发现 {len(unknown)} 个技能未识别的账号目录/文件，默认不迁移；如需迁移请在确认时说明",
            INFO, hint=unknown))
    if pending:
        warnings_list.append(error_item(
            'PENDING_BINDINGS',
            f"有 {len(pending)} 个会话无法判定归属（待确认），需先由用户指定归属才能随工作空间导出；"
            "未确认的会话不进入任何工作空间迁移单元",
            RECOVERABLE, hint=pending))
    # 凭据实体检测（2026-10-23 加固：无凭据时不允许选加密——加密选项没有可加密的对象）
    has_credentials = bool(ch.collect_credentials(acc_data))
    emit({
        "ownerLabel": op.masked_owner_label(),
        "dataRoot": str(dr),
        "hasCredentials": has_credentials,
        "domains": domains,
        "workspaces": workspaces,
        "pendingSessions": pending,
        "blobReferences": {g: len(s) for g, s in blob_refs.items()},
        "unknownItems": unknown,
        "staleStaging": None,  # export 时清理；此处仅提示存在
    }, ok=True, warnings=warnings_list)


# ---------------------------------------------------------------------------
# 依赖闭包（方案 4.2）
# ---------------------------------------------------------------------------
def resolve_dependencies(selected_domains, selected_ws_count, credential_mode):
    """返回 (自动联选后的 domains set, 联选说明列表)。"""
    domains = set(selected_domains)
    notes = []
    if selected_ws_count > 0 and 'core' not in domains:
        domains.add('core')
        notes.append("已自动联选【账号核心数据】：工作空间的绑定任务需要会话数据库")
    if 'scheduler' in domains and 'config-resources' not in domains:
        domains.add('config-resources')
        notes.append("已自动联选【配置与扩展资源】：定时任务引用的模型/Skill/MCP/Tool 需同源迁移")
    if 'im-service' in domains and 'config-resources' not in domains:
        domains.add('config-resources')
        notes.append("已自动联选【配置与扩展资源】：IM 路由和渠道依赖账号配置")
    if selected_ws_count > 0:
        has_sched_ws = False  # 工作空间内定时任务判定：workspace_path 落在选中工作空间内
        # V1：任何选中工作空间都可能包含定时任务，保守联选 config-resources
        if 'config-resources' not in domains:
            domains.add('config-resources')
            notes.append("已自动联选【配置与扩展资源】：工作空间内定时任务引用的模型/Skill/MCP/Tool 需同源迁移")
    if credential_mode == 'encrypted':
        if 'config-resources' not in domains and not ({'scheduler', 'im-service'} & domains):
            notes.append("加密迁移凭据需要明确的消费者（配置/定时任务/IM），请至少选择其一")
            return domains, notes
    return domains, notes


# ---------------------------------------------------------------------------
# export（方案 6.1 / 6.5）
# ---------------------------------------------------------------------------
def cmd_export(args):
    errors, warnings_list = [], []
    dr = op.get_data_root(strict=True)
    acc_data = op.get_account_data_root(dr, strict=True)
    acc_cfg = op.get_account_config_root(data_root=dr, strict=True)

    selected_domains = [d.strip() for d in (args.domains or '').split(',') if d.strip()]
    for d in selected_domains:
        if d not in DOMAIN_KEYS:
            errors.append(error_item('BAD_DOMAIN', f"未知数据域: {d}", BLOCKING))
    selected_ws_ids = [w.strip() for w in (args.workspaces or '').split(',') if w.strip()]
    credential_mode = args.credential_mode or 'redacted'
    if credential_mode not in ('redacted', 'encrypted'):
        errors.append(error_item('BAD_CREDENTIAL_MODE', "凭据方式必须是 redacted 或 encrypted", BLOCKING))
    if errors:
        emit({}, errors=errors)
        return

    # 依赖闭包
    domains, dep_notes = resolve_dependencies(selected_domains, len(selected_ws_ids), credential_mode)

    # 就绪预检
    ready, reason = op.is_owner_ready(dr)
    if not ready:
        emit({}, errors=[error_item('OWNER_NOT_READY', reason, BLOCKING)])
        return

    # 扫描基线（预估值）
    scan_ws, pending, blob_refs_all = scan_workspaces(dr, acc_data)
    ws_by_id = {w['stableId']: w for w in scan_ws}
    ws_by_key = {norm_key(w['rootPath']): w for w in scan_ws}
    chosen_ws = []
    for wid in selected_ws_ids:
        w = ws_by_id.get(wid) or ws_by_key.get(norm_key(wid))
        if not w:
            errors.append(error_item('WS_NOT_FOUND',
                                     f"未找到工作空间: {wid}（请以扫描输出中的 stableId 选择）", BLOCKING))
        elif w.get('missing'):
            errors.append(error_item('WS_MISSING',
                                     f"工作空间 {w['name']} 的原目录已不存在，无法迁移；"
                                     "其会话将保留在账号核心数据中，不随工作空间单元迁移", RECOVERABLE))
        else:
            chosen_ws.append(w)
    if errors:
        emit({}, errors=errors)
        return
    chosen_roots = [w['rootPath'] for w in chosen_ws]
    # scheduler 定时任务数（导出报告字段，AI 渲染包内容摘要用，禁止自造）
    _sd, _ = scan_domains(acc_data, acc_cfg)
    scheduler_job_count = _sd.get('scheduler', {}).get('jobCount')
    # 裁剪仅针对"存在且未选"的工作空间；missing 工作空间与待确认会话的记录保留在 core 快照；
    # 嵌套于已选工作空间内的未选子空间：其文件树已随父空间进包，会话记录必须一并保留，不裁剪
    unselected_roots = [w['rootPath'] for w in scan_ws
                        if not w.get('missing')
                        and w['stableId'] not in {c['stableId'] for c in chosen_ws}
                        and not any(is_within(w['rootPath'], cr) for cr in chosen_roots)]
    nested_kept = [w['name'] for w in scan_ws
                  if w['stableId'] not in {c['stableId'] for c in chosen_ws}
                  and not w.get('missing')
                  and any(is_within(w['rootPath'], cr) for cr in chosen_roots)]
    if nested_kept:
        dep_notes.append(f"嵌套子空间（{', '.join(nested_kept)}）位于已选工作空间内，"
                         "其文件与绑定任务将一并迁移")

    # 加密迁移：读 stdin 密码
    password = None
    if credential_mode == 'encrypted':
        password = None
        if args.password_stdin:
            password = __import__('common').read_password_stdin()
        if not password:
            emit({}, errors=[error_item('PASSWORD_REQUIRED',
                                        "加密迁移需要密码（经 stdin 传入，禁止命令行参数）", RECOVERABLE)])
            return

    extra_paths = [p.strip() for p in (args.extra_paths or '').split('|') if p.strip()]
    for ep in extra_paths:
        if not (acc_data / ep).exists():
            errors.append(error_item('EXTRA_NOT_FOUND', f"追加项不存在: {ep}", RECOVERABLE))
    if errors:
        emit({}, errors=errors)
        return

    # 暂存区 + 旧残留清理（中断恢复：新 uuid 互不冲突；超 24h 旧残留自动清理，
    # 并把 24h 内仍存在的残留告知用户——可能是上次中断留下的）
    cleanup_result = cleanup_stale_staging(EXPORT_STAGING_PREFIX)
    still_alive = list_stale_staging(EXPORT_STAGING_PREFIX)
    if still_alive:
        warnings_list.append(error_item(
            'STALE_STAGING_FOUND',
            f"发现 {len(still_alive)} 个近期导出暂存目录残留（可能是上次导出中断留下，"
            f"不影响本次导出，占用临时空间约 {human_size(sum(s['sizeBytes'] for s in still_alive))}）；"
            "超过 24 小时后会自动清理，也可手动删除",
            INFO, hint=[s['path'] for s in still_alive[:5]]))
    staging = new_staging(EXPORT_STAGING_PREFIX)
    pkg_data = staging / 'data'

    try:
        # ---------------------------------------------------------------
        # 1) 数据库热备份（不暂停服务；方案 6.4.1）
        #    sqlite3.Error 不再裸崩：热备份失败按 blocking 上报，不允许半成品包
        # ---------------------------------------------------------------
        need_db = 'core' in domains or chosen_ws
        if need_db:
            src_db = acc_data / 'teleagent.db'
            dst_db = pkg_data / 'core' / 'teleagent.db'
            try:
                if unselected_roots:
                    db_snapshot.create_portable_snapshot(src_db, dst_db, unselected_roots)
                else:
                    db_snapshot.backup_db(src_db, dst_db)
            except sqlite3.Error as e:
                raise RuntimeError(f'DB_BACKUP_FAIL:会话数据库热备份失败（{e}）。'
                                   '请确认 TeleAgent 正在运行且磁盘可写后重试')
            ok, detail = db_snapshot.integrity_check(dst_db, frozen=True)
            if not ok:
                raise RuntimeError(f'DB_INTEGRITY_FAIL:{detail}')
        for domain, sub in (('scheduler', 'scheduler'), ('im-service', 'im-service')):
            if domain in domains:
                src = acc_data / sub / ('scheduler.db' if domain == 'scheduler' else 'im-service.db')
                if src.is_file():
                    try:
                        db_snapshot.backup_db(src, pkg_data / sub / src.name)
                    except sqlite3.Error as e:
                        raise RuntimeError(f'DB_BACKUP_FAIL:{domain} 数据库热备份失败（{e}）')

        # ---------------------------------------------------------------
        # 2) 数据域文件复制（mtime 复查保证冻结时点一致）
        # ---------------------------------------------------------------
        excluded_patterns = []

        def copy_tree_filtered(src: Path, dst: Path, skip):
            # 长路径防御：遍历根 wp() 包裹；返回/报错里保持普通路径
            src_root = Path(wp(src))
            if not src_root.is_dir():
                return 0, 0
            n = s = 0
            for f in src_root.rglob('*'):
                try:
                    if not f.is_file():
                        continue
                    rel = f.relative_to(src_root)
                    if skip and skip(rel):
                        continue
                    stable_copy(f, dst / rel)   # stable_copy 内部已做长路径包裹
                    n += 1
                    s += f.stat().st_size
                except OSError as e:
                    warnings_list.append(error_item('COPY_FAIL',
                                                    f"复制失败: {src / rel} ({e.strerror})", SKIPPABLE))
            return n, s

        def _skip_db_and_sidefiles(rel, db_name, staged_db):
            """scheduler/im-service 整目录拷贝必须排除活库主文件与 -wal/-shm/-journal：
            主文件已由 backup API 快照落位（raw 拷贝会用可能撕裂的活库覆盖一致性快照），
            伴随文件是活库运行时状态，绝不进包（打包前另有 sweep_known_dbs 兜底）。"""
            n = rel.name
            if n.endswith(('-wal', '-shm', '-journal')):
                return True
            return n == db_name and staged_db.is_file()

        if 'core' in domains:
            for folder in ('storage', 'tool-output'):
                copy_tree_filtered(acc_data / folder, pkg_data / 'core' / folder, lambda r: False)
            copy_tree_filtered(acc_data / 'state', pkg_data / 'core' / 'state',
                               lambda r: r.parts[0] in STATE_EXCLUDE_DIRS
                               or is_copy_or_backup_file(r.name))
            excluded_patterns.append({"pattern": "state/powershell-temp/*", "reason": "临时产物"})

        if 'config-resources' in domains:
            for f in ('TeleAgent.jsonc',):
                if (acc_cfg / f).is_file():
                    stable_copy(acc_cfg / f, pkg_data / 'config-resources' / f)
            if (acc_cfg / 'skills').is_dir():
                copy_tree_filtered(acc_cfg / 'skills', pkg_data / 'config-resources' / 'skills',
                                   _cfg_skills_skip)
                excluded_patterns.append({"pattern": "skills/.backup|.cache|.locks|.temp/*",
                                          "reason": "技能管理目录"})
            if (acc_cfg / 'plugins').is_dir():
                copy_tree_filtered(acc_cfg / 'plugins', pkg_data / 'config-resources' / 'plugins',
                                   lambda r: is_copy_or_backup_file(r.name))
            for extra in ('tools', 'extension-deps'):  # 存在才迁
                if (acc_cfg / extra).is_dir():
                    copy_tree_filtered(acc_cfg / extra, pkg_data / 'config-resources' / extra,
                                       lambda r: False)
            for f in ('model-catalog.json', 'user-agent-config.json', 'skills-metadata.json'):
                if (acc_data / f).is_file():
                    stable_copy(acc_data / f, pkg_data / 'config-resources' / f)
            # 2026-10-19 第四轮：导出侧对齐检查——技能登记表逐条比对账号 skills 目录，
            # 不随包的条目提前警告（源机只读铁律，导出阶段绝不修改源机任何文件；
            # 导入侧对这类条目按目标机现场定生死：现场无实体的对齐剔除并留痕）
            if (acc_data / 'skills-metadata.json').is_file():
                _sm = read_json_file(acc_data / 'skills-metadata.json')
                if isinstance(_sm, dict):
                    _stale = [k for k, v in _sm.items()
                              if isinstance(v, dict) and isinstance(v.get('location'), str)
                              and not (acc_cfg / 'skills' / k / 'SKILL.md').is_file()]
                    if _stale:
                        warnings_list.append(error_item(
                            'SKILLS_METADATA_STALE',
                            f"技能登记表中 {len(_stale)} 个条目不会随包迁移（源机目录缺失"
                            f"或位于应用目录，如 {', '.join(_stale[:5])}"
                            f"{'…' if len(_stale) > 5 else ''}）；导入时目标机也没有对应"
                            f"文件的将按落位对齐剔除（导入报告留痕），"
                            f"如需使用请先在源机修复后重新导出",
                            SKIPPABLE, hint=_stale[:10]))

        if 'experts' in domains:
            for src_p, dst_p in ((acc_cfg / 'experts', pkg_data / 'experts' / 'experts'),
                                (acc_cfg / 'expert-avatars', pkg_data / 'experts' / 'expert-avatars')):
                copy_tree_filtered(src_p, dst_p, lambda r: False)
            for f in ('experts-metadata.json', 'experts-sessions.json'):
                if (acc_data / f).is_file():
                    stable_copy(acc_data / f, pkg_data / 'experts' / f)

        if 'memory' in domains:
            copy_tree_filtered(acc_data / 'memory', pkg_data / 'memory',
                               lambda r: is_copy_or_backup_file(r.name))

        if 'scheduler' in domains:
            _sdb_name = 'scheduler.db'
            copy_tree_filtered(acc_data / 'scheduler', pkg_data / 'scheduler',
                               lambda r: is_copy_or_backup_file(r.name)
                               or _skip_db_and_sidefiles(r, _sdb_name, pkg_data / 'scheduler' / _sdb_name))
            excluded_patterns.append({"pattern": "scheduler/*副本*|*.bak", "reason": "用户手工副本"})

        if 'im-service' in domains:
            _idb_name = 'im-service.db'
            copy_tree_filtered(acc_data / 'im-service', pkg_data / 'im-service',
                               lambda r: is_copy_or_backup_file(r.name)
                               or _skip_db_and_sidefiles(r, _idb_name, pkg_data / 'im-service' / _idb_name))

        if 'ui-state' in domains:
            for f in ('onboarding.json', 'skills-dismissed-updates.json'):
                if (acc_data / f).is_file():
                    stable_copy(acc_data / f, pkg_data / 'ui-state' / f)
            for f in ('state/session-status.json', 'state/deleted-session-ids.json'):
                if (acc_data / f).is_file():
                    stable_copy(acc_data / f, pkg_data / 'ui-state' / Path(f).name)

        # 未知项追加（用户确认后）
        for ep in extra_paths:
            p = acc_data / ep
            if p.is_file():
                stable_copy(p, pkg_data / 'unknown' / ep)
            elif p.is_dir():
                copy_tree_filtered(p, pkg_data / 'unknown' / ep, lambda r: False)

        # ---------------------------------------------------------------
        # 3) blob 归属迁移（校准表 §6：跟随引用会话归属）
        # ---------------------------------------------------------------
        blob_moved, blob_missing = [], []
        if need_db:
            refs = db_snapshot.extract_blob_references(pkg_data / 'core' / 'teleagent.db', frozen=True)
            # 判定每个 GUID 的引用会话归属：绑定选中工作空间 → workspace 单元；否则 core
            for guid, sids in refs.items():
                src_blob = dr / 'blob_storage' / guid
                if not src_blob.is_dir():
                    blob_missing.append(guid)
                    continue
                into_ws = None
                try:
                    conn = db_snapshot.connect_frozen(pkg_data / 'core' / 'teleagent.db')
                    for sid in sids:
                        d = conn.execute("SELECT directory FROM session WHERE id=?", (sid,)).fetchone()
                        if d and d[0]:
                            for w in chosen_ws:
                                if is_within(d[0], w['rootPath']):
                                    into_ws = w
                                    break
                        if into_ws:
                            break
                    conn.close()
                except sqlite3.Error:
                    pass
                if into_ws:
                    dst = pkg_data / 'workspaces' / into_ws['stableId'] / 'blobs' / guid
                else:
                    dst = pkg_data / 'core' / 'blobs' / guid
                shutil.copytree(wp(src_blob), wp(dst), dirs_exist_ok=True)
                blob_moved.append(guid)
            if blob_missing:
                warnings_list.append(error_item(
                    'BLOB_MISSING',
                    f"有 {len(blob_missing)} 个数据引用的附件目录缺失（未进入迁移包），"
                    "不影响其余内容；如需完整迁移请检查来源数据", SKIPPABLE, hint=blob_missing[:10]))

        # ---------------------------------------------------------------
        # 4) 工作空间冻结（文件树 + 任务快照 + workspace.json；方案 6.5）
        # ---------------------------------------------------------------
        for w in chosen_ws:
            ws_dir = pkg_data / 'workspaces' / w['stableId']
            root = Path(w['rootPath'])
            if root.is_dir():
                copy_tree_filtered(root, ws_dir / 'files', tree_should_exclude)
            # 任务快照（绑定会话清单）
            tasks = []
            try:
                conn = db_snapshot.connect_frozen(pkg_data / 'core' / 'teleagent.db')
                for sid, title, d in conn.execute(
                        "SELECT id, title, directory FROM session WHERE directory IS NOT NULL").fetchall():
                    if is_within(d, w['rootPath']):
                        tasks.append({"id": sid, "title": title or sid, "directory": d})
                conn.close()
            except sqlite3.Error:
                pass
            write_json_file(ws_dir / 'tasks' / 'sessions.json',
                            {"sessions": tasks, "taskCount": len(tasks)})
            write_json_file(ws_dir / 'workspace.json', {
                "stableId": w['stableId'], "name": w['name'], "type": w['type'],
                "sourcePlatform": sys.platform, "sourcePath": w['rootPath'],
                "fileTotalSize": w['fileTotalSize'], "fileCount": w['fileCount'],
                "taskCount": len(tasks),
            })

        # 冻结后实际值 vs 预估值偏差（方案 6.3：超阈值生成包前再次提示）
        if not args.accept_drift:
            for w in chosen_ws:
                actual_n, actual_s = _dir_stats(Path(w['rootPath']), skip=tree_should_exclude)
                if (abs(actual_s - w['fileTotalSize']) > DRIFT_MIN_BYTES
                        and abs(actual_s - w['fileTotalSize']) > DRIFT_RATIO * max(actual_s, 1)):
                    raise RuntimeError('SIZES_DRIFT:' + json.dumps({
                        "workspace": w['name'], "scanned": w['fileTotalSize'],
                        "actual": actual_s}, ensure_ascii=False))

        # ---------------------------------------------------------------
        # 5) 凭据处理（方案 6.6）
        #    redacted（默认）：凭据文件【不进包、不落位】——脱敏伪凭据落到新机，
        #      会被服务端解析成非法值导致应用打不开。新机无此文件属全新账号常态，
        #      导入后由用户重新填写模型密钥。
        #    encrypted：包内放脱敏版占位（防直接读包见明文）+ secrets.enc 存真实值；
        #      导入时密码正确则覆盖为真实凭据再落位，skip-credentials 则由导入侧识别并跳过。
        # ---------------------------------------------------------------
        creds = ch.collect_credentials(acc_data)
        # 【防"选加密却无凭据可加密"】（2026-10-23 加固，替代原"警告+自动降级 redacted"）：
        # 源机无可加密凭据文件时，加密迁移没有可加密的对象——直接阻断，让用户改用脱敏模式，
        # 而不是事后才告知"密码不会被使用"（用户白设一次密码）。
        if credential_mode == 'encrypted' and not creds:
            emit({}, errors=[error_item(
                'NO_CREDENTIALS_TO_ENCRYPT',
                "源机无可迁移的凭据文件（auth.json/mcp-auth.json 均不存在），加密迁移不可用；"
                "请改用脱敏模式导出，导入后在新设备重新填写模型密钥或完成授权",
                BLOCKING)])
            return
        manifest_credential_mode = credential_mode
        if credential_mode == 'encrypted' and creds and password:
            for name, red in ch.build_redacted_files(creds).items():
                write_json_file(pkg_data / 'core' / name, red)
            ch.write_secrets_enc(staging, creds, password)
            del password  # 用完即弃

        # ---------------------------------------------------------------
        # 6) manifest + checksums + 导出报告 + 打包自校验
        # ---------------------------------------------------------------
        owner = op.get_owner_key_info(dr)
        import platform as _pf
        # schema/配置版本记录（方案 5.2/12.1：零接口下无法读产品版本号，
        # 以 SQLite user_version + 表清单数量近似表达，校验以运行时探测为准）
        db_schema_ver = ""
        if (acc_data / 'teleagent.db').is_file():
            try:
                _c = sqlite3.connect(f"file:{acc_data / 'teleagent.db'}?mode=ro", uri=True)
                _uv = _c.execute("PRAGMA user_version").fetchone()[0]
                _tn = _c.execute(
                    "SELECT COUNT(*) FROM sqlite_master WHERE type='table'").fetchone()[0]
                _c.close()
                db_schema_ver = f"user_version={_uv}; tables={_tn}"
            except sqlite3.Error:
                db_schema_ver = "unknown"
        config_ver = ""
        try:
            _cfg_txt = (acc_cfg / 'TeleAgent.jsonc').read_text(encoding='utf-8', errors='replace')
            import re as _re
            _m = _re.search(r'"version"\s*:\s*"?([\w.]+)', _cfg_txt)
            config_ver = _m.group(1) if _m else "unknown"
        except OSError:
            config_ver = "unknown"
        manifest = {
            "migrationFormatVersion": MIGRATION_FORMAT_VERSION,
            "exportTime": time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
            "source": {
                "teleagentVersion": os.environ.get('TELEAGENT_VERSION_HINT', 'unknown'),
                "platform": sys.platform, "arch": _pf.machine(),
                "ownerKeyVersion": owner.get('ownerKeyVersion'),
                "tenantId": owner.get('tenantId'), "userId": owner.get('userId'),
                "ownerDir": owner.get('ownerDir'),
                # 源侧绝对路径（导入时用于账号根/配置根路径自动重写）
                "accountDataRoot": str(acc_data),
                "accountConfigRoot": str(acc_cfg),
                "dataRoot": str(dr),
                "defaultWorkspacePath": str(op.get_default_workspace_dir(dr) or ''),
                "sourceHome": str(Path.home()),
                # 源设备应用自带 skill 名单（导入时与目标应用名单取并集，
                # 判定为"系统自带"的 skill 不迁移、保留目标机随应用版本）
                "builtinSkills": op.list_builtin_skills(),
            },
            "dbSchemaVersion": db_schema_ver,
            "configFormatVersion": config_ver,
            "dataDomains": [
                {"name": d, "present": d in domains or (d == 'core' and need_db)}
                for d in DOMAIN_KEYS],
            "workspaces": [
                {"stableId": w['stableId'], "name": w['name'], "type": w['type'],
                 "sourcePlatform": sys.platform, "sourcePath": w['rootPath'],
                 "fileTotalSize": w['fileTotalSize'], "fileCount": w['fileCount'],
                 "taskCount": w['taskCount'],
                 "pathRefs": ["session.directory", "project.worktree"]}
                for w in chosen_ws],
            "unselectedWorkspaceCount": len(scan_ws) - len(chosen_ws),
            "credentialMode": manifest_credential_mode,
            "excludedItems": excluded_patterns,
            "extraItems": extra_paths,
            "blobs": {"moved": blob_moved, "missing": blob_missing},
        }
        write_json_file(staging / 'manifest.json', manifest)

        # 打包前数据库伴随文件清扫（-wal/-shm/-journal 不进包）：backup API 快照
        # 本身自包含；历史缺陷：快照后的只读校验会在暂存区创建空 wal/shm、
        # 整目录 raw 拷贝会把活库 wal（含真实未落盘数据）打进包。此处统一
        # 折叠+删除，失败即中止导出——不允许带着 WAL 运行时状态出包
        sweep_actions, sweep_errors = db_snapshot.sweep_known_dbs(
            pkg_data, ['core/teleagent.db', 'scheduler/scheduler.db', 'im-service/im-service.db'])
        if sweep_actions:
            warnings_list.append(error_item(
                'DB_SIDEFILES_SWEPT',
                f"已清理 {len(sweep_actions)} 个数据库伴随文件（-wal/-shm/-journal，不进包）",
                INFO, hint=[a['file'] for a in sweep_actions[:5]]))
        if sweep_errors:
            raise RuntimeError('DB_SIDEFILE_SWEEP_FAIL:' + json.dumps(sweep_errors[:5], ensure_ascii=False))

        checksums, stats = pb.build_checksums(staging)

        # 导出报告（方案 16.1）
        summary = {
            "generatedAt": time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
            "ownerLabel": op.masked_owner_label(),
            "credentialMode": manifest_credential_mode,
            "selectedDomains": sorted(domains),
            "schedulerJobCount": scheduler_job_count,
            "selectedWorkspaces": [
                {"stableId": w['stableId'], "name": w['name'], "sourcePath": w['rootPath'],
                 "fileCount": w['fileCount'], "fileTotalSize": human_size(w['fileTotalSize']),
                 "taskCount": w['taskCount']} for w in chosen_ws],
            "unselectedWorkspaceCount": manifest["unselectedWorkspaceCount"],
            "pendingSessionsNotMigrated": [p['id'] for p in pending],
            "unknownItemsNotMigrated": _unknown_items_not_migrated(acc_data, acc_cfg, extra_paths),
            "blobMoved": blob_moved, "blobMissing": blob_missing,
            "packageFileCount": stats['fileCount'],
            "packageTotalSize": human_size(stats['totalSize']),
            "integrity": "checksums generated",
            "dbSidefilesSwept": sweep_actions,
        }
        write_json_file(staging / 'reports' / 'export-summary.json', summary)

        output_dir = Path(args.output_dir).expanduser()
        pkg_path = pb.compress_package(staging, output_dir)
        ok, detail = pb.self_verify_package(pkg_path)

        emit({
            "packagePath": str(pkg_path),
            "packageSize": human_size(pkg_path.stat().st_size),
            "reportPath": "reports/export-summary.json (包内)",
            "manifest": manifest,
            "summary": summary,
            "dependencyNotes": dep_notes,
            "verify": detail,
        }, ok=ok, errors=None if ok else [error_item('SELF_VERIFY_FAIL', '迁移包自校验失败', BLOCKING)],
            warnings=warnings_list)
    except RuntimeError as e:
        msg = str(e)
        if msg.startswith('DB_INTEGRITY_FAIL:'):
            emit({}, errors=[error_item('DB_INTEGRITY_FAIL',
                                        f"数据库快照完整性校验失败，导出已中止（未生成迁移包）: {msg.split(':', 1)[1]}", BLOCKING)])
        elif msg.startswith('DB_BACKUP_FAIL:'):
            emit({}, errors=[error_item('DB_BACKUP_FAIL', msg.split(':', 1)[1], BLOCKING)])
        elif msg.startswith('DB_SIDEFILE_SWEEP_FAIL:'):
            emit({}, errors=[error_item(
                'DB_SIDEFILE_SWEEP_FAIL',
                f"暂存区数据库伴随文件清理失败，导出已中止（未生成迁移包）: {msg.split(':', 1)[1]}", BLOCKING)])
        elif msg.startswith('SIZES_DRIFT:'):
            drift = json.loads(msg.split(':', 1)[1])
            emit(drift, errors=[error_item(
                'SIZES_DRIFT',
                f"工作空间「{drift['workspace']}」在扫描后内容发生变化"
                f"（预估 {human_size(drift['scanned'])} → 实际 {human_size(drift['actual'])}），"
                "为避免包与预期不符，已中止导出。请确认工作空间无写入活动后重试；"
                "如确认忽略差异，可加 --accept-drift 重跑", RECOVERABLE)])
        else:
            emit({}, errors=[error_item('EXPORT_FAILED', msg, BLOCKING)])
    finally:
        shutil.rmtree(wp(staging), ignore_errors=True)   # 长路径防御：深树残留裸删必失败


# ---------------------------------------------------------------------------
# report
# ---------------------------------------------------------------------------
def cmd_report(args):
    import zipfile
    pkg = Path(args.package)
    if not pkg.is_file():
        emit({}, errors=[error_item('PKG_NOT_FOUND', f"迁移包不存在: {pkg}", BLOCKING)])
        return
    try:
        with zipfile.ZipFile(pkg) as zf:
            summary = json.loads(zf.read('reports/export-summary.json'))
        emit(summary, ok=True)
    except (KeyError, ValueError, zipfile.BadZipFile):
        emit({}, errors=[error_item('REPORT_MISSING', "迁移包内缺少导出报告", BLOCKING)])


# ---------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser(description='TeleAgent 设备迁移技能 · 导出引擎')
    ap.add_argument('--precheck', action='store_true')
    ap.add_argument('--scan', action='store_true')
    ap.add_argument('--export', action='store_true')
    ap.add_argument('--domains', help='逗号分隔数据域')
    ap.add_argument('--workspaces', help='逗号分隔工作空间 stableId')
    ap.add_argument('--credential-mode', choices=['redacted', 'encrypted'], default='redacted')
    ap.add_argument('--output-dir')
    ap.add_argument('--extra-paths', help='竖线分隔的未知项追加路径（相对账号数据根）')
    ap.add_argument('--password-stdin', action='store_true', help='迁移密码经 stdin 传入')
    ap.add_argument('--accept-drift', action='store_true', help='接受扫描后大小偏差继续打包')
    ap.add_argument('--report', action='store_true')
    ap.add_argument('--package', help='迁移包路径（report 用）')
    args = ap.parse_args()
    if args.precheck:
        cmd_precheck()
    elif args.scan:
        cmd_scan()
    elif args.export:
        if not args.output_dir:
            emit({}, errors=[error_item('NO_OUTPUT_DIR', "需要 --output-dir 指定迁移包输出目录", BLOCKING)])
            return
        cmd_export(args)
    elif args.report:
        if not args.package:
            emit({}, errors=[error_item('NO_PACKAGE', "需要 --package 指定迁移包", BLOCKING)])
            return
        cmd_report(args)
    else:
        emit({"usage": "--precheck | --scan | --export --domains ... --workspaces ... "
                       "--credential-mode redacted|encrypted --output-dir <dir> [--password-stdin] "
                       "| --report --package <zip>"}, ok=False)


if __name__ == '__main__':
    main()
