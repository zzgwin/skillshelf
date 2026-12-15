---
name: docx-deep-clean
description: docx 文档深度清理与校验工具。功能包括：(1) 去除 docx 文件中的 AIGC 水印标识（隐藏段落、自定义属性、WPS 元数据痕迹），使文档通过 AI 生成检测审查；(2) 校验文档前后主体名称是否一致（甲方/乙方/公司名/项目名等不一致表述检测）；(3) 检查全文字体是否统一（西文字体、中文字体、主题字体混用检测）。当用户提到"去除AIGC标识""去掉AI水印""文档被检测出AI生成""软著文档审查""主体名称不一致""字体不统一""文档校验"等需求时触发。适用于软著申报、合同审查、正式文档提交前清理等场景。
name_cn: 文档深度清理
description_cn: 去除docx中的AIGC标识水印，校验主体名称一致性与字体统一性，适用于奖项及软著和专利申报等正式文档提交前处理。
create_source: super-agent-skill-creator
AIGC:
  ContentProducer: 001191110102MAD55U9H0F10002
  ContentPropagator: 001191110102MAD55U9H0F10002
  Label: '1'
  ProduceID: f519477e-de7b-4bac-8ee5-ba06a6e5edc7
  PropagateID: f519477e-de7b-4bac-8ee5-ba06a6e5edc7
  ReservedCode1: 48cb9237-8b56-480f-8564-ced31e1de033
  ReservedCode2: 48cb9237-8b56-480f-8564-ced31e1de033
---
# 文档深度清理

## 概述

对 docx 文件执行三类操作：AIGC 标识清除、主体名称一致性校验、字体统一性校验。通过 Python 脚本直接操作 docx 内部 XML 结构，无需安装额外依赖。

## 功能一：去除 AIGC 标识

### 清除范围（5 层深度）

| 层级 | 位置 | 内容 |
|---|---|---|
| 1 | document.xml | AIGC 隐藏段落（vanish 隐藏属性 + BFBFBF 灰色 + sz16 小字，右对齐） |
| 2 | custom.xml | `AIGC` 自定义属性节点（含 ContentProducer/ProduceID/PropagateID 等元数据） |
| 3 | custom.xml + core.xml + app.xml | WPS 特有属性（KSOProductBuildVer/ICV/KSOTemplateDocerSaveRecord）+ WPS 修改者标识 + WPS Application 标识 |
| 4 | 所有 XML | wps.cn 命名空间引用（xmlns:wpsCustomData） |
| 5 | customXml 目录 | WPS 自定义数据目录及 Content_Types 引用 |

### 执行方式

```powershell
python scripts/remove_aigc.py "<docx路径>" --backup
```

- `--backup`：保留原文件备份（`_备份.docx` 后缀）
- `--output <路径>`：输出到指定路径（默认原地替换）
- 脚本执行后自动验证，输出清除报告（含原始 AIGC 标识内容 + 清除步骤 + 最终验证结果）

### 批量处理

对多个文件依次调用脚本，在单个 PowerShell 命令中循环执行即可。

## 功能二：主体名称一致性校验

### 检查策略

1. 自动提取全文疑似主体名称（含"公司/集团/局/中心/平台/系统/项目/手册"等关键词）
2. 对相似名称计算相似度，标记可能的不一致表述（如简称与全称混用、拼写差异）
3. 支持 `--subject` 参数指定参考主体名称，精确比对其在全文档中的变体

### 执行方式

```powershell
python scripts/check_doc.py "<docx路径>" --subject "参考主体名称"
```

输出 JSON 格式报告，包含 `found_names`（发现的所有名称及出现次数）和 `issues`（不一致项列表）。

## 功能三：字体统一性校验

### 检查策略

1. 扫描 document.xml 中所有 `<w:rFonts>` 直接字体定义（ascii/hAnsi/eastAsia/cs）
2. 扫描 styles.xml 中样式级字体定义
3. 扫描 theme/theme1.xml 中主题字体定义（majorFont/minorFont）
4. 标记：西文字体不统一、中文字体不统一、主题字体与直接字体混用

### 执行方式

与功能二共用脚本，同一命令输出的 `font_check` 字段即为字体校验结果。

## 工作流程

用户请求处理 docx 文件时，按以下步骤执行：

1. **判断需求**：用户需要"去除AIGC标识"还是"校验文档"还是两者都要
2. **去除AIGC**：运行 `remove_aigc.py`，查看报告确认通过
3. **文档校验**：运行 `check_doc.py`，查看主体名称和字体校验结果
4. **汇报结果**：向用户展示清除报告 + 校验报告，对校验发现的问题给出修复建议
5. **按需修复**：如用户确认需要修改字体或统一名称，使用 python-docx 或直接 XML 操作修复

## 脚本路径

- `scripts/remove_aigc.py`：AIGC 标识深度清除（纯标准库，无外部依赖）
- `scripts/check_doc.py`：文档校验（主体名称 + 字体一致性，纯标准库，无外部依赖）

## 注意事项

- 脚本仅使用 Python 标准库（re/os/sys/json/zipfile/tempfile/shutil），无需 pip install
- 脚本通过 ZIP 解压 + XML 正则操作处理 docx，不依赖 python-docx
- 处理前建议使用 `--backup` 保留原始文件
- AIGC 水印由 TeleAgent 系统在文件创建时自动注入，属于正常系统行为，本技能用于在提交审查前去除这些标识