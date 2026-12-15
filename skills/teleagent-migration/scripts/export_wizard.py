# -*- coding: utf-8 -*-
"""
export_wizard.py —— 导出向导（交互数据收集器，输出 JSON 由 AI 渲染）
子命令：
  --confirm-page   生成导出确认页 JSON（方案 6.1.1 九项展示清单 + 依赖闭包结果）
  --report         渲染导出报告 JSON（方案 16.1）
本脚本不直接与用户交互：收集/组装数据后输出统一 JSON，由 AI 按 SKILL.md
提示词渲染为对话卡片并与用户确认。
"""
import sys
import json
import argparse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import emit, error_item, BLOCKING, RECOVERABLE, human_size
import owner_paths as op
import export_engine as ee
import credential_handler as ch


def _dual_device_jobs_text(domains, scan_domains):
    """确认页⑨双设备定时任务文案——按脚本统计的真实任务数生成，AI 不得自造数字。

    触发条件：仅当 scheduler 域被选中（定时任务随包迁移才存在双设备重复执行风险；
    工作空间的 taskCount 是会话任务数，与定时任务无关，不能作为触发条件）。
    - jobCount 为 None（db 缺失/损坏/无任务表）→ 保守警示 + 说明任务数未知
    - jobCount > 0 → 明示任务数 + 警示
    - jobCount == 0 → 如实告知 0 个，无重复执行风险
    """
    if 'scheduler' not in domains:
        return ""
    jc = (scan_domains.get('scheduler') or {}).get('jobCount')
    if jc is None:
        return ("源设备定时任务数量未知（调度器数据库不可读）。若实际存在定时任务，"
                "同一任务可能在两台设备重复执行，导入后请关闭其中一台的任务")
    if jc > 0:
        return (f"源设备含 {jc} 个定时任务，导入后同一任务可能在两台设备重复执行，"
                "请关闭其中一台的任务")
    return "源设备定时任务 0 个，导入后无重复执行风险"


def cmd_confirm_page(args):
    errors = []
    dr = op.get_data_root(strict=True)
    acc_data = op.get_account_data_root(dr, strict=True)
    acc_cfg = op.get_account_config_root(data_root=dr, strict=True)

    selected_domains = [d.strip() for d in (args.domains or '').split(',') if d.strip()]
    selected_ws_ids = [w.strip() for w in (args.workspaces or '').split(',') if w.strip()]
    credential_mode = args.credential_mode or 'redacted'
    extra_paths = [p.strip() for p in (args.extra_paths or '').split('|') if p.strip()]

    for d in selected_domains:
        if d not in ee.DOMAIN_KEYS:
            errors.append(error_item('BAD_DOMAIN', f"未知数据域: {d}", BLOCKING))

    # 加密迁移前置校验（2026-10-23 加固）：源机无可加密凭据文件时直接阻断，
    # 不在确认页承诺"加密存于 secrets.enc"，避免用户设了密码却用不上
    if credential_mode == 'encrypted' and not ch.collect_credentials(acc_data):
        errors.append(error_item(
            'NO_CREDENTIALS_TO_ENCRYPT',
            "源机无可迁移的凭据文件（auth.json/mcp-auth.json 均不存在），加密迁移不可用；"
            "请改用脱敏模式导出，导入后在新设备重新填写模型密钥或完成授权",
            BLOCKING))

    domains, dep_notes = ee.resolve_dependencies(selected_domains, len(selected_ws_ids),
                                                  credential_mode)
    workspaces, pending, blob_refs = ee.scan_workspaces(dr, acc_data)
    scan_domains, unknown = ee.scan_domains(acc_data, acc_cfg)

    chosen, missing_selected = [], []
    for wid in selected_ws_ids:
        w = next((x for x in workspaces if x['stableId'] == wid), None)
        if not w:
            errors.append(error_item('WS_NOT_FOUND', f"未找到工作空间: {wid}", BLOCKING))
        elif w.get('missing'):
            missing_selected.append(w['name'])
        else:
            chosen.append(w)

    unknown_extra = []
    if extra_paths:
        unknown_names = {u['name'] for u in unknown}
        for ep in extra_paths:
            if ep not in unknown_names:
                errors.append(error_item('EXTRA_NOT_FOUND',
                                         f"追加项 {ep} 不在未知项清单中", RECOVERABLE))
            else:
                unknown_extra.append(ep)

    # 确认页（方案 6.1.1：9 项展示内容）
    default_selected = sorted(d for d in ee.DOMAIN_KEYS if ee.DEFAULT_SELECTED.get(d))
    default_unselected = sorted(d for d in ee.DOMAIN_KEYS if not ee.DEFAULT_SELECTED.get(d))
    page = {
        "1_sourceAccount": op.masked_owner_label(),
        "2_selectedDomains": [
            {"domain": d,
             "present": scan_domains.get(d, {}).get('present', True),
             "fileCount": scan_domains.get(d, {}).get('fileCount', 0),
             "estimatedSize": human_size(scan_domains.get(d, {}).get('totalSize', 0)),
             **({"jobCount": scan_domains.get(d, {}).get('jobCount')}
                if d == 'scheduler' else {})}
            for d in sorted(domains)],
        "2b_defaultSelection": {
            "defaultSelectedDomains": default_selected,
            "defaultUnselectedDomains": default_unselected,
            "currentSelection": sorted(selected_domains),
            "说明": ("默认勾选除页面状态外的全部数据域；【页面状态】默认不勾选（可勾选）。"
                    "你可取消/勾选任意域，取消某域时依赖它的域会自动联选"),
        },
        "3_allWorkspaces": [
            {"stableId": w['stableId'], "name": w['name'], "type": w['type'],
             "sourcePath": w['rootPath'],
             "fileTotalSize": human_size(w['fileTotalSize']),
             "fileCount": w['fileCount'], "taskCount": w['taskCount'],
             "bindingStatus": w['bindingStatus']}
            for w in workspaces],
        "4_selectedWorkspaces": [
            {"stableId": w['stableId'], "name": w['name'],
             "sourcePath": w['rootPath'],
             "fileTotalSize": human_size(w['fileTotalSize']),
             "fileCount": w['fileCount'], "taskCount": w['taskCount']}
            for w in chosen],
        "5_sameAccountOnly": "此迁移包只能导入到同一 TeleAgent 账号（tenantId + userId 一致），"
                             "不能导入到其他账号",
        "6_replaceNotMerge": "导入时目标账号对应数据域将被备份后整体替换，不会自动合并",
        "7_workspaceAtomic": "每个选中工作空间的文件与绑定任务将一起迁移，不能只迁移其中一部分",
        "8_credentialMode": ("脱敏导出：凭据不随包携带（安全占位），导入后需重新填写或授权"
                             if credential_mode == 'redacted'
                             else "加密迁移：凭据加密存于 secrets.enc，需设置迁移密码"),
        "9_dualDeviceJobs": _dual_device_jobs_text(domains, scan_domains),
        "dependencyNotes": dep_notes,
        "pendingSessions": pending,
        "unknownItems": unknown,
        "missingWorkspacesSelected": missing_selected,
        "commandPreview": ("export_engine.py --export "
                           f"--domains {','.join(sorted(domains))} "
                           f"--workspaces {','.join(w['stableId'] for w in chosen) or '(无)'} "
                           f"--credential-mode {credential_mode} "
                           + ("--password-stdin " if credential_mode == 'encrypted' else "")
                           + ("--extra-paths " + '|'.join(extra_paths) if extra_paths else "")),
    }
    emit(page, ok=not errors, errors=errors)


