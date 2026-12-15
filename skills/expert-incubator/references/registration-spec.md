# 安全审查与发布注册

## 暂存区与发布

专家在**发布暂存区**完成初始化、填充、头像生成、校验与安全审查，全部通过后由 MCP 工具 `publish_local_expert` 完成落盘与注册（AIS 负责落盘、安装记录和 Runtime Agent 注册）——**发布是全部工作完成后的最后一步，任务未完成不得发布**。代理不直接写数据库，也不直接调用 Runtime 的 Agent 接口，也不手动复制到加载目录。

暂存区结构（与 expert-creator 一致，由 `init_expert.py` 创建）：

```text
<专家根>/
├── .creator-staging/<operation>/<名称>/    发布暂存候选包（init 生成，operation 即 stagingId）
│   ├── .teleagent-plugin/plugin.json
│   ├── agents/<名称>.md
│   ├── avatars/expert.png
│   ├── skills/          init 自动创建空目录，按需填充技能
│   └── README.md
└── <名称>/                                 已发布专家（由 publish_local_expert/AIS 落位，代理不直接写）
```

- `operation` 由 `init_expert.py` 在 `op-<年月日-时分秒>-<随机>` 格式下生成，作为 `publish_local_expert` 的 `stagingId`（一个安全路径段），也作为内容的幂等键。
- 未过审专家只存在于 `.creator-staging` 下；查重扫描排除全部 `.creator-staging`（及旧的 `.incubator-*`）暂存/中转目录，中断残骸不占名、不阻塞同名重建。
- **发布**：候选包通过校验、安全审查与指纹计算后，调用 `publish_local_expert`（见下）完成落盘与注册；代理不手工复制、写入加载目录。

## 发布前必经步骤（顺序）

1. `init_expert.py` 初始化候选包到暂存区，得到 `operation`（stagingId）。
2. 填充内容、复制技能、生成头像（均在暂存区）。
3. `validate_expert.py --require-avatar` 完整校验（保持现有包格式：`source`、`avatars/`、64×64）。
4. `teleai_claw_scan` 安全审查（见下）。
5. `expert_tool.py fingerprint <候选包>` 计算指纹（AIS canonical-v1，返回 `sha256:...`）。本技能只使用 expert_tool.py 的 `fingerprint` 命令；其 `init`/`validate`/`avatar` 生成/校验的是 expert-creator 的 canonical 包格式，与本技能现有包格式（`source`、`avatars/`、64×64）不匹配，不得在本流程调用。
6. 调用 `publish_local_expert` 发布（见下）。

## publish_local_expert 发布

候选包通过校验、扫描和指纹后：

```json
{
  "name": "my-expert",
  "stagingId": "op-20261022-120000-abcd1234",
  "mode": "EXPERT_PUBLISH_MODE_CREATE",
  "candidateFingerprint": "sha256:..."
}
```

- `name` 必须等于候选包目录名。
- `stagingId` 是 `init_expert.py` 返回的 `operation`。
- `candidateFingerprint` 是 `expert_tool.py fingerprint` 的输出。
- 创建时不传 `expectedFingerprint`；**修改已有自建专家**时用 `EXPERT_PUBLISH_MODE_UPDATE` 并传 `expectedFingerprint`（编辑前安装内容的旧指纹）。

### 返回值处理

| outcome | 处理 |
| --- | --- |
| `PUBLISHED` | 只有 `expert.runtimeSync == EXPERT_RUNTIME_SYNC_SYNCED` 才告诉用户“已可使用”。 |
| `WAITING_SYNC` | 文件与记录已保存，注册未完成；告诉用户“已保存，后台会自动重试，通常一分钟内恢复，重启客户端也会自动重新加载”。不要重新生成，也不要重复发布。 |
| `CONFLICT` | 名称被占用。先刷新“我的专家”；若 `error_code` 是 `EXPERT_NAME_CONFLICT` 且候选指纹与磁盘已有内容一致，刷新后重试；否则请用户换名，不覆盖。 |
| `INVALID` | 按 `error_code` 修包后重新校验、扫描、指纹。`EXPERT_INSTALLED_PACKAGE_INVALID` 表示已安装专家损坏，应先修复/重装已安装专家，不是候选包的问题。 |
| `NOT_SELF_CREATED` | 平台专家，不允许原地修改；走“平台专家复制”后按创建发布。 |
| `CONTENT_CHANGED` | `EXPERT_CONTENT_CHANGED`：已安装内容在编辑期间变了，重新读取安装目录并重算旧指纹；`EXPERT_CANDIDATE_CHANGED`：扫描后候选内容变了，重新校验、扫描、指纹后再发布。 |
| `NOT_INSTALLED` | 更新目标不存在；刷新列表，确认后再新建。 |
| 非业务错误 | 文件、数据库、Runtime 等基础设施错误；不要宣称成功；可按相同输入重试（指纹即幂等键），不换名、不改内容绕过。 |

