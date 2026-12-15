# -*- coding: utf-8 -*-
"""
import_wizard.py —— 导入向导（交互数据收集器，输出 JSON 由 AI 渲染）
子命令：
  --preview-page --package <zip> [--workspace-paths ...]
      导入预览页（方案 7.2 全部条目）
  --final-confirm --package <zip> --workspace-paths ...
      最终确认页（方案 10.2：逐域源/目标数量、替换大小、备份空间、不合并告知）
与 export_wizard 相同：不直接与用户交互，输出统一 JSON 由 AI 渲染对话卡片。
"""
import sys
import json
import argparse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import emit, error_item, BLOCKING, RECOVERABLE, INFO, human_size, wp
import owner_paths as op
import import_engine as ie


def _load_pkg_manifest(pkg):
    """返回 (manifest, pkg_path, has_secret)；has_secret=包内是否真有 secrets.enc。
    【防"错密码也通过"】历史缺陷包 manifest 标 encrypted 但无加密区，
    页面/命令拼装必须以实体为准，否则会引导用户输一个永远不会被校验的密码"""
    import zipfile
    p = Path(pkg)
    if not p.is_file():
        return None, None, False
    try:
        with zipfile.ZipFile(p) as zf:
            if 'manifest.json' not in zf.namelist():
                return None, None, False
            has_secret = 'secrets.enc' in zf.namelist()
            return ie.read_zip_json(zf, 'manifest.json'), p, has_secret
    except (zipfile.BadZipFile, ValueError):
        return None, None, False