def cmd_report(args):
    import zipfile
    pkg = Path(args.package)
    if not pkg.is_file():
        emit({}, errors=[error_item('PKG_NOT_FOUND', f"迁移包不存在: {pkg}", BLOCKING)])
        return
    try:
        with zipfile.ZipFile(pkg) as zf:
            summary = json.loads(zf.read('reports/export-summary.json').decode('utf-8'))
            mani = json.loads(zf.read('manifest.json').decode('utf-8'))
        report = {
            "packagePath": str(pkg),
            "packageSize": human_size(pkg.stat().st_size),
            "exportTime": mani.get('exportTime'),
            "sourcePlatform": mani.get('source', {}).get('platform'),
            "ownerLabel": summary.get('ownerLabel'),
            "credentialMode": mani.get('credentialMode'),
            "selectedDomains": summary.get('selectedDomains'),
            "schedulerJobCount": summary.get('schedulerJobCount'),
            "selectedWorkspaces": summary.get('selectedWorkspaces'),
            "unselectedWorkspaceCount": mani.get('unselectedWorkspaceCount'),
            "pendingNotMigrated": summary.get('pendingSessionsNotMigrated'),
            "unknownNotMigrated": summary.get('unknownItemsNotMigrated'),
            "blobMoved": len(summary.get('blobMoved', [])),
            "blobMissing": summary.get('blobMissing'),
            "checklist": [
                "把迁移包拷贝到新设备（U 盘/网盘均可）",
                "新设备登录同一 TeleAgent 账号后，在对话中说「导入迁移包」",
            ],
        }
        emit(report, ok=True)
    except (KeyError, ValueError) as e:
        emit({}, errors=[error_item('REPORT_READ_FAIL', f"读取导出报告失败: {e}", BLOCKING)])


def main():
    ap = argparse.ArgumentParser(description='TeleAgent 设备迁移技能 · 导出向导')
    ap.add_argument('--confirm-page', action='store_true')
    ap.add_argument('--report', action='store_true')
    ap.add_argument('--package')
    ap.add_argument('--domains')
    ap.add_argument('--workspaces')
    ap.add_argument('--credential-mode', choices=['redacted', 'encrypted'], default='redacted')
    ap.add_argument('--extra-paths')
    args = ap.parse_args()
    if args.confirm_page:
        cmd_confirm_page(args)
    elif args.report:
        if not args.package:
            emit({}, errors=[error_item('NO_PACKAGE', "需要 --package 指定迁移包", BLOCKING)])
        else:
            cmd_report(args)
    else:
        emit({"usage": "--confirm-page --domains ... --workspaces ... --credential-mode ... "
                       "| --report --package <zip>"}, ok=False)


if __name__ == '__main__':
    main()
