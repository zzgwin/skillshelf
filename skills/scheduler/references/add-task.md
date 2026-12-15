# Creating Tasks

## Direct Create Rule

When the user explicitly asks to create a task and provides both task content
and a usable execution time, create it immediately. Do not ask for
confirmation, display a task card, inspect conversation history, inspect the
workspace, list scheduler tools, probe a daemon, or access the AIS SQLite
database.

**必须直接创建**：例如“帮我创建一个讲个冷笑话的定时任务，每天早上 9 点执行”，
只需解析为 cron 参数后调用一次 AIS 命令。不得为了确认实现方式而检索历史、命令、
工作空间或表结构。

**AIS Failure Handling**: If the command fails (for example authentication,
connection, or validation failure):
- Stop immediately and report the error
- DO NOT attempt to use the retired daemon CLI as a workaround
- DO NOT inspect or write the AIS database `ais.db` (under `TeleAgent/ais/`
  or `TeleAgent/users/<owner>/ais/`) through `sqlite3`, Python, PowerShell,
  or any other script; this bypasses AIS and is rejected

The only supported creation path is one invocation of AIS. Use the shell-specific
UTF-8 stdin transport in SKILL.md (PowerShell here-string on Windows, quoted
here-document on macOS/Linux):

```bash
ais schedule create --json -
```

Never use `teleai-agent-schedule`, a scheduler daemon, `--offline` options,
`sqlite3`, Python, PowerShell, or a script to read or write
`TeleAgent/ais/ais.db`.

## Fixed Procedure

1. Parse the request locally from the user's message.
2. Build one JSON payload with the fields below.
3. Run `ais schedule create --json -` once, supplying JSON via the shell-specific stdin pattern in SKILL.md.
4. On success, state the task title and schedule. On failure, report the
   command error and stop.

Do not add discovery, validation, retry, or fallback steps. AIS validates the
payload authoritatively.

## Payload

Recurring task:

```json
{
  "title": "每日讲个冷笑话",
  "schedule_type": "cron",
  "cron_expression": "0 9 * * *",
  "timezone": "Asia/Shanghai",
  "task_prompt": "讲个冷笑话",
  "workspace_id": "<current-workspace>"
}
```

Relative one-time reminder (“3分钟后提醒我喝水”):

```json
{
  "title": "喝水提醒",
  "schedule_type": "once",
  "run_after_seconds": 180,
  "timezone": "Asia/Shanghai",
  "task_prompt": "提醒我喝水",
  "workspace_id": "<current-workspace>"
}
```

`run_after_seconds` is a positive integer, create-only, and mutually exclusive
with `run_at` and `cron_expression`. For “N秒/分钟/小时后”, use N / N×60 / N×3600
seconds. Do not retrieve the current time or calculate an absolute timestamp.
AIS CLI resolves the delay when submitting creation. State the returned trigger
time, not a promise measured from the original user message.

Absolute one-time task (an explicit date/time):

```json
{
  "title": "项目日报",
  "schedule_type": "once",
  "run_at": "2026-09-22T15:00:00+08:00",
  "timezone": "Asia/Shanghai",
  "task_prompt": "生成项目日报",
  "workspace_id": "<current-workspace>"
}
```

Use the current workspace path for `workspace_id`, unless the user explicitly
selected another workspace. Set `task_prompt` to the user's requested work. Do
not turn a task request into instructions for creating a task.

## Execution Mode

`yolo_enabled` is an optional boolean, defaulting to `false` (normal mode).
Set it to `true` only if the user explicitly requests YOLO / 全自动执行 for
this scheduled task. Never inherit the current chat's execution mode.
YOLO approves tool permissions automatically; it does not answer questions.

## Time Mapping

Use timezone `Asia/Shanghai` unless the user specifies another IANA timezone.

| Natural language | `cron_expression` |
|---|---|
| 每天早上 9 点 | `0 9 * * *` |
| 每天早上 8 点 | `0 8 * * *` |
| 每天下午 2 点 | `0 14 * * *` |
| 每周一早上 9 点 | `0 9 * * 1` |
| 每周五下午 5 点 | `0 17 * * 5` |
| 每隔 1 小时 | `0 */1 * * *` |
| 每隔 30 分钟 | `*/30 * * * *` |

## Ask Only If Needed

### Mainland China workday task

“每个工作日早上9点提醒我喝水” uses this payload (and the same UTF-8 stdin
transport as every other create):

```json
{
  "title": "工作日喝水提醒",
  "schedule_type": "cron",
  "cron_expression": "0 9 * * *",
  "calendar": "china_workday",
  "timezone": "Asia/Shanghai",
  "task_prompt": "提醒我喝水",
  "workspace_id": "<current-workspace>"
}
```

The daily cron is required to include makeup weekends. AIS applies the holiday
calendar, with Monday–Friday fallback when annual data is unavailable. Use
Beijing time for this calendar. Do not ask for holiday dates or fetch them yourself.
For an explicit “周一至周五” request, use `0 9 * * 1-5` without `calendar`;
do not silently turn it into a holiday-aware schedule.

### Missing or ambiguous details

Ask one concise question only when task content, frequency, or execution time
is missing, or when the wording cannot be converted to one schedule. For
example, ask whether “明天” means a one-time task when no clock time is given.

## Example

User: `帮我创建一个讲个冷笑话的定时任务，每天早上 9 点执行`

Execute immediately:

```bash
ais schedule create --json - <<'AIS_JSON'
{"title":"每日讲个冷笑话","schedule_type":"cron","cron_expression":"0 9 * * *","timezone":"Asia/Shanghai","task_prompt":"讲个冷笑话","workspace_id":"<current-workspace>"}
AIS_JSON
```

On Windows use the PowerShell UTF-8 here-string pattern in SKILL.md with this
same JSON payload; do not execute the Bash example in PowerShell.
