# -*- coding: utf-8 -*-
"""
backup_manager.py —— 目标数据备份/恢复（方案 7.3.2）
- 备份目录：<DataRoot>/migration-backups/<owner_dir>/<timestamp>/（按 Owner 隔离，
  不被其他账号读取；导入报告同目录、同生命周期）
- build_backup_plan：按选中数据域与工作空间生成"将被替换"的目标路径清单
- backup_targets / restore_backup：冷备份与回滚（生效脚本第二段调用；
  apply_migration.py 模板内联同逻辑，本模块供第一段构建计划与测试使用）
"""
import sys
import time
import shutil
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import emit, error_item, BLOCKING, human_size, read_json_file, write_json_file

DOMAIN_TARGETS = {
    "core": [  # 相对账号数据根
        {"kind": "file", "rel": "teleagent.db"},
        {"kind": "dir", "rel": "storage"},
        {"kind": "dir", "rel": "tool-output"},
        {"kind": "dir", "rel": "state"},
        {"kind": "file", "rel": "auth.json"},          # 脱敏/加密恢复时会被替换
        {"kind": "file", "rel": "mcp-auth.json"},
    ],
    "config-resources": [  # 相对账号配置根/数据根（tools/extension-deps 存在才迁，备份计划须含，否则回滚无法恢复）
        {"kind": "file", "cfg": True, "rel": "TeleAgent.jsonc"},
        {"kind": "dir", "cfg": True, "rel": "skills"},
        {"kind": "dir", "cfg": True, "rel": "plugins"},
        {"kind": "dir", "cfg": True, "rel": "tools"},
        {"kind": "dir", "cfg": True, "rel": "extension-deps"},
        {"kind": "file", "data": True, "rel": "model-catalog.json"},
        {"kind": "file", "data": True, "rel": "user-agent-config.json"},
        {"kind": "file", "data": True, "rel": "skills-metadata.json"},
    ],
    "experts": [
        {"kind": "dir", "cfg": True, "rel": "experts"},
        {"kind": "dir", "cfg": True, "rel": "expert-avatars"},
        {"kind": "file", "data": True, "rel": "experts-metadata.json"},
        {"kind": "file", "data": True, "rel": "experts-sessions.json"},
    ],
    "memory": [{"kind": "dir", "data": True, "rel": "memory"}],
    "scheduler": [{"kind": "dir", "data": True, "rel": "scheduler"}],
    "im-service": [{"kind": "dir", "data": True, "rel": "im-service"}],
    "ui-state": [
        {"kind": "file", "data": True, "rel": "onboarding.json"},
        {"kind": "file", "data": True, "rel": "skills-dismissed-updates.json"},
        {"kind": "file", "data": True, "rel": "state/session-status.json"},
        {"kind": "file", "data": True, "rel": "state/deleted-session-ids.json"},
    ],
}


def build_backup_plan(selected_domains, workspace_targets,
                      acc_data: Path, acc_cfg: Path):
    """
    生成备份计划。workspace_targets: [{stableId, targetPath}]。
    返回 [{id, source（将被替换的目标侧路径）, kind}]，仅包含已存在的项。
    """
    plan = []
    for domain in selected_domains:
        for item in DOMAIN_TARGETS.get(domain, []):
            base = acc_cfg if item.get('cfg') else acc_data
            src = base / item['rel']
            if src.exists():
                plan.append({"id": f"{domain}:{item['rel']}",
                             "source": str(src), "kind": item['kind']})
    for ws in workspace_targets:
        tp = Path(ws['targetPath'])
        if tp.exists():
            plan.append({"id": f"workspace:{ws['stableId']}",
                         "source": str(tp), "kind": "dir"})
    return plan


