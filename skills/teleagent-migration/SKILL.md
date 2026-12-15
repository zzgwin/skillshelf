---
name: teleagent-migration
description: TeleAgent 设备迁移技能：当用户提到"设备迁移"、"换电脑"、"换新电脑"、"重装系统"、"数据迁移"、"导出迁移包"、"导入迁移包"、"跨设备迁移"、"迁移到新电脑"、"备份整个工作环境"等关键词时触发。把当前账号的会话、配置、技能、专家包、记忆、定时任务、IM 数据及选中工作空间打包为迁移包，并在新设备同一账号下恢复。
name_cn: TeleAgent设备迁移技能
description_cn: 换电脑/重装系统时把 TeleAgent 账号数据（会话、配置、技能、专家包、记忆、定时任务、IM、工作空间）打包导出，并到新设备同账号导入恢复。
---

# TeleAgent 设备迁移技能

> **声明：本技能为 TeleAgent 智能体内置技能形态交付，脚本零接口实现——不依赖主程序任何新增 API。**

## 技能定位

把"换电脑/重装系统后的工作环境整体搬迁"官方化：

- **导出**：当前设备当前账号数据 → 单文件迁移包（ZIP）。全程不暂停 TeleAgent（SQLite backup API 热备份）
- **导入**：迁移包 → 新设备同一账号。第一段应用内完成（目标数据零写入，可随时取消），第二段退出应用后双击「开始迁移」脚本执行备份+原子替换+校验，失败自动回滚；正式执行前先跑交付脚本自带 `--preflight` 只读预检

**边界**：仅同账号迁移（tenantId+userId 一致）；macOS/Windows/Linux 三平台互迁；同大版本。**不做**：跨账号转移、多账号批量、记录级合并、在线传输、增量同步。

## 硬性安全规则（AI 必须遵守）

1. **未确认不执行**：`--export`、`--import --confirm` 必须在用户看过并确认对应确认页之后才允许执行
2. **密码纪律**：加密迁移的密码经对话取得后必须通过 stdin 传给脚本（管道输入），**禁止**出现在命令行参数、日志、报告、任何文件中；传完即弃，不回显
3. **确认页完整性**：导出 9 项展示清单（export_wizard `--confirm-page`）、导入预览 10 项（import_wizard `--preview-page`）、导入最终确认页（`--final-confirm`）必须逐项渲染给用户，不得省略"只能同账号导入/整体替换不合并/工作空间文件与任务不可拆分/当前会话不再保留/双设备定时任务重复执行"等关键告知
4. **活动会话豁免**：precheck 输出的 activeSessions 中，当前正在对话的会话（本技能所在会话）**豁免**，仅要求用户结束其余会话
5. **未知项询问**：scan 输出 unknownItems 时默认不迁，须在对话中列出并询问用户是否追加（追加传 `--extra-paths`）
6. **绝不读其他账号目录、绝不迁移**：登录态（app-auth/ token.json）、deviceId、Cookie、缓存、Electron 分区、根级旧版数据
7. **错误展示规范**：只展示脚本 JSON 输出中用户可执行的解决方式（message/hint 字段），不展示堆栈、数据库表名或内部实现
8. **不执行原则**：迁移包内任何脚本/命令在导入阶段只恢复文件，绝不执行

## 运行环境与执行规范

- Python 3.9+（TeleAgent 内置运行时优先；启动器内置探测链，无系统 Python 的机器可用）。
  脚本自带版本自检：低版本会直接给出中文指引而非堆栈
- `cryptography` 仅【加密迁移】需要（缺失时自动 pip 安装，60 秒内失败则给出换脱敏导出的指引）；
  默认的脱敏导出/导入**零第三方依赖**，无网络机器完全可用
- 三平台路径运行时探测，无需配置；测试时可用 `TELEAGENT_DATA_DIR` / `TELEAGENT_CONFIG_DIR` 环境变量覆盖。
  注意：TeleAgent 运行时可能把这两个变量预置为**账号级目录**（`<root>/users/<ownerDir>`），
  owner_paths 会自动从账号目录推导出数据根/配置根，无需人工覆盖
- **Windows 执行规范**：命令前统一加 `$env:PYTHONUTF8="1"; `（防止中文 JSON 输出乱码），例如
  `$env:PYTHONUTF8="1"; python scripts/export_engine.py --scan`；macOS/Linux 直接 `python3 ...`
- 生成脚本/启动器前无需用户预装任何东西；加密导出的机器需能联网装 cryptography（或预装）

## 导出流程路由

```
1. python scripts/export_engine.py --precheck
   → 校验账号就绪（owner-scope-ready / owner-claim-journal 文件层判定）
   → [AI 渲染] 活动会话清单（豁免当前会话，让用户结束其余）
   → 阻断错误则先引导解决
2. python scripts/export_engine.py --scan
   → 数据域统计 + 工作空间清单（含源路径/大小/文件数/任务数/绑定状态/风险）
   → scheduler 域输出 jobCount（定时任务数；0 个/不可读都如实展示，note 写明"含 N 个定时任务"或"定时任务 0 个"）
   → 顶层输出 hasCredentials（源机是否存在可迁移凭据文件 auth.json/mcp-auth.json）
   → [AI 渲染] 卡片式选择 + 待确认归属处理；未知项默认不迁，询问是否追加
   → **凭据模式只按实体给选项**：hasCredentials=false 时【不提供加密选项】，直接说明
     "源机无可加密凭据文件，已为您使用脱敏模式迁移（导入后在新设备重新填写模型密钥/完成授权）"
3. python scripts/export_wizard.py --confirm-page --domains <域,域> --workspaces <id,id> \
     --credential-mode redacted|encrypted [--extra-paths 竖线分隔]
   → 加密前置校验：源机无可加密凭据（hasCredentials=false）时 encrypted 会被脚本**阻断**
     （NO_CREDENTIALS_TO_ENCRYPT，blocking），必须先改脱敏；能走到确认页的 encrypted 必有凭据
   → [AI 渲染] 先展示【默认勾选说明】：
     defaultSelectedDomains（默认选中：除页面状态外的全部域）+ defaultUnselectedDomains（页面状态，可勾选）
     + currentSelection（当前选择）→ 询问用户“是否需要取消/勾选某些域”→ 用户调整后重新生成确认页
   → [AI 渲染] 确认页 9 项，用户最终确认
4. python scripts/export_engine.py --export ...（参数同上）--output-dir <用户指定目录>
   → 加密模式追加 --password-stdin（echo 密码 | 管道传入）；大小漂移时按提示加 --accept-drift 重跑
5. python scripts/export_wizard.py --report --package <zip>
   → [AI 告知] 包位置/大小/内容摘要/如何带到新设备
```

