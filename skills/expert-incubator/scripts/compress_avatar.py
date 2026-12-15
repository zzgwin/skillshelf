#!/usr/bin/env python3
"""Resize any generated image into the 64x64 expert avatar before placement.

compress_avatar.py <input-image> [--output avatars/expert.png] [--format png|jpg]

Cross-platform (macOS / Linux / Windows): pure Pillow, no system tools
(sips / ImageMagick / System.Drawing are NOT used). Run this after AI
generation or receiving a user image of any size; validation requires
exactly 64x64 PNG/JPG.

Safety: an input that is already a compliant avatar (64x64 PNG/JPG,
<=500KB) is copied as-is without reprocessing, so a ready user avatar
never gets the platform watermark applied by accident.
"""
import argparse
import shutil
import sys
from pathlib import Path
from PIL import Image

SIZE = (64, 64)


def compress(src, out, fmt):
    src, out = Path(src), Path(out)
    if not src.is_file():
        print(f'输入图片不存在: {src}', file=sys.stderr)
        return 1
    if '.' not in out.name:
        out = out.with_suffix(f'.{fmt}')
    fmt = fmt or out.suffix.lstrip('.').lower()
    if fmt not in ('png', 'jpg'):
        print('格式仅支持 png 或 jpg', file=sys.stderr)
        return 1
    out.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(src) as im:
        # 防御：输入已是合规头像（64×64 PNG/JPG 且 ≤500KB）时跳过加工、原样复制，
        # 避免误调用给用户提供的头像添加平台水印。
        if im.size == SIZE and im.format in ('PNG', 'JPEG') and src.stat().st_size <= 500 * 1024:
            src_fmt = 'jpg' if im.format == 'JPEG' else 'png'
            if src_fmt != fmt:
                out = out.with_suffix(f'.{src_fmt}')
            if src.resolve() != out.resolve():
                shutil.copyfile(src, out)
            size_kb = out.stat().st_size / 1024
            note = '' if src_fmt == fmt else '（输出扩展名已按源格式调整，请同步 plugin.json 的 avatar 引用）'
            print(f'输入已是 64x64 合规头像，跳过压缩、原样复制: {out}（64x64 {src_fmt.upper()}，{size_kb:.1f}KB）{note}')
            return 0
        im = im.convert('RGBA') if fmt == 'png' else im.convert('RGB')
        # LANCZOS 高质量缩放：从任意生成尺寸（如 2048x2048）压到 64x64
        resized = im.resize(SIZE, Image.LANCZOS)
        resized.save(out, format='PNG' if fmt == 'png' else 'JPEG',
                     optimize=True, quality=95)
    size_kb = out.stat().st_size / 1024
    print(f'已压缩: {out}（64x64 {fmt.upper()}，{size_kb:.1f}KB）')
    return 0


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('input', help='生成或用户提供的大图（任意尺寸/格式）')
    p.add_argument('--output', default='avatars/expert.png', help='输出路径，默认 avatars/expert.png')
    p.add_argument('--format', choices=['png', 'jpg'], help='输出格式；默认按输出扩展名或 png')
    a = p.parse_args()
    return compress(a.input, a.output, a.format)


if __name__ == '__main__':
    sys.exit(main())