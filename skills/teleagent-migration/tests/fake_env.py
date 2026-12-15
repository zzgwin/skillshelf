# -*- coding: utf-8 -*-
"""
fake_env.py —— 假数据隔离环境构造器（测试专用，不碰真实账号数据）
按校准表实测结构构造：
- DataRoot 控制文件（current-owner / owner-scope-ready / owner-claim-journal）
- 账号级 teleagent.db：8 张表（session/message/part/todo/project/permission/
  permission_rule/session_fork），含系统后台会话、默认/外部工作空间会话、
  嵌套目录会话、未登记目录会话（pending 用例）
- 全部数据域样本目录 + 应排除项（.temp/__pycache__/~$锁/副本文件）
- blob 引用藏于 part.data JSON
- ConfigRoot：TeleAgent.jsonc、skills/、plugins/、experts 三处、根级 node_modules
用法：python fake_env.py <目标根目录> [--json]
"""
import sys
import os
import json
import sqlite3
import shutil
import argparse
from pathlib import Path

OWNER_TENANT = "public"
OWNER_USER = "testuser123456"
OWNER_DIR = f"v1_{OWNER_TENANT}_{OWNER_USER}"

DEFAULT_WS_NAME = "TeleAgent的工作空间"
BLOB_GUID = "e1f5a7b2-3c4d-4e5f-8a9b-0c1d2e3f4a5b"


