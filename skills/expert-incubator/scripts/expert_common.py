# Shared format, name-check, lock and placeholder helpers for expert incubation.
import contextlib
import json
import os
from pathlib import Path
import re
import yaml
from PIL import Image

MANIFEST = '.teleagent-plugin/plugin.json'
NAME = re.compile(r'^[a-z0-9]+(?:-[a-z0-9]+)*$')
FIELDS = {'name', 'description', 'skills', 'avatar', 'source', 'quickPrompts',
          'displayName', 'version', 'agents', 'profession', 'displayDescription', 'tags'}
# 专家包内挂载技能（skills/ 下的 SKILL.md）的元数据，仅允许这四个字段
SKILL_FIELDS = {'name', 'name_cn', 'description', 'description_cn'}
PLACEHOLDER = re.compile(r'\[TODO\b|\[TBD\b|\{\{[^}]+\}\}|<待填写>|待填写', re.I)
# 用户可见展示字段禁含 HTML 标签：平台前端不渲染行内 HTML，<br> 等标签会原样显示为明文
HTML_TAG = re.compile(r'<\s*/?\s*[a-zA-Z][^>]*>')
# 孵化暂存/中转目录前缀：查重时排除，避免残骸阻塞同名重建，也避免中转目录被当作专家。
# .creator-staging 为发布暂存区（与 expert-creator 一致）；旧 .incubator-* 一并兼容排除。
STAGE_PREFIXES = ('.creator-staging', '.incubator-stage-', '.incubator-incoming-', '.incubator-backup-')


class Invalid(ValueError):
    pass

def require(condition, message):
    if not condition:
        raise Invalid(message)

def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))

def write_json(path, value):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')

def text(value, field):
    require(isinstance(value, str) and bool(value.strip()), f'{field} 必须是非空字符串')
    require(not PLACEHOLDER.search(value), f'{field} 含未完成占位符')
    return value

def no_html(value, field):
    """仅用于用户可见的展示字段；正文、技能体等面向模型的内容不走此检查。"""
    require(not HTML_TAG.search(value),
            f'{field} 含 HTML 标签，前端不渲染行内 HTML 会原样显示；请改为纯文本（分隔用序号或标点，不换行）')

def valid_name(value):
    require(isinstance(value, str) and NAME.fullmatch(value), 'name 必须是 kebab-case')
    require(value.upper() not in {'CON', 'PRN', 'AUX', 'NUL', *(f'COM{i}' for i in range(1, 10)),
                                 *(f'LPT{i}' for i in range(1, 10))}, 'name 是系统保留名称')

def bilingual(value, field):
    require(isinstance(value, dict) and set(value) == {'en', 'zh'}, f'{field} 必须含 en/zh')
    for lang in ('en', 'zh'):
        text(value[lang], field + '.' + lang)

def inside(path, root):
    return path == root or root in path.parents

def no_links(root):
    root = Path(root)
    require(not root.is_symlink() and not (root.lstat().st_file_attributes & 0x400
            if hasattr(root.lstat(), 'st_file_attributes') else False), f'不支持链接或 junction: {root}')
    if root.is_dir():
        for base, dirs, files in os.walk(root, onerror=lambda e: (_ for _ in ()).throw(e)):
            for name in dirs + files:
                p = Path(base) / name
                st = p.lstat()
                require(not p.is_symlink() and not (getattr(st, 'st_file_attributes', 0) & 0x400),
                        f'不支持链接或 junction: {p}')

def scan(cfg, exclude=None):
    """Recursively collect occupied directory/file names AND plugin.json names.

    Each source is independent: a missing/mismatched manifest never frees a
    filesystem name. Only the current operation's explicit staging path is
    excluded; hidden directories are scanned too.
    """
    found = {}
    roots = cfg['plugin_roots'] + cfg['expert_roots']
    if cfg['output_root'].exists():
        roots = roots + [cfg['output_root']]
    def add(name, source, kind):
        found.setdefault(name.casefold(), set()).add(f'{kind}: {source}')
    for root in dict.fromkeys(roots):
        no_links(root)
        for base, dirs, files in os.walk(root, onerror=lambda e: (_ for _ in ()).throw(e)):
            current = Path(base)
            # 排除所有暂存/中转目录（不只当前操作的）：中断残骸不占名、不阻塞同名重建
            if any(current.name.startswith(p) for p in STAGE_PREFIXES):
                dirs[:] = []
                continue
            if exclude and inside(current, exclude):
                dirs[:] = []
                continue
            add(current.name, current, '文件夹名')
            for filename in files:
                p = current / filename
                add(filename, p, '文件名')
                if p.suffix:
                    add(p.stem, p, '文件名（不含扩展名）')
                if filename.casefold() != 'plugin.json':
                    continue
                data = read_json(p)  # A malformed registry must not silently pass.
                require(isinstance(data, dict), f'配置不是对象: {p}')
                require(isinstance(data.get('name'), str) and data['name'].strip(), f'插件缺少 name: {p}')
                add(data['name'], p, 'plugin.json.name')
    return {k: sorted(v) for k, v in sorted(found.items())}

def unique(name, cfg, exclude=None):
    hits = scan(cfg, exclude).get(name.casefold(), [])
    require(not hits, f'name 冲突: {name}; 已存在于 {hits}')

