# 头像规范

单角色通常使用 `avatars/expert.png`，也支持 `avatars/expert.jpg`，与 plugin.avatar 一致。**最终交付规格：PNG/JPG、64×64、≤500KB。**

## 三条来源

1. **用户提供图片**：已是 64×64 PNG/JPG 且 ≤500KB 的直接复制为 `avatars/expert.png`（JPG 则为 `expert.jpg`），无需压缩；其他任意尺寸/格式的复制前走 compress_avatar.py 压缩到 64×64（用户文件先备份到专家目录外再处理）。
2. **用户选择 AI 生成**：先告知会耗费大量积分并取得授权，**必须按 [avatar-prompt-template.md](avatar-prompt-template.md) 从专家资料提取特征、按风格锚定词与七段式结构组装提示词**（禁止临场写一两句话的通用提示词），调用生成工具得到方形大图（2048×2048），再压缩到 64×64。不默认收费生成。
3. **默认头像**：用户未提供图片且未授权 AI 生成时，用 make_default_avatar.py 生成——从几种预设背景色中随机选 1 个，绘制 **displayName 中文名** 的首字（白色，圆角方形扁平风），输出到 `avatars/expert.png`：

   ```powershell
   python -X utf8 scripts/make_default_avatar.py '<displayName 中文名>' --output '<专家目录>/avatars/expert.png'
   ```

   传入 displayName 的中文名（如"财报解读专家"），首字取"财"；不要传内部标识 name（如 earnings-analyst）。不传 `--seed` 时每次随机选背景色；同一专家如需稳定，可传固定 `--seed`。

## 生成与压缩流程

1. 用户图片 / AI 大图：先正常得到图，再统一压缩为 64×64（用户提供的图已是 64×64 PNG/JPG 且 ≤500KB 时跳过压缩，直接复制到位；compress_avatar.py 检测到合规输入时同样自动原样复制、不做加工，防止误调用给用户头像添加平台水印）：

   ```powershell
   python -X utf8 scripts/compress_avatar.py '<大图>' --output '<专家目录>/avatars/expert.png'
   ```

2. 默认头像：直接由 make_default_avatar.py 生成 64×64，无需再压缩（内置粗字重优先的字体清单，降低小尺寸笔画糊化）。
3. 头像是内容流水线的最后一步，在**暂存区**的专家目录上生成（发布前完成）；随后随专家一起做检查与完整校验（64×64、格式、扩展名与 ≤500KB 均为硬检查），通过后才发布：

   ```powershell
   python -X utf8 scripts/validate_expert.py '<专家目录>' --require-avatar
   ```

## 头像就位后的检查（硬性环节）

用户提供的 64×64 合规头像（PNG/JPG 且 ≤500KB、原样复制未经加工）免视觉检查，直接进入校验；其余头像（用户大图压缩产物、AI 生成图、默认头像）就位后，都必须用视觉理解工具做一次检查，全部通过才可进入校验：

| 检查项 | 判定 |
| --- | --- |
| 水印 | AI 生成图右下角的不清晰色块/水印是生图服务自动添加的标识，属正常现象：不视为缺陷、不拦截，保留原样不做处理；除此区域外不得有半透明文字、logo 印记、角标等水印 |
| 多余字符/图形 | 除目标首字（或用户图片主体）外不得有其他字符、字母、图形；注意低分辨率笔画粘连形成的字母状误读（如“导”的“寸”部形似"A"）；AI 生成图右下角的生图标识区域不算多余图形 |
| 首字可辨 | 笔画清晰、居中、无糊化到不可辨认 |
| 背景纯净 | 纯色均匀，无异常色带、色块、渐变杂质；AI 生成图右下角的生图水印区域不参与判定 |

不通过的处置：**重新生成后再次检查**（调用原生成流程重来一遍即可），不更换其他来源或方案；AI 生成图右下角色块/水印不算不通过，不据此重新生成；连续多次仍不通过时如实告知用户并按"头像实在无法生成"的规则处理。

## 默认头像细节

- 背景色：脚本内置 8 种色板，随机取 1 个（深蓝/青绿/砖红/琥珀/紫蓝/湖蓝/灰绿/玫紫）。
- 内容：取 **displayName 中文名** 的第一个字符，白色居中。
- 样式：扁平、大圆角方形、无渐变阴影，参照参考图。

## 三平台一致性

压缩与默认头像生成均仅依赖 Pillow（`requirements.txt` 已声明，macOS / Linux / Windows 均可 `pip install`），不调用任何系统工具（不用 macOS 的 sips、不用 ImageMagick、不用 Windows System.Drawing）。三平台行为一致：默认头像用系统 CJK 字体（Windows 微软雅黑/黑体、macOS 苹方、Linux Noto/文泉驿）绘制首字，LANCZOS 缩放至 64×64，PNG 保留透明通道，JPG 转 RGB。

初始化时的 .gitkeep 不是头像。内容校验（`validate_expert.py` 默认）不阻断缺失头像，仅产生"头像待接入"警告——但按流程头像须在发布前生成，发布前必须通过 `--require-avatar` 完整校验（把缺头像判为硬错误）；发布同样要求头像就绪，仅用户同意草稿交付时用 `--allow-reserved-avatar` 兜底。

> AI生成
