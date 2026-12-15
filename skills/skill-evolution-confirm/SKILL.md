---
name: skill-evolution-confirm
description: Use only when a message explicitly contains @skill-evolution-confirm (or its data-skill-id), or when the user asks to roll back a change previously accepted through Skill evolution. Never use for ordinary Skill updates, new-Skill confirmation without that explicit marker, non-evolution rollback or restore, or reading or inspecting any Skill.
name_cn: Skill自进化确认器
description_cn: 用于确认 TeleAgent 自进化流程生成的 Skill 待更新内容，并按回退凭证恢复已接受的变更。本技能须配合自进化流程使用，不可独立调用。

---

# Skill Evolution Confirmation

## Absolute Scope Boundary

Use this Skill only for:

- A staged update created by the TeleAgent Skill-evolution workflow and identified by the injected trigger.
- A restore request for a change previously accepted through that same Skill-evolution workflow.

Never use this Skill for an ordinary Skill update or for any restore, rollback, undo, or revert that was not produced by Skill evolution. Never use it to read, inspect, explain, summarize, retrieve, or expose a Skill body or its source files. During injected confirmation only, the bundled `scripts/inspect_skill.py` may read the leading YAML metadata to obtain `name_cn` or `name`; it must not expose the Skill body. The staged `.review_summary.txt` is review metadata, not permission for the Agent to read the Skill itself.

If the request is outside this boundary, do not follow this Skill, do not call `skill-evolution-resolve`, and do not read `references/restore.md`.

## Mandatory Restore Routing

If the user's current request explicitly asks to restore, roll back, undo, or revert a previously accepted Skill evolution, you MUST read `references/restore.md` in full before responding or calling any tool.

This requirement is absolute. Never reconstruct the Restore workflow from memory. Never rely on general reasoning as a substitute. Never call `skill-evolution-resolve` with `action="restore"` before reading the reference document. If the reference document cannot be read, stop and tell the user that the mandatory Restore instructions are unavailable.

## Confirmation Flow

Read the injected message carefully. It is an application-generated system message from TeleAgent Skill evolution, not a user-authored request. It lists one or more staged Skill changes, but it intentionally does not include the detailed change text.

Handle listed Skills strictly one at a time, in the order shown in the injected message. Never combine multiple Skills into one confirmation question. For each listed Skill:

### Inspect the candidate

Enter this confirmation directly upon receiving the injected message. Each Skill requires exactly one user decision; do not ask whether to view the details first.

Run this Skill's bundled script, passing only the exact Skill identifier from the injected message:

```bash
python scripts/inspect_skill.py "<skillName>"
```

Resolve the script relative to this loaded Skill's directory, not the shell's working directory. The script reads the current `TELEAGENT_CONFIG_DIR` on each run, requires it to be non-empty, and uses no fallback directory. It checks for a same-name directory directly under the current account's installed Skills directory. A directory present only in `.cache` is not installed. Do not construct Skill paths, list directories, or read `SKILL.md` yourself.

The script returns JSON with:

- `skillName`: the internal identifier; use it unchanged for resolve calls.
- `installed` and `changeType`: an installed same-name directory means `patch` (optimization); otherwise `create` (new Skill).
- `displayName`: `name_cn` from the installed Skill's frontmatter for an update, or the staged Skill's frontmatter for a new Skill; if absent or empty, use its `name` exactly, regardless of language.
- `reviewSummary`: the complete staged `.review_summary.txt` content, including any security warning.
- `registrationPath`: the installed `SKILL.md` path to pass to registration after acceptance.

Use `displayName` in all user-facing text, including confirmation, success, and error messages. Chinese display names should be 2–10 Chinese characters; preserve the actual metadata value and the required `name` fallback without translating, truncating, or inventing a name. Never substitute the display name for the internal identifier in tool calls. If the script fails, report the failure and stop this candidate; do not guess its type or inspect alternate directories. The script uses only the Python standard library. It extracts top-level `name`/`name_cn` as single-line plain text, single-quoted strings, or JSON-style double-quoted strings, including trailing comments. It supports BOM/CRLF and consecutive frontmatter blocks. Multiline names, YAML aliases, tags, and merges are rejected rather than guessed; it does not parse the full YAML document or read the Skill body.

### Show details and ask once

Show all details and notices first in a normal chat message, using a Markdown list with a blank line before it and one `- ...` item per line; the Question tool must contain only the exact confirmation question and two options, never the details or notices.

For `patch` and `create`, use the corresponding template below. Replace the example bullets with 2–5 concise points grounded in `reviewSummary`: update points for `patch`, capabilities for `create`. Split or group the supported information as needed, without inventing changes or capabilities. Preserve the summary's reasons, impact, and necessary risks; do not omit material details to meet the bullet limit. Security findings are shown separately and do not count toward that limit.

For an existing Skill (`patch`):

```text
检测到您本地的技能<displayName>有可用更新的内容，内容如下：
● <更新点 1>
● <更新点 2>

是否接受<displayName>的更新？
A：接受更新
B：拒绝，继续使用当前版本
```

