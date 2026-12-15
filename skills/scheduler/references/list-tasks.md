# Listing Tasks (scheduler list)

## Command Syntax

**Usage**:
```bash
ais schedule list
```

Optional: `ais schedule list --include-deleted` also returns soft-deleted tasks.

**Failure Handling**: If the command fails (e.g. missing `AIS_RUN_TOKEN`, "run token is invalid", connection error):
- Stop immediately and report the error
- DO NOT attempt to read the AIS database or any retired daemon command as a workaround

**Output Format**: One JSON object with all tasks flattened (the CLI follows pagination internally): `{"schedules": [...]}`

## Workflow

**Why stop on errors**: When a scheduler command fails, continuing can cause confusion or show incorrect data to the user. Stop immediately and report the error clearly.

1. **Execute Command** - Run `ais schedule list`
   - **Success**: Proceed to step 2
   - **Failure**: Stop and show error: `❌ 无法获取定时任务列表\n\n错误详情：[error output]`

2. **Parse JSON** - Extract the `schedules` array; the task count is `schedules.length`

3. **Identify Filters** (Optional) - Analyze user input for filter conditions
   - **Status**: "启用/开启" → `enabled === true`, "禁用/关闭" → `enabled === false`
   - **Type**: "周期/cron" → `schedule_type === "SCHEDULE_TYPE_CRON"`, "一次性/once" → `schedule_type === "SCHEDULE_TYPE_ONCE"`
   - **Name**: "包含xxx" → `title.includes(keyword)`
   - **Content**: "内容包含xxx" → `task_prompt.includes(keyword)`
   - Use AND logic for multiple conditions

4. **Apply Filters** - Filter `schedules` array based on identified conditions

5. **Format & Display** - Convert to user-friendly table format

   **Field Mapping Rules**:
   - `title` → `名称` (task identifier)
   - `cron_expression`/`run_at` → `执行时间`
     - Cron: Convert "0 9 * * *" → "每天 09:00", "0 14 * * 1" → "每周一 14:00"
     - Once: Convert run_at "2026-03-20T00:00:00Z" → "2026-03-20 08:00" (UTC to local time)
   - `task_prompt` → `内容` (truncate to 16 chars + "...")
   - `enabled` → `状态` (✅ 已启用 / ❌ 已禁用)

   **Display Format (With Tasks)**:
   ```markdown
   ✅ 定时任务查询完成！共查询到 N 个定时任务

   🔍 过滤条件：[条件名称] [if applicable]

   | 名称 | 执行时间 | 内容 | 状态 |
   |:-----|:---------|:-----|:-----|
   | 每日AI进展 | 每天 09:00 | 简单总结一下大模型领域最新动向和... | ✅ 已启用 |
   | 房价走势 | 2026-03-20 15:00 | 北京今年房价走势 | ❌ 已禁用 |
   ```

   **Display Format (No Tasks)**:
   ```markdown
   ✅ 定时任务查询完成！未找到符合条件的定时任务
   ```

## JSON Response Format

**Response Structure**:
```json
{
  "schedules": [...]   // Array of task objects, every field always present
}
```

**Task Object Example**:
```json
{
  "id": "gen-1a2b3c",
  "title": "定时测试任务",
  "schedule_type": "SCHEDULE_TYPE_CRON",
  "cron_expression": "0 9 * * *",
  "run_at": null,
  "timezone": "Asia/Shanghai",
  "task_prompt": "测试任务",
  "workspace_id": "/workspace",
  "enabled": false,
  "next_fire_at": null,
  "version": "3",
  "created_at": "2026-09-30T04:00:00Z",
  "updated_at": "2026-09-30T04:00:00Z",
  "task_context": {"tool_overrides": {}, "referenced_files": [], "referenced_skills": [], "enabled_mcp_servers": []}
}
```

- `schedule_type`: `"SCHEDULE_TYPE_CRON"` or `"SCHEDULE_TYPE_ONCE"`
- `enabled`: `true` = enabled, `false` = disabled
- `next_fire_at`: next occurrence (null when disabled)
- The `id` value is what `run`/`update`/`delete`/`enable`/`disable` take as `<schedule-id>`

## Example

**User Input**: "查看已启用的任务"

**Workflow**:
1. Execute `ais schedule list`
2. Parse JSON
3. Identify filter: "已启用" → `enabled === true`
4. Apply filter
5. Display result

**Output**:
```markdown
✅ 定时任务查询完成！共查询到1个已启用的定时任务

🔍 过滤条件：已启用

| 名称 | 执行时间 | 内容 | 状态 |
|------|----------|------|------|
| 每日新闻收集 | 每天 09:00 | 收集昨天AI行业热点新闻 | ✅ 已启用 |
```