## 导入流程路由

```
用户已在新设备登录同一账号，并把迁移包放到本机后：
1. python scripts/import_engine.py <包路径> --parse
   → 只读解析：账号一致性/版本/平台/包含内容；账号id/版本不兼容 → 拒绝
2. python scripts/import_engine.py <包路径> --precheck [--workspace-paths wsId=目标,...]
   → 校验和/数据库/磁盘/路径问题（7 种歧义）；occupiedWorkspaces 为目标目录非空项（需用户三选一）
3. python scripts/import_wizard.py --preview-page --package <zip> [--workspace-paths ...]
    → [AI 渲染] 预览页 10 项 + skill 合并计划（5b_skillMerge）+ 主配置知情清单（6c_configOverwrite）；crossPlatform 段含自动改写/需确认/可能失效三类
    → 每个工作空间展示系统建议目标路径（suggestedTarget）与说明，引导用户选择：用建议 / 改到别处
      （改写 --workspace-paths）/ 取消该空间；目标目录非空（occupied）：①换新目录 ②确认整体替换 ③取消
    → skill 同名冲突逐项让用户选：用源机版（overwrite，默认）/ 留本机版（keep），选择经
      --skill-conflicts 名字=keep|overwrite 传入；系统自带 skill 自动跳过不迁移
4. python scripts/import_wizard.py --final-confirm --package <zip> --workspace-paths ... [--accept-occupied]
   → [AI 渲染] 最终确认页（逐域替换范围+备份大小、逐空间最终落点、不合并/会话不保留告知）
   → 存在 occupied 时先展示拟替换效果，用户确认“整体替换”后带 --accept-occupied 重新生成
4.5 [加密包密码快检] 最终确认页收齐迁移密码后、执行导入前（只读约 1 秒）：
    echo 密码 | python scripts/import_engine.py <包路径> --verify-password --password-stdin
    → 密码校验前移（2026-10-26 方案A）：原流程密码在“全量解压+校验和+备份计划”之后才校验，
      错一次密码白付一整轮解压、重试再付一轮（GB 级包数分钟）；快检只读包内几 KB 的
      secrets.enc 试解（PBKDF2 600k 迭代实测约 0.2s），错密码当场拦（DECRYPT_FAILED）
      → 让用户立即重输，对了才进第 5 步
    → 快检不解压整包、零写入、不触碰目标数据；脱敏包（无 secrets.enc）返回
      NO_PASSWORD_NEEDED（无需密码），不算失败
    → 快检 ≠ 免检：第 5 步导入内的解密落位校验保持原样（防两步之间包被替换），
      其 DECRYPT_FAILED 仍按可恢复处理（重新输密码 / --skip-credentials / 取消）
5. python scripts/import_engine.py <包路径> --import --workspace-paths ... [--accept-occupied] --confirm
   → occupied 未确认会被阻断；加密包：追加 --password-stdin（密码错误→可 --skip-credentials 或取消）；
   → 输出生效脚本位置 + 被占用文件清单（第一道防线）；发现旧暂存区残留时告知用户
5.5 [AI 先预检] python <workDir>/apply_migration.py --preflight
    → 只读预检交付脚本本身：Python 版本/参数完整性/断点状态/暂存区替换源/磁盘空间
      （备份+替换按盘分算）/目标可写性/回滚可用性（每个既有替换目标都有备份，防回滚误删）/
      备份源可读提示；不写任何数据、不改断点状态
    → 同目录已同步生成回滚脚本（rollback_migration.py + 回滚迁移.bat/.command/.sh +
      rollback-params.json，与生效脚本同时产出、模板固定逻辑，想撤销时双击即用）
    → 占用清单（命中替换目标/备份源的标"高危"，可关的标"可关"）与 TeleAgent 运行中属
      提示不算失败；进程检测不在此列（预检在应用内运行恒为"运行中"，无信息量）
    → 有失败项：展示问题清单（各检查项 message/hint），处理后重跑预检；全过才进入第 6 步引导
    → 深度结构校验（moves/backupPlan id 唯一、字段齐全）由生成器源头 fail-fast，预检只做轻量复核
6. [AI 引导] ① 关闭预检/占用提示中列出的文件 ② 完全退出 TeleAgent（含托盘）③ 双击
   <migration-work>/<ts>/开始迁移.bat（macOS:.command / Linux:.sh）④ 自行打开 TeleAgent
   黑窗口=操作界面：占用清单/进度/等待；关窗口=安全取消，重开断点续跑
   macOS 备选：等提示符完全就绪后在终端手动执行完整绝对路径（或从 Finder 拖入 .command
   自动补全路径回车）；若双击后报 "no such file or directory: Users/..."（路径缺开头 /），
   按「macOS 双击吞首字符指纹纪律」处置，勿让用户重复双击、勿归因粘贴错误
7. 用户重启后：python scripts/import_engine.py --report
   → [AI 告知] 导入结果 + 完成后检查提醒（模型/Skill 可用性、凭据/密钥重填、MCP 路径、IM 重新授权）
8. 如需撤销本次导入（二选一）：
    ① 双击 <migration-work>/<ts>/回滚迁移.bat（macOS:.command / Linux:.sh）
      → macOS 双击若报 "no such file or directory: Users/..."（路径缺开头 /），同按
        「macOS 双击吞首字符指纹纪律」处置：勿重复双击，改终端手动执行完整路径
        （提示符就绪后输入 / Finder 拖入补全）或走②命令方式
      → 预生成脚本按恢复计划执行：被覆盖项从备份还原、导入新增项移入回收区不硬删、
        blob 合并不撤销；**恢复 DB 前先清 -wal/-shm**；回滚后校验 DB 完整性 +
        wal/shm 无残留 + 主配置可解析；断点续跑，关窗=安全取消；写 rollback-report.json
    ② 命令方式：先完全退出应用 → python scripts/import_engine.py --rollback <导入报告中的 backupDir>
    → 两者读同一份备份；应用运行时回滚会被拒绝；回滚脚本先跑 --preflight 可只读预检
```

## 用户交互渲染规范

