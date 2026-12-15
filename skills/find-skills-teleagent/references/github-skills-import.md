# skills.sh / GitHub 第三方技能本地导入手册

适用前提：目标技能不在技能广场，用户明确给出 skills.sh 榜单、GitHub 仓库或技能链接，要求装进本地 TeleAgent。实测环境：Windows + PowerShell + curl.exe、本机无 git、raw.githubusercontent.com 被 DNS 污染的国内网络。

## 0. 前置确认

1. `ais_search_skills` 确认广场无此技能（同义词、中英文各试一次即可，不反复换词）。
2. 告知用户：第三方技能未经广场审核，安装前后各做一次本地安全初筛；外部账号 / API Key / CLI 依赖以技能自身声明为准。
3. 本地技能目录：`%USERPROFILE%\.config\TeleAgent\users\<账号ID>\skills\`；以会话内任一 `SKILL_SOURCE_LOCAL_IMPORT` 技能实际所在目录为准。

## 1. 定位技能来源

- skills.sh 每个条目形如 `/owner/repo/skill-name`，对应 GitHub 仓库内的技能子目录；抓榜单页即可得到前 N 名映射。
- 仓库内技能目录常见位置：`skills/<name>`、`skills/<分类>/<name>`、`.claude/skills/`、`.agents/skills/`。先抓 `.claude-plugin/marketplace.json`（小文件）了解结构，再用 git/trees 搜索含 `SKILL.md` 的目录。
- 整仓 `git/trees?recursive=1` 的 JSON 可能上 MB 且易超时；先取根树（小），再按 `skills` 子树 sha 单独取 `?recursive=1`（本次 417 条，秒回）。

## 2. 下载策略

- 小仓库（整仓 <20MB）：`curl.exe -sSL -o repo.zip https://codeload.github.com/<owner>/<repo>/zip/refs/heads/main`，解压后取技能子目录。
  - 坑：多个仓库解压根目录常同名（如都是 `skills-main`），必须每个 zip 解压到独立子目录，否则互相覆盖、文件清单错乱。
  - 坑：整仓上百 MB（hyperframes 约 133MB）时 codeload 实测仅约 27KB/s（要 80 分钟以上），放弃整仓方案改逐文件。
- 大仓库：API 取清单后逐文件下载：
  1. `GET https://api.github.com/repos/<owner>/<repo>/git/trees/main` 找 `skills` 子树 sha；
  2. `GET .../git/trees/<sha>?recursive=1` 得到相对子树根的 path/sha/size，存 CSV；
  3. 逐文件下载并校验 `字节数 == size`。
- git/trees 的 size 是权威值；jsDelivr 等镜像清单可能停留在旧 commit（本次 jsDelivr 清单里是旧名 `hyperframes-media` 且大小对不上，当前 main 实为 `media-use`），一律以 git/trees 为准。
- **最容易踩的坑**：子树清单的 path 相对子树根（如 `hyperframes/SKILL.md`），拼 raw URL 必须补子树前缀：`https://raw.githubusercontent.com/<owner>/<repo>/main/skills/<path>`。漏前缀时全部返回 14 字节 `404: Not Found`，且 curl 退出码为 0，极易误判成功，只能靠逐文件大小校验暴露。

## 3. 受限网络通道矩阵（国内实测）

| 通道 | 用法 | 实测结论 |
| --- | --- | --- |
| raw IP 直连 | `curl.exe --resolve raw.githubusercontent.com:443:185.199.108.133 <raw-url>`（Fastly IP 段 185.199.108~111.133 可轮换） | DNS 污染下直连可用，速度波动，作兜底 |
| ghfast.top | `curl.exe --ssl-no-revoke https://ghfast.top/<raw-url>` | 实测最快（约 50 文件/分钟），批量首选 |
| gh-proxy.com | `https://gh-proxy.com/<raw-url>` | 单发可用；连续批量被 404 限流，仅作单文件兜底 |
| api.github.com | git/trees、git/blobs（base64） | 匿名 60 次/小时：够取清单（2~3 次），不够逐文件（254 个文件烧完两轮额度还要整小时等待）；`/rate_limit` 端点不占额度，可查重置时间 |
| codeload.github.com | 整仓 zip | 小仓库可用；大仓库太慢 |
| jsDelivr | `cdn.jsdelivr.net/gh/...@main/...` | 本例超大仓库拒绝代理，返回 63 字节 `Couldn't find the requested file` 占位文件；data API 清单可能是旧版本 |
| statically.io / raw.githack / jsdelivr.us | — | 本机实测证书链失败（SEC_E_UNTRUSTED_ROOT）或被劫持/人机验证，均不可用 |

- schannel 报 `CRYPT_E_REVOCATION_OFFLINE` / `SEC_E_UNTRUSTED_ROOT` 时加 `--ssl-no-revoke`；仍失败直接换通道，不用 `-k` 强绕。
- 占位文件特征：14 字节 = `404: Not Found`（URL 缺前缀或被限流）；63 字节 = jsDelivr 找不到文件。批量循环 matched 数不涨时，先手动单发同一 URL 对比，定位是 URL 拼错还是被限流。

## 4. 校验与组装

- 每个技能目录必须有 `SKILL.md`，frontmatter `name` 与目录名一致，不一致先对齐再装。
- 引用型技能（SKILL.md 正文只有 `Call the Skill tool with "X"` 一类指针）必须连同被引用技能一起安装。本次实例：grill-me、grill-with-docs → 依赖 grilling、domain-modeling。
- 技能名可能与 skills.sh 页面不同步（历史改名残留），以仓库当前 main 为准并向用户说明。

## 5. 安装与验证

- 技能文件夹整体复制到 `<本地skills目录>\<技能名>\`。实测 TeleAgent 自动注册为 `SKILL_SOURCE_LOCAL_IMPORT`、ACTIVE、SYNCED/PENDING，无需重启客户端。
- 以当前会话实际可用的列表工具逐个核对名称、状态、来源（本会话为 `teleagent__list_installed_skills`，技能文档登记名 `ais_list_installed_skills`）。
- 收尾删除任务自建的临时下载目录（如工作区 `.temp\skills-import`），无需用户确认；原始来源在远端，不留中间产物。

## 6. 安全初筛与依赖披露

- 安装前后各 grep 一次全部文件：`ignore (all|previous) instructions`、`exfiltrate`、携带凭据外传的 `api[_-]?key|token|password|credential`、隐藏 `curl -X POST`。命中先读上下文再定性（如 design-mobile-apps 里的 `Authorization: Bearer $SLEEK_API_KEY` 是正常 API 文档用法，非窃取）。
- 汇报必须列出外部依赖：hyperframes 四件套需 `npx hyperframes` CLI 与 HeyGen 账号（生成/配音类功能付费）；design-mobile-apps 需 SLEEK_API_KEY；agent-browser、reddit-automation、grill 系列开箱即用。

## 7. 长时任务的会话纪律

- 等待型步骤（限流重置可能长达 1 小时）与后续下载合并成一条长命令放进同一会话，避免 30 秒一次的空轮询反复触发运行时重复调用提醒。
- 轮询改查磁盘进度（按 size 匹配的文件数），不反复 poll 会话输出。
- 清理后台循环用 `Stop-Process -Id <PID>` 定点停止；按 CommandLine 通配过滤会误杀当前 PowerShell（命令行里含同样字符串），先列 PID 再定点杀。