def cmd_preview_page(args):
    manifest, pkg, has_secret = _load_pkg_manifest(args.package)
    if not manifest:
        emit({}, errors=[error_item('PKG_INVALID', "迁移包不存在或无法读取", BLOCKING)])
        return
    data, errors, warnings = ie.cmd_precheck(args, return_data=True)
    ok_owner, msg, owner_info = ie.check_owner_match(manifest)
    domains = manifest.get('dataDomains', [])
    selected = [d['name'] for d in domains if d.get('present')]
    ws_plan = data.get('workspacePlan', [])

    page = {
        "1_ownerConsistency": {
            "一致" if ok_owner else "不一致": owner_info,
            "说明": "迁移包只能导入到同一账号；不一致时拒绝导入" if ok_owner else msg,
        },
        "2_replaceScope": {
            "domains": selected,
            "backupPlanSize": data.get('backupPlanSize'),
            "note": "目标侧对应数据域的现有数量在确认页展示；将被备份后整体替换",
        },
        "3_noMerge": "系统不会把两台设备的会话、技能、记忆、任务或 IM 记录自动合并",
        "4_backupLocation": {
            "directory": str(op.get_backup_base()) if op.get_data_root() else None,
            "purpose": "导入失败时自动回滚用；用户可随时从备份目录恢复",
        },
        "5_workspaceDetails": [
            {"name": w['name'], "sourcePath": w['sourcePath'],
             "suggestedTarget": w.get('suggestedTarget'), "targetPath": w.get('targetPath'),
             "targetSource": w.get('targetSource'),
             "locationEditable": True,
             "locationNote": ("系统建议的目标位置，可改用其它目录（写入 --workspace-paths）"
                              if w.get('targetSource') != '用户指定' else "用户指定的目标位置"),
             "fileTotalSize": human_size(w.get('fileTotalSize', 0)),
             "fileCount": w.get('fileCount'), "taskCount": w.get('taskCount')}
            for w in ws_plan],
        "6_pathConfirmations": data.get('pathIssues', []),
        "6b_occupiedWorkspaces": {
            "items": data.get('occupiedWorkspaces', []),
            "说明": ("以下工作空间目标目录已存在非空内容，需用户三选一：①换新目录 "
                     "②备份后整体替换（确认后 AI 加 --accept-occupied）③取消该工作空间"
                     if data.get('occupiedWorkspaces') and not args.accept_occupied else
                     "用户已确认对目标非空目录备份后整体替换" if args.accept_occupied else ""),
        },
        "5b_skillMerge": {
            "说明": "Skill 分层合并（不再整目录替换）：系统自带不迁移、保留本机随应用版本；"
                    "本机独有的用户 skill 保留不动；同名冲突逐项选择（未选默认以源机为准覆盖），"
                    "选择经 --skill-conflicts 名字=keep|overwrite 传入",
            "plan": data.get('skillPlan', {}),
        },
        "6c_configOverwrite": {
            "说明": "主配置（TeleAgent.jsonc）将整体替换（已选知情替换）："
                    "以下为本机独有、替换后将丢失的条目（已进备份目录，可手工拷回）；"
                    "凭据（模型密钥）不随包迁移，导入后需重新填写",
            "lost": data.get('configOverwrite', {}),
        },
        "7_workspaceAtomic": "工作空间文件与绑定任务必须一起导入；取消某工作空间时其文件和任务同时取消",
        "8_jobsStayEnabled": ("启用中的定时任务将保持启用，并可能在目标设备继续执行；"
                              "若源设备仍启用请关闭其一避免重复执行"
                              if 'scheduler' in selected else ""),
        "9_twoSegments": ("导入分两段：第一段在应用内完成且不修改目标数据（可随时取消）；"
                          "第二段需退出应用后双击生效脚本，完成后自行重启应用"),
        "10_sessionLoss": "执行导入的当前会话记录不保留（随旧库进入备份目录），导入报告写入备份目录",
        "credentialMode": manifest.get('credentialMode', 'redacted'),
        "credentialNote": ("包标记为加密凭据模式，但包内没有加密凭据区（secrets.enc）："
                           "导入无需迁移密码，凭据不随包迁移，导入后请重新填写模型密钥或完成授权"
                            if manifest.get('credentialMode') == 'encrypted' and not has_secret
                            else ""),
        "crossPlatform": {
            "自动改写": [
                "账号数据根/配置根路径（DB 与配置中的源绝对路径 → 目标）",
                "skills-metadata / experts-metadata 的 location",
                "scheduler-daemon-state 的 dbPath（按目标重新生成）",
                "会话目录（session.directory / project.worktree）按用户确认的目标路径重写",
                "跨设备同平台：工作空间建议目标已按本机用户目录/数据根对齐（见下方 5_workspaceDetails，可改）",
            ],
            "需用户确认": data.get('pathIssues', []),
            "导入后可能失效需重配": [
                *([f"MCP 命令路径：{f['message']}" for f in data.get('mcpFindings', [])] or []),
                ("Skill 内硬编码的账号根路径已自动改写；其余绝对路径导入后需人工核对"
                 if manifest.get('source', {}).get('platform') != sys.platform else "同平台，无"),
                ("IM 渠道如需跨设备复用将标记为需重新授权（跨平台换设备）"
                 if manifest.get('source', {}).get('platform') != sys.platform
                 and 'im-service' in selected else ""),
            ],
            "说明": "账号根/配置根、Skill/Expert 位置、会话目录等由系统自动改写；"
                    "工作空间目标路径、MCP 命令、散落的绝对路径需确认或重配（见上方各项）；"
                    "跨设备同平台时工作空间路径会按目标设备用户目录自动对齐，仍可在上方 5 项中确认或修改",
        },
        "precheckErrors": [e['message'] for e in errors],
        "precheckWarnings": [w['message'] for w in warnings],
    }
    emit(page, ok=not errors, errors=errors, warnings=warnings)