- wizard 脚本只输出 JSON，**AI 负责渲染**：清单用表格，选择用卡片式选项；大小用已格式化字段直接展示
- 数据域/工作空间选择建议一次卡片多选，而非逐项询问
- 待确认归属会话（pendingSessions）：列出会话标题与目录，让用户认领到某个工作空间或选择"随账号核心数据"
- **定时任务数字纪律（2026-10-23 导出误导案：本地 0 个定时任务却被报告"包内含 6 个定时任务"——数字取自工作空间 taskCount，禁止再犯）**：
  - scheduler 域的任务数只准用脚本输出的 **`jobCount`** 字段（scan/确认页⑨/报告 `schedulerJobCount` 同一来源）
  - 工作空间清单里的 **`taskCount` 是会话任务数**（teleagent.db 中该工作空间绑定的会话），与定时任务**无关**，严禁把工作空间 taskCount 表述成"定时任务 N 个"
  - jobCount 为 null/缺失（数据库不可读）时，报告不得写任何任务数字，如实说"定时任务数量未知"
  - 双设备重复执行提醒话术**以确认页 ⑨（脚本按真实任务数生成）为准照抄**，不得自行改写数字
- **凭据模式实体纪律（2026-10-23 加固，防"设了密码却用不上"）**：
  - scan 输出 `hasCredentials` 是凭据模式的唯一依据：**false 时禁止提供"加密导出"选项**，
    只给脱敏模式，并说明"源机无可加密凭据文件，已为您使用脱敏模式迁移（导入后需重新填写模型密钥/授权）"
  - 脚本层兜底：confirm-page / export 对 encrypted+无凭据会**阻断**（NO_CREDENTIALS_TO_ENCRYPT，blocking），
    被阻断时引导用户改脱敏重跑，不要绕过
  - 能成功导出的 encrypted 包必有 secrets.enc；AI 报告如实区分脱敏/加密，不写"设置了加密密码"除非包内确有凭据区

## 降级与错误处理

| 级别 | 典型场景 | AI 行为 |
|---|---|---|
| blocking | 账号未就绪/包损坏/校验失败/账号不一致/版本不兼容/磁盘不足 | 终止并展示 message 中的解决方式；不重试 |
| recoverable | 大小漂移/密码错误/待确认绑定/工作空间目标缺失/occupied | 展示选项让用户决策后带对应参数重跑 |
| skippable | 工作空间不可访问/IM 凭据不跨设备/blob 缺失 | 说明影响后继续（默认按脚本行为执行） |
| info | 未知项/双设备任务/占用提示/迁移路径明细/默认选中告知 | 渲染进确认页或完成后提醒 |

脚本失败时按退出码与 JSON errors 处理；**任何情况下不得虚构导出/导入成功的结果**。

## 跨设备路径确认指引

> 路径对齐适用于「跨平台」与「跨设备同平台」两种场景，原则一致：把源绝对路径换算到目标设备对应位置，而不是照抄源路径。

- **自动改写（无需用户操作）**：账号数据根/配置根（DB 与配置中的源绝对路径）、skills-metadata / 双层 experts-metadata 的 location（**约定重指优先**，见实现事实路径改写五件套）、scheduler dbPath（按目标重新生成）、会话目录（session.directory / project.worktree 按确认后的目标路径）、**主配置 TeleAgent.jsonc 中的设备路径**（文本级多形态替换保留注释，MCP command 等随之换新）
- **系统给建议 + 用户可改**：每个工作空间的目标路径。系统按「目标设备对应位置」给出建议——默认工作空间映射到目标默认工作空间目录；位于源设备用户目录下的路径对齐到目标设备用户目录（如 `C:\Users\旧用户\proj` → `C:\Users\新用户\proj`）；位于源数据根下的对齐到目标数据根；其余同平台沿用源路径、跨平台落到目标盘符/主目录+项目尾路径。**必须让用户选**“用建议 / 改到别处 / 取消该空间”，改到别处写入 `--workspace-paths`
- **导入后可能失效需重配**：MCP 命令绝对路径（列表列给用户）、Skill 内散落的绝对路径、IM 渠道（跨设备需重新授权）——预览页 crossPlatform 段统一列出，导入完成后提醒核查
- **不直接信任源路径**：源设备用户名/盘符/目录结构不简单替换即用；同设备也不直接沿用旧路径（尤其旧机用户名残留），统一走 suggest_workspace_target 的用户目录/数据根对齐（manifest 记录源默认工作空间路径与 sourceHome 供换算；存量包无 sourceHome 时从 dataRoot 反推家目录）；跨平台尾部提取按**源平台**用 ntpath/posixpath 切盘符，不用运行平台语义
- **MCP 扫描按实测结构**：主配置键为 `mcp`（兼容 mcpServers）、command 为字符串或**数组**、env 键为 `environment`（兼容 env）；否则扫不到任何 MCP 路径
- **改写正确 ≠ 服务可用**：改写只保证路径正确；cloud189-mcp 等 runtimes 运行时包不随包迁移（路径对但服务不存在）——由阶段⑤落地核验如实列入报告 pathAudit.missing（提示重装/禁用），绝不假报成功，也不阻塞导入

## 关键实现事实（实测校准）