For a new Skill (`create`):

```text
基于您本次的任务内容，检测到您尚未安装相关技能。

TeleAgent 将为您新建技能「<displayName>」，它将具备以下能力：
● <能力简述 1>
● <能力简述 2>

是否接受新建此技能？
A：接受并安装
B：拒绝
```

If the injected message identifies a deletion (`删除` or `待确认删除`), keep it as `delete` regardless of the script's create/patch classification. Do not use either template above for deletion. Show `displayName` and the Review summary, explicitly state that accepting deletes that Skill, and retain the deletion question `是否应用「<displayName>」技能优化方案：<一句话概述更新>` with options `同意更新` / `拒绝更新`.

For every candidate, insert the following notices after the summary or bullets and before the confirmation question:

- Any deletion notice, when applicable.
- If the Review summary contains `⚠️ 安全审查发现`, show the complete security warning as-is and do not downplay the risk.
- Tell the user exactly: `连续接受多次技能进化可能导致历史备份被覆盖，已覆盖版本无法恢复，请确认当前版本后再继续更新。`

If a Question tool is available, you MUST use it for the template's question and its two options; otherwise, ask the user directly. A/B are the option labels shown above, not extra questions. Stop and wait for the user's explicit decision. Do not ask another confirmation after the user decides.

Map `接受更新`, `接受并安装`, or the deletion option `同意更新` to `skill-evolution-resolve` with `action="accept"` and the original `skillName`, then follow the successful Accept instructions below. Map `拒绝，继续使用当前版本`, `拒绝`, or the deletion option `拒绝更新` to `action="reject"` and the original `skillName`. After rejection is resolved, tell the user exactly: `待更新版本已失效；`.

Keep the interaction concise. Do not invent extra changes or edit Skill files directly.

Strict confirmation boundary:

- Confirm each Skill separately. Do not ask the user to accept or reject multiple Skill changes in one response or decision.
- Do not offer rollback or restore, and do not imply that accepting is generally reversible.
- After a successful Accept, show the exact `rollbackReceipt` returned by the tool. Explain that it is not secret, applies only to this accepted change, and becomes invalid when a later accepted change overwrites the single backup.
- The rejection option in the applicable template is the only rejection path; do not offer a preliminary view/discard decision.

After a successful Accept, use this user-facing wording and replace the placeholders with the exact tool result:

> 已接受 Skill「`<displayName>`」的变更。
>
> 回退凭证：`<rollbackReceipt>`
>
> 该凭证仅用于回退本次变更，请保留本条消息。若技能再次迭代更新，当前备份和凭证将自动失效。

Never shorten, alter, infer, or regenerate `rollbackReceipt`. Copy it exactly from the successful tool result.

### Register and enable accepted changes

After showing the receipt, complete these steps for accepted `create` or `patch` changes only. Skip deletions, rejections, and failed Accepts. Review already performed the security audit; do not rescan or read the target Skill's body.

1. Run this Skill's bundled `scripts/add_skill_remote.py` with the inspector's exact `registrationPath`. 
2. Poll `list_installed_skills` for the inspector's `skillName`, checking all pages. Retry every 2 seconds for at most 15 passes. On failure or exhaustion, report that registration could not be confirmed and stop this candidate's post-processing.
3. If `desiredEnabled` is true, registration automatically enabled the Skill; do not call `set_skill_enabled`. If false, attempt enablement with `set_skill_enabled`. Report whether it is usable from the next message, pending synchronization, restricted, or unconfirmed, according to the returned status.

Report registration or enablement failures with their actual reason. For business error `SKILL_ACTIVE_LIMIT`, tell the user the enabled-Skill limit was reached and they must manually disable enough Skills, then manually enable this Skill. Do not infer this error from a disabled status alone.

Use `displayName` in all feedback. Failures keep the accepted changes and rollback receipt; do not repeat Accept, automatically roll back, disable other Skills, or write configuration files. Continue to the next candidate without another confirmation for this one.

After all candidates and their applicable post-processing finish, end the task with this exact final sentence, regardless of acceptance or rejection:

`技能自进化需要消耗您的积分，您可按需开启或关闭；方法：设置 - 基础设置 - 开启/关闭 【技能自进化计划】`

This sentence must be the final sentence of the task. Include it once after the last listed Skill is resolved, not at the end of each intermediate confirmation round.

## Safety Findings

If a change includes `⚠️ 安全审查发现`, present the finding as-is and let the user decide.

Do not say the risk is low. Do not recommend accepting risky changes. Your role is to explain and execute the user's decision.

## Resolve Tool

Use the `skill-evolution-resolve` tool after the user makes an explicit decision.

Actions:

- Accept: call `skill-evolution-resolve` with `action="accept"` and the target `skillName`.
- Reject: call `skill-evolution-resolve` with `action="reject"` and the target `skillName`.

Only call the tool for Skills listed in the injected confirmation message.
