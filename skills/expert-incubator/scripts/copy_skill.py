#!/usr/bin/env python3
"""Copy a user-supplied or selected builtin Skill without rewriting it."""
import argparse
import os
import shutil
import sys
import tempfile
from expert_common import *


def copy_skill(expert_dir, source, builtin_root=None):
    expert_dir = Path(expert_dir).expanduser().resolve()
    source = Path(source).expanduser()
    require(source.is_dir(), f'技能目录不存在: {source}')
    no_links(source)
    source = source.resolve()
    if builtin_root is not None:
        builtin_root = Path(builtin_root).expanduser().resolve()
        require(builtin_root.is_dir(), '内置技能根目录不存在')
        no_links(builtin_root)
        require(inside(source, builtin_root) and source != builtin_root, '必须从实际内置技能目录复制')
    # 源技能只做宽松检查（不强制四字段，避免开源技能缺中文字段被误拒）；复制后再规整校验
    src_meta, _ = frontmatter(source / 'SKILL.md')
    require(src_meta.get('name') == source.name, f'技能目录名与 frontmatter.name 不一致: {source}')
    require(src_meta.get('description'), f'源技能缺少 description: {source}')
    require(not inside(expert_dir, source) and not inside(source, expert_dir), '技能来源与目标专家不能相互嵌套')
    with lock({'output_root': expert_dir.parent}):
        no_links(expert_dir)
        m = read_json(expert_dir / MANIFEST)
        require(m.get('name') == expert_dir.name, '专家目录名与 plugin.name 不一致')
        require(isinstance(m.get('skills'), list), 'plugin.skills 必须为数组')
        dest = expert_dir / 'skills' / source.name
        refs = {str(r).casefold().removeprefix('./').rstrip('/') for r in m['skills']}
        require(f'skills/{source.name}'.casefold() not in refs and not dest.exists(), '技能已存在，不覆盖已有内容')
        dest.parent.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='.skill-copy-tmp-', dir=expert_dir.parent) as tmp:
            staged = Path(tmp) / source.name
            shutil.copytree(source, staged)
            normalize_skill_frontmatter(staged / 'SKILL.md')
            skill_check(staged)
            staged.rename(dest)
            try:
                m['skills'].append(f'./skills/{source.name}')
                temporary_manifest = Path(tmp) / 'plugin.json'
                write_json(temporary_manifest, m)
                os.replace(temporary_manifest, expert_dir / MANIFEST)
            except BaseException:
                # Only undo the new directory from this operation.
                shutil.rmtree(dest)
                raise
    return dest


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('expert_dir')
    choice = p.add_mutually_exclusive_group(required=True)
    choice.add_argument('--source', help='用户提供的完整技能目录')
    choice.add_argument('--builtin', help='用户选定的内置技能目录名')
    p.add_argument('--builtin-root', help='平台内置技能根目录')
    a = p.parse_args()
    try:
        if a.builtin:
            valid_name(a.builtin)
            root = a.builtin_root or os.environ.get('TELEAGENT_BUILTIN_SKILLS_DIR')
            require(root, '请提供内置技能根目录')
            result = copy_skill(a.expert_dir, Path(root) / a.builtin, root)
        else:
            result = copy_skill(a.expert_dir, a.source)
        print(f'技能已完整复制: {result}\n请继续填充并校验专家。')
        return 0
    except (OSError, ValueError, TypeError, yaml.YAMLError) as e:
        print(f'复制失败: {e}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