- Windows 数据目录实为 XDG 风格 `~/.local/share/TeleAgent`（非 %LOCALAPPDATA%），候选序列探测、禁止硬编码
- `current-owner.json` 无 status 字段；就绪判定 = `owner-scope-ready.json` status=ready 且 `owner-claim-journal.json` phase=completed
- 账号级库 8 张表（session/message/part/todo/project/permission/permission_rule/session_fork），运行时 sqlite_master 探测
- 工作空间清单 = 默认工作空间目录 ∪ session.directory 去重；`workspace_id` 全 NULL，绑定靠路径包含；空 directory 的 `_SYS_MEMORY_*` 系统会话归账号核心数据
- blob 引用藏于 part.data JSON，跟随引用会话归属（绑定空间→工作空间单元，其他→核心数据）
- 默认工作空间嵌套在 `<DataRoot>/TeleAgent的工作空间/`，扫描/打包/落位须显式处理嵌套关系
- 凭据：redacted（默认）导出 auth.json/mcp-auth.json **不进包不落位**（脱敏伪凭据落到新机服务端解析失败打不开）；仅 encrypted 包内放脱敏占位+secrets.enc，导入时密码正确覆盖为真实值，skip-credentials 时导入侧识别脱敏并跳过落位
- manifest 记录 `source.defaultWorkspacePath` 与 `source.sourceHome`，供跨设备同平台的工作空间路径对齐（suggest_workspace_target 三级映射：默认工作空间→家目录→数据根）
- **skill 分层迁移**：系统自带 skill 存于 `<安装目录>/resources/skills/`（实测，并同步副本到账号 skills）；导出侧把源机自带名单记入 manifest.builtinSkills，导入侧与目标机名单取并集判定 → 系统自带不迁移保留目标机版；用户自装逐个落位，同名冲突由用户逐项选 keep/overwrite（--skill-conflicts），目标独有保留；探测不到安装目录时降级为全部迁移并警告（TELEAGENT_APP_DIR 可覆盖探测）
- **回滚脚本框架化**：导入第一段与生效脚本同时生成 rollback_migration.py + 回滚迁移启动器 + rollback-params.json（恢复计划在生成时从 moves+backupPlan 推导：restore/remove/cleanup 逐条），模板固定逻辑、生成器只注入参数，杜绝临场写脚本；恢复 DB 前清 -wal/-shm（旧 wal 配新 db 是回滚后打不开的元凶），回滚后校验 DB 完整性/wal-shm 无残留/主配置可解析
- **回滚事务性（失败必须自动回到运行回滚脚本之前，不留半回滚混合态）**：restore 用换位而非删后拷——备份内容先落 `.rb-incoming`，与目标现有内容换位（现有内容保名保留为 `.rb-old`，位置记入 STATE.oldByItem 断点），成功校验后才统一删 .rb-old；恢复期任一条目失败 / 校验未通过 / 未预期异常 → do_reverse 自动把已换位（rename old 回去）、已移除（从回收区移回）的条目全部反向回退，目标回到运行前状态（导入后态，应用可用），phase 回 pending 可重试；回退自身被占用卡住置 phase=reversing，重跑续跑回退；半途换位（中断在两次 rename 之间）重跑时按 old/dst 存在性自动修复；preflight 磁盘估算按 2× 恢复内容（含 .rb-old 保留份）。注意：apply 脚本内部自动回滚（导入失败回退）不适用此对称语义——其失败只能续跑收敛到导入前，因为"回滚的回滚"= 半导入态，无回退价值
- **回滚链路 WAL 四点防护（apply 备份/do_rollback 自动回滚/rollback 模板/--rollback CLI 全覆盖）**：①backup 前——backup_plan 生成前对 dbVerify 各库"非空 wal 先 checkpoint 折叠、再删 wal/shm"（file-copy 备份缺 wal 数据回滚丢数据、dir-copy 备份携带 wal/shm 回滚后打不开）；②恢复完——dir 型备份（scheduler/im-service 整目录）可能带回 wal/shm，仅 file 型有条目清理，残留检查必失败且无条目可清=死局，故 verify 前统一折叠+清理（折叠优先保数据）；③--rollback CLI——restore_backup 前清目标侧 wal/shm（防旧 db 配新 wal），restore 后做 frozen 完整性+残留校验；④模板自包含，归一化逻辑内联（不能 import db_snapshot）。测试构造法：子进程写入 wal 后 os._exit(0) 硬退模拟崩溃残留
- **包不携带 WAL 状态（2026-10-19 实机导入失败根因，四处联动修复）**：WAL 模式库用 `mode=ro` 打开也会在其旁创建 -wal/-shm（只读连接无权在关闭时清理，实测 SQLite 3.50 仍如此）——①快照/暂存库只读一律 immutable=1（db_snapshot.connect_frozen / integrity_check(frozen=True)），活库严禁 immutable（绕锁读撕裂数据）；②scheduler/im-service 整目录拷贝必须排除主 db 与 `*-wal/-shm/-journal`（主库已由 backup API 快照落位，raw 拷贝会撕裂快照并带入活库 wal）；③导出打包前 sweep_known_dbs 折叠+删除全部伴随文件（非空 wal 先 checkpoint 折叠，数据不丢），失败即中止出包；导入解包后同样归一化（兼容旧包：im-service 2MB 真实未落盘数据曾整目录进包），moves 生成前二次清扫；④生效/回滚脚本"残留 wal/shm"校验必须**先查残留、再 immutable 开库**——先开后查会把自己创建的文件判成残留，WAL 库导入必然校验失败回滚。旧回归全过但假环境 DB 非 WAL 未暴露，故新增 WAL 活库场景用例（basics/export/import 三处）
- **长路径纪律（2026-10-24 实机缺陷回归：27163 导入"专家应用.zip"两处失败——解压 staging 顶达 260、apply 换位后缀把 241 字符 experts 目录顶到 270，最终落位本身 <260 合法）**：Windows MAX_PATH=260 全链路 `\\?\` 防御——引擎（common/package_builder/export_engine/import_engine/import_wizard）与两个自包含模板的**所有触碰文件系统的调用**（解压/copytree/copy2/rename/rmtree/move/open/glob 根/rglob 根）一律在系统调用瞬间经 `wp()` 包裹，参数文件/报告/日志保持普通路径；apply 换位后缀用短名 `.mi-<ts>`/`.mo-<ts>`/`.mi-tmp`（旧 `.mig-incoming-<长ts>` 是实机根因），`cleanup_switch_residue` 同时兼容清理新旧两代后缀（旧版脚本已生成在盘的机器残留也清）；配套深落位审计 `PATH_DEPTH_INFO`（≥250 知情不阻断：脚本自身不受限，但资源管理器等第三方可能访问不了）。三条铁律：①新增 fs 调用必须同样包裹；②**裸 `.exists()/.is_dir()/.is_file()` 对 >260 一律返回 False，深项会被静默跳过**——判断必须走 `Path(wp(x))` 或模板内 `_ex/_isd`；③模板自包含故 wp 在 apply/rollback 模板与 common.py 各存一份，修改必须三处同步。`_is_within` 用字符串归一比较（resolve() 对长路径会抛错造成误判逃逸）
- **路径改写五件套（2026-10-19 第二轮实机回归，38+8+2 处残留根因；issuser→xinan 全链路沙箱复现后固化，防复发）**：
  ①**双映射 A 级隔离**：build_auto_rewrite_map 返回 (config_map, db_map)；config_map 含 sourceHome，但只许用于四个定位类文件（两份 skills-metadata、experts-metadata、TeleAgent.jsonc）；db_map 只含账号/设备根锚点且**绝不登记 sourceHome**（part.data 历史/其余 JSON 与 DB 同配额——历史记录不改是硬规则）；
  ②**dataRoot 映射禁用 parent 凑**：device_data_root 必传（ValueError 强制），目标必须是设备数据根本体 `…/TeleAgent`；账号数据根的 parent 是 `…/TeleAgent/users`，用它会把 runtimes 等设备路径错映到 users 层（实测残留根因之一）；
  ③**多形态替换**：JSON 文本层是双反斜杠转义（`"C:\\Users\\…"`），单反斜杠键在文本层**永不命中**（实测根因之二）；锚点必须登记原样/正斜杠/转义/Windows 小写四组形态（_pair_forms）；DB 通道维持历史双形态；
  ④**约定重指 > 前缀转译**：形状错的路径（根级 skills 形态、专家包 `.tmp-new`/双名段）前缀替换治不了——skill 随包时按落位规则重建（`acc_cfg/skills/<k>/SKILL.md`、`acc_cfg/experts/<E>/skills/<k>/SKILL.md`、专家根形状归一 _repoint_expert_segment），落点即真相、天然跨平台；未随包且无锚点命中 → needsManual；jsonc/跨平台时值与文本层分隔符归一到目标平台（尾巴边界 _PATH_TAIL_STOP，`${PATH}` 等后缀不误伤）；
  ⑤**自检三件套不静默**：audit={residuals/mixedSeparators/postCheck} 全数进导入报告；postCheck 由 apply_migration 替换完成后逐项存在性核验，写入 import-report.json 的 `pathAudit`（missing 如实报——类型例：cloud189-mcp 路径改对但运行时包未随迁，需重装/禁用；修复≠服务可用）；残留项绝不因"零命中替换"而静默——那是上一版的第五个缺陷（零命中时连 broken 都不记）。
- **postCheck 防误报三道防线（2026-10-19 第三轮实机反馈：模型 API baseUrl 等 URL 方案头被当路径致 3 条 missing 误报；跨系统同治）**：①ABS_PATH_RE 顶部 `(?<![A-Za-z])` 负向后行——https://ai.cnjsbc.com/v1 的 "s://" 不再命中盘符分支（方案字母前必是 ASCII 字母，真路径前是行首/引号/空白/`=` 等不冲突；x.com/Users/… 也不再当 posix 家目录）；②尾类追加 `; :`——列表分隔符不是路径字符：Windows PATH `C:\a;C:\b;${PATH}` 按 `;` 分段逐段提取（真目录全登记、`${PATH}` 宏不登记，同治真机 "node;${PATH}" 整段当路径核验），posix PATH `/opt/x:/usr/bin` 按 `:` 分段（NTFS 文件名本禁 `:`、posix 路径不以 `:` 续段，真路径不误截）；③`_extract_device_paths_for_audit` 二道防线——token 含 `://` 一律跳过（防 `=s://x` 等非字母前导漏网形态）。URL 绝不进 postCheck/missing；该正则 5 处调用点（MCP command/env 扫描、skill 文本扫描、残留/混合斜杠、审计提取）同享收益。测试：test_path_rewrite.py F 组
- **metadata 落位对齐 + missing 分类 + 跳过留痕（2026-10-19 第四轮，普通用户"零红字"目标）**：①**导出侧对齐检查**——技能登记表逐条比对账号 skills 目录（按 metadata 键查 `<acc_cfg>/skills/<k>/SKILL.md`，与导入侧包内实体判定同谓词），不随包条目（源机目录缺失/位于应用目录）导出即警告"不会随包迁移、导入时目标机也没有的将按落位对齐剔除"（源机只读铁律，导出阶段绝不改源机文件）；②**导入侧目标机现场定生死**——未随包条目先按锚点转译，再查目标机现场（导入第一段本就运行在目标机上，判定真实可信）：现场已有（应用级/用户级同名文件）→ 保留条目并核验，不误杀；现场也没有（pdf-direct 类死条目/ghost）→ 对齐剔除+留痕（audit.removed → 报告 pathAudit.removed 可查源值），**不再改写指向空目录、不进 needsManual、不出"需人工核查"红字**；判定谓词用 `Path(final).exists()` 与生效脚本 `os.path.exists` 完全一致——凡保留必过核验、凡剔除必是必红项；1a 账号级与 1b 嵌套专家包同规则，边删边遍历必须 `list(data.keys())`；③**missing 分 category**——'landing'（metadata 重指落点：包内实体的落位，缺失=真异常，保留 ⚠）/'config'（TeleAgent.jsonc 设备路径：MCP 等运行时不随迁=设计边界，预期类降为"重装或禁用"提示行，不再 ⚠ 红字）；④**非本地路径跳过留痕**——token 含成对 `${…}` 宏或 `://` 的拦下进 audit.skipped（报告 pathAudit.skipped；孤立 `$` 是合法文件名字符不拦；正则一道防线不命中的 URL 天然无痕）。报告结构：`pathAudit={checked, missingCount, missing, missingConfig, missingLanding, skipped, removed}`；apply-params 透传 pathAuditSkipped/pathAuditRemoved（make_apply_script 校验为对象列表）。测试：test_path_rewrite.py F2/F3/F6、E1b/E2a/E2b/E4b/E4b2/E4d/E5b2/E5b3 + self-test metadataPrune
- **jsonc 审计提取按 JSON 字符串值（2026-10-19 第五轮遗留修复："Program Files"/John Doe 类带空格路径在自由文本正则的空白处截断→假 missing 误导）**：通道 3 弃用自由文本正则，改值层三步——①`_strip_jsonc_comments` 注释剥离器（状态机：字符串内 `//` 不误剥，URL 防误剥）→ ②解析后递归收集字符串值 → ③值内规则：整值含 `://` 一律跳过留痕（不命中正则的 URL 值也留痕）、`;` 分段（Windows PATH）、盘符形态整段登记（NTFS 禁 `:`、空格合法不截断）、posix/tilde 形态按 `:` 再分段（值层无目录白名单——白名单是自由文本防误报手段，`/usr/bin` 等同样核验）、成对 `${…}` 宏留痕；**畸形 jsonc 解析失败自动降级回自由文本正则（保底不崩、行为同旧版）**；注释不是生效配置不参与提取。改写本身本就不受空格影响（锚点前缀替换），此修复只影响审计提取/报告观感。测试：test_path_rewrite.py G 组、E4f4/E5d 带 空格目录 + self-test jsoncValueExtract/jsoncValueFallback
- **进程名单纪律：退出检测名单只允许 TeleAgent 自有进程名（2026-10-22 实机误报根因，20261022-27163 案）**：曾把校准机上共存的企业终端管控服务（tbAgent/tbAgentSrv/trantorAgent，Windows 系统服务形态常驻、不随应用退出）误当"伴随进程"写入 TELEAGENT_PROCESS_NAMES，导致用户**完全退出应用后**生效/回滚脚本 [1/x] 检测仍恒命中 → 无限误报"TeleAgent 仍在运行"，按 R 重检永远过不去（企业终端装管控软件即必现）。名单收缩为 `['TeleAgent']`：Windows 主程序全家（Electron 多进程）与 server 二进制 runtimes/super-agent-code/bin/TeleAgent.exe 同名；macOS/Linux server 二进制同叫 TeleAgent 且"主程序活着 ⇒ server 必在跑"，测 server 即覆盖主程序运行态。Mac 注意：`ps comm=` 可能输出可执行文件**完整路径**形态，unix 枚举须补 basename 形态 + ucomm 备用，否则按名匹配全程失效（原实现在 macOS 上从未真正命中过）。IMService/SchedulerDaemon 等 node 子进程持有数据库文件但**不进名单**——它们随主程序退出（SIGTERM，实测日志铁证），个别残留由第二道防线（文件占用检测）兜底。三处实现同步（service_controller.py / apply 模板 / rollback 模板），名单经 apply-params/rollback-params.json 注入存量脚本——修复技能后**旧 workDir 里的旧参数文件仍带旧名单**，存量现场需重走导入第一段生成新脚本或手改两份 params 的 processNames。进程名单统一过滤空串/空白项（手改 params 引入 `""` 会使 `startswith("")` 恒真 → 全进程命中，同款死局）。
- **凭据模式实体一致律：manifest.credentialMode 必须反映包内实体（2026-10-22 "输错密码也通过"根因，黑盒复现证实）**：历史缺陷三处断点——①导出端 `credential_mode=='encrypted' and creds and password` 才写 secrets.enc，但 creds 为空（源机账号级无 auth.json/mcp-auth.json）时 manifest 仍**谎标 encrypted** 且导出零告知；②parse 只看 manifest 不看实体，继续提示"需要输入迁移密码"；③import 端 `and secrets_enc.is_file()` 使解密块整块静默跳过——**密码从未被校验，输任何密码都 ok:true 通过**（用户表象："输错密码也能导入"，credentialStatus 显示 redacted 而用户无感知）。三层修复：导出端 creds 空时警告 NO_CREDENTIALS_TO_ENCRYPT 并如实改标 `redacted`（manifest 与 export-summary 同步用 manifest_credential_mode，密码未使用要讲明）；parse 按包内 namelist 实测 secrets.enc，无实体时警告 ENCRYPTED_PKG_NO_SECRET 并撤回"需要密码"提示；import 端对无实体包**不再静默跳过**——固定警告 + credentialStatus="encrypted-no-secret（…未校验密码…）"，数据照常迁移（兼容 27163 存量包）。import_wizard 的 `_load_pkg_manifest` 返回三元组带 has_secret，preview/最终确认页的 credentialNote 与 commandPreview 拼 `--password-stdin` 一律以实体为准——**凡"是否要密码/是否加密"的判断，一律查包内 secrets.enc 实体，不得只信 manifest 声明**（包防篡改校验 checksums.json 在 --precheck 与 --import 均生效，篡改构造测试包必须同步重算对应条目）。加密原语（AES-256-GCM/PBKDF2 600k 迭代）本身无缺陷：creds 非空时错误密码始终被 DECRYPT_FAILED 拦截（回归用例护栏）。测试：test_export "无凭据机器加密导出"、test_import 8b 段"旧缺陷包防御"。**2026-10-23 加固（27163 导出案：用户选加密设密码后被告知"密码未使用"）**——上一轮只修了"事后"，确认页⑧仍按参数无脑承诺"加密存于 secrets.enc"，用户白设密码。本轮改"事前拦截"：scan 输出 `hasCredentials`（collect_credentials 实体检测），false 时 AI 不提供加密选项、直接脱敏模式并说明；confirm-page 与 export 对 encrypted+无凭据一律 **BLOCKING 阻断**（NO_CREDENTIALS_TO_ENCRYPT，不再警告降级），引导改脱敏——能成功的 encrypted 包必有 secrets.enc。测试：test_export 无凭据加密阻断（confirm-page+export）、hasCredentials 断言、有凭据加密回环不受影响。
- **路径残留终检与 DB 改写全覆盖纪律（2026-10-23 xinan 测试机实测残留根因，双缺陷+一名单 bug）**：①**scheduler / im-service 整库漏改**——DB 改写管道只挂了 core/teleagent.db，jobs.project_path / jobs.prompt（定时任务执行目录）原样落地，目标机任务全部失效（实测 5 条命中）；现三库齐走改写管道（import_engine 阶段 4），用 `replace_text_paths_all_tables` 全表 TEXT 列替换（键原样+正斜杠双形态、JSON 转义双反斜杠同步替换）；teleagent.db 侧 `apply_db_rewrites` 增加全表扫（排除 part/message——**A 级历史隔离只豁免历史会话正文，不豁免功能字段**，session.permission / todo.content 实测残留 12+1 处即为漏网）。②**导入后无终检**——残留全部静默通过；apply 模板新增 [5.5/6] `do_residue_verify`：账号数据根内 SQLite 库按**文件头动态发现**（`SQLite format 3\x00`，防库名漂移——本机已出现 DIPS 等新库名）SQL 层反扫 anchors（**不按文件大小跳过**：>60MB 主库曾被字节扫跳过致"主库干净"误判）、定位类配置文件白名单扫、**旧机根/junction 存在即红灯**（演练桥接会把残留伪装成可用，issuser ghost 会话实证）、db 伴随 `*.db-wal.bak / *.db-shm.bak / *.db.bak` 白名单清理（防误删用户文件）；**残留红灯不触发回滚**——残留属完整性缺陷而非数据损坏，报告 residueCheck 红标+完成页提示由用户决断。params 注入 residueAnchors/ScanRoot/ExemptTables/TextFiles/Probes 五键（probe 恒等场景过滤——同用户名跨机不得把自己家目录判成残留；scanRoot 限账号数据根——工作区用户文件里的库含旧路径属正常搬运，不属导入残留，防误报）。③**jobs 表名单数 bug 顺修**——JOBS_STAY_ENABLED 探测写 'job'（单数），实机表名 jobs（复数），警告自上线以来从未触发过。运维纪律：**新增数据域先问"它的库进 apply_db_rewrites 了吗"**；审计一律 SQL 层扫，字节扫大文件跳过是已知犯错路径。测试：tests/test_residue.py A~F 组（scheduler 漏改回归 / 豁免边界 / 终检场景含 LIKE `_` 转义防误报 / 动态发现 / 全量编译 / 二轮修复）。
- **路径残留终检二轮复审修正（2026-10-23 同日，复审自纠 4 缺陷 + 2 健壮性缺口）**：①**A 级历史隔离延伸到全部库**——im-service.im_message（IM 聊天历史表，实机实测存在）与 scheduler.job_runs（任务运行历史）纳入豁免（历史正文不改写、终检只计数不红灯），功能表（jobs / im_channel_profile）照常改写——首轮实现按"两库无历史正文"假设全表替换，属误改历史；②experts-sessions.json 从红灯文本清单剔除（专家会话历史=A 级隔离同类，含旧机家目录引用属设计内，列进去必误报）；③终检降噪与覆盖面——residueScanSkipDirs 跳过 tool-output/log/logs/playwright-mcp/blob_storage（工具产物目录里的 sqlite 副本属用户数据存档非功能载体，深扫必误报）；residueDeviceRoot 设备根**浅层扫描**（DIPS 落设备根不在账号根，账号根深扫是盲区；iterdir 不递归，天然避开备份/migration-work 里的旧库副本）；豁免键改相对路径（rel key，同名 db 不串号）；④崩溃面加固——终检 per-db 整体 try/except（伪 SQLite 头/损坏文件记 unreadable 不崩、不判残留）；replace_text_paths_all_tables 表级 try（WITHOUT ROWID 表 SELECT rowid 不可用 / FTS 虚拟表，安全跳过单表不拖垮整库）；⑤**重构残留缩进 bug 被回归测试当场抓出**（文本残留扫描块 8 格缩进被吸进 db 循环内层→配置残留会按库数重复报告 N 遍）——修复后 C7 断言（problems==3 恰好可数）复绿；教训：**任何"重构不涉及功能"的改动也必须全量重跑断言精确计数的用例**；⑥已知限制如实入档：小写盘符形态（c:/users/...）LIKE 可检出但 replace（大小写敏感）改不了→红灯不可自动收敛需人工处理（**已由 2026-10-26 对称律条目取代，见下条**）；旧版存量 apply-params 无 residue 键时明示"跳过终检"而非假通过；旧 workDir 存量脚本不随技能更新获得终检，需重走导入第一段重新生成。测试：tests/test_residue.py F 组 11 用例。

