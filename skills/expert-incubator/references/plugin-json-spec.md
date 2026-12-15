# 专家格式

配置输出到 `.teleagent-plugin/plugin.json`。

| 字段 | 类型与规则 |
| --- | --- |
| name | 非空 kebab-case，小写字母、数字、单连字符；用户确认；全扫描范围唯一——名字是专家的唯一标识，新建与改名均不得与已有专家或插件重名 |
| description | 英文一句话 |
| skills | 相对 Skill 目录路径数组，必填；每条指向有效 SKILL.md |
| avatar | `avatars/expert.png` 或 `avatars/expert.jpg`；默认资源未提供可留路径，但包只可作为草稿 |
| source | 字符串，固定 `user_created`，表示专家来源 |
| quickPrompts | 恰好 3 个 `{en, zh}`，每个不超过 40 字；第一项为默认引导语，不另写 defaultInitPrompt |
| displayName | `{en, zh}` 展示名称；全局唯一，不得与其他专家的 displayName 重名 |
| version | 版本号，默认 `1.0.0` |
| agents | 路径数组，单角色专家为 `["./agents/{name}.md"]` |
| profession | `{en, zh}` 职业头衔 |
| displayDescription | `{en, zh}` 能力介绍；中文 40–50 个汉字，当前实现不计标点、空白、英文和数字；中文内容须完整展示给用户确认 |
| tags | 双语 `{en, zh}` 列表，恰好 3 个；中文每条恰好 4 个汉字，紧贴能力、体现具体能力、不夸大、易读，须展示给用户 |

所有字段必填，使用精确字段集合：多写或少写任何字段都会报错，不静默迁移已有旧包。

用户可见字符串字段（quickPrompts、tags、displayName、profession、displayDescription、description）的值禁止包含 HTML 标签（如 `<br>`）：平台前端不渲染行内 HTML，标签会原样显示给用户；多条内容用序号或标点分隔，不用标签换行（校验脚本会拦截）。

目录名、plugin.name、角色 MD 文件名、角色 frontmatter.name 必须一致。路径均为包内相对路径；不允许 `..`、绝对路径、软链接/junction 或链接资源。

```text
expert-name/
  .teleagent-plugin/plugin.json
  agents/expert-name.md
  avatars/                         # reserved 时为空目录
  skills/selected-skill/SKILL.md   # 完整复制原技能目录
  README.md                       # 用途、示例、头像与接入状态
```

角色 frontmatter 必须包含 name、description、displayName、profession，展示内容与插件一致。禁止声明 tools。正文包含二级标题：角色描述、核心能力、工作流程、输出规范、注意事项。技能本身的 frontmatter 元数据须严格为 name/name_cn/description/description_cn 四字段（复制后自动规整，剔除其它字段）；技能目录名与 name 一致。格式检查不判断技能脚本安全，不替代平台审核。

头像校验为真实 PNG/JPG、64×64、≤500KB；生成的大图先经 scripts/compress_avatar.py（纯 Pillow，macOS/Linux/Windows 行为一致）压缩到 64×64 再发布。保留默认头像路径不意味着已存在图片。`valid: true` 仅说明已实现的结构检查通过。

> AI生成
