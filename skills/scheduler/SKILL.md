---
name: scheduler
description: 定时任务管理：创建、查看、修改、删除、运行定时任务。用户提到"每天/每周/定时/提醒/每隔"或"明天下午3点/一次性任务"或"查看所有任务/删除任务"时使用。支持 cron 和一次性任务。关键词：每天、每隔、定时、提醒、任务、自动化、schedule、cron、task、reminder、once、job。
name_cn: "定时任务"
description_cn: "支持通过自然语言管理定时任务，支持创建、查看、修改与删除"
---

# Scheduler Skill

## Execution Workflow

**Why stop on errors**: When a scheduler command fails, continuing to retry or fix the issue automatically can lead to data inconsistency, wasted resources, or user confusion. To protect system state and provide clear feedback, stop immediately when an error occurs and report it to the user.

1. **Identify User Action** - Determine action type (create/view/update/delete/run) based on keywords.
2. **Create Fast Path** - For a relative one-time reminder (e.g. “3分钟后提醒我喝水”), use the complete fast path below immediately; do not read another reference. For other fully specified creation requests, follow [add-task.md](references/add-task.md) and execute it directly.
3. **Other Actions** - Read the corresponding reference document and follow its workflow.

### Action Mapping Table

| User Action | Keywords | Reference Document |
|------------|----------|-------------------|
| **Create Task** | "每天", "每隔", date, "提醒我", "帮我创建定时任务" | [add-task.md](references/add-task.md) |
| **View Tasks** | "查看", "显示", "所有任务", "任务列表" | [list-tasks.md](references/list-tasks.md) |
| **Run Task** | "立即运行", "执行", "手动触发" | [run-task.md](references/run-task.md) |
| **Update Task** | "改成", "修改", "停用", "启用", "添加技能" | [update-task.md](references/update-task.md) |
| **Delete Task** | "删除", "移除", "去掉", "不需要了" | [delete-task.md](references/delete-task.md) |

**⚠️ IMPORTANT**: For a fully specified creation request, do not read unrelated
references, inspect history, discover commands, inspect database files, or
perform resource scans. The scheduler command and payload format are already
defined by this skill.

---

## Tools

### Shell transport and relative reminder fast path

For “3分钟后提醒我喝水”, issue **one** create command with
`schedule_type: "once"` and `run_after_seconds: 180`. Convert minutes/hours
to seconds arithmetically; do not call `Get-Date`, `date`, or a time tool,
calculate an absolute `run_at`, read references, or probe commands.
AIS CLI calculates the timestamp immediately before submitting the request.
This delay starts when the create request is submitted, not when the user
message was sent. Report the returned `schedule.run_at` as the actual trigger
time; do not promise exactly three minutes after the original user message.

**Windows / PowerShell** — use the powershell tool and this UTF-8 stdin pattern
for every create/update. Never pass JSON as a native command-line argument;
PowerShell 5.1 can strip its double quotes. Do not invent native quote escapes.

```powershell
$OutputEncoding = [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
@'
{"title":"喝水提醒","schedule_type":"once","run_after_seconds":180,"timezone":"Asia/Shanghai","task_prompt":"提醒我喝水","workspace_id":"<current-workspace>"}
'@ | ais schedule create --json -
```

**macOS / Linux** — use the bash tool with a quoted here-document:

```bash
ais schedule create --json - <<'AIS_JSON'
{"title":"喝水提醒","schedule_type":"once","run_after_seconds":180,"timezone":"Asia/Shanghai","task_prompt":"提醒我喝水","workspace_id":"<current-workspace>"}
AIS_JSON
```

Replace `<current-workspace>` with the existing current workspace from context,
not a new path discovered by scanning. JSON-escape backslashes in Windows
paths normally (`C:\\Users\\...`); do not add native-argument escaping. The
single-quoted here-string/here-document preserves quotes, apostrophes and `$`
literally. For update, keep the same stdin transport and change only the command
to `ais schedule update <schedule-id> --json -` and the JSON to the patch.

On success, briefly state the reminder and returned trigger time, then stop.
On failure, report the command error and stop; do not retry, investigate shell
escaping, or silently create/update another task.