- **改写/终检锚点对称律（2026-10-26 27163 实机截图复盘：session.directory 9 行 + jobs.project_path 1 行"改不中但终检报红"）**：终检 residueAnchors 含 sourceHome（原样+正斜杠双形态），而改写通道 db_map 按 A 级隔离**禁登** sourceHome、ws_map 只含已随包工作区——源家目录下、非随包工作区的功能路径两头不靠，落库即死区（导入校验"数据完好"绿灯 + 残留终检红灯并存的自相矛盾即此病）。三层修复：①**build_functional_extra**（path_transformer）产出 `{源家目录: 目标家目录}` 并带 norm_key 恒等跳过（同用户名跨机返回 {}，防小写形态无限替换），只喂功能表通道——apply_db_rewrites(functional_extra=...) 覆盖 session.directory/project.worktree/todo 等功能表、scheduler/im-service 的 replace_text_paths_all_tables 合并 `{**func_extra, **db_map, **ws_map}`；**part.data 历史正文通道（replace_text_paths_in_db 只吃 db_map）禁入不变**；②**长锚点优先排序**（rewrite_session_paths / replace_text_paths_all_tables 内置，按锚点长度降序迭代）——同图并存家目录短锚与其下工作区长锚时，短锚先跑会劫持用户显式指定的目标（工作区迁 D 盘被吞成目标家目录子路径）；显式映射（ws_map/mapping）在合并时覆盖 func_extra 同键项；③**改写与终检大小写同域**——终检 LIKE 对 ASCII 不区分大小写，DB 子串通道改 _ci_replace（re.sub IGNORECASE+字面量替换）、session 通道改 _nk 小写前缀匹配，c:/Users/… 混合大小写变体不再"检出但改不掉"（上条⑥的已知限制就此消除）；rewrite_session_paths 尾巴分隔符归一到 new 主分隔符（治 D:\ws/x 混合形态，值层 _relayout_to_sep 同约定）。运维纪律：**新增终检锚点必须同步回答"哪个改写通道吃得下它"**——锚点只在终检出现而无改写通道兜底，就是把死区留给用户；新数据域/新字段先问"功能还是历史"再选通道。测试：tests/test_residue.py G 组 12 用例（截图场景复刻/劫持回归/A 级隔离不受污染/恒等场景/大小写收敛）。

