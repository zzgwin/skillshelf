#!/usr/bin/env python3
"""TeleAgent expert validation: fields, references and avatar."""
import argparse
import sys
from expert_common import *

class ValidationResult:
    def __init__(self):
        self.errors = []
        self.warnings = []

    def error(self, msg):
        self.errors.append(msg)

    def warn(self, msg):
        self.warnings.append(msg)

    @property
    def is_valid(self):
        return len(self.errors) == 0

    def summary(self):
        lines = []
        if self.errors:
            lines.append(f"❌ {len(self.errors)} error(s):")
            for e in self.errors:
                lines.append(f"   • {e}")
        if self.warnings:
            lines.append(f"⚠️  {len(self.warnings)} warning(s):")
            for w in self.warnings:
                lines.append(f"   • {w}")
        if self.is_valid:
            lines.append("✅ 本地格式校验通过；不代表安全审查已通过。")
        return '\n'.join(lines)

def validate_report(root, expected_name=None):
    root = Path(root).resolve()
    errors, warnings = [], []
    avatar_pending = False
    try:
        no_links(root)
        m = read_json(root / MANIFEST)
        manifest_check(m)
        require(m['name'] == (expected_name or root.name), '目录名与 plugin.name 不一致')
        a, body = frontmatter(safe_ref(root, m['agents'][0]))
        require(a.get('name') == m['name'], '角色 frontmatter.name 与插件不一致')
        require('tools' not in a, '角色 frontmatter 禁止声明 tools')
        for key in ('description', 'displayName', 'profession'):
            require(a.get(key) == m[key], f'角色 {key} 与插件不一致')
        require(not PLACEHOLDER.search(body), '角色正文存在占位符')
        for section in ('角色描述', '核心能力', '工作流程', '输出规范', '注意事项'):
            require(re.search(r'^## ' + section + r'\s*$', body, re.M), f'角色正文缺少 {section}')
        for ref in m['skills']:
            p = safe_ref(root, ref)
            require(p.parent == root / 'skills', 'Skill 必须是 skills/ 下的独立目录')
            skill_check(p)
        count = len(m['skills'])
        if not 2 <= count <= 5:
            warnings.append(f'当前 {count} 个技能，建议 2–5 个；数量不阻断生成')
        avatar = safe_ref(root, m['avatar'])
        if avatar.exists():
            image_check(avatar)
        else:
            avatar_pending = True
            warnings.append('头像待接入：avatars/expert.png 尚不存在；内容校验不阻断，交付时须标注“头像待接入”，最终交付校验（--require-avatar）会将其判为错误')
    except (Invalid, OSError, ValueError, TypeError, KeyError, yaml.YAMLError) as e:
        errors.append(str(e))
    return {'valid': not errors, 'errors': errors, 'warnings': warnings,
            'avatar_pending': avatar_pending}

def validate_expert(expert_path, require_avatar=False):
    report = validate_report(expert_path)
    result = ValidationResult()
    result.errors.extend(report['errors'])
    result.warnings.extend(report['warnings'])
    # 内容校验默认不要求头像（头像在最后一步生成）；
    # 最终交付校验（require_avatar=True）才把缺头像判为硬错误。
    if report['avatar_pending'] and require_avatar:
        result.error('头像文件缺失；最终交付校验要求头像已就绪（64×64 PNG/JPG，≤500KB）')
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('expert_dir')
    p.add_argument('--require-avatar', action='store_true',
                   help='最终交付校验：头像必须已就绪（64×64 PNG/JPG）；默认内容校验缺头像仅警告')
    a = p.parse_args()
    result = validate_expert(a.expert_dir, a.require_avatar)
    print(result.summary())
    return 0 if result.is_valid else 1


if __name__ == '__main__':
    sys.exit(main())
