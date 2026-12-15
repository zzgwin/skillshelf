# TeleAgent 设备迁移技能

> 依据《TeleAgent 设备迁移技能技术方案 v1.0.0》（实测校准修订版）与《方案实测校准表 v0.2》实现。
> 版本：1.0.0 | 日期：2026-10-15 | 平台：macOS / Windows / Linux

## 这是什么

换电脑或重装系统时，把 TeleAgent 当前账号的完整工作环境搬走：

- **导出**：会话、配置、自装技能、专家包、记忆、定时任务、IM 数据、用户勾选的工作空间（文件树+绑定任务+关联 Blob）→ 一个 ZIP 迁移包。**全程不暂停 TeleAgent**（SQLite backup API 热备份，不锁库不中断使用）
- **导入**：新设备登录**同一账号**后恢复。第一段在应用内完成（目标数据零写入，取消不留痕）；第二段退出应用双击「开始迁移」脚本执行备份→原子替换→校验，**失败自动回滚**，支持断点续跑；同目录同步生成「回滚迁移」脚本（导入成功后想撤销时双击即用，恢复 DB 前自动清 -wal/-shm，回滚后校验 DB/主配置）；正式执行前先跑交付脚本自带 `--preflight` 只读预检（Python/参数/暂存区/磁盘/可写性），把问题提前暴露

## 目录结构

```
TeleAgent设备迁移技能/
├── SKILL.md                       # 技能入口（路由 + 交互规范 + 安全规则）
├── README.md
├── scripts/
│   ├── common.py                  # JSON 输出/错误分级/暂存区/排除模式
│   ├── owner_paths.py             # 三平台运行时探测 + Owner 就绪判定（3.1/3.2）
│   ├── migration_crypto.py        # AES-256-GCM + PBKDF2(600000)，自动装 cryptography
│   ├── package_builder.py         # ZIP 打包/安全解包/checksums/路径穿越与保留名校验
│   ├── service_controller.py      # 进程退出检测 + 文件占用检测（WPS/Office）
│   ├── export_engine.py           # 导出：precheck/scan/export/report
│   ├── export_wizard.py           # 导出确认页/报告（输出 JSON 供 AI 渲染）
│   ├── workspace_binder.py        # 任务绑定分析（系统会话/路径包含/最长路径/待确认）
│   ├── db_snapshot.py             # 热备份/可移植快照裁剪/blob 引用提取/路径重写
│   ├── credential_handler.py      # 凭据收集/脱敏占位(仅加密包)/加密/解密
│   ├── import_engine.py           # 导入：parse/precheck/第一段 import/report
│   ├── import_wizard.py           # 导入预览页/最终确认页（输出 JSON 供 AI 渲染）
│   ├── path_transformer.py        # 自动改写矩阵 + 7 种路径歧义检测 + MCP/Skill 扫描
│   ├── backup_manager.py          # 目标备份/恢复（migration-backups/<owner>/<ts>）
│   ├── make_apply_script.py       # 生效脚本生成器 + 三平台启动器（开始迁移.bat/.command/.sh）
│   ├── make_rollback_script.py    # 回滚脚本生成器（回滚迁移.bat，与生效脚本同目录同时产出）
│   └── templates/
│       ├── apply_migration.template.py   # 第二段执行体（自包含模板）
│       └── rollback.template.py         # 回滚执行体（自包含模板：restore/remove/cleanup+校验）
└── tests/
    ├── fake_env.py                # 假数据环境构造器（8 表 DB + 全数据域 + 工作空间 + 假应用安装目录）
    ├── test_basics.py             # M1 基础层 28 项
    ├── test_export.py             # M2 导出链路 61 项
    └── test_import.py             # M3 导入链路 93 项（双环境、含只读预检+自动回滚+回滚脚本+skill 分层）
```

## 安装