def frontmatter(path):
    content = Path(path).read_text(encoding='utf-8-sig')
    parts = re.split(r'^---\s*$', content, maxsplit=2, flags=re.M)
    require(len(parts) == 3 and not parts[0].strip(), f'缺少 YAML frontmatter: {path}')
    data = yaml.safe_load(parts[1])
    require(isinstance(data, dict), f'frontmatter 必须是对象: {path}')
    text(parts[2], str(path))
    return data, parts[2]

def normalize_skill_frontmatter(path):
    """把技能 SKILL.md 的元数据重写为严格四字段（name/name_cn/description/description_cn），
    剔除其它字段；缺失的中文字段用对应英文值兜底，保证四字段齐全。"""
    data, body = frontmatter(path)
    norm = {
        'name': data.get('name', ''),
        'name_cn': data.get('name_cn') or data.get('name', ''),
        'description': data.get('description', ''),
        'description_cn': data.get('description_cn') or data.get('description', ''),
    }
    new_front = '---\n' + yaml.dump(norm, allow_unicode=True, sort_keys=False).rstrip('\n') + '\n---\n'
    Path(path).write_text(new_front + body.lstrip('\n'), encoding='utf-8')
    return norm


def skill_check(path):
    require(path.is_dir(), f'技能目录不存在: {path}')
    no_links(path)
    meta, body = frontmatter(path / 'SKILL.md')
    require(set(meta) == SKILL_FIELDS, f'技能元数据必须严格为 name/name_cn/description/description_cn，实际含多余或缺失字段: {sorted(meta)}')
    valid_name(meta.get('name'))
    require(meta['name'] == path.name, f'技能目录名与 frontmatter.name 不一致: {path}')
    text(meta.get('description'), 'skill.description')
    text(meta.get('name_cn'), 'skill.name_cn')
    text(meta.get('description_cn'), 'skill.description_cn')
    for f in ('description', 'name_cn', 'description_cn'):
        no_html(meta[f], f'skill.{f}')
    require(not PLACEHOLDER.search(body), f'技能正文含占位符: {path}')

def safe_ref(root, value):
    text(value, '资源路径')
    require('\\' not in value and ':' not in value and not value.startswith('/'), '资源路径须为相对 POSIX 路径')
    require('..' not in value.split('/'), '资源路径禁止目录穿越')
    path = (root / value).resolve()
    require(inside(path, root.resolve()) and path != root.resolve(), '资源引用越界')
    return path

def manifest_check(m):
    require(isinstance(m, dict) and set(m) == FIELDS, f'plugin 字段必须精确符合最新版: {sorted(FIELDS)}')
    valid_name(m['name'])
    require(re.fullmatch(r'\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?', text(m['version'], 'version')), 'version 格式错误')
    desc = text(m['description'], 'description')
    require('\n' not in desc and re.search('[A-Za-z]', desc) and not re.search('[\u4e00-\u9fff]', desc), 'description 应为英文一句话')
    no_html(desc, 'description')
    for key in ('displayName', 'profession', 'displayDescription'):
        bilingual(m[key], key)
        for lang in ('en', 'zh'):
            no_html(m[key][lang], f'{key}.{lang}')
    length = len(re.findall(r'[\u3400-\u4dbf\u4e00-\u9fff]', m['displayDescription']['zh']))
    require(40 <= length <= 50, f'中文能力描述须含 40–50 个汉字（不计标点），实际 {length}')
    for key in ('quickPrompts', 'tags'):
        require(isinstance(m[key], list) and len(m[key]) == 3, f'{key} 必须恰好 3 项')
        for i, item in enumerate(m[key]):
            bilingual(item, key)
            for lang in ('en', 'zh'):
                no_html(item[lang], f'{key}[{i}].{lang}')
    for item in m['quickPrompts']:
        qlen = len(re.findall(r'[\u3400-\u4dbf\u4e00-\u9fff]', item['zh']))
        require(qlen <= 40, f'推荐问法（zh）不得超过 40 字，实际 {qlen}')
    for item in m['tags']:
        tlen = len(re.findall(r'[\u3400-\u4dbf\u4e00-\u9fff]', item['zh']))
        require(tlen == 4, f'标签（zh）必须恰好 4 个汉字，实际 {tlen}')
    require(m['agents'] == [f"./agents/{m['name']}.md"], 'agents 必须为单角色路径数组且与 name 一致')
    require(isinstance(m['skills'], list) and all(isinstance(x, str) for x in m['skills']), 'skills 必须为路径数组')
    require(len(m['skills']) == len(set(x.casefold().removeprefix('./').rstrip('/') for x in m['skills'])), '技能引用重复')
    require(m['avatar'] in ('avatars/expert.png', 'avatars/expert.jpg'), 'avatar 应为 avatars/expert.png 或 expert.jpg')

def image_check(path):
    # 64x64 小图几乎不可能超限，保留上限作为防御性硬检查
    require(path.stat().st_size <= 500 * 1024, '头像须 ≤500KB')
    with Image.open(path) as im:
        require(im.size == (64, 64) and im.format in ('PNG', 'JPEG'), '头像须为 64×64 PNG/JPG')
        require((im.format == 'PNG') == (path.suffix.lower() == '.png'), '头像扩展名与实际格式不一致')
        im.verify()


@contextlib.contextmanager
def lock(cfg):
    out = cfg['output_root']
    out.mkdir(parents=True, exist_ok=True)
    lockfile = out / '.incubator-lock'
    try:
        fd = os.open(lockfile, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        raise Invalid(f'已有生成/修改任务，或异常退出遗留锁: {lockfile}；确认无进程使用后再清理')
    try:
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
        yield
    finally:
        lockfile.unlink()