# fine-grained PAT 创建与 API 免 git 自动更新

> 场景：用户要求"为某个 AI 工具/脚本配一个 GitHub 令牌"，让它能读写**单个私有仓库**。
> fine-grained PAT 相比 classic token 可做到仓库级最小授权（只授权 1 个仓库、仅 Contents 读写），这是给自动化工具授权的首选。
> 本流程与建仓/上传同属 GitHub 网页自动化，登录交接方式相同（用户自己登录，AI 只做后续操作）。

## 一、创建流程（浏览器自动化逐控件操作）

1. 导航 `https://github.com/settings/personal-access-tokens/new`（页面标题 "New Fine-grained Personal Access Token"，登录态下直接可用）
2. 填 Token name（如 `toolname-purpose`，GitHub 校验唯一性，出现 "'xxx' is available." 即可）与 Description
3. **Expiration**：点下拉按钮（默认 30 days），选项为 7/30/60/90 days、Custom、No expiration；选 **Custom** 后出现日期输入框，填一年后的日期（约等于 fine-grained PAT 的最长有效期）。到期前要在任务简报里提醒用户续期
4. **Repository access**：选 radio "Only select repositories" → 点 "Select repositories" 按钮打开选择对话框 → （可先在 Filter 搜索框过滤）点击目标仓库 option。验证选中看 option 的 `aria-selected="true"` 及对话框内 "Selected 1 repository" 提示
   - **坑：页面上 "Repositories N (N)" 计数按钮是 Permissions 标签的权限数计数，不是已选仓库数**，别据此误判"没选上仓库"
5. **权限**：点 "Add permissions" → 打开 "Select repository permissions" 对话框（listbox）→ 点 "Contents" 选项（默认加入为 Read-only）→ 关闭对话框 → 在权限行点 "Access:Read-only" 下拉 → 选 **"Read and write"**。Metadata（read-only）会自动添加，属必需项，正常现象
6. 点 **Generate token** → 弹出确认对话框；即使对话框显示 **"Token details could not be loaded. You can still generate your token."（预览加载失败）也可以继续生成**，属网络抖动，不影响最终权限
   - **坑：页面上存在两个 "Generate token" 按钮**（确认对话框内一个 + 表单提交一个），`getByRole('button', {name:'Generate token'})` 会 strict mode 冲突；要定位对话框内的那个
   - **坑：点击后页面 alert 区可能残留隐藏的 "Sorry, something went wrong." / "You can't perform that action at this time." 横幅**（[role=alert] 元素常驻 DOM，不代表本次操作失败），不要据此判定提交失败而重复点击；先检查确认对话框是否已打开
7. 生成成功后跳到 token 列表页，一次性显示 token 明文与 "Make sure to copy your personal access token now" 提示

## 二、令牌安全转存（核心安全流程，绝不在对话/输出回显明文）

1. 在成功页找到 `clipboard-copy[aria-label="Copy token"]` 元素并点击（aria-label 不会变化，不能以它判断复制成败）
2. 用本地命令读剪贴板并校验格式后写入配置文件（Windows PowerShell 示例）：

```powershell
$t = Get-Clipboard -Raw
if ($t -notmatch '^github_pat_[A-Za-z0-9_]{60,}$') { throw 'clipboard token invalid' }
$cfg = [ordered]@{ owner='zzgwin'; repo='my-ai-profile'; branch='main'; token=$t }
($cfg | ConvertTo-Json) | Out-File -FilePath "$dir\config.json" -Encoding utf8
Set-Clipboard -Value ' '   # 用后立即清空剪贴板
```

3. 校验/汇报只输出掩码信息（前缀 `github_pat_` + 总长度，如 len=93），完整 token 不出现在任何对话、日志、报告里
4. 配置文件（含 token）放工具自己的工作目录，并在任务提示词里写明"token 属敏感凭据，严禁回显明文"

## 三、API 验证与调试（三个关键判别）

1. **`/rate_limit` 无凭据也返回 200，不能用来验证 token 有效性**。要验证 token 是否有效，用必须鉴权的 `GET /user`（带 Bearer 头返回 login 即有效）
2. **尾部斜杠 404 坑**：拼接 URL 时若 path 为空仍追加了 `/`（形如 `repos/{owner}/{repo}/`），GitHub API 返回 404——症状与"token 无仓库访问权"完全一样，极易误判。正确写法：

```python
base = f"{API}/repos/{cfg['owner']}/{cfg['repo']}"
url = f"{base}/{path}" if path else base
```

3. 401/403 = token 失效或权限不足；token 有效但仓库端点 404 = 尾部斜杠或仓库未授权。存疑时打开 token 详情页（`/settings/personal-access-tokens/<id>`）核对 Repository access 列表与 permissions（"Read and Write access to code" 即 Contents 读写）

请求头必须带：`Authorization: Bearer <token>`、`Accept: application/vnd.github+json`、`User-Agent`（缺失 User-Agent 会被拒）。

## 四、免安装 git 的提交（Git Data API，Python 标准库即可）

多文件单次提交流程（blob → tree → commit → ref）：

1. `GET /repos/{o}/{r}/git/ref/heads/main` → 基准 commit sha
2. `GET /repos/{o}/{r}/git/commits/{sha}` → 基准 tree sha
3. 每个文件 `POST /git/blobs` `{"content": base64, "encoding": "base64"}` → blob sha
4. `POST /git/trees` `{"base_tree": <基准tree>, "tree": [{"path","mode":"100644","type":"blob","sha"}]}`
5. `POST /git/commits` `{"message", "tree", "parents":[<基准commit>]}`
6. `PATCH /git/ref/heads/main` `{"sha": <新commit>}`
7. 回读验证：`GET /repos/{o}/{r}/contents/{path}` 核对 path/size/sha

更新已有文件（追加式）：先 `GET contents/{path}` 取 base64 内容 → 解码 → 修改 → 走上面 blob/tree/commit 流程整体提交。

## 五、与定时任务的衔接

- 定时任务提示词中写明：token 失效（401/403）时在简报中明确告知用户到 GitHub 重新生成同名 token（token 页有 "Regenerate token" 按钮）并更新本地 config.json
- 严禁删除仓库文件、严禁 force push、严禁提交无关文件
- token 有效期一年，到期前由任务简报主动提醒续期
- 无人值守的定时更新任务需 YOLO 全自动模式：任务创建时默认普通模式，用户明确要求并确认后经 `ais schedule update <schedule-id> --json -` 传 `{"yolo_enabled": true}` 切换；不切换则定时运行会停在工具权限确认上等待人工，无法完成自动提交
