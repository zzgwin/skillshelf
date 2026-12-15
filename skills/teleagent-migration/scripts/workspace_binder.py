# -*- coding: utf-8 -*-
"""
workspace_binder.py —— 任务绑定分析（方案 8.2 / 校准表 §4 定案）
绑定优先级（写死）：
  0: directory 为空/NULL → _SYS_MEMORY_* 系统后台会话 → 归账号核心数据（不推给用户认领）
  1: session.workspace_id 非空 → 直接对号入座（预留字段，实测全 NULL）
  2: 路径包含判断（session.directory 为主；project.worktree 存在才作辅助）
  3: 多个嵌套工作空间命中 → 绑定到路径最长（最具体）
  4: 无命中 → 待确认，用户人工认领
工作空间清单来源：默认工作空间目录 ∪ session.directory 去重（空值除外）。
"""
import sys
import sqlite3
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import emit, normalize_path, norm_key, is_within

SYSTEM_SESSION_PREFIX = "_SYS_MEMORY_"


def connect_ro(db_path):
    """只读连接（file:...?mode=ro），避免锁生产库。"""
    return sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)


def load_workspaces(db_path, default_ws_dir):
    """
    工作空间清单（支持 1..N 个）。
    返回 [{key, name, rootPath, type(default|external), sessionDirCount}]
    """
    default_key = norm_key(default_ws_dir) if default_ws_dir else None
    dirs = {}
    with connect_ro(db_path) as conn:
        rows = conn.execute("SELECT id, directory FROM session").fetchall()
    for _sid, directory in rows:
        if not directory:
            continue
        key = norm_key(directory)
        dirs.setdefault(key, {"path": directory, "count": 0})
        dirs[key]["count"] += 1
    # 默认工作空间即使无会话引用也列入（存在才列）
    if default_key and Path(default_ws_dir).is_dir() and default_key not in dirs:
        dirs[default_key] = {"path": str(default_ws_dir), "count": 0}
    workspaces = []
    for key, info in sorted(dirs.items(), key=lambda kv: kv[1]["path"]):
        p = Path(info["path"])
        ws_type = "default" if key == default_key else "external"
        workspaces.append({
            "key": key,
            "name": p.name,
            "rootPath": info["path"],
            "type": ws_type,
            "missing": not p.is_dir(),  # 会话曾指向但目录已不存在
            "sessionCount": info["count"],
        })
    return workspaces


def _project_worktrees(db_path):
    """project 表 worktree 映射（实测账号级 0 行；存在才用）。"""
    out = {}
    try:
        with connect_ro(db_path) as conn:
            tables = {r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}
        if 'project' not in tables:
            return out
        for pid, wt in conn.execute("SELECT id, worktree FROM project").fetchall():
            if wt:
                out[pid] = wt
    except sqlite3.Error:
        pass
    return out


def resolve_binding(session, workspaces, project_worktrees=None):
    """
    单会话绑定判定。返回 dict:
      {bind: "system"|"workspace"|"pending", workspaceKey, workspaceRoot}
    """
    directory = session.get("directory")
    # 优先级 0：空 directory → 系统后台会话 → 账号核心数据
    if not directory:
        return {"bind": "system", "workspaceKey": None, "workspaceRoot": None}
    # 优先级 1：workspace_id 非空 → 对号入座
    ws_id = session.get("workspace_id")
    if ws_id:
        for ws in workspaces:
            if ws.get("workspaceId") == ws_id or ws["key"] == norm_key(ws_id):
                return {"bind": "workspace", "workspaceKey": ws["key"],
                        "workspaceRoot": ws["rootPath"]}
    # 优先级 2/3：路径包含；多命中取最长路径
    candidates = []
    norm_dir = normalize_path(directory)
    for ws in workspaces:
        ws_root = ws["rootPath"]
        if is_within(norm_dir, ws_root):
            candidates.append((ws, len(norm_key(ws_root))))
    if candidates:
        candidates.sort(key=lambda x: -x[1])
        ws = candidates[0][0]
        return {"bind": "workspace", "workspaceKey": ws["key"],
                "workspaceRoot": ws["rootPath"]}
    # 辅助判据：project.worktree（存在才用）
    if project_worktrees:
        wt = project_worktrees.get(session.get("project_id"))
        if wt:
            for ws in workspaces:
                if is_within(wt, ws["rootPath"]):
                    return {"bind": "workspace", "workspaceKey": ws["key"],
                            "workspaceRoot": ws["rootPath"]}
    # 无命中 → 待确认
    return {"bind": "pending", "workspaceKey": None, "workspaceRoot": None}


def analyze_bindings(db_path, workspaces):
    """
    全量绑定分析。返回：
    {
      "workspaceSessions": {wsKey: [{id, title, directory}]},
      "systemSessions": [{id, title}],
      "pendingSessions": [{id, title, directory}],
    }
    """
    project_worktrees = _project_worktrees(db_path)
    # 目录已不存在的工作空间不参与绑定：其会话 → 待确认（用户人工认领）
    bindable = [ws for ws in workspaces if not ws.get("missing")]
    result = {"workspaceSessions": {}, "systemSessions": [], "pendingSessions": []}
    with connect_ro(db_path) as conn:
        rows = conn.execute("SELECT id, title, directory, workspace_id, project_id FROM session").fetchall()
    for sid, title, directory, ws_id, proj_id in rows:
        sess = {"id": sid, "title": title or sid, "directory": directory,
                "workspace_id": ws_id, "project_id": proj_id}
        binding = resolve_binding(sess, bindable, project_worktrees)
        if binding["bind"] == "system":
            result["systemSessions"].append({"id": sid, "title": sess["title"]})
        elif binding["bind"] == "workspace":
            k = binding["workspaceKey"]
            result["workspaceSessions"].setdefault(k, []).append(
                {"id": sid, "title": sess["title"], "directory": directory})
        else:
            result["pendingSessions"].append(
                {"id": sid, "title": sess["title"], "directory": directory})
    # 工作空间无会话也初始化空列表
    for ws in workspaces:
        result["workspaceSessions"].setdefault(ws["key"], [])
    return result


def binding_status(workspaces, analysis):
    """每个工作空间的绑定状态：已完成 / 存在待确认任务 / 无法访问。"""
    statuses = []
    pending_dirs = {norm_key(p["directory"]) for p in analysis["pendingSessions"]}
    for ws in workspaces:
        root = Path(ws["rootPath"])
        if not root.is_dir():
            status = "无法访问（原目录已不存在）"
        elif any(is_within(d, ws["rootPath"]) for d in pending_dirs):
            status = "存在待确认任务"
        else:
            status = "已完成"
        statuses.append({"key": ws["key"], "name": ws["name"],
                          "rootPath": ws["rootPath"], "status": status,
                          "missing": ws.get("missing", False)})
    return statuses


if __name__ == '__main__':
    import argparse, json
    ap = argparse.ArgumentParser()
    ap.add_argument('--db', required=True)
    ap.add_argument('--default-ws', required=True)
    ap.add_argument('--analyze', action='store_true')
    args = ap.parse_args()
    wss = load_workspaces(args.db, args.default_ws)
    if not args.analyze:
        emit({"workspaces": wss}, ok=True)
    else:
        ana = analyze_bindings(args.db, wss)
        emit({
            "workspaces": wss,
            "analysis": {
                "workspaceCounts": {k: len(v) for k, v in ana["workspaceSessions"].items()},
                "systemCount": len(ana["systemSessions"]),
                "pending": ana["pendingSessions"],
                "statuses": binding_status(wss, ana),
            },
        }, ok=True)
