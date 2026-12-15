# 老式 .xls 与伪 Excel 处理参考

适用场景：源文件是教务系统/学习通等网页导出的"伪 Excel"（HTML 伪装成 .xls），或需要读写真正的老式 .xls（BIFF 格式）。这两类文件 openpyxl 和 pandas 都无法直接处理，必须先识别真实格式再选工具链。

## 1. 先验格式，别信扩展名

读文件前 8~16 字节判断魔数：

| 魔数 | 真实格式 |
|---|---|
| `D0 CF 11 E0 A1 B1 1A E1` | 真 .xls（OLE2/BIFF），用 xlrd 读 |
| 连续 `\r\n`（0D 0A）后跟 `<!DOCTYPE HTML` | HTML 伪 .xls，网页系统导出常见 |
| `50 4B`（PK） | 真 .xlsx（zip 容器），用 openpyxl/pandas |

```powershell
[System.IO.File]::ReadAllBytes('x.xls')[0..15] | ForEach-Object { $_.ToString('X2') }
```

## 2. 解析 HTML 伪 .xls

- 编码通常为 GBK（看 `<meta charset>`），用 `raw.decode('gbk', errors='replace')` 读，不要按 utf-8 硬解。
- 正则提取：
  ```python
  tables = re.findall(r'<table[^>]*>.*?</table>', html, re.S)
  rows = re.findall(r'<tr[^>]*>(.*?)</tr>', t, re.S)
  cells = re.findall(r'<t[dh][^>]*>(.*?)</t[dh]>', row, re.S)
  ```
- 单元格清洗：先处理 `<br>`，再去全部标签，还原 `&nbsp;`/`&amp;`，strip。
- 此类导出常含多个 table：第一个是表头信息（课程/教师/上课人数等），第二个才是数据表。
- **陷阱：占位序号行**。网页表格常有一行 `1|2|3|4|...` 的列序号占位行，首格也是数字；只按"首格为数字"判断会把占位行当数据行、产生幽灵重复记录。行过滤必须同时满足：学号列 ≥8 位纯数字，且姓名列匹配 `^[\u4e00-\u9fa5·\s]+$`。
- 提取后立即与文件头标称数核对（如"上课人数：95"），对不上先查解析，不要带病往下走。

## 3. 真 .xls 的读写工具链

- 读：xlrd 2.x（只支持 .xls；`formatting_info=True` 才能读样式、列宽、行高、合并单元格）。
- 写：xlwt；在原模板基础上填充用 xlutils.copy（xlrd 读 + xlwt 写回）。xlrd 2.x 已不支持 .xlsx。
- 安装依赖不污染全局环境：
  ```powershell
  pip install --target .temp/pylibs xlwt xlutils
  ```
  脚本内 `sys.path.insert(0, r".temp\pylibs")` 后再 import。
- xlrd 2.x XF 属性路径（易错，没有 `xf.fill` / `xf.fill_pattern`）：
  - 边框：`xf.border.top_line_style` / `bottom_line_style` / `left_line_style` / `right_line_style`
  - 对齐：`xf.alignment.hor_align` / `vert_align` / `text_wrapped`
  - 填充：`xf.background.fill_pattern` / `pattern_colour_index` / `background_colour_index`
  - 字体：`wb.font_list[xf.font_index].name`，`.height` 单位为 1/20 pt（240 = 12pt）
- 复刻模板样式要点：
  - 行高：`rowinfo_map[r].height`（twips）；xlwt 写入需 `row(r).height_mismatch = True` 并赋同单位 height。
  - 列宽：`colinfo_map[c].width`（1/256 字符宽）。
  - 合并单元格：`merged_cells` 为 `(r_lo, r_hi, c_lo, c_hi)` 列表。
- xlwt 注意：对齐常量是 `xlwt.Alignment.VERT_CENTER` 等；水平对齐保持默认值 0（General）即可，`xlwt.Alignment` 没有 `GENERAL` 常量；已有 sheet 无法直接改名，需要新结构时重建 sheet。

## 4. 第三方导入模板填充规范

- 表头行逐字保留（见本 skill 的 Header Row Protection 规则）；模板中的说明性文字行不得带入输出文件。
- 学号/证件号/手机号列写文本格式：xlwt 用 `style.num_format_str = "@"`；pandas 读源数据时用 `dtype={'学号': str}`，防止长数字转数值丢精度、出现 `.0` 尾巴或科学计数。
- Sheet 名与目标软件中的目标（班级/组织）一一对应是常见约定——模板说明里写明时必须遵守；Sheet 名可用全角括号，长度 ≤31 字符，不能含 `: \ / ? * [ ]`。
- 同一份名单常存在两种分组维度（教学班 vs 行政班），分组方式直接改变导入结果时先让用户选择；用户要求"分成 N 个文件"时，每文件一个 sheet、按选定维度拆分，文件名带上班级与人数。
- 字段映射中的推导假设（如入学年份取学号前两位）要在交付说明中显式写明，不要静默填默认值。

## 5. 交付前读回校验（必做）

生成文件后用 xlrd/pandas 重新读回并逐项断言，全部通过才交付：
1. Sheet 名与个数符合约定。
2. 每个输出文件的表头与原模板逐字一致。
3. 每行每字段与源数据核对（全量比对，不要只抽检首末行）。
4. 关键列（学号）全局去重、无遗漏。
5. 总人数与源文件标称数一致。

校验与生成脚本写入 `.temp/*.py` 后执行。**不要用 PowerShell 内联 `python -c "...f-string..."` 写复杂代码**——PowerShell 会打碎内部引号导致 SyntaxError，多花一轮重试。