- **macOS 双击吞首字符指纹纪律（2026-10-25 mac 导入 Linux 包实测：双击「开始迁移.command」两连败 "no such file or directory"，migration-state 恒 staging、备份目录空=零执行；机制链三层证伪排除"脚本缺陷/包内容/粘贴失误"；唯"消除提示后双击复跑"待实机终验）**：macOS Terminal 双击 .command = 开新交互窗口 + 把启动命令注入输入通道，注入早于 .zshrc 加载完成（命令回显先于提示符出现、尾部固定 `; exit;` 为注入指纹，人手敲命令不带）；shell 初始化期间任何单字符交互提示（实证 oh-my-zsh 自动更新 `[Y/n]`——读到非 y 字符随即打印 "You can update manually by running omz update" 即吃字铁证；nvm 首装/p10k 向导为同类推断）会把注入命令首字符 `/` 吞掉，剩余 `Users/...` 按相对路径从家目录解析 → `zsh: no such file or directory` + 尾部 exit 关窗，**脚本从未启动**（与包内容、跨平台改写、脚本本体无关——.command 由导入侧现场生成，预检已证脚本可用）。三指纹同时命中才判：①命令尾部 `; exit;`；②执行回显/报错路径缺开头 `/`（提示符后回显 `Users/...`）；③报错前出现过 `[Y/n]` 等等待输入提示。纪律：命中 → 禁止归因"用户复制粘贴丢斜杠"（本例现场 AI 误判两轮致用户反复重试）；禁止盲目让用户重复双击（提示未消除前每开新窗口必复发）——**双击失败本身无害**（脚本零执行、断点机制兜底），但每次失败消耗用户信任；数据状态勿直接断"零改动"——指纹只证本次未执行，实际以 migration-state.json 断点语义核定（phase=staging 且备份目录空 才是零写入）。处置：降级优先——指导用户打开「终端」→若弹 `[Y/n]` 按 n→**等提示符完全就绪**→手动输入完整绝对路径（开头必须有 /）或从 Finder 拖入 .command 自动补全回车，前提仍是完全退出 TeleAgent；治本二选一：`omz update` 做完更新 / `~/.zshrc` 加 `zstyle ':omz:update' mode disabled`，治理后双击可恢复。

