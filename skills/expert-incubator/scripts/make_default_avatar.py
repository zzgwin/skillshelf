#!/usr/bin/env python3
"""Generate a default expert avatar: one of several background colors chosen at
random, with the expert name's first character drawn in white.

make_default_avatar.py <expert-name> --output avatars/expert.png [--seed N]

Style matches the reference (flat rounded-square, solid background, white
character). Output is exactly 64x64 PNG (or JPG via --format), within the
avatar size limit. Pure Pillow + a system CJK font; no system tools.
"""
import argparse
import random
import sys
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

SIZE = (64, 64)
# 预设背景色（RGB）：从专家能力相关的常用色板中随机选 1 个
BACKGROUNDS = [
    (26, 61, 118),    # 深蓝
    (0, 121, 107),    # 青绿（参考图同款）
    (186, 56, 42),    # 砖红
    (198, 137, 20),   # 琥珀
    (87, 75, 160),    # 紫蓝
    (34, 104, 156),   # 湖蓝
    (90, 112, 87),    # 灰绿
    (155, 81, 140),   # 玫紫
]
FONT_CANDIDATES = [
    # 粗字重优先：64px 小尺寸下笔画更凝实，避免多笔画首字糊化粘连
    'C:/Windows/Fonts/msyhbd.ttc',   # Windows 微软雅黑 Bold
    'C:/Windows/Fonts/msyh.ttc',   # Windows 微软雅黑
    'C:/Windows/Fonts/simhei.ttf',   # Windows 黑体
    '/System/Library/Fonts/PingFang.ttc',  # macOS 苹方
    '/System/Library/Fonts/STHeiti Medium.ttc',   # macOS 中易黑体（Medium 字重）
    '/System/Library/Fonts/Hiragino Sans GB.ttc',  # macOS 冬青黑体
    '/System/Library/Fonts/STHeiti Light.ttc',
    '/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc',  # Linux Noto 粗体
    '/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc',  # Linux Noto
    '/usr/share/fonts/truetype/wqy/wqy-microhei.ttc',
    '/usr/share/fonts/truetype/droid/DroidSansFallbackFull.ttf',
]


def load_font(size):
    for path in FONT_CANDIDATES:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                continue
    raise OSError('未找到可用中文字体，请安装微软雅黑、黑体、苹方或 Noto Sans CJK')


def make_default(name, out, fmt, seed=None):
    out = Path(out)
    if not name:
        print('需要专家名称作为头像内容', file=sys.stderr)
        return 1
    char = name.strip()[0]
    if '.' not in out.name:
        out = out.with_suffix(f'.{fmt}')
    fmt = fmt or out.suffix.lstrip('.').lower()
    if fmt not in ('png', 'jpg'):
        print('格式仅支持 png 或 jpg', file=sys.stderr)
        return 1
    rng = random.Random(seed)
    bg = rng.choice(BACKGROUNDS)

    # 生成高清画布（64 的整数倍，保证圆角与文字抗锯齿更平滑），再缩放到 64x64
    scale = 8
    W = SIZE[0] * scale
    radius = int(W * 0.18)  # 大圆角
    img = Image.new('RGBA', (W, W), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle([0, 0, W - 1, W - 1], radius=radius, fill=bg + (255,))

    # 首字：占画布约 60% 高度，垂直/水平居中，纯白
    font = load_font(int(W * 0.6))
    bbox = draw.textbbox((0, 0), char, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    x = (W - tw) / 2 - bbox[0]
    y = (W - th) / 2 - bbox[1]
    draw.text((x, y), char, font=font, fill=(255, 255, 255, 255))

    final = img.resize(SIZE, Image.LANCZOS)
    if fmt == 'jpg':
        final = final.convert('RGB')
    out.parent.mkdir(parents=True, exist_ok=True)
    final.save(out, format='PNG' if fmt == 'png' else 'JPEG', optimize=True, quality=95)
    print(f'已生成默认头像: {out}（64x64 {fmt.upper()}，背景 {bg}，内容“{char}”）')
    return 0


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('name', help='displayName 中文名（取首个字符作为头像内容）')
    p.add_argument('--output', default='avatars/expert.png', help='输出路径，默认 avatars/expert.png')
    p.add_argument('--format', choices=['png', 'jpg'], help='输出格式；默认按输出扩展名或 png')
    p.add_argument('--seed', type=int, default=None, help='随机种子；不传则每次随机选背景色')
    a = p.parse_args()
    return make_default(a.name, a.output, a.format, a.seed)


if __name__ == '__main__':
    sys.exit(main())