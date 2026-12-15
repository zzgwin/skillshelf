---
name: github-web-automation
description: "GitHub web operations via browser automation for users who only use the GitHub website: create private repos, upload files preserving directory structure, commit, and verify. Covers the folder-flattening pitfall of web upload, per-directory batch upload, Playwright MCP allowed-roots staging workaround, login handoff, and DOM-based verification for private repos. Also covers creating fine-grained personal access tokens via browser automation, securely transferring the token to a local config via clipboard without echoing it, and updating a private repo through the GitHub REST API without installing git."
name_cn: "GitHub网页自动化操作"
description_cn: "为只用网页操作 GitHub 的用户通过浏览器自动化建仓、分批上传、提交与验证，覆盖网页上传目录拍平坑、按目录分批上传法、文件访问授权暂存法与私有仓库 DOM 核验；并覆盖 fine-grained PAT 创建与剪贴板安全转存、REST API 免 git 提交。"
---

# GitHub 网页端自动化操作（建仓 / 上传 / 验证）

## 适用场景

- 用户有 GitHub 账号但只用网页操作（不会/不用 git 命令行），要求 AI 直接开浏览器代为建仓、上传文件
- 触发词：帮我上传到 GitHub、新建私有仓库、你直接操作浏览器上传
- 典型任务：把本地一个带子目录的文件夹整体发布为 GitHub 私有仓库

## 通道选择

1. 优先 agent-browser CLI（若已安装）
2. 未安装时直接用环境内已注册的 Playwright MCP 浏览器工具，**不必为单次任务全局安装 npm 包**；向用户说明改用通道即可

## 登录交接

- 打开 `https://github.com/login`，让用户在浏览器窗口自行登录（账密或验证码均由用户完成），用户回复确认后再继续操作
- 不代填账号、密码或验证码

## 建仓流程

1. 导航 `https://github.com/new`
2. 填 Repository name
3. 可见性：点击 "Choose visibility" 按钮 → 菜单展开出现 menuitemradio "Public / Private" → 点选 Private（默认是 Public，务必显式切换）
4. 空仓库不要勾选任何初始化选项（README / .gitignore / license）
5. 点 Create repository，跳转到仓库页后确认页面出现 Private 标签再继续

## 上传文件（两个核心坑）

### 坑 1：网页文件选择器不保留目录结构

GitHub 网页上传通过文件选择器选中的文件会被**拍平到当前上传目录**，子文件夹结构丢失。带子目录的仓库必须**按目录分批上传**：

- 根目录文件：`https://github.com/<owner>/<repo>/upload/main`
- 子目录：直接导航 `https://github.com/<owner>/<repo>/upload/main/<subdir>`（目录尚不存在时该 URL 同样可用，提交后自动创建）
- 每批操作：点 "Choose your files" → 进入 file chooser modal → `browser_file_upload` 传入该目录全部文件 → 填 Commit summary → 点 Commit changes → 等待 "Processing your files" 文案消失（表示提交完成并跳回仓库页）
- 隐藏文件（如 `.gitignore`）随根目录批次一起上传，不要遗漏

### 坑 2：Playwright MCP 文件访问授权（allowed roots）

`browser_file_upload` 只接受授权根目录（allowed roots，典型为 playwright-mcp 工作目录与当前工作区）内的路径。桌面等外部路径会报错 `File access denied: ... is outside allowed roots`。

解法（暂存法）：
1. 用本地命令把待上传的整个文件夹复制到 playwright-mcp 目录下的暂存文件夹（如 `upload-staging`）
2. 从暂存路径逐批 `browser_file_upload`
3. 全部上传完成并验证后，删除暂存文件夹

### 提交前自检

- 用 DOM 核对已加入上传区的文件：读取 `button[aria-label^="Remove"]` 的 aria-label（如 "Remove README.md"），数量与文件名与预期完全一致才点 Commit；不一致先补传或移除

## 上传后验证

- **私有仓库在页面内 `fetch` api.github.com 会因不带凭据返回 Not Found，不要据此判断上传失败**
- 改用 DOM 核对：导航 `/<owner>/<repo>/tree/main/<dir>`，读取行元素（`div[role="row"]` / `.react-directory-row`）文本得到文件清单，与本地清单逐项比对
- 内容抽验：打开任一 blob 页面（`/blob/main/<file>`），检查正文关键字符串是否命中，确认中文与格式渲染正常

## 良性噪音（不要误判为失败）

- 上传过程中 console 出现 `Refused to get unsafe header "X-Digest-Sha256" / "X-Digest-Sha256-Hmac"` 是 GitHub 自身资源（githubassets）的行为，与上传成败无关，忽略即可
- 判断上传是否完成看页面状态（"Uploading N of M files" 消失、Commit 后 "Processing your files" 消失），不看 console 错误计数

## 令牌授权与 API 自动更新（fine-grained PAT）

用户要求"给 AI 工具/脚本配一个 GitHub 令牌让它能更新仓库"时，创建仓库级最小授权的 fine-grained PAT（仅授权单个仓库、Contents 读写），安全转存到本地配置后，用 GitHub REST API 免安装 git 完成提交。完整流程见 [references/fine-grained-pat.md](references/fine-grained-pat.md)，要点：

- 创建走 `/settings/personal-access-tokens/new`：Custom 有效期（最长约一年）→ "Only select repositories" 勾选单个仓库 → Add permissions → Contents → Read and write；确认对话框 "Token details could not be loaded" 属良性，可继续生成
- 令牌转存：点页面 `clipboard-copy` 的 "Copy token" → 本地命令读剪贴板校验 `github_pat_` 格式写入 config.json → 立即清空剪贴板；**全程不得在对话/输出中回显明文**
- API 调试三判别：`/rate_limit` 无凭据也 200，验证 token 用 `GET /user`；`repos/{o}/{r}/`（尾部斜杠）会 404 且症状与"无仓库权限"相同；401/403 才是令牌失效
- 免 git 提交：Git Data API 的 blob → tree → commit → ref 流程，纯 Python 标准库可跑

## 安全注意



- 含个人、学生等敏感信息的仓库务必确认 Private；上传前主动提醒用户仓库保持 Private、不分享链接
- 暂存副本属于临时文件，任务结束即删除
- 只做用户请求范围内的操作，不顺手改动仓库其他设置
