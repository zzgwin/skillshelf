# Updating Tasks

## Command Syntax

**Failure Handling**: If the command fails (e.g. missing `AIS_RUN_TOKEN`, "run token is invalid", connection error):
- Stop immediately and report the error
- DO NOT attempt to read the AIS database or any retired daemon command as a workaround

### Enable/Disable Tasks

```bash
# Enable task
ais schedule enable <schedule-id>

# Disable task
ais schedule disable <schedule-id>
```

### Modify Task Properties

Use the shell-specific UTF-8 stdin pattern in SKILL.md, with the command
`ais schedule update <schedule-id> --json -` and the JSON patch as stdin.
On Windows, do not pass JSON as a native command-line argument. On macOS/Linux,
use a quoted here-document. `run_after_seconds` is create-only; updates use an
explicit RFC3339 `run_at`.

**Patch fields** (JSON object; only the keys you include change, everything else keeps its stored value):
- `"title"` - Update task name
- `"task_prompt"` - Update task requirement（遵循 SKILL.md「任务要求」规则：有明确表述则原样复制，否则尽可能准确、全面描述意图）
- `"cron_expression"` - Update schedule (cron tasks), e.g. `"30 9 * * *"`
- `"run_at"` - Update execution time (once tasks), RFC3339 timestamp
- `"timezone"` - Update timezone (IANA name, e.g. `"Asia/Shanghai"`)
- `"calendar"` - `"china_workday"` selects mainland China holidays/makeup workdays;
  it requires a daily fixed-time cron (`"0 9 * * *"`) and `"Asia/Shanghai"`.
  Changing a task to “每天” or an explicit “周一至周五” must also send
  `"calendar": ""` to clear this filter. Omission preserves the current calendar.
- `"workspace_id"` - Update workspace
- `"provider_id"` / `"model_id"` / `"agent"` - Update model selection
- `"yolo_enabled"` - Boolean: `true` enables YOLO, `false` restores normal mode.
  Omit it unless the user requests a mode change. Changes apply to the next run,
  not a run already in progress. YOLO does not answer questions automatically.

**Patch rules**:
- An empty patch `{}` is invalid; include at least one field
- `"field": null` counts as not provided (keeps the stored value)
- Unknown keys are rejected — do not invent fields
- `tool_overrides` / `referenced_files` / `referenced_skills` / `enabled_mcp_servers` replace the whole task context when present — include all desired entries, not just the additions

## Prompt Update Rules

Apply these rules only when the user changes the task requirement or when the update patch will include `"task_prompt"`.

### Content or `task_prompt` changes

- Reclassify the new trigger-time behavior as **提醒通知类**, **自动执行类**, or **意图不明确**
- Follow "Task Intent and Prompt Generation" in [add-task.md](add-task.md) to generate the final prompt
- For reminder tasks, rewrite the new content into a natural trigger-time instruction that directly sends the user a concise reminder
- For execution tasks, preserve the actionable query, collection, check, summary, generation, synchronization, or other work requirements
- If intent is unclear, ask whether the user wants "到点仅发送提醒" or "到点自动执行事项" before showing the update preview
- When switching between reminder and execution behavior, replace the complete prompt instead of partially appending text to the old prompt

### Non-content changes

When the user only changes the task name, schedule, workspace, or enabled status:
- Preserve the existing prompt exactly
- Do not reclassify or rewrite the task content
- Do not include `"task_prompt"` in the update patch

## Workflow

**Why stop on errors**: When a scheduler command fails, continuing can cause confusion or show incorrect data to the user. Stop immediately and report the error clearly.

1. **Get Task List**
   ```bash
   ais schedule list
   ```
   **⚠️ Check Result**: Success → continue, Failure → STOP

2. **Identify Target Task**
   - Match from list using: task ID, `title`, time, content, or combination
   - **Multiple matches**: Use question tool for disambiguation
   - **No matches**: Show message, STOP