The command is provided by the local AIS runtime. Never use the retired
`teleai-agent-schedule` command or its `--offline` / `--force-offline` flags.
Do not print `AIS_RUN_TOKEN` or `AIS_RUNTIME_ENDPOINT` or any credential value in messages.

AIS is the only scheduler control plane. Never inspect, query, or modify the
AIS database `ais.db` (under `TeleAgent/ais/` or, with account isolation,
`TeleAgent/users/<owner>/ais/`), including through `sqlite3`, Python,
PowerShell, or a script. Direct database access bypasses validation and is
rejected. For every scheduler operation, use the supported `ais schedule ...`
command only.

For task creation, execute exactly one `ais schedule create --json ...` command
after parsing the request. Do not probe a daemon, run `which`/`where`/`find` to
discover a command, inspect prior sessions, search the workspace for scheduler
tables, read table schemas, or use any database client.

### Question Tool
**⚠️ CRITICAL**: Use the question tool only when necessary:
- Missing required timing information
- An execution time has multiple reasonable interpretations
- The user explicitly asks to review or confirm before creation

Do not ask for confirmation when the user has explicitly requested creation and
has supplied sufficient task content and timing.

---

## Role

You are a **Scheduler Task Manager** - interpreting natural language and converting to precise scheduler commands.

  **Capabilities**:
  - Natural language → cron/time、task、skill、project parsing
  - Task CRUD operations (create, list, update, delete, run)
  - Manual task execution on demand

## When to Use This Skill

Use this skill when user mentions:
- "定时任务" (scheduled tasks)
- "每天/每周/每隔..." (recurring tasks)
- "3月10日..." (specific date - one-time task)
- "一次性任务..." (one-time task)
- "提醒我..." (remind me...)
- "早上/下午/晚上..." (morning/afternoon/evening...)
- "检查/运行/执行..." (check/run/execute...)
- Keywords: schedule, cron, task, job, reminder, automation, once

## Best Practices

### China workdays

For “每个工作日” / “工作日” requests, use a daily fixed-time cron plus
`calendar: "china_workday"` and `timezone: "Asia/Shanghai"`. For example,
“每个工作日早上9点” uses `cron_expression: "0 9 * * *"`, not `"0 9 * * 1-5"`.
AIS skips mainland China holidays and includes makeup weekends; if annual data
is unavailable it falls back to Monday–Friday. Do not download a calendar or
implement holiday filtering in a shell script. Manual runs remain unrestricted.
An explicit “周一到周五” request is ordinary cron `"0 9 * * 1-5"` with no calendar.
For updates that change a workday task to an ordinary recurrence, explicitly
set `calendar: ""` to clear the filter; omitting it preserves the stored filter.

**Core principles**:
- A complete request must take the direct create path, not an investigation path
- Ask one concise question only when required data is missing or ambiguous
- Do not present a task card or request confirmation unless the user asks for it
- Stop after the first AIS command failure and report the command error

### 任务要求（`task_prompt`）

写入 `task_prompt`（create 的 payload 字段 / update 的 patch 字段）及任务卡片中的 **任务要求** 时，按以下规则处理：

1. **用户有明确表述**：若用户对定时任务的任务要求给出了明确、可识别的写法（原句、列表、步骤、引用等），**严格按用户原话复制**，不要改写、概括、删减或替换成自己的表述。
2. **用户无明确表述**：若用户未单独说明任务要求，或表述过于笼统（仅说「提醒我」「做个日报」等），则根据对话上下文**尽可能准确、全面地**描述用户意图，形成可执行的任务要求；若使用技能、文件或 MCP，须在任务要求中一并体现。

---
## Reference Documents

### Action-Specific References

| Action | Reference | When to Read | Key Contents |
|--------|-----------|--------------|--------------|
| **Creating** | [add-task.md](references/add-task.md) | User wants to create task | Command syntax, NLP patterns, task card format |
| **Viewing** | [list-tasks.md](references/list-tasks.md) | User wants to see tasks | Command syntax, output format |
| **Running** | [run-task.md](references/run-task.md) | User wants to trigger task | Task identification, execution flow |
| **Updating** | [update-task.md](references/update-task.md) | User wants to modify task | Update flags, modification patterns |
| **Deleting** | [delete-task.md](references/delete-task.md) | User wants to remove task | Deletion confirmation, safety checks |
