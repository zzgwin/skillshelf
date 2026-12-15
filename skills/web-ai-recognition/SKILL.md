---
name: web-ai-recognition
description: Route image/document recognition through free web AI services via browser automation when built-in vision costs too many credits or is unavailable. Qianwen (qianwen.com) is the primary channel; DeepSeek (chat.deepseek.com) is the fallback when Qianwen recognition quality is poor or the user explicitly requests it. Covers cost-vs-privacy routing, channel selection (Playwright MCP Chrome requirement, Node+Playwright+system-Edge fallback), Qianwen web operations (login detection, QR login, upload via filechooser, send, extract), DeepSeek fallback channel, login persistence, measured pitfalls, and zero-cost end-to-end verification.
name_cn: "网页AI识别通道"
description_cn: "通过浏览器自动化调用免费网页版AI识别图片与文档并提取结果：千问为主通道，DeepSeek为备选（识别不佳或用户点名时切换），涵盖成本与隐私路由、通道选择、页面操作、登录持久化、实测陷阱与零成本验证。"
---

# 网页 AI 识别通道

## 定位与触发

用浏览器自动化驱动**免费网页版 AI**（主通道：通义千问 qianwen.com；备选：DeepSeek chat.deepseek.com）完成图片/扫描件识别与内容提取，替代按次消耗积分的内置视觉识别，全程 0 积分。

触发情形：
- 用户明确表达内置识别积分成本高（"积分太高/太贵"），或直接要求"打开网页用千问/DeepSeek 识别"
- 内置视觉识别配额耗尽或不可用，需要兜底通道
- 批量识别任务预算敏感

## 路由决策（识别任务分流）

1. 文本型 PDF/Word/表格可本地解析 → 本地解析技能（0 积分、不出本机），不开网页
2. 图片/扫描件识别 + 用户有成本顾虑 → 本技能网页通道（0 积分）
3. 含个人隐私或敏感数据（身份证、成绩、心理档案、学生个人信息等）→ 上传第三方网站属于数据外发，**必须逐次取得用户对该文件的明确确认**后才可走网页通道，否则本机处理
4. 用户无成本顾虑且要求快、或文件敏感不宜外发 → 内置视觉识别（快，耗积分）

硬性规则：敏感文件未经用户明确确认，不得上传任何第三方网站（千问、DeepSeek 同样适用）。

网页通道内部再分流：默认千问；千问识别效果不佳，或用户点名 DeepSeek 时切换 DeepSeek（见下文备选通道）。

## 技术通道选择

### 通道 A：内置浏览器工具（playwright_browser_*）——首选

- 前提：本机已安装 Chrome；per-user（`%LocalAppData%\Google\Chrome\Application\chrome.exe`）与系统级（`C:\Program Files\Google\Chrome\Application\chrome.exe`）均可，Playwright 按标准路径解析（实测系统级安装 v158 直接可用）
- 未装时报错 `Chromium distribution 'chrome' is not found at ...`；修复首选请用户自行安装 Chrome（安装位置不限）
- `npx playwright install chrome` 需访问 dl.google.com，受限网络会失败；winget 源异常时同样不可用。自动安装途径失败时改走通道 B，或等用户手动安装
- 实测：该通道 profile 的登录态跨浏览器关闭/重开保留，扫码一次即可

### 通道 B：Node + Playwright + 系统 Edge（兜底；已验证可打开页面与扫码登录）

- 依赖：临时目录内 `npm install playwright`
- **PowerShell 陷阱**：npm.ps1/npx.ps1 会被执行策略拦截（running scripts is disabled），必须直接调用 npm.cmd/npx.cmd 完整路径
- 启动：`chromium.launchPersistentContext(profileDir, { channel: 'msedge', headless: false })`，专用 profile 目录保存登录态
- 排查登录问题一律用有头模式；headless 下登录态判定可能失真
- 实测：Edge 持久化 profile 登录态未跨重启保留，登录后需导出 `ctx.storageState()` 存本地文件并在下次启动恢复，或保持浏览器常驻

## 千问网页（qianwen.com）操作要点（已端到端验证）