- **终检先收尾再检查纪律 + 换位暂存形态豁免（2026-10-26 xinan 二次导入实机复盘：`scheduler.mo-<ts>/scheduler.db` jobs.prompt/project_path 命中 5 行红灯，实为终检误报）**：终检扫描窗口（账号数据根递归）内 `.mo-/.mi-` 换位暂存仍在盘——`move_item` 注释设计本意"verify 通过后清理"，但 `cleanup_switch_residue` 调用点在 `finish_ok` 晚于 [5.5/6] 终检；被换出的旧库（上一轮旧版导入落地残留）被 SQL 层反扫命中报红，红灯随 finish_ok 静默清理成为"已消失问题的永久记录"。缺陷埋三天才爆的机理：换位仅目标侧已存在时才产生 `.mo-`（首导无暂存无误报），复测机二次导入 + 旧内容含源路径才集齐条件。双层修复：①**先清后检**——verify 通过后、终检前调 `cleanup_switch_residue`（幂等空转；断点续跑 phase=verify 重走安全；回滚走 backupDir 不依赖 `.mo-`；finish_ok 原调用保留兜底），cleanup 改返回删除成功计数并记日志（rmtree ignore_errors 被占用静默失败是 Windows 真实场景，删除失败由②兜底）；②**终检豁免换位形态**——`_discover_sqlite_template` 对 rel.parts 任一段命中 `.mo-/.mi-\d{14}$`、`.mi-tmp`/`.mig-tmp`、`.mig-old-*`/`.mig-incoming-*` 即跳过并去重收集（STATE.residueCheck.switchResidue + 不红灯提示"可安全删除/重跑可自动清"）；正则锚定 14 位时间戳防用户目录误伤（data.mo-2024 不豁免）。rollback 模板无终检无换位清理，不受影响。运维纪律：**新增扫描/校验关卡前，先枚举该扫描窗口内还有什么"生命周期内临时产物"在盘**（换位暂存/伴随 .bak/probe/锁标志），关卡语义是"终态检查"就必须先收尾后检查；新增暂存形态必须同步三件事：cleanup 清理模式、终检豁免、留痕提示。测试：tests/test_residue.py H 组 10 用例。

