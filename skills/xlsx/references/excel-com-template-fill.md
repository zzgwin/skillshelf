# Windows Excel COM 模板填充参考（pywin32）

适用场景：在 Windows 上"按模板逐份生成/填充"Excel（如每个班/单位一个 Sheet），要求输出与模板格式完全一致（字体、边框、列宽、合并单元格、行高）。openpyxl/xlwt 复刻复杂旧模板样式成本高时，用 Excel COM 复制模板页是保真度最高的路线；输出真 .xls（BIFF）也必须走 COM（openpyxl 不支持 .xls）。

## 1. 必用早期绑定，别用动态分发

```python
import win32com.client, pythoncom
pythoncom.CoInitialize()
app = win32com.client.gencache.EnsureDispatch("Excel.Application")  # 早期绑定
```

**大坑：`Dispatch`/`DispatchEx` 动态分发会静默丢弃可选命名参数。** `tpl.Copy(After=wb.Worksheets(wb.Worksheets.Count))` 在动态分发下等效于无参 `Copy()`——把表复制进一个新建工作簿，原工作簿毫无变化，且不报任何错；`pythoncom.Missing` 位置传参同样无效。循环复制多份时每步 print 都"成功"，实际全部丢进临时新簿，原簿只剩一份被反复改名填充的数据。必须用 `EnsureDispatch`（从 Excel 类型库生成静态包装）才能让 `Copy(After=...)`、`PasteSpecial(Paste=-4122)` 等可选参数正确传递。

排查特征：脚本无报错但结果表数量/数据不对 → 先怀疑参数被吞。跑最小实验：打印 `wb.Worksheets.Count` 与 `app.Workbooks.Count`，若 Copy 后工作簿数增加即坐实。

## 2. 复制模板页填充的标准流程

1. `app.Workbooks.Open(模板路径, ReadOnly=True)`，模板原件不受影响；成品 `wb.SaveAs(新路径)` 落盘（同格式扩展名）。
2. 每个输出单元（班级/单位）：`tpl.Copy(After=wb.Worksheets(wb.Worksheets.Count))` → 取 `wb.Worksheets(wb.Worksheets.Count)` 改名、填抬头与数据。Sheet 名即班级名等约定见 legacy-xls 参考第 4 节。
3. 数据行数超过模板数据区：复制末行格式扩展（`PasteSpecial(-4122)` 即 xlPasteFormats），填完 `app.CutCopyMode = False`。
4. 数据行数不足模板：**删除多余空格式行**（如 `ws.Rows("{4+n}:36").Delete()`）。残留带边框空行既难看，读回校验时 xlrd `nrows` 也会被幽灵行撑大。
5. 删除原模板空页：**按索引倒序删**（`for idx in range(3, 0, -1): wb.Worksheets(idx).Delete()`），在复制页已存在之后执行。**坑：工作簿至少保留 1 张可见表**，删到最后一张报 com_error -2147024891（0x80070005 拒绝访问）。删除前先打印全部表名确认，别假设空页一定叫 Sheet1/2/3。
6. 收尾 `wb.Close(...)`、`app.Quit()`、`pythoncom.CoUninitialize()`；随后检查无残留 EXCEL 进程（`Get-Process -Name EXCEL`）。

## 3. 写入单元格的类型陷阱

- **手机号/证件号等长数字先设文本格式再写**：General 格式下把长数字串直接赋 `.Value` 会被 Excel 转成数值，≥12 位显示为科学计数法。正确写法：
  ```python
  c = ws.Cells(r, 4); c.NumberFormat = "@"; c.Value = "183130279270"
  ```
  源头同样要防：pandas/openpyxl 读源数据用 `dtype=str`；xlrd 读到的 float 电话用 `int(p)` 归一化后再判断位数。
- 11 位正常手机号可写 int；列宽 ≥12 字符不会变 `####`，写前核对模板列宽。
- 异常数据（位数不对、缺失电话、性别异常）不擅自改：**原样保留 + 备注列标注「待核实」**，交付说明中列明，交由用户与源头核对。

## 4. 多来源数据归集校验（填前必做）

- 各来源结构不同（学工系统导出 / 班级信息表 / 他人已填模板），先逐个探明表头与有效行；`max_row` 常被格式撑大到几千，按"姓名列非空"过滤真实数据行。
- 核对**届别/范围过滤**：导出表常混多届学生，按通知对象（如"2026 级新生"）筛掉范围外的班级，交付说明中写明排除项与人数。
- 填前全局校验：同班同名/同学号查重、必填字段缺失清单、性别枚举、电话位数；异常清单先行确认再动笔。
- 人数与通知附件标称数（如预安排 400 人）不符时算清差额来源并在交付时说明，不要静默放行。

## 5. 读回校验（必做）

生成后用 xlrd（`formatting_info=True`）读回成品逐项断言：
1. Sheet 名与顺序；
2. 抬头/表头逐字一致（含 `merged_cells` 合并区）；
3. 每行每字段与源数据全量比对（序号连续、电话逐位核对）；
4. 样式抽检：字体字号、边框、列宽与模板一致；
5. 每张表 `nrows == 表头行数 + 人数`，防幽灵行/缺行。