发布失败**不要靠换名绕过**，先按 `outcome`/`error_code` 处理。工具超时后用相同输入重试；只有返回 `EXPERT_CANDIDATE_CHANGED` 才说明候选真的变了。

## 安全审查实现：teleai_claw_scan

安全审查调用平台安全扫描工具 `teleai_claw_scan` 完成，扫描代码与能力均在平台侧，本包只做编排：

1. 调用 `teleai_claw_scan`：`scan_type` 取 `expert`（专家快捷模式，等价 target=expert + combined：plugin.json 必填合规 + skills/ 代码安全 + 技能权限聚合审计 + 实际能力一致性审计 + LLM 复核），`expert_path` 指向暂存区内的专家目录，`output_format` 取 markdown。
2. 判定只统计位置在专家目录内的发现；权限超配、能力一致性偏差等审计结论按其标注的风险等级判定，高危即阻断，中低风险如实记录不阻断。专家模式只扫专家包的 `skills/` 与配置文件，`agents/`、`avatars/` 等结构目录不按技能规则扫描，不产生“缺少 SKILL.md”类误报；若 skills/ 下技能报出问题均为真实发现，须正常处理。
3. 专家目录内无高危项 → 审查通过；存在高危项 → 修复后重新扫描，最多 3 次。
4. 报告的 LLM 深度分析未覆盖专家目录内代码时，代理须自行读取专家目录内全部脚本文件完成代码审查，与规则引擎结果合并判定。
5. 连续 3 次失败 → 清理暂存区内该专家目录（`.creator-staging/<operation>/<名称>`），停止交付，把最后一次报告中专家目录内的问题清单发送给用户；清理后禁止发布。加载位置全程未被手工触碰。

**深度分析补充**：报告的 LLM 深度分析部分可能未提取到专家目录内代码；此时代理须自行逐个读取专家目录内全部脚本文件完成代码审查（识别变形代码、文件删除/数据外传/权限提升等恶意行为），与规则引擎结果合并判定。

## 头像与发布前校验

头像是内容流水线最后一步，在暂存区的专家目录上生成（不走“发布后再补路径”）。发布前须用 `validate_expert.py --require-avatar` 完成包含头像的完整校验，随后连同安全扫描一起通过。**专家发布后（已安装到 `publish_local_expert` 指向的加载位置）不得直接修改任何文件**；后续变更必须重新走“暂存区新候选 → 完整校验 → 安全扫描 → fingerprint → `publish_local_expert`（UPDATE，传旧指纹）”流程。

## 修改已有自建专家

1. 读取安装目录 `<专家根>/<名称>`，用 `expert_tool.py fingerprint` 计算旧指纹。
2. 确认是自建专家（`source: user_created`；最终授权以 AIS 安装记录为准）。平台专家走“平台专家复制”。
3. 用 `init_expert.py` 新开暂存候选，把安装目录内容复制到候选包，删除 `skills-metadata.json`（如存在）。
4. 只改用户确认的范围；名称、Agent 文件名与 `source` 保持不变；改名按“新建”处理，新名称不得与任何已有专家或插件重名——plugin.json 的 name 是专家的唯一标识；displayName（花名）同样不得与其他专家重名。用户坚持同名时拒绝并请其换名。
5. 重新校验、扫描、计算新指纹。
6. 用 `EXPERT_PUBLISH_MODE_UPDATE` 发布，传第 1 步读到的旧指纹。
7. 若收到 `EXPERT_CONTENT_CHANGED`，说明旧指纹已过期，重新读取安装目录、重新校验、扫描、指纹后再发布，不要强行覆盖。

## 平台专家复制

平台专家保持原包和平台更新关系，不原地修改：

1. 读取原包，确认新名称（不能与原名称相同，也不得与其他已有专家或插件重名——plugin.json 的 name 是专家的唯一标识，displayName 也不得与其他专家重名）。
2. 新开暂存候选目录，复制原包内容，删除 `skills-metadata.json`（如存在）。
3. 修改 `plugin.json` 的 `name`、`agents` 与角色文件名/目录名到新名称，`source: user_created`。
4. 重新生成或确认头像、展示信息和推荐问题。
5. 校验、扫描、指纹，按 create 发布。

## 收尾话术

- `PUBLISHED` 且已同步：可以说“已发布并可使用”，并提示用户在“我的专家”里选择。
- `WAITING_SYNC`：只能说“已保存，等待同步”；不要建议重新生成。
- `CONFLICT`：说明名称被占用，给换名或刷新后重试的选择。
- `INVALID`：给出稳定的 `error_code` 和需要修的具体项，不要泛泛说“失败了”。
- 基础设施错误：说明是临时故障，保留候选包，等待重试；不要删除候选包。
- 不能宣称“AIS 已认证安全”；发布接口只返回发布和注册结果。