- 入口 `https://www.tongyi.com/qianwen/` 会重定向到 `https://www.qianwen.com/`
- 登录检测：页面存在可见"登录"文本按钮即未登录；以 DOM 判定为准，勿凭 cookie 中的 `b-user-id` 判断
- 登录：有头窗口由用户扫码，脚本轮询检测（建议等待上限 10–12 分钟）
- 上传（二级菜单）：点 `aria-label="添加附件"` → 弹出菜单（上传文档/上传图片/分享屏幕与应用/截图提问）→ 点"上传图片"菜单项 → 触发 filechooser → `playwright_browser_file_upload` 传文件路径；上传成功后输入框上方出现图片缩略图。页面初始没有 `input[type=file]`，不能直接 setInputFiles
- 发送：提示词填入 textbox（contenteditable），`aria-label="发送消息"` 按钮由 disabled 转为可用后点击；发送后页面跳转 `/chat/<id>`
- 提取：`wait_for` 等待回答中的关键文字出现，再等数秒至生成完成（页面无"停止生成"），`evaluate` 读取 `main.innerText` 截取回答区；回答完成标记"已完成分析"

## DeepSeek 网页（chat.deepseek.com）备选通道

切换规则（用户指定）：
- 默认走千问；千问识别效果不佳（文字错漏、结构混乱、答非所问）时，切换 DeepSeek 用同一文件重试
- 用户明确要求"用 DeepSeek"时直接走 DeepSeek，不先试千问
- 与千问共用同一浏览器 profile，登录态按站点各自保留、互不影响
- 敏感文件确认规则与千问通道相同

已验证（2026-12-01）：
- 入口 `https://chat.deepseek.com/`，未登录重定向 `/sign_in`（标题"DeepSeek - 探索未至之境"）
- 登录方式：手机号(+86)+验证码、密码登录、Apple 账号、微信扫码（iframe 二维码）；扫码由用户在有头窗口完成
- 上传与提取流程尚未实测：首次使用时按千问同款模式用 DOM 探索确认入口 → filechooser 上传 → 发送 → 提取，选择器以当次 DOM 为准

细节与待验证清单见 [references/deepseek-automation-notes.md](references/deepseek-automation-notes.md)。

## 实测陷阱

1. **登录态持久化分通道**：通道 A（Playwright MCP + Chrome）实测登录态跨浏览器关闭/重开保留；通道 B（Edge launchPersistentContext）实测未保留（重启后页面仍显示"登录"，即使 `b-user-id` cookie 仍在）。Edge 通道登录后立即导出 `ctx.storageState()` 存本地文件，下次启动恢复
2. **登录后遮罩层**：`data-qianwen-auth-renderer` 的 auth 层会拦截点击（subtree intercepts pointer events），登录完成后等其消失或 reload 再操作
3. **元素重渲染**：`elementHandle.click` 报 `Element is not attached to the DOM`——页面频繁重渲染，用 locator 每次重新定位，不持有旧 elementHandle
4. **日志缓冲**：PowerShell `*>>` 重定向 Node 输出可能全缓冲，进程运行中日志 0 字节、结束才落盘；需要实时进度时脚本内改用 `fs.appendFileSync` 写状态文件
5. **编码**：路径含中文时，PowerShell 读日志加 `-Encoding UTF8`
6. **file_upload 目录白名单**：`playwright_browser_file_upload` 只允许 playwright-mcp 输出目录与当前工作空间根目录内的文件，白名单外报 `File access denied ... outside allowed roots`；先复制到 playwright-mcp 目录再上传

## 验证方法（零成本端到端自测）

1. 用 PowerShell System.Drawing 本地生成带中文文字的测试 PNG（0 积分），不调用任何图像生成能力
2. 完整链路：打开页面 → 确认登录 → 上传测试图 → 发送"请识别这张图片并提取全部文字" → 提取回答
3. 比对提取文字与原图文字一致才算通过；不一致时先确认上传是否成功（回答是否提及图片）
4. 需确认浏览器窗口状态时可用 System.Windows.Forms CopyFromScreen 截屏（0 积分）
5. 新通道（如 DeepSeek）首次启用时同样跑此自测，通过后再用于正式识别

## 支持文件

- [references/qianwen-automation-notes.md](references/qianwen-automation-notes.md)：实测脚本模式、千问页面结构快照（2026-12-01 版）、Chrome 通道已验证结论
- [references/deepseek-automation-notes.md](references/deepseek-automation-notes.md)：DeepSeek 备选通道登录页结构、切换规则与待验证清单
