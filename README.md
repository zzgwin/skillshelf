# skillshelf · 我的 AI 技能库

把日常在用的 51 个 Agent Skills 收进一个仓库，换电脑、换 AI 工具都能直接搬过去用。
采用通用的 **Agent Skills 标准格式**（每个技能一个目录，入口是带 YAML frontmatter 的 `SKILL.md`），
不绑定任何一家产品：Claude Code、Cursor、Codex、ChatGPT/Claude 网页版、以及本机的 TeleAgent 都能消费。

- 技能数：**51** ｜ 文件数：887 ｜ 体积：9.57 MB
- 索引：见 [INDEX.md](INDEX.md) ｜ 未收录的大文件：见 [ASSETS.md](ASSETS.md)
- 机器可读清单：[manifest.json](manifest.json)（技能名、中文名、简介、文件数、缺失资源）

## 目录结构

```
skillshelf/
├─ skills/
│  └─ <技能名>/
│     ├─ SKILL.md          # 入口：frontmatter 声明 name / description，正文是执行规范
│     ├─ references/       # 按需读取的参考资料（可选）
│     └─ scripts/          # 可执行脚本（可选）
├─ INDEX.md                # 分类索引
├─ ASSETS.md               # 未上传的二进制资源清单
├─ manifest.json           # 结构化清单，供脚本或其他 AI 读取
├─ install.ps1             # Windows 一键安装
└─ install.sh              # macOS / Linux 一键安装
```

## 怎么在新设备上用

### 1. 本机有技能目录的工具（命令行式 AI）

把 `skills/` 下的目录整个拷到工具的技能目录即可，或用自带脚本：

```powershell
# Windows：克隆后执行（先装 git，或直接下载 ZIP 解压）
git clone https://github.com/zzgwin/skillshelf.git
cd skillshelf
.\install.ps1 -Dest "$env:USERPROFILE\.claude\skills"        # 全部安装
.\install.ps1 -Dest "$env:USERPROFILE\.claude\skills" -Only pdf,xlsx,docx
```

```bash
# macOS / Linux
git clone https://github.com/zzgwin/skillshelf.git && cd skillshelf
./install.sh ~/.claude/skills
```

常见落地位置：

| 工具 | 技能目录 |
| --- | --- |
| Claude Code | `~/.claude/skills/` 或项目内 `.claude/skills/` |
| TeleAgent | 该账号配置目录下的 `skills/`（用 `install.ps1 -Dest <路径>` 指定） |
| 其他支持 Agent Skills 的工具 | 工具文档里标注的 skills 目录，格式一致 |

### 2. 只能用对话的网页版 AI（ChatGPT / Claude / 豆包 / Kimi 等）

这类工具读不到本地目录，按需手动搬运最省事：

1. 打开 `skills/<技能名>/SKILL.md`，复制全文；
2. 粘进对话开头的系统提示 / Project 指令 / 知识库文件；
3. 如果 `SKILL.md` 里提到 `references/xxx.md`，把用得到的那几份一并附上——**不必全传**，多数场景只要入口文件。

### 3. 只想要索引和清单的软件

让 AI 直接读 `manifest.json` 或 `INDEX.md`，它就知道有哪些技能可用、各自能干什么、需要哪些附带文件。

## 维护方式

- **演进方向**：本仓库是"发布端快照"，日常新增/修改技能仍在本机进行，攒够一批从这里重新导出、整体覆盖提交。
- **回写链路**：其他设备的 AI 不直接改本仓库，按增量建议回传到工作机合并，避免多端覆盖冲突。
- **同步前**：确认本机 `skills/` 是最新状态；`ASSETS.md` 会随导出重新生成。

## 许可证与使用边界

- 仓库内技能来源分三类：本人编写、工具/平台内置、第三方公开技能。
- 带 `license:` 字段的技能（`docx`、`xlsx`、`pptx`、`pdf`、`canvas-design`、`print`、`frontend-design`、`mcp-builder`、`skill-creator`、`web-artifacts-builder` 等）保留原许可条款，其 `LICENSE.txt` 随目录存放，**仅限本人自用，不再分发**。
- 本仓库设为**私有**：内容包含个人工作流程与所在单位业务细节，任何情况下不要改为公开、不要分享链接、不要整包外发。

## 隐私

仓库内容为技能说明与脚本，不包含学生名单、身份证号、手机号等个人数据；
需要学生或单位内部数据的技能，只写"从系统导出"的流程，不落盘真实数据。