def build_fake_env(root: Path):
    root = Path(root)
    if root.exists():
        shutil.rmtree(root, ignore_errors=True)
    data_root = root / "data"
    cfg_root = root / "config"
    acc_data = data_root / "users" / OWNER_DIR
    acc_cfg = cfg_root / "users" / OWNER_DIR
    default_ws = data_root / DEFAULT_WS_NAME
    external_ws = root / "外部项目A"

    for p in (acc_data, acc_cfg, default_ws, external_ws):
        p.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------
    # 控制文件
    # ------------------------------------------------------------------
    _w(data_root / "current-owner.json", {
        "ownerDir": OWNER_DIR, "tenantId": OWNER_TENANT,
        "userId": OWNER_USER, "generation": 1})
    _w(data_root / "owner-scope-ready.json", {"version": 1, "status": "ready"})
    _w(data_root / "owner-claim-journal.json", {"phase": "completed"})

    # ------------------------------------------------------------------
    # 账号核心数据：teleagent.db（8 张表，校准表 §3 结构）
    # ------------------------------------------------------------------
    db = acc_data / "teleagent.db"
    conn = sqlite3.connect(db)
    cur = conn.cursor()
    cur.executescript("""
    CREATE TABLE session (id TEXT PRIMARY KEY, project_id TEXT, parent_id TEXT,
        slug TEXT, directory TEXT, title TEXT, version TEXT, share_url TEXT,
        time_created TEXT, time_updated TEXT, workspace_id TEXT);
    CREATE TABLE message (id TEXT PRIMARY KEY, session_id TEXT, role TEXT,
        content TEXT, time_created TEXT);
    CREATE TABLE part (id TEXT PRIMARY KEY, session_id TEXT, message_id TEXT,
        type TEXT, data TEXT);
    CREATE TABLE todo (id TEXT PRIMARY KEY, session_id TEXT, content TEXT,
        status TEXT, priority TEXT, position INTEGER);
    CREATE TABLE project (id TEXT PRIMARY KEY, worktree TEXT, vcs TEXT, name TEXT);
    CREATE TABLE permission (id TEXT PRIMARY KEY, name TEXT);
    CREATE TABLE permission_rule (id TEXT PRIMARY KEY, permission_id TEXT, rule TEXT);
    CREATE TABLE session_fork (id TEXT PRIMARY KEY, session_id TEXT, forked_from TEXT);
    """)
    cur.execute("INSERT INTO project VALUES ('global', NULL, NULL, 'global')")

    def add_session(sid, directory, title, ws_id=None):
        cur.execute("INSERT INTO session VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (sid, 'global', None, sid, directory, title, '1',
                     None, '2026-10-01T10:00:00Z', '2026-10-02T10:00:00Z', ws_id))
        cur.execute("INSERT INTO message VALUES (?,?,?, ?, ?)",
                    (f"msg-{sid}", sid, 'user', f"消息-{title}", '2026-10-01T10:00:00Z'))
        data = json.dumps({"type": "text", "text": f"内容-{title}"},
                          ensure_ascii=False)
        cur.execute("INSERT INTO part VALUES (?,?,?,?,?)",
                    (f"part-{sid}", sid, f"msg-{sid}", "text", data))
        cur.execute("INSERT INTO todo VALUES (?,?,?,?,?,?)",
                    (f"todo-{sid}", sid, f"待办-{title}", 'pending', 'normal', 1))

    # 系统后台会话（directory 为空 → 账号核心数据）
    add_session("_SYS_MEMORY_maint_1", None, "记忆维护-1")
    add_session("_SYS_MEMORY_maint_2", None, "记忆维护-2")
    # 默认工作空间会话 ×2
    add_session("ses-ws-default-1", str(default_ws), "默认空间任务1")
    add_session("ses-ws-default-2", str(default_ws), "默认空间任务2")
    # 默认工作空间的嵌套子目录会话（测试最长路径绑定）
    nested = default_ws / "子项目"
    add_session("ses-ws-nested", str(nested), "嵌套子目录任务")
    # 外部工作空间会话 ×2
    add_session("ses-ws-ext-1", str(external_ws), "外部项目A任务1")
    add_session("ses-ws-ext-2", str(external_ws), "外部项目A任务2")
    # 未登记目录会话（→ pending 待确认）
    add_session("ses-pending-1", str(root / "未登记目录"), "未登记目录任务")

    # blob 引用：藏于 part.data JSON（校准表 §6）
    blob_ref = json.dumps({"type": "blob", "blobId": BLOB_GUID,
                           "text": "附图引用"}, ensure_ascii=False)
    cur.execute("INSERT INTO part VALUES (?,?,?,?,?)",
                ("part-blob-1", "ses-ws-default-1", "msg-ses-ws-default-1",
                 "blob", blob_ref))
    conn.commit()
    conn.close()

    # blob_storage 根级 GUID 目录（方案 4.1：引用存在即迁）
    blob_dir = data_root / "blob_storage" / BLOB_GUID
    blob_dir.mkdir(parents=True, exist_ok=True)
    (blob_dir / "attachment.png").write_bytes(b"\x89PNG-fake-bytes")

    # ------------------------------------------------------------------
    # 其他账号数据域
    # ------------------------------------------------------------------
    _mf(acc_data / "storage" / "session_diff", "diff-1.json", '{"diff": "示例"}')
    _mf(acc_data / "storage" / "migration", "note.json", '{"note": "示例迁移状态"}')
    _mf(acc_data / "tool-output" / "attachments", "att-1.txt", "工具输出示例")
    _w(acc_data / "state" / "session-status.json",
       {"ses-ws-default-1": {"status": "running"}})
    _w(acc_data / "state" / "deleted-session-ids.json", ["ses-deleted-1"])
    _mf(acc_data / "state" / "powershell-temp", "tmp-1.ps1", "临时产物（应排除）")
    _w(acc_data / "onboarding.json",
       {"deviceWelcomeGuideCompleted": True, "quickStartGuideDone": True})
    _w(acc_data / "skills-dismissed-updates.json", {"dismissedUpdateVersions": []})

    # 用户记忆
    _mf(acc_data / "memory", "MEMORY.md", "# 假记忆\n- 用户偏好测试\n")
    _mf(acc_data / "memory", "USER.md", "# 用户档案\n- 称呼：测试用户\n")
    _mf(acc_data / "memory", "PATHS.md", "- 记忆路径说明\n")
    _w(acc_data / "memory" / "progress.json", {"lastIndex": 10})
    _mf(acc_data / "memory" / "daily-log", "2026-10-01.md", "## 2026-10-01\n测试日志\n")
    _mf(acc_data / "memory" / "daily-log", "2026-10-02.md", "## 2026-10-02\n测试日志2\n")
    _mf(acc_data / "memory", "LATEST_DAILY_MEMORY.md", "> 最近日志\n")

    # 定时任务（含应排除的副本文件）
    (acc_data / "scheduler").mkdir(parents=True, exist_ok=True)
    sdb = acc_data / "scheduler" / "scheduler.db"
    scon = sqlite3.connect(sdb)
    scur = scon.cursor()
    scur.executescript("""
    CREATE TABLE job (id TEXT PRIMARY KEY, name TEXT, cron TEXT, enabled INTEGER, workspace_path TEXT);
    CREATE TABLE run (id TEXT PRIMARY KEY, job_id TEXT, status TEXT, time TEXT);
    CREATE TABLE missed (id TEXT PRIMARY KEY, job_id TEXT, time TEXT);
    """)
    scur.execute("INSERT INTO job VALUES ('job-1','每日报告','0 9 * * *',1,?)",
                 (str(default_ws),))
    scur.execute("INSERT INTO run VALUES ('run-1','job-1','success','2026-10-01 09:00')")
    scur.execute("INSERT INTO missed VALUES ('m-1','job-2','2026-09-30 09:00')")
    scon.commit()
    scon.close()
    _w(acc_data / "scheduler" / "scheduler-daemon-state.json",
       {"baseUrl": "http://127.0.0.1:18999", "dbPath": str(sdb),
        "pid": 1234, "updatedAt": "2026-10-02T00:00:00Z"})
    _mf(acc_data / "scheduler", "scheduler - 副本.db", "应被排除的手工副本")

    # IM 数据（含渠道凭据占位）
    (acc_data / "im-service").mkdir(parents=True, exist_ok=True)
    idb = acc_data / "im-service" / "im-service.db"
    icon = sqlite3.connect(idb)
    icur = icon.cursor()
    icur.executescript("""
    CREATE TABLE channel (id TEXT PRIMARY KEY, type TEXT, name TEXT, credential TEXT, connected INTEGER);
    CREATE TABLE message (id TEXT PRIMARY KEY, channel_id TEXT, content TEXT, time TEXT);
    """)
    icur.execute("INSERT INTO channel VALUES ('ch-1','wecom','企业微信测试渠道','FAKE-IM-SECRET',1)")
    icur.execute("INSERT INTO message VALUES ('im-1','ch-1','历史消息示例','2026-10-01')")
    icon.commit()
    icon.close()

    # 敏感凭据（假值，脱敏/加密测试对象）
    _w(acc_data / "auth.json",
       {"providers": {"deepseek": {"apiKey": "FAKE-PROVIDER-KEY-1"},
                      "baidu": {"apiKey": "FAKE-PROVIDER-KEY-2"}}})

    # 配置侧数据文件（含 location 绝对路径——路径重写对象）
    skills_meta = {
        "test-skill": {"name": "test-skill",
                       "location": str(acc_cfg / "skills" / "test-skill"),
                       "version": "1.0.0"}}
    _w(acc_data / "skills-metadata.json", skills_meta)
    _w(acc_data / "user-agent-config.json", {"theme": "dark", "language": "zh-CN"})
    _w(acc_data / "model-catalog.json", {"models": [{"id": "test-model"}]})

    # 专家包元数据（location 为路径重写对象，校准表 §2 第 3 行）
    _w(acc_data / "experts-metadata.json", {
        "industry-research-controller": {
            "name": "industry-research-controller",
            "location": str(acc_cfg / "experts" / "industry-research-controller"),
            "avatar": "a.png"}})
    _w(acc_data / "experts-sessions.json",
       {"sessions": [{"id": "exp-ses-1", "expert": "industry-research-controller"}]})

    # 未知项（技能不认识的数据，扫描时应列出且默认不迁）
    _mf(acc_data / "unknown-feature-data", "x.dat", "未来版本新增数据")

    # ------------------------------------------------------------------
    # 工作空间文件树（含应排除项）
    # ------------------------------------------------------------------
    _mf(default_ws, "项目方案.docx", "docx-content")
    _mf(default_ws, "工作笔记.md", "# 工作笔记\n")
    _mf(default_ws / "data", "数据表.csv", "a,b\n1,2\n")
    nested.mkdir(parents=True, exist_ok=True)
    _mf(nested, "子项目文档.md", "# 子项目")
    _mf(default_ws / ".temp", "临时文件.txt", "应排除")
    (default_ws / "__pycache__").mkdir(exist_ok=True)
    _mf(default_ws / "__pycache__", "x.pyc", "应排除")
    _mf(default_ws, "~$项目方案.docx", "WPS 锁标志（应排除）")

    _mf(external_ws, "外部文档.md", "# 外部项目 A\n")
    _mf(external_ws / "docs", "说明.txt", "外部说明")

    # ------------------------------------------------------------------
    # ConfigRoot
    # ------------------------------------------------------------------
    jsonc = json.dumps({
        "mcpServers": {
            "demo-mcp": {
                "command": str(Path(root) / "tools" / "demo-mcp.exe"),
                "args": ["--stdio"],
                "env": {"DATA_DIR": str(root / "mcp-data")}}},
        "version": "2",
    }, ensure_ascii=False, indent=2)
    (acc_cfg / "TeleAgent.jsonc").write_text("// 主配置\n" + jsonc, encoding='utf-8')

    skill_dir = acc_cfg / "skills" / "test-skill"
    skill_dir.mkdir(parents=True, exist_ok=True)
    (skill_dir / "SKILL.md").write_text(
        f"# test-skill\n\n路径引用：{acc_cfg}\n", encoding='utf-8')
    _mf(skill_dir / "scripts", "run.py", "# 示例脚本")
    # skills/ 管理目录（应排除）
    for mgmt in ('.backup', '.cache', '.locks', '.temp'):
        (acc_cfg / "skills" / mgmt).mkdir(parents=True, exist_ok=True)
        _mf(acc_cfg / "skills" / mgmt, "junk.txt", "管理目录（应排除）")
    # 假应用安装目录（隔离系统自带 skill 探测：不依赖测试机是否装了 TeleAgent）
    # builtin-demo 模拟"应用自带且同步了一份到账号目录"的 skill（导入时应跳过，保留目标机版）
    app_skills = root / "app" / "resources" / "skills"
    _mf(app_skills / "builtin-demo", "SKILL.md", "# builtin-demo（应用自带）\n")
    _mf(acc_cfg / "skills" / "builtin-demo", "SKILL.md", "# builtin-demo（账号目录副本）\n")
    # user-extra：用户自装 skill（源机有、目标机没有 → 导入时新增）
    _mf(acc_cfg / "skills" / "user-extra", "SKILL.md", "# user-extra（用户自装）\n")
    _mf(acc_cfg / "plugins", "plugin-a.json", '{"name":"plugin-a"}')

    exp_dir = acc_cfg / "experts" / "industry-research-controller"
    exp_dir.mkdir(parents=True, exist_ok=True)
    _mf(exp_dir, "SKILL.md", "# 行业研究控制器\n")
    _mf(acc_cfg / "expert-avatars", "a.png", b"\x89PNG-avatar")

    # 根级排除项（设备类，永不出现在包内）
    _mf(cfg_root / "node_modules", "junk.js", "应排除")
    _mf(data_root / "Cache", "cache-1.bin", "设备缓存（应排除）")
    _mf(data_root / "app-auth", "token.json", '{"token": "FAKE-LOGIN-TOKEN"}')

    return {
        "root": str(root),
        "dataRoot": str(data_root),
        "configRoot": str(cfg_root),
        "accountDataRoot": str(acc_data),
        "accountConfigRoot": str(acc_cfg),
        "defaultWorkspace": str(default_ws),
        "externalWorkspace": str(external_ws),
        "nestedWorkspace": str(nested),
        "blobGuid": BLOB_GUID,
        "ownerDir": OWNER_DIR,
        "db": str(db),
        # 假应用安装目录：测试 env 须设 TELEAGENT_APP_DIR 指向它（隔离系统自带探测）
        "appDir": str(root / "app"),
    }


def _w(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, (dict, list)):
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    else:
        path.write_text(data, encoding='utf-8')


def _mf(path: Path, name: str, data):
    path.mkdir(parents=True, exist_ok=True)
    f = path / name
    if isinstance(data, bytes):
        f.write_bytes(data)
    else:
        f.write_text(data, encoding='utf-8')


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('root')
    ap.add_argument('--json', action='store_true')
    args = ap.parse_args()
    info = build_fake_env(Path(args.root))
    print(json.dumps(info, ensure_ascii=False, indent=2))
