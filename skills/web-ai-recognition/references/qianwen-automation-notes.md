# 千问网页自动化实测笔记（2026-12-01）

本文件为 web-ai-recognition 的实测细节支撑：已验证脚本模式、页面结构快照与端到端已验证结论。网页改版后以 DOM 探索脚本重新确认选择器为准，不固守本快照。

## 环境快照（本机）

- 系统 Edge：`C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe`（x86 路径，x64 路径不存在）
- Chrome（用户后装）：`C:\Program Files\Google\Chrome\Application\chrome.exe`（系统级安装，v158），Playwright MCP 内置浏览器工具直接可用
- TeleAgent Node 运行时：`<用户目录>\.local\share\TeleAgent\runtimes\node\`（node.exe、npm.cmd、npx.cmd）
- 依赖与 profile：工作空间 `.temp\qwen-web\`（`npm install playwright`；`profile\` 存浏览器登录态）

## 已验证脚本模式

### 1. 持久化上下文启动（Edge 通道）

```js
const { chromium } = require('playwright');
const path = require('path');

const ctx = await chromium.launchPersistentContext(path.join(__dirname, 'profile'), {
  channel: 'msedge',
  headless: false, // 排查登录问题必须用有头模式
  viewport: { width: 1400, height: 900 },
});
const page = ctx.pages()[0] || await ctx.newPage();
await page.goto('https://www.qianwen.com/', { waitUntil: 'domcontentloaded', timeout: 60000 });
```

### 2. 登录状态检测（DOM 判定，0 积分且比截图可靠）

```js
const loginVisible = () => page.evaluate(() =>
  [...document.querySelectorAll('button,a,div,span')].some(el =>
    el.textContent.trim() === '登录' && el.offsetParent !== null));
```

- 未登录：可见"登录"按钮；扫码成功后按钮消失（实测 LOGIN_OK）
- cookie 中存在 `b-user-id` 不代表登录态有效，以 DOM 判定为准

### 3. DOM 探索（确认按钮 aria-label / 输入框 / file input 数量）

```js
const info = await page.evaluate(() => ({
  fileInputs: document.querySelectorAll('input[type=file]').length,
  editors: document.querySelectorAll('textarea, [contenteditable="true"]').length,
  buttons: [...document.querySelectorAll('button, [role="button"]')]
    .filter(el => el.offsetParent !== null)
    .slice(0, 40)
    .map(el => ({
      aria: el.getAttribute('aria-label') || '',
      title: el.getAttribute('title') || '',
      text: (el.textContent || '').trim().slice(0, 20),
    })),
}));
console.log(JSON.stringify(info, null, 2));
```

## 千问页面结构快照（2026-12-01 版）

- 上传入口：`aria-label="添加附件"` 按钮 → 弹出菜单（上传文档/上传图片/分享屏幕与应用/截图提问），点"上传图片"菜单项才触发文件选择；页面无 `input[type=file]`
- 发送：`aria-label="发送消息"` 按钮
- 输入框：1 个 contenteditable/textarea
- 登录弹层：`div[data-qianwen-auth-renderer]`，登录完成后可能残留并拦截点击（subtree intercepts pointer events），需等待消失或 reload
- 首页可见文本含"新对话、云空间、千问创作、定时任务、登录"等，可用于快速核对页面是否正常加载

## 已验证结论（Chrome 通道端到端实测，2026-12-01）

1. **上传**：点 `添加附件` 弹出菜单（上传文档/上传图片/分享屏幕与应用/截图提问），点"上传图片"菜单项才触发 filechooser；`playwright_browser_file_upload` 上传成功后输入框上方出现图片缩略图。注意是二级菜单入口，直接点 `添加附件` 不弹文件选择。Node 通道等价写法：`Promise.all([page.waitForEvent('filechooser'), page.getByRole('menuitem', { name: '上传图片' }).click()])` 后 `chooser.setFiles(img)`（菜单结构已验证，Node 侧待实际跑通）
2. **发送与提取**：提示词填入 textbox 后 `发送消息` 按钮启用，点击后跳转 `/chat/<id>`；`wait_for` 等回答关键文字出现 + 数秒缓冲，`evaluate` 读 `main.innerText` 提取；完成标记"已完成分析"，测试图识别结果与原图零误差
3. **登录态持久化**：Playwright MCP Chrome profile 跨浏览器关闭/重开保留登录态（重开后无"登录"按钮、侧栏出现历史对话），扫码一次即可；Edge launchPersistentContext 通道实测未持久（重启后仍显示"登录"）
4. **Chrome 通道**：系统级安装（`C:\Program Files\Google\Chrome\Application\chrome.exe`，v158）即可用，无需 per-user 路径
5. **file_upload 白名单**：`playwright_browser_file_upload` 只允许 playwright-mcp 输出目录与当前工作空间根目录内的文件，白名单外报 `File access denied ... outside allowed roots`；先复制进白名单目录再上传

## 其他实测要点

- PowerShell 后台运行 Node 时 `*>>` 重定向有缓冲：进程运行中日志 0 字节，结束才落盘；实时进度用 `fs.appendFileSync` 写状态文件
- npm/npx 必须调用 .cmd（npm.ps1 被执行策略拦截）
- 截屏确认窗口：System.Windows.Forms `CopyFromScreen`（0 积分）
- 测试图生成：System.Drawing 画带中文文字 PNG（0 积分）
- 长时等待（如等用户扫码）用后台任务 + 日志轮询模式运行，避免阻塞对话
