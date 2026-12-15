---
name: local-tool-builder
description: 'Build and deliver locally-run batch processing tools: a Python CLI script plus a double-click .bat launcher on Windows. Use when the user asks for a program, script, or tool (帮我写一个程序、写个脚本批量处理、一键检测/一键移除/一键处理) to batch process local files that they will run themselves, instead of having the AI process the files directly. Covers CLI conventions (dry-run, auto-backup, output-dir, report, interactive mode), .bat launcher pitfalls (CRLF line endings, ASCII-only text, GBK console), Windows Python console encoding, dependency strategy, and test-then-deliver methodology.'
name_cn: 本地批量工具交付
description_cn: '为用户编写并交付本机运行的批量处理工具：Python命令行脚本加双击bat启动器，涵盖dry-run、自动备份、bat换行与编码陷阱、控制台编码、依赖策略与测试交付方法。'
---

# 本地批量工具交付

当用户要一个「程序」「脚本」「工具」来**批量处理本地文件**（检测、清理、转换、重命名、汇总等），且**由用户自己运行**——而不是让 AI 直接代为处理文件——按本技能交付。典型触发语：「帮我写一个程序」「写个脚本批量……」「能不能一键……」。

交付形态：**一个 Python 命令行主脚本 + 一个双击即用的 .bat 启动器**，全部在本机运行、文件不上传。对非技术用户，「双击启动器 → 拖入文件/文件夹 → 按提示选择」比 GUI 更简单可靠；中文交互全部由 Python 脚本承担。

## 交付物清单

1. **主脚本**：放工作空间根目录（用户找得到、路径稳定），用中文功能名命名（如 `AIGC标识清理.py`）。
2. **启动器**：同目录 `<功能名>.bat`，模板见 [`templates/launcher.bat.txt`](templates/launcher.bat.txt)。
3. **交付说明**（在对话里讲清即可，不另建说明文档）：双击用法、命令行用法、处理范围、安全机制、限制（旧格式、额外依赖）。

## CLI 设计约定

- `--dry-run`：只检测/预览、不改动；永远支持，并作为推荐的第一步。
- **自动备份**：就地修改类操作前，自动在同目录建《原始备份》文件夹留存原件，不提供关闭选项。
- `-o/--output <目录>`：另存模式，原文件完全不动。
- `--report <文件>`：结果落盘为文本报告。
- `--only <范围>`：多目标工具提供范围开关（如只清标识 / 只清属性）。
- **无参数进入交互模式**：提示拖入路径（`input()` 后 strip 引号），再问操作选择，默认值取安全项（只检测）。

## .bat 启动器陷阱（实测踩坑，务必遵守）

1. **必须 CRLF 换行**。write 类工具默认写 LF；LF-only 的 bat 会被 cmd 逐行错乱解析（`if`/`echo` 被拆碎，报 "not recognized"）。写完必须转 CRLF：
   ```powershell
   $p="工具.bat"
   $t=[System.IO.File]::ReadAllText($p) -replace "`r`n","`n" -replace "`n","`r`n"
   [System.IO.File]::WriteAllText($p,$t,(New-Object System.Text.UTF8Encoding($false)))
   ```
2. **bat 内只用 ASCII 字符**。UTF-8 无 BOM 的中文 bat 在默认 GBK 代码页控制台下乱码并破坏语法；`chcp 65001` 救不了（cmd 按当前代码页逐行读文件）。bat 只做三件事：检查 python 是否可用 → 透传参数运行主脚本 → 结束 pause。
3. 交互选择（检测/清理、模式选择）交给 Python 的交互模式，不要用 bat 的 `set /p` 承担中文交互。

## Python 控制台编码（Windows）

- Windows 控制台输出走 Unicode API，中文本就正常；**不要**无条件 `sys.stdout.reconfigure(encoding='utf-8')`（反而乱码）。仅在重定向到文件/管道时统一 UTF-8：
  ```python
  try:
      if not sys.stdout.isatty():
          sys.stdout.reconfigure(encoding='utf-8', errors='replace')
  except Exception:
      pass
  ```
- 第三方库弃用告警（如 `import fitz` 的 FutureWarning）会混进输出干扰阅读，入口处 `warnings.filterwarnings('ignore', category=FutureWarning)` 抑制。
- **读用户生成的文件一律 `encoding="utf-8-sig"`**：Windows PowerShell 5.1 的 `Set-Content -Encoding UTF8` / `Out-File` 写出的文件带 BOM，`read_text(encoding="utf-8")` 会把 `\ufeff` 留在首行，令 frontmatter `---`、首行来源标记等按行解析全部失配。`utf-8-sig` 对带/不带 BOM 的文件都正确；写出仍用无 BOM 的 `utf-8`。

## 在 PowerShell 里运行/测试脚本（Windows）

- **PowerShell 没有 heredoc**：`python - <<'PY'` 直接解析报错（`<` 是保留符）。要执行多行 Python，先把代码写到 `.temp\probe.py` 之类的临时脚本文件，再 `python .temp\probe.py` 执行，不要尝试内联。
- 要正确看到 Python 的中文输出（尤其经管道/工具读回的场景），先执行 `[Console]::OutputEncoding = [Text.Encoding]::UTF8` 并设 `$env:PYTHONIOENCODING='utf-8'` 再运行。
- subprocess 调用本工具脚本并传 `cwd=` 参数时，脚本路径必须先 `.resolve()` 成绝对路径；相对路径会与 cwd 重复拼接导致「找不到文件」。

## 依赖策略

- 核心功能尽量只用标准库 + 本机已有库（如直接 zipfile + lxml 操作 OOXML，不强制 python-docx/openpyxl/python-pptx）。
- 可选依赖（仅验证或特定格式需要）用 try/except 导入；缺失时打印友好提示（含 `pip install` 命令）再退出，不要裸崩溃。
- 测试期临时依赖装到 `.temp\pydeps` 并用 `PYTHONPATH` 引用，不污染全局环境；交付前确认不设 PYTHONPATH 也能跑通核心功能。

## 测试与交付

1. **合成样本**：构造覆盖各格式、各命中形态的最小样本（正常内容 + 注入目标内容）。先 `--dry-run` 验证检测准确——**重点构造「看起来像目标、实为正常内容」的边界样本验证零误报**（如含关键词与日期的正常表格行），再实际执行验证清零、复检通过。
2. **真实文件副本**：复制用户真实文件到 `.temp` 测兼容性；处理前后做内容一致性比对（段落数/表格数/图片数/关键内容逐项 diff），并用相应库重新打开验证文件完好。
   - **会写状态的工具（台账 manifest、索引、git 提交）在完整副本上测**：把整个项目目录复制到 `.temp` 副本再跑，避免测试污染真实的台账/索引/版本状态；幂等性连跑两遍验证（第二遍应输出「无变化」类提示）。
   - **校验/自检类工具必须做负向测试**：故意注入坏样本（缺必填字段、非法日期、含空格的文件名、死链、类型错配），确认全部报出且退出码非零；只验证「好文件全过」不算测过。
3. **清理测试产物先列目录再删**：`.temp` 里常有其他任务的产物（pylibs、历史脚本等），只删本次创建的条目，严禁整目录删除。
4. **交付说明要点**：双击用法 + 命令行用法、检测/处理范围、安全机制（备份/另存/复检）、限制（旧格式需先另存为新格式、特定格式需装什么依赖）、本地运行不上传。