def backup_targets(plan, backup_dir: Path):
    """冷备份：把 plan 中每个存在的 source 复制到 backup_dir/<id 安全化>/。"""
    backup_dir.mkdir(parents=True, exist_ok=True)
    results = {"ok": 0, "failed": []}
    for item in plan:
        src = Path(item['source'])
        if not src.exists():
            continue
        safe_id = item['id'].replace(':', '__').replace('/', '_').replace('\\', '_')
        dst = backup_dir / safe_id
        try:
            if src.is_dir():
                shutil.copytree(src, dst, dirs_exist_ok=True,
                                ignore=shutil.ignore_patterns('.temp', '__pycache__'))
            else:
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
            results['ok'] += 1
        except OSError as e:
            results['failed'].append({"id": item['id'], "error": str(e)})
    write_json_file(backup_dir / 'backup-plan.json',
                    {"plan": plan, "results": results,
                     "backedUpAt": time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())})
    return results


def restore_backup(backup_dir: Path, plan=None):
    """回滚：把备份内容复制回原位（生效失败自动回滚用）。"""
    meta = read_json_file(backup_dir / 'backup-plan.json')
    plan = plan or (meta.get('plan') if isinstance(meta, dict) else None) or []
    restored, failed = [], []
    for item in plan:
        safe_id = item['id'].replace(':', '__').replace('/', '_').replace('\\', '_')
        src = backup_dir / safe_id
        if not src.exists():
            continue
        target = Path(item['source'])
        try:
            if target.exists():
                if target.is_dir():
                    shutil.rmtree(target)
                else:
                    target.unlink()
            target.parent.mkdir(parents=True, exist_ok=True)
            if src.is_dir():
                shutil.copytree(src, target)
            else:
                shutil.copy2(src, target)
            restored.append(item['id'])
        except OSError as e:
            failed.append({"id": item['id'], "error": str(e)})
    return {"restored": restored, "failed": failed}


def backup_base_dir(data_root=None, owner_dir=None):
    import owner_paths as op
    dr = Path(data_root) if data_root else op.get_data_root(strict=True)
    owner = owner_dir or op.get_owner_dir(dr)
    return dr / 'migration-backups' / owner


def new_backup_dir(data_root=None, owner_dir=None):
    base = backup_base_dir(data_root, owner_dir)
    ts = time.strftime('%Y%m%d-%H%M%S')
    d = base / ts
    d.mkdir(parents=True, exist_ok=True)
    return d


def estimate_backup_size(plan):
    total = 0
    for item in plan:
        p = Path(item['source'])
        try:
            if p.is_dir():
                for f in p.rglob('*'):
                    if f.is_file():
                        total += f.stat().st_size
            elif p.is_file():
                total += p.stat().st_size
        except OSError:
            pass
    return total


if __name__ == '__main__':
    import argparse, tempfile
    ap = argparse.ArgumentParser()
    ap.add_argument('--self-test', action='store_true')
    args = ap.parse_args()
    if args.self_test:
        tmp = Path(tempfile.mkdtemp(prefix='bm-selftest-'))
        try:
            acc = tmp / 'acc'
            (acc / 'memory').mkdir(parents=True)
            (acc / 'memory' / 'MEMORY.md').write_text('原数据', encoding='utf-8')
            (acc / 'teleagent.db').write_bytes(b'db-old')
            ws = tmp / 'ws'
            ws.mkdir()
            (ws / 'doc.md').write_text('原文件', encoding='utf-8')
            plan = [
                {"id": "memory:memory", "source": str(acc / 'memory'), "kind": "dir"},
                {"id": "core:teleagent.db", "source": str(acc / 'teleagent.db'), "kind": "file"},
                {"id": "workspace:ws-x", "source": str(ws), "kind": "dir"},
            ]
            bk = tmp / 'backup'
            r = backup_targets(plan, bk)
            check_backup = r['ok'] == 3 and not r['failed']
            # 模拟替换失败 → 回滚
            shutil.rmtree(acc / 'memory')
            (ws / 'doc.md').write_text('被改坏', encoding='utf-8')
            rr = restore_backup(bk)
            check_restore = (len(rr['restored']) == 3 and not rr['failed']
                             and (acc / 'memory' / 'MEMORY.md').read_text(encoding='utf-8') == '原数据'
                             and (ws / 'doc.md').read_text(encoding='utf-8') == '原文件')
            emit({"backup3Items": check_backup, "rollbackRestores": check_restore},
                 ok=check_backup and check_restore)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