- **三平台启动链路同构律（2026-10-26 四机制修复，TeleAgent-logs-20261025-174517 实机缺陷驱动；与上条吞字符纪律互补衔接）**：mac 双击失败经日志定性为"脚本主流程从未启动"（state 恒 staging+startedAt null），上条定位了**零执行**的主因（Terminal 注入命令被 shell 初始化提示吞首字符），本轮把"**即使跑起来也会卡死/误报**"的四个平台缺陷一并修死。**诊断分层（修复后 AI 排查顺序）**：`bootAt` 无值 → 脚本零执行 → 查上条吞字符三指纹（脚本侧任何改动都无效，走环境治理）；`bootAt` 有值且 `bootPhase` 停在 checking-process → 进程检测卡死 → 看白盒命中清单；停在 checking-occupancy → 占用卡死 → 看是锁标志提示还是真占用。**四机制**：①**启动器实测链**——BAT/COMMAND 两模板统一"逐候选实测 `import sys`"语义（原 .command 只判存在性：临时形态路径退出应用后失效、双击终端 PATH 不含 Homebrew、/usr/bin/python3 是 CLT stub"存在但跑不了"三环全裸奔）；候选注入经 find_python_candidates 按"退出应用后仍存在"排序（runtimes 常驻 > 非临时 sys.executable > 临时形态 > PATH），POSIX 模板 bash 3.2 方言 + LF 强制（write_text newline='\n'）+ 失败白盒列出各候选结果；②**进程检测自免疫+封闭匹配+逃生门**——list_processes 收集 (pid,name) 排除自身进程树（PyInstaller 宿主形态免疫），匹配只认精确名/`w+'.exe'`/`w+' helper'` 前缀三形态（裸 startswith 废除），命中白盒列 PID 清单，超时按 Y 由脚本执行平台化 pkill/taskkill（只杀命中清单，逐项留痕）；③**boot 痕迹+日志前置**——`bootAt`/`bootPhase` 独立字段（**startedAt 语义不变**，仍是"真正动数据"），log() 在 PARAMS 未就绪时写脚本同目录 BOOT_LOG，load_params 失败必留痕，--report 回读 apply-run.log 尾 30 行（远程定性不再依赖日志包）；④**占用检测去假承诺**——`~$`/`.~lock.` 锁标志从阻断占用降级为提示（随包迁移残留、本机无进程持有，原行为用户永远找不到可关的程序）；POSIX 不做 open(rb)/flock 假检测（flock 与 SQLite fcntl 锁不互通），真实冲突由替换期失败兜底给 lsof 指引；wait_occupancy 去多线程（原每轮 spawn watch 线程抢 stdin、终端卡 raw 模式）；read_key 改 setcbreak（保留 ISIG，Ctrl+C 可用）。**次级修复**：sqlite URI 百分号转义（`? #%` 路径防截断误报回滚）、_nc 平台感知（darwin 折叠小写对齐 APFS 语义，linux 原样）、rglob 进度输出（preflight 下抑制防污染 JSON）。**三条铁律**：三平台启动器语义必须同构，禁止单平台改模板；apply 与 rollback 两模板同构修复必须成对落地；preflight 通过 ≠ 双击可用（预检跑在技能运行时 Python，双击走启动器实测链+Terminal 注入，两环境不同）——排查 mac/Linux 双击问题禁止以预检结论反推。退出话术平台分叉（mac："⌘Q 退出，点窗口红叉不算退出"；原 Windows 托盘话术对 mac 是错误心智）。存量现场：修复技能后旧 workDir 的旧启动器/旧模板不自动更新，需重走导入第一段重新生成（或手动覆盖 apply_migration.py+启动器）。测试：test_launcher_matrix.py 三分支断言 + 进程匹配场景矩阵 + 两模板同构 diff。
