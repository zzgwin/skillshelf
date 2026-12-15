#!/usr/bin/env python3
"""Initialize a single TeleAgent expert template in the publish staging area.

init_expert.py <name> --root <expert-root> [--plugin-root ...] [--expert-root ...]

--root only accepts the platform-fixed hot-load experts root
(~/.config/TeleAgent/users/<account>/experts, or ~/.config/TeleAgent/experts;
TELEAGENT_CONFIG_DIR is honored when set). Custom paths are rejected:
experts outside the hot-load directory are never detected.

The candidate is created under <expert-root>/.creator-staging/<operation>/<name>
(the same staging layout used by expert-creator); it never enters the load
directory. Templates intentionally contain TODOs; fill them before validation.
Registration is done later via the publish_local_expert tool (stagingId is the
operation returned here), not by writing the load directory directly.
"""
import argparse
import os
import sys
import time
from pathlib import Path
from expert_common import *
from agent_template import AGENT_MD_TEMPLATE


def scan_config(root, plugin_roots=None, expert_roots=None):
    plugins = plugin_roots or [p for p in os.environ.get('TELEAGENT_PLUGIN_ROOTS', '').split(os.pathsep) if p]
    require(plugins, '需要 --plugin-root 或 TELEAGENT_PLUGIN_ROOTS，不能省略已有插件查重')
    extra = expert_roots or [p for p in os.environ.get('TELEAGENT_EXPERT_ROOTS', '').split(os.pathsep) if p]
    cfg = {'output_root': Path(root).expanduser().resolve(),
           'plugin_roots': [Path(p).expanduser().resolve() for p in plugins],
           'expert_roots': [Path(p).expanduser().resolve() for p in extra]}
    for p in cfg['plugin_roots'] + cfg['expert_roots']:
        require(p.is_dir(), f'查重目录不存在: {p}')
    return cfg


def init_agent(expert_dir, name):
    """Write the template files (manifest, role md, dirs, README) for one expert."""
    def i18n(label):
        return {'en': f'[TODO: {label} EN]', 'zh': f'[TODO: {label} 中文]'}
    manifest = {
        'name': name, 'version': '1.0.0', 'description': '[TODO: English one-line description]',
        'agents': [f'./agents/{name}.md'], 'skills': [], 'avatar': 'avatars/expert.png',
        'source': 'user_created', 'displayName': i18n('display name'),
        'profession': i18n('profession'), 'displayDescription': i18n('能力介绍 40–50 字'),
        'tags': [i18n(f'Tag {i}') for i in range(1, 4)],
        'quickPrompts': [i18n(f'Prompt {i}') for i in range(1, 4)],
    }
    write_json(expert_dir / MANIFEST, manifest)
    (expert_dir / 'agents').mkdir()
    (expert_dir / 'agents' / f'{name}.md').write_text(
        AGENT_MD_TEMPLATE % {'agent_name': name}, encoding='utf-8')
    (expert_dir / 'skills').mkdir()
    (expert_dir / 'avatars').mkdir()
    (expert_dir / 'avatars/.gitkeep').touch()
    (expert_dir / 'README.md').write_text(
        f'# {name}\n\n[TODO: 专家用途、能力与使用示例]\n\n'
        '## 状态\n创建中：内容与文件整理完成后启用，当前未启用。\n\n'
        '## 头像\n默认头像在生成阶段用 make_default_avatar.py 生成（随机背景色 + 名称首字），或使用用户提供/AI 生成的图片。'
        '规格：PNG/JPG、64×64、≤500KB。\n', encoding='utf-8')


def new_operation_id():
    """Generate a staging operation id in the same format as expert_tool.py init."""
    return f"op-{time.strftime('%Y%m%d-%H%M%S')}-{os.urandom(4).hex()}"


def validate_expert_root(root):
    """--root 只接受平台固定的专家根目录（热加载目录），拒绝一切自定义路径。

    兼容两种 TELEAGENT_CONFIG_DIR 约定：指向配置根（其下 users/<账号>/experts）
    或直接指向账号目录（其下 experts）；未设置时按 ~/.config/TeleAgent 兜底。
    """
    root = Path(root).expanduser().resolve()
    bases = {(Path.home() / '.config' / 'TeleAgent').resolve()}
    configured = os.environ.get('TELEAGENT_CONFIG_DIR', '').strip()
    if configured:
        bases.add(Path(configured).expanduser().resolve())
    fixed = root.name.casefold() == 'experts' and any(
        root.parent == b or root.parent.parent == b / 'users' for b in bases)
    hint = Path.home() / '.config' / 'TeleAgent' / 'users' / '<用户ID>' / 'experts'
    require(fixed,
            f'生成到其他目录将无法被检测到，专家仍生成在热加载的目录内；'
            f'--root 只接受平台固定的专家根目录（如 {hint}），不接受自定义路径: {root}')


def init_expert(name, root, plugin_roots=None, expert_roots=None):
    """Create the template in the publish staging area; do NOT place it in the load root.

    The candidate lives at <root>/.creator-staging/<operation>/<name> and is only
    installed by the publish_local_expert tool (AIS) after validation and review.
    """
    valid_name(name)
    root = Path(root).expanduser().resolve()
    validate_expert_root(root)
    require(root.is_dir(), f'专家根目录不存在: {root}')
    staging_root = root / '.creator-staging'
    operation = new_operation_id()
    target = staging_root / operation / name
    require(not target.exists() and not target.is_symlink(),
            f'暂存区已存在同名专家: {target}')
    cfg = scan_config(root, plugin_roots, expert_roots)
    cfg['staging_root'] = staging_root
    with lock(cfg):
        # 查重范围：专家根（已发布专家）+ 其他配置目录；.creator-staging 统一被 scan 排除
        unique(name, cfg)
        init_agent(target, name)
        unique(name, cfg)
    return target, operation


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('name')
    p.add_argument('--root', help='平台固定的专家根目录（热加载目录，不接受自定义路径；发布暂存区 .creator-staging 位于其下，与 expert-creator 一致）')
    p.add_argument('--plugin-root', action='append', help='所有已有插件根目录，可重复')
    p.add_argument('--expert-root', action='append', help='其他已有专家目录，可重复')
    a = p.parse_args()
    try:
        root = (a.root or os.environ.get('EXPERT_CREATOR_ROOT', '')).strip()
        require(root, '请通过 --root 或 EXPERT_CREATOR_ROOT 指定专家根目录')
        target, operation = init_expert(a.name, Path(root), a.plugin_root, a.expert_root)
        print(f'模板已初始化（仅暂存区，未进入热加载目录）: {target}')
        print(f'stagingId/operation: {operation}')
        print('下一步：填充内容 → 复制指定技能 → 生成头像 → 完整校验（--require-avatar）'
              '→ 安全检查（teleai_claw_scan）→ fingerprint → publish_local_expert 发布（最后一步）。')
        print('模板含 TODO，不是已完成或已启用的专家。')
        return 0
    except (OSError, ValueError, TypeError) as e:
        print(f'初始化失败: {e}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())