3. **Parse Modification Type**
   - **Enable/Disable**: Keywords "启用", "开启", "停用", "禁用", "关闭"
   - **Property update**: Keywords "改成", "修改", "添加", "移除"
   - **任务要求变更**：用户给出新的明确表述时原样写入 `"task_prompt"`；仅笼统说明时按意图尽可能准确、全面描述（同 SKILL.md「任务要求」规则）
   - **Prompt update**: If task requirements change, apply "Prompt Update Rules" before continuing
   - **Non-content update**: Keep the existing prompt unchanged

4. **Show Task Card Preview**

   ```markdown
   | 📋 定时任务详情（更新预览） |
   |:---|
   | **任务名称**：<title> |
   | **任务要求**：<task_prompt> |
   | **执行频率**：<frequency> |
   | **执行时间**：<time> |
   | **工作空间**：<workspace_id> |
   | **使用技能**：<skill> |
   | **使用MCP**：<mcp> |
   | **启用状态**：<status> |

   **变更说明**：
   • <field>：<old> → <new>
   ```
   - If the prompt changes, `任务要求` must show the exact final content passed in `"task_prompt"`
   - If the prompt does not change, show the existing task requirement unchanged

5. **Confirm with User** ⚠️ **REQUIRED STEP**

   **⚠️ IMPORTANT**: Always use question tool to get user confirmation BEFORE executing any command to prevent unintended changes.
   - **Do not execute command until user confirms**

6. **Execute Command**

   **Only AFTER user confirmation**, execute the appropriate command:

   **For Property Updates**:
   ```bash
    ais schedule update <schedule-id> --json -
   ```

   **For Enable/Disable**:
   ```bash
   ais schedule enable <schedule-id>
   ais schedule disable <schedule-id>
   ```

   **⚠️ Check Result**: Success → show success (the updated schedule object is returned as JSON), Failure → STOP and show error

## Examples

### Example 1: Modify Execution Time

**User**: "把每天早上9点的日报任务改成9点半"

```bash
# Step 1: Get task list
ais schedule list

# Step 2: Identify task
Match: "每天早上9点的日报" → gen-001

# Step 3: Parse modification
Type: Property update (time)

# Step 4: Show preview
| 📋 定时任务详情（更新预览） |
|:---|
| **任务名称**：日报汇总 |
| **任务要求**：查看所有人员的日报并进行汇总 |
| **执行频率**：每天 |
| **执行时间**：9:30 |
| **工作空间**：/workspace |
| **使用技能**：无 |
| **使用MCP**：无 |
| **启用状态**：✅ 开启 |

**变更说明**：• 执行时间：09:00 → 09:30

# Step 5: Confirm with user (使用 question tool)
Question: "确认要修改吗？"
User: "确认"

# Step 6: Execute
ais schedule update gen-001 --json - <<'AIS_JSON'
{"cron_expression":"30 9 * * *"}
AIS_JSON
✅ 任务已更新成功
```

### Example 2: Disable Task

**User**: "把周五的日报汇总先停用一下"

```bash
# Step 1-2: Get list and identify
ais schedule list
Match: "周五的日报" → gen-002

# Step 3: Parse modification
Type: Disable operation

# Step 4: Show preview
| 📋 定时任务详情（更新预览） |
|:---|
| **任务名称**：日报汇总 |
| **任务要求**：查看所有人员的日报并进行汇总 |
| **执行频率**：仅一次 |
| **执行时间**：2026-03-20 09:30:00 |
| **工作空间**：/workspace |
| **使用技能**：无 |
| **使用MCP**：无 |
| **启用状态**：❌ 停用 |

**变更说明**：• 启用状态：✅ 开启 → ❌ 停用

# Step 5: Confirm with user (使用 question tool)
Question: "确认要修改吗？"
User: "确认"

# Step 6: Execute
ais schedule disable gen-002
✅ 任务已更新成功
```

## Error Handling

### ais schedule list Fails

```
❌ 无法获取任务列表

错误详情：[error output]
```

### Task Not Found

```
❌ 未找到匹配的任务

请尝试：
1. 使用"查看任务列表"查看所有任务
2. 使用更具体的关键词
```

### Update/Enable/Disable Fails

```
❌ 操作失败

任务ID：<schedule-id>

可能原因：
• 任务不存在
• 无效的cron表达式或时间格式
• patch 含未知字段

错误详情：[error output]
```
