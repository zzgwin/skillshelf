# Agent MD 规范

单角色模板文件放在 `agents/{name}.md`，名称与插件、目录一致。

```yaml
---
name: my-expert
description: An English description matching plugin.json.
displayName:
  en: English display name
  zh: 中文展示名
profession:
  en: English profession
  zh: 中文职业头衔
---
```

description、displayName、profession 与 plugin.json 同步。工具权限由平台决定，禁止 tools 字段。

正文结构：

```markdown
# 职业 - 展示名称

## 角色描述
说明服务对象、职责与目标。

## 核心能力
描述真实能力及适用范围，与挂载的技能一致。

## 工作流程
明确输入、步骤、必要的澄清及验证方式。

## 输出规范
约定交付结构、格式及质量要求。

## 注意事项
说明业务边界、数据限制和不能做的事。
```

每一节填入实际内容，不保留 TODO。不输出专家团成员、TeamCreate 或 SendMessage 团队编排约定。