def cmd_final_confirm(args):
    manifest, pkg, has_secret = _load_pkg_manifest(args.package)
    if not manifest:
        emit({}, errors=[error_item('PKG_INVALID', "迁移包不存在或无法读取", BLOCKING)])
        return
    data, errors, warnings = ie.cmd_precheck(args, return_data=True)
    if errors:
        emit({"blocking": [e['message'] for e in errors]}, errors=errors)
        return
    ws_input = ie.parse_ws_paths_arg(args.workspace_paths)
    domains = [d['name'] for d in manifest.get('dataDomains', []) if d.get('present')]
    ws_plan = data.get('workspacePlan', [])

    # 目标侧现有数量统计
    acc_data = op.get_account_data_root(strict=True)
    acc_cfg = op.get_account_config_root(data_root=None, strict=True)

    def count_dir(p):
        # 长路径防御：目标侧可能有 >260 深树，裸 rglob 不可见会漏计
        root = Path(wp(p))
        return sum(1 for f in root.rglob('*') if f.is_file()) if root.is_dir() else 0

    target_counts = {
        "sessions": 0, "skills": count_dir(acc_cfg / 'skills'),
        "memoryFiles": count_dir(acc_data / 'memory'),
    }
    try:
        import sqlite3
        conn = sqlite3.connect(f"file:{acc_data / 'teleagent.db'}?mode=ro", uri=True)
        target_counts['sessions'] = conn.execute("SELECT COUNT(*) FROM session").fetchone()[0]
        conn.close()
    except sqlite3.Error:
        pass

    page = {
        "domains": [{"domain": d,
                     "sourceInPackage": True,
                     "targetCountHint": target_counts}
                    for d in domains],
        "workspaces": [
            {"name": w['name'], "sourcePath": w['sourcePath'],
             "confirmedTarget": w.get('targetPath'),
             "locationEditable": "确认页展示的是最终落点；如需改位置，返回上一步改用 --workspace-paths 重新指定",
             "fileTotalSize": human_size(w.get('fileTotalSize', 0)),
             "fileCount": w.get('fileCount'), "taskCount": w.get('taskCount'),
             "conflictHandling": ("整体替换（先备份）" if w.get('type') == 'default' or
                                   any(o.get('stableId') == w.get('stableId')
                                       for o in data.get('occupiedWorkspaces', []))
                                   else "无冲突/新目录")}
            for w in ws_plan],
        "replaceWarning": [
            "继续导入后，当前设备所选数据域及冲突工作空间的现有内容将被备份并整体替换",
            "两台设备的数据不会自动合并（skill 目录除外：系统自带与本机独有不迁移/保留）",
            "工作空间文件与绑定任务不会拆分处理",
            "执行导入的当前会话在导入完成后不再保留（随旧库进入备份目录）",
        ],
        "skillsMerge": data.get('skillPlan', {}),
        "configOverwriteLost": data.get('configOverwrite', {}),
        "backupEstimate": data.get('backupPlanSize'),
        "credentialMode": manifest.get('credentialMode', 'redacted'),
        "credentialNote": ("包标记为加密凭据模式，但包内没有加密凭据区（secrets.enc）："
                           "导入无需迁移密码，凭据不随包迁移，导入后请重新填写模型密钥或完成授权"
                            if manifest.get('credentialMode') == 'encrypted' and not has_secret
                            else ""),
        "occupiedConfirmed": bool(args.accept_occupied) or not data.get('occupiedWorkspaces'),
        "commandPreview": ("import_engine.py --import --package " + str(pkg) +
                            " --workspace-paths " +
                            ",".join(f"{k}={v}" for k, v in ws_input.items()) +
                            (f" --skill-conflicts {args.skill_conflicts}"
                             if getattr(args, 'skill_conflicts', None) else "") +
                            (" --password-stdin"
                             if manifest.get('credentialMode') == 'encrypted' and has_secret
                             else "") +
                            (" --accept-occupied" if data.get('occupiedWorkspaces') else "") +
                            " --confirm"),
    }
    if data.get('occupiedWorkspaces') and not args.accept_occupied:
        page["occupiedPending"] = {
            "items": data.get('occupiedWorkspaces'),
            "说明": "确认页展示的是拟替换效果；用户明确选择【备份后整体替换】后，"
                    "AI 需带 --accept-occupied 重新生成本页并执行导入",
        }
    emit(page, ok=True)


def main():
    ap = argparse.ArgumentParser(description='TeleAgent 设备迁移技能 · 导入向导')
    ap.add_argument('--preview-page', action='store_true')
    ap.add_argument('--final-confirm', action='store_true')
    ap.add_argument('--package')
    ap.add_argument('--workspace-paths')
    ap.add_argument('--skill-conflicts',
                    help='同名 skill 冲突逐项选择：名字=keep|overwrite（预览页展示用，透传给 precheck）')
    ap.add_argument('--accept-occupied', action='store_true',
                    help='用户已确认对目标非空目录【备份后整体替换】')
    args = ap.parse_args()
    if args.preview_page:
        if not args.package:
            emit({}, errors=[error_item('NO_PACKAGE', "需要 --package", BLOCKING)])
        else:
            cmd_preview_page(args)
    elif args.final_confirm:
        if not args.package:
            emit({}, errors=[error_item('NO_PACKAGE', "需要 --package", BLOCKING)])
        else:
            cmd_final_confirm(args)
    else:
        emit({"usage": "--preview-page --package <zip> [--workspace-paths ...] | "
                       "--final-confirm --package <zip> --workspace-paths ..."}, ok=False)


if __name__ == '__main__':
    main()