把整个文件夹复制到 TeleAgent 技能目录（Windows：`%USERPROFILE%\.config\TeleAgent\users\<账号ID>\skills\`），重启 TeleAgent 后在对话中说"导出迁移包"即可触发。

## 使用（对话即用）

| 设备 | 说什么 | 发生什么 |
|---|---|---|
| 旧设备 | "我要换电脑，导出迁移包" | AI 引导选数据域/工作空间/凭据方式 → 确认页 → 生成 `teleagent-migration-<时间>.zip` |
| 转移 | U 盘/网盘拷贝 zip | — |
| 新设备 | 登录同一账号后说"导入迁移包 <路径>" | AI 引导路径澄清/skill 同名冲突选择/最终确认 → 生成「开始迁移.bat」+「回滚迁移.bat」→ AI 先跑 `--preflight` 只读预检 → 全绿后你退出 TeleAgent 双击它 → 完成后自行打开应用；想撤销就双击「回滚迁移」 |

## 安全设计速览

| 机制 | 说明 |
|---|---|
| 同账号限制 | 迁移包只能导入 tenantId+userId 一致的账号；不覆盖目标 Owner 指针/deviceId/登录态 |
| 零接口 | 不依赖主程序 API；登录态/就绪判定读文件层控制 JSON |
| 热备份导出 | SQLite backup API，导出不暂停服务不锁库 |
| 两段式导入 | 第一段目标零写入可随时取消；第二段脚本前先只读预检（--preflight）；备份+原子替换+校验 |
| 预生成回滚脚本 | 与生效脚本同时产出「回滚迁移」（模板固定逻辑、参数注入）；恢复 DB 前清 -wal/-shm；回滚后校验 DB 完整性/wal-shm 无残留/主配置可解析；新增项进回收区不硬删 |
| skill 分层合并 | 系统自带不迁移（保留目标机随应用版本）；用户自装逐个落位，同名冲突用户逐项选；目标独有保留；不整目录替换 |
| 自动回滚 | 替换/校验失败自动从备份恢复并校验；断点续跑不留半成品 |
| 凭据安全 | 默认不迁：auth.json / mcp-auth.json **不进包、不落位**（新机重填密钥；脱敏伪凭据落到新机会导致应用打不开，已根除）；可选 AES-256-GCM 加密（PBKDF2 60 万次），密码仅 stdin、永不落盘 |
| 不可信输入 | 包按不可信处理：路径穿越/保留名/大小写碰撞/checksums 逐文件校验，任一失败拒绝导入 |
| 不迁设备类 | 登录 Token、deviceId、Cookie、缓存、Electron 分区、根级旧版数据永不进包 |

## 测试

```bash
cd tests
python test_basics.py    # 28 项
python test_export.py    # 61 项
python test_import.py    # 93 项（含只读预检 + 失败自动回滚 + 回滚脚本端到端 + 脱敏伪凭据识别 + skill 分层合并）
```

全部在临时目录假数据环境运行（`TELEAGENT_DATA_DIR` 环境变量覆盖），**不触碰真实账号数据**；可反复运行。

## 环境依赖（重点说明）

| 依赖 | 何时需要 | 缺失时的行为 |
|---|---|---|
| Python 3.9+ | 始终（技能运行与生效脚本） | 脚本启动即自检并给出中文指引（不报堆栈）；「开始迁移」启动器依次探测：生成时解析的 TeleAgent 内置 Python → py launcher → 系统 python，全都没有则提示安装 |
| cryptography | **仅加密迁移**（加密导出/凭据恢复） | 自动尝试 pip 安装（60 秒超时）；无网络/嵌入式 Python 场景失败并提示**换脱敏导出**（默认模式零第三方依赖，凭据导入后重新填写） |
| 联网 | 仅加密迁移首次装库；解析包/导入凭据**不需联网** | 脱敏模式全程离线可用 |
| tasklist / ps / msvcrt | 进程与占用检测 | tasklist/ps 系统自带；Windows 独占试探用 msvcrt（标准库）；Linux/macOS 占用检测为锁标志+打开试探（较弱，见已知限制） |
| 双击运行 .sh（Linux） | 第二段启动 | 取决于桌面环境"在终端中运行"选项；也可终端执行 `bash 开始迁移.sh` |

**平台差异说明**：三平台路径全部运行时探测（候选序列），无硬编码；Windows 数据目录实测为 XDG 风格 `~/.local/share/TeleAgent`。

## 已知限制

1. **macOS/Linux 真机未验证**：路径按候选探测与平台分支实现，发布前需各真机过一轮（对应技术方案 M5）
2. **Linux/macOS 文件占用检测较弱**：仅锁标志文件（`~$`/`.~lock.*`）+ 独占打开试探，未使用 lsof；Windows 有 rename 独占试探更可靠。极端场景下生效脚本会等待用户关闭
3. 源 TeleAgent 版本号零接口下无法精确读取，manifest 记 unknown；schema 兼容以迁移包格式版本 + 运行时表探测 + SQLite user_version 记录为准
4. 待确认会话（目录不存在的旧会话）随账号核心数据迁移，目标侧目录指向旧路径，需用户后续在应用内归位
5. 加密迁移在**嵌入式 Python（无 pip）**且未预装 cryptography 的机器上不可用（报错指引换脱敏导出）
6. blob 合并采用目录级 merge（GUID 幂等），回滚时不撤销已合并的 blob 目录（GUID 全局唯一，残留无冲突风险）
7. 文档/表格中的"AI生成"水印与 AIGC 标识为平台要求，保留在生成报告中
