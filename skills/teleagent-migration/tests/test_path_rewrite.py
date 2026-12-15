# -*- coding: utf-8 -*-
"""
test_path_rewrite.py —— 路径改写五件套回归（2026-10-19 第二轮实机缺陷：38+8+2 残留根因）

覆盖（对应 SKILL.md「路径改写五件套」）：
  A 映射与隔离：build_auto_rewrite_map 双映射 / dataRoot 锚设备根本体 / home 禁入 db_map / ValueError
  B 文本转义盲区（治 38+8+2 的核心 Bug）：jsonc 文本层单反斜杠键永不命中 → 多形态命中；
    跨平台分隔符归一（值层 + 文本层）；${PATH} 等后缀不误伤
  C 脏形状治理：根级 skills 形态约定重指 / 专家包 .tmp-new 归一 / 大小写混合命中
  D DB 隔离（A 级）：part.data 账号根照改、home 不改、dataRoot 映设备根本体
  E 端到端：双假环境注入真实脏形状（根级 skills 形态、.tmp-new、转义 jsonc）
    → 导出 → 导入 → 预检 → 生效 → 目标落点断言 + import-report.json.pathAudit
    （missing 如实报：未随迁 MCP 路径；ghost 死条目对齐剔除进 removed；不阻塞导入成功）
  F URL/路径列表/宏防误报（第三轮实机反馈 3 条 missing 误报；第四轮留痕）：
    URL 方案头零命中（lookbehind）/ :// 与 ${…} 宏拦下进 skipped 留痕 /
    PATH 按 ; 与 : 分段提取 / 真路径不回归
  G metadata 落位对齐（第四轮）：未随包死条目对齐剔除进 removed（不再指向空目录）；
    目标机现场已有则保留核验（不误杀）；导出侧提前警告；missing 按 category 分组输出
  H jsonc 值层提取（第五轮遗留修复）：带空格路径整值提取（Program Files/John Doe 不截断）；
    URL 值整值留痕、posix 按 : 分段、畸形降级回正则
运行：python test_path_rewrite.py
"""
import sys
import os
import json
import sqlite3
import tempfile
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent / 'scripts'
sys.path.insert(0, str(SCRIPTS))
import fake_env  # noqa: E402

PASS, FAIL = [], []


def check(name, cond, detail=""):
    (PASS if cond else FAIL).append(name)
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f"  <- {detail}" if not cond else ""))


def run_cli(py_file, args, env_extra, timeout=300):
    env = dict(os.environ)
    env['PYTHONUTF8'] = '1'
    env.update(env_extra)
    r = subprocess.run([sys.executable, str(SCRIPTS / py_file)] + args,
                       capture_output=True, text=True, encoding='utf-8',
                       errors='replace', env=env, timeout=timeout)
    try:
        out = json.loads(r.stdout)
    except Exception:
        out = {}
    return r, out


# ---------------------------------------------------------------------------
# 真实 XDG 形态锚点（单元部分与 E2E 的假环境路径形态不同，故单元单独构造）
# ---------------------------------------------------------------------------
SYN = {
    'source': {
        'accountDataRoot': r'C:\Users\old\.local\share\TeleAgent\users\v1_t',
        'accountConfigRoot': r'C:\Users\old\.config\TeleAgent\users\v1_t',
        'dataRoot': r'C:\Users\old\.local\share\TeleAgent',
        'sourceHome': r'C:\Users\old',
    }
}
TGT_DATA = r'C:\Users\new\.local\share\TeleAgent\users\v1_t'
TGT_CFG = r'C:\Users\new\.config\TeleAgent\users\v1_t'
TGT_DEV = r'C:\Users\new\.local\share\TeleAgent'
TGT_HOME = r'C:\Users\new'


def unit_maps():
    import path_transformer as pt
    from common import normalize_path
    print("== A. 双映射与隔离")
    cfg_map, db_map = pt.build_auto_rewrite_map(
        SYN, Path(TGT_DATA), Path(TGT_CFG),
        device_data_root=Path(TGT_DEV), target_home=TGT_HOME)
    home_keys = (r'C:\Users\old', r'c:\users\old', 'C:/Users/old', 'c:/users/old')
    check("A1 config_map 登记家目录四形态", all(k in cfg_map for k in home_keys))
    check("A2 db_map 不含家目录键（历史隔离）",
          all(k not in db_map for k in home_keys))
    dr_old = normalize_path(SYN['source']['dataRoot'])
    check("A3 dataRoot 映射设备数据根本体（非 users 层）",
          db_map.get(dr_old) == normalize_path(TGT_DEV),
          db_map.get(dr_old))
    check("A4 config_map 含转义形态（jsonc 文本层用）",
          r'C:\Users\old\.local\share\TeleAgent'.replace('\\', '\\\\') in cfg_map)
    try:
        pt.build_auto_rewrite_map(SYN, Path(TGT_DATA), Path(TGT_CFG))
        check("A5 缺 device_data_root 必须报错", False)
    except ValueError:
        check("A5 缺 device_data_root 必须报错", True)


def unit_text_escape():
    import path_transformer as pt
    print("== B. 文本转义盲区（旧缺陷现场复现 + 修复验证）")
    # B1 旧缺陷现场复现：单反斜杠键在转义文本层永不命中（用单形态 map 证明）
    naive = {r'C:\Users\old\.local\share\TeleAgent': r'C:\Users\new\.local\share\TeleAgent'}
    jt = ('{\n  "mcp": {"cloud189-mcp": {\n'
          '      "command": ["node", "C:\\\\Users\\\\old\\\\.local\\\\share\\\\TeleAgent'
          '\\\\runtimes\\\\node\\\\node_modules\\\\@codesentryai\\\\cloud189-mcp\\\\src\\\\mcp-server.js"],\n'
          '      "environment": {"PATH": "C:\\\\Users\\\\old\\\\.local\\\\share\\\\TeleAgent\\\\runtimes\\\\node;${PATH}"}\n'
          '  }}\n}'
          '// 注释：保留')
    out_naive, hits_naive = pt.rewrite_jsonc_text(jt, naive, 'win32', 'win32')
    check("B1 复现旧缺陷：单形态 map 在转义文本层零命中", hits_naive == 0)
    # B2 修复：_pair_forms 全形态 map 命中
    full_map = {}
    for o, n in pt._pair_forms(r'C:\Users\old\.local\share\TeleAgent',
                               r'C:\Users\new\.local\share\TeleAgent'):
        full_map[o] = n
    out_fixed, hits_fixed = pt.rewrite_jsonc_text(jt, full_map, 'win32', 'win32')
    exp_esc = r'C:\Users\new\.local\share\TeleAgent'.replace('\\', '\\\\')
    check("B2 多形态命中：MCP command 与 PATH 均已换新",
          hits_fixed >= 2 and (r'C:\Users\old' in out_fixed) is False
          and (exp_esc + r'\\runtimes\\node\\node_modules') in out_fixed,
          out_fixed[:200])
    check("B3 ${PATH} 后缀不被误伤", ';${PATH}"' in out_fixed)
    check("B4 注释保留", '// 注释：保留' in out_fixed)
    # B5 跨平台：win→darwin 分隔符归一（含头部，杜绝混合斜杠）
    out_cross, _ = pt.rewrite_jsonc_text(jt, full_map, 'win32', 'darwin')
    check("B5 跨平台归一（posix 目标）",
          '/Users/new/.local/share/TeleAgent/runtimes/node/node_modules' in out_cross
          and '\\Users' not in out_cross and ';${PATH}"' in out_cross,
          out_cross[:200])
    # B6 值层跨平台（posix 匹配锚点 + win 值层归一，杜绝 /new/...\\x 混合）
    v, hit = pt._rewrite_value_forms(
        'C:/Users/old/.local/share/TeleAgent/runtimes/node/x.js',
        full_map, 'win32')
    check("B6 值层跨平台归一（win 目标）",
          hit and v == r'C:\Users\new\.local\share\TeleAgent\runtimes\node\x.js', v)


def unit_shapes():
    import path_transformer as pt
    from common import normalize_path
    print("== C. 脏形状治理")
    canon = Path(TGT_CFG) / 'experts' / 'e1'
    # C1 .tmp-new 双名段（真实 8 处残留形状）
    rep = pt._repoint_expert_segment(
        r'C:\Users\old\.config\TeleAgent\users\v1_t\experts\e1.tmp-new\e1\skills\sector-overview\SKILL.md',
        'e1', canon, 'win32')
    check("C1 .tmp-new 双名段归一到 canonical 专家根",
          rep is not None
          and normalize_path(rep).lower().endswith('/experts/e1/skills/sector-overview/skill.md')
          and '.tmp-new' not in rep, rep)
    # C2 纯 E 段（已干净形状也归一）
    rep2 = pt._repoint_expert_segment(
        r'C:\Users\old\.config\TeleAgent\users\v1_t\experts\e1\agents\a.md',
        'e1', canon, 'win32')
    check("C2 普通专家段保留子树",
          rep2 is not None and rep2.replace('\\', '/').endswith('/experts/e1/agents/a.md'))
    # C3 无 experts 段定位不到（交回锚点重写）
    check("C3 非 experts 形状返回 None",
          pt._repoint_expert_segment(r'C:\Users\old\other\path\x', 'e1', canon, 'win32') is None)
    # C4 大小写混合值锚点命中（Windows）
    cfg_map, _ = pt.build_auto_rewrite_map(
        SYN, Path(TGT_DATA), Path(TGT_CFG),
        device_data_root=Path(TGT_DEV), target_home=TGT_HOME)
    v, hit = pt._rewrite_value_forms(
        r'c:\USERS\old\.local\share\TELEAGENT\runtimes\y.js', cfg_map, 'win32')
    check("C4 大小写混合值命中（Windows）",
          hit and v.lower() == r'c:\users\new\.local\share\teleagent\runtimes\y.js', v)


def unit_db_isolation():
    import path_transformer as pt
    print("== D. DB 通道隔离（A 级：历史记录不改）")
    cfg_map, db_map = pt.build_auto_rewrite_map(
        SYN, Path(TGT_DATA), Path(TGT_CFG),
        device_data_root=Path(TGT_DEV), target_home=TGT_HOME)
    tmp = Path(tempfile.mkdtemp(prefix='tpr-db-'))
    try:
        db = tmp / 't.db'
        conn = sqlite3.connect(db)
        conn.executescript("""
        CREATE TABLE part (id TEXT, session_id TEXT, message_id TEXT, type TEXT, data TEXT);
        """)
        rows = {
            'p-dr': '设备缓存：' + r'C:\Users\old\.local\share\TeleAgent\runtimes\node\cache.bin',
            'p-home': '历史提到过：' + r'C:\Users\old\私有笔记\说明.txt',
            'p-cfg': '配置引用：' + r'C:\Users\old\.config\TeleAgent\users\v1_t\experts\x',
        }
        for k, v in rows.items():
            conn.execute("INSERT INTO part VALUES (?,?,?,?,?)",
                         (k, 's', 'm', 'text', v))
        conn.commit()
        conn.close()
        cnt = pt.apply_db_rewrites(db, db_map, {})
        conn = sqlite3.connect(db)
        got = dict(conn.execute("SELECT id, data FROM part").fetchall())
        conn.close()
        check("D1 dataRoot 文本 → 设备数据根本体（不是 users 层）",
              r'C:\Users\new\.local\share\TeleAgent\runtimes\node\cache.bin' in got['p-dr']
              and 'old' not in got['p-dr'], got['p-dr'])
        check("D2 home 路径历史不改（A 级隔离）",
              got['p-home'] == rows['p-home'], got['p-home'])
        check("D3 账号配置根照常改写",
              r'C:\Users\new\.config\TeleAgent\users\v1_t\experts\x' in got['p-cfg'])
        check("D4 DB 改写计数 > 0", isinstance(cnt, int) and cnt >= 2, cnt)
    finally:
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)


def unit_url_path_audit():
    import path_transformer as pt
    print("== F. URL/路径列表/宏防误报（第三轮 3 条 missing 误报 + 第四轮留痕）")
    # F1 一道防线：三个真机 URL 形态（模型 API baseUrl 等）—— ABS_PATH_RE 零命中
    url_text = ('"baseUrl": "https://ai.cnjsbc.com/v1", '
                '"authUrl": "https://open.bigmodel.cn/api/paas/v4", '
                '"docUrl": "https://opencode.ai/config.json", '
                '"ftp": "ftp://files.example.com/pub"')
    check("F1 URL 方案头零命中（lookbehind 拦 s:// 盘符误报）",
          pt.ABS_PATH_RE.search(url_text) is None,
          [m.group(0) for m in pt.ABS_PATH_RE.finditer(url_text)])
    # F2 二道防线：非字母前导的漏网 :// 形态——不进核验、进 skipped 留痕
    got, sk2 = pt._extract_device_paths_for_audit('"u": "=s://x/y", "v": "url https://a.com/b"')
    check("F2 含 :// 的 token 不进核验、进 skipped 留痕（二道防线）",
          got == [] and len(sk2) == 1 and sk2[0].get('token') == 's://x/y', sk2)
    # F3 PATH 列表按 ; 分段（真机形状 node;${PATH}）：真目录逐段登记、宏不登记
    jtx = '"PATH": "C:\\\\Users\\\\xin\\\\node;${PATH}", "PATH2": "C:\\\\a;C:\\\\b"'
    got, sk3 = pt._extract_device_paths_for_audit(jtx)
    check("F3 Windows PATH 按 ; 分段（${PATH} 宏不提取、多目录全提取）",
          got == [r'C:\Users\xin\node', r'C:\a', r'C:\b'] and sk3 == [],
          {'got': got, 'skipped': sk3})
    # F4 posix PATH 按 : 分段（跨系统迁移同治）
    got4, _ = pt._extract_device_paths_for_audit('"/opt/x:/usr/bin"')
    check("F4 posix PATH 按 : 分段（跨系统迁移）", got4 == ['/opt/x'], got4)
    # F5 回归保障：真设备路径（转义/原样）提取不回归
    got5, sk5 = pt._extract_device_paths_for_audit(
        '"cmd": "C:\\\\Users\\\\xin\\\\mcp-server.js", "doc": "C:\\Users\\plain\\a.txt"')
    check("F5 真设备路径提取不回归（转义/原样均还原）",
          r'C:\Users\xin\mcp-server.js' in got5 and r'C:\Users\plain\a.txt' in got5
          and sk5 == [], {'got': got5, 'skipped': sk5})
    # F6 中段嵌 ${…} 宏：拦下留痕；孤立 $ 是合法文件名字符不拦
    got6, sk6 = pt._extract_device_paths_for_audit(
        '"p": "C:\\\\apps\\\\${FOO}\\\\bin", "q": "C:\\\\a$b\\\\x.txt"')
    check("F6 中段嵌 ${…} 宏拦下留痕；孤立 $ 不误伤",
          got6 == [r'C:\a$b\x.txt'] and len(sk6) == 1
          and '${FOO}' in sk6[0].get('token', ''),
          {'got': got6, 'skipped': sk6})


def unit_jsonc_value_extract():
    import path_transformer as pt
    print("== G. jsonc 值层提取（第五轮遗留修复：带空格路径不截断）")
    # G1 带空格路径整值提取 + 注释内路径不参与（真实形态：Program Files / John Doe）
    jx = ('// 注释里的 C:\\\\fake\\\\path.js 不算数\n'
          '{"mcp": {"demo": {"command": ["node", "C:\\\\Users\\\\John Doe\\\\App Data\\\\mcp\\\\server.js"], '
          '"environment": {"PATH": "C:\\\\Users\\\\John Doe\\\\runtimes;${PATH}"}}, '
          '"model": {"baseUrl": "https://ai.cnjsbc.com/v1"}}}')
    got, sk = pt._extract_paths_from_jsonc_values(jx)
    check("G1 带空格路径整值提取（转义还原、注释不参与）",
          r'C:\Users\John Doe\App Data\mcp\server.js' in got
          and r'C:\Users\John Doe\runtimes' in got
          and 'fake' not in json.dumps(got, ensure_ascii=False)
          and 'fake' not in json.dumps(sk, ensure_ascii=False),
          {'got': got, 'skipped': sk})
    check("G2 URL 值整值留痕、${PATH} 宏段留痕",
          any('ai.cnjsbc.com' in s.get('token', '') for s in sk)
          and any('${PATH}' in s.get('token', '') for s in sk), sk)
    # G3 posix PATH 按 : 分段（值层无目录白名单，/usr/bin 同样核验）
    got3, _ = pt._extract_paths_from_jsonc_values('"/opt/x:/usr/bin"')
    check("G3 posix PATH 按 : 分段（跨系统，值层无白名单）",
          got3 == ['/opt/x', '/usr/bin'], got3)
    # G4 相对路径/命令参数/普通文本不登记
    got4, _ = pt._extract_paths_from_jsonc_values(
        '{"a": "node", "b": "--port 8080", "c": "server.js", "d": "reports/2026"}')
    check("G4 相对路径/参数不登记", got4 == [], got4)
    # G5 畸形 jsonc 降级回自由文本正则（保底不崩，行为同旧版）
    got5, _ = pt._extract_paths_from_jsonc_values('{"broken": "C:\\\\Users\\\\John Doe\\\\x')
    check("G5 畸形 jsonc 降级回正则（保底不崩）",
          got5 == [r'C:\Users\John'], got5)


def e2e():
    print("== E. 端到端（双假环境 + 脏形状注入 + 全链路到 import-report）")
    tmp = Path(tempfile.mkdtemp(prefix='tpr-e2e-'))
    src_info = fake_env.build_fake_env(tmp / 'envSrc')
    tgt_info = fake_env.build_fake_env(tmp / 'envTgt')
    for lk in Path(tgt_info['defaultWorkspace']).glob('~$*'):
        lk.unlink()
    for lk in Path(tgt_info['externalWorkspace']).glob('~$*'):
        lk.unlink()
    src_root = Path(src_info['root'])
    src_data = Path(src_info['dataRoot'])
    src_cfg = Path(src_info['configRoot'])
    acc_data_s = Path(src_info['accountDataRoot'])
    acc_cfg_s = Path(src_info['accountConfigRoot'])
    acc_cfg_t = Path(tgt_info['accountConfigRoot'])
    acc_data_t = Path(tgt_info['accountDataRoot'])
    E = 'industry-research-controller'

    # 目标机“现场已有”文件（账号数据根下、不在任何替换计划内）：
    # 验证未随包条目“目标机现场已有→保留核验”分支（不误杀）
    (acc_data_t / 'pre-existing').mkdir(parents=True, exist_ok=True)
    (acc_data_t / 'pre-existing' / 'demo.txt').write_text('x', encoding='utf-8')

    # ---- 注入真实脏形状（源机形态；全部发生在导出前）----
    # 1) 源 DB：part.data 增 2 行（dataRoot 文本 / 家目录历史文本）
    conn = sqlite3.connect(src_info['db'])
    conn.execute("INSERT INTO part VALUES (?,?,?,?,?)",
                 ('part-dr', 'ses-ws-default-1', 'msg-ses-ws-default-1', 'text',
                  '设备缓存：' + str(src_data / 'runtimes' / 'node' / 'cache.bin')))
    conn.execute("INSERT INTO part VALUES (?,?,?,?,?)",
                 ('part-home', 'ses-ws-default-1', 'msg-ses-ws-default-1', 'text',
                  '历史提到过：' + str(src_root / '私有笔记' / '说明.txt')))
    conn.commit()
    conn.close()
    # 2) skills-metadata：根级形态（.config\TeleAgent\skills\<k>，无 users 段——38 处真实形状）
    sm = json.loads((acc_data_s / 'skills-metadata.json').read_text(encoding='utf-8'))
    root_form = lambda k: str(src_cfg / 'skills' / k / 'SKILL.md')
    for k in ('test-skill', 'user-extra', 'builtin-demo'):
        sm[k] = {"location": root_form(k), "source": "import"}
    sm['ghost-skill'] = {"location": root_form('ghost-skill'), "source": "import"}  # 未随包死条目
    # 未随包 + 目标机账号数据根现场已有（上面注入的 pre-existing/demo.txt）→ 应保留核验、不误杀
    sm['hosted-file'] = {"location": str(acc_data_s / 'pre-existing' / 'demo.txt'),
                         "source": "import"}
    (acc_data_s / 'skills-metadata.json').write_text(
        json.dumps(sm, ensure_ascii=False, indent=2), encoding='utf-8')
    # 3) 嵌套专家包 metadata：.tmp-new 双名段（8 处真实形状）+ 无文件 ghost
    exp_dir = acc_cfg_s / 'experts' / E
    for sk in ('sector-overview', 'competitive-analysis'):
        (exp_dir / 'skills' / sk).mkdir(parents=True, exist_ok=True)
        (exp_dir / 'skills' / sk / 'SKILL.md').write_text(f'# {sk}\n', encoding='utf-8')
    nested = {}
    for sk in ('sector-overview', 'competitive-analysis', 'ghost-e-skill'):
        nested[sk] = {
            "location": str(acc_cfg_s / 'experts' / f'{E}.tmp-new' / E / 'skills' / sk / 'SKILL.md'),
            "expertName": E}
    (exp_dir / 'skills-metadata.json').write_text(
        json.dumps(nested, ensure_ascii=False, indent=2), encoding='utf-8')
    # 4) 账号级 experts-metadata：.tmp-new 多字段（11 处真实形状）
    em = json.loads((acc_data_s / 'experts-metadata.json').read_text(encoding='utf-8'))
    ent = em[E]
    t = str(acc_cfg_s / 'experts' / f'{E}.tmp-new' / E)
    ent.update({
        "location": t,
        "manifestPath": t + '\\.teleagent-plugin\\plugin.json',
        "agentPath": t + '\\agents\\a.md',
        "avatarPath": t + '\\avatars\\expert.png',
        "skills": [t + '\\skills\\sector-overview', t + '\\skills\\competitive-analysis'],
    })
    (acc_data_s / 'experts-metadata.json').write_text(
        json.dumps(em, ensure_ascii=False, indent=2), encoding='utf-8')
    # 5) 主配置 jsonc：转义设备路径（数据根锚定 MCP + PATH env）+ 不可锚定（家目录式）
    mcp_js = str(src_data / 'runtimes' / 'node' / 'node_modules' / '@x' / 'y' / 'mcp-server.js')
    node_dir = str(src_data / 'runtimes' / 'node')
    unanchor = str(src_root / '带 空格目录' / 'demo-mcp.exe')
    jsonc = json.dumps({
        "mcp": {
            "cloud189-like": {"command": ["node", mcp_js],
                              "environment": {"PATH": node_dir + ";${PATH}"}},
            "unanchorable": {"command": [unanchor]},
        },
        "model": {"baseUrl": "https://ai.cnjsbc.com/v1"},        # URL：不进核验
        "cache": {"dir": str(src_data) + "\\cache\\${TMPDIR}"},  # 中段嵌宏：跳过留痕
    }, ensure_ascii=False, indent=2)
    (acc_cfg_s / 'TeleAgent.jsonc').write_text(
        '// 设备路径注释保留\n' + jsonc, encoding='utf-8')

    src_env = {'TELEAGENT_DATA_DIR': str(src_data), 'TELEAGENT_CONFIG_DIR': str(src_cfg),
               'TELEAGENT_APP_DIR': src_info['appDir']}
    tgt_env = {'TELEAGENT_DATA_DIR': tgt_info['dataRoot'], 'TELEAGENT_CONFIG_DIR': tgt_info['configRoot'],
               'TELEAGENT_APP_DIR': tgt_info['appDir'], 'MIGRATION_TEST_MODE': '1',
               'MIGRATION_TEST_PROCESS_NAMES': 'NoSuchProcessXYZ'}

    print("== E1. 导出")
    r, sc = run_cli('export_engine.py', ['--scan'], src_env)
    default_id = next(w['stableId'] for w in sc['data']['workspaces'] if w['type'] == 'default')
    ext_id = next(w['stableId'] for w in sc['data']['workspaces'] if w['name'] == '外部项目A')
    r, ex = run_cli('export_engine.py',
                    ['--export', '--domains', 'core,config-resources,experts,memory,scheduler,im-service',
                     '--workspaces', f'{default_id},{ext_id}', '--credential-mode', 'redacted',
                     '--output-dir', str(tmp / 'out')], src_env)
    check("E1 导出 ok", ex.get('ok') is True, r.stdout[-500:])
    check("E1b 导出侧对齐警告：死条目提前告知（SKILLS_METADATA_STALE 含 ghost-skill）",
          any(w.get('code') == 'SKILLS_METADATA_STALE'
              and 'ghost-skill' in json.dumps(w, ensure_ascii=False)
              for w in ex.get('warnings', [])),
          ex.get('warnings'))
    pkg = Path(ex['data']['packagePath'])

    print("== E2. 导入第一段")
    tgt_ws = Path(tgt_info['defaultWorkspace'])
    tgt_ext = tmp / 'envTgt-target' / '外部项目A'
    ws_args = f'{default_id}={tgt_ws},{ext_id}={tgt_ext}'
    tgt_db_before = Path(tgt_info['db']).read_bytes()
    r, imp = run_cli('import_engine.py',
                     ['--import', '--package', str(pkg),
                      '--workspace-paths', ws_args, '--confirm'], tgt_env)
    check("E2 导入 ok", imp.get('ok') is True,
          json.dumps(imp.get('errors', []), ensure_ascii=False)[:600] + r.stdout[-400:])
    if not imp.get('ok'):
        return 1
    d = imp['data']
    pr = d.get('pathRewrites', {})
    aud = pr.get('audit', {})
    check("E2a audit 五件套就位（postCheck/residuals/mixed + removed/skipped）",
          aud.get('postCheck', 0) and isinstance(aud.get('residuals'), int)
          and isinstance(aud.get('mixedSeparators'), int)
          and aud.get('removed', 0) >= 2 and isinstance(aud.get('skipped'), int), aud)
    check("E2b ghost 死条目对齐剔除进 removed（不静默、不进 needsManual 红字）",
          any('ghost-skill' in str(m) for m in aud.get('removedItems', []))
          and not any('ghost-skill' in (m.get('item') or '')
                      for m in pr.get('manualItems', [])),
          {'removedItems': aud.get('removedItems'),
           'manualItems': pr.get('manualItems')})

    print("== E3. 预检 + 生效")
    ar_pf = subprocess.run([sys.executable, d['applyScript'], '--preflight'],
                           capture_output=True, text=True, encoding='utf-8', errors='replace',
                           cwd=str(Path(d['applyScript']).parent), timeout=300,
                           env={**os.environ, 'PYTHONUTF8': '1'})
    try:
        pf = json.loads(ar_pf.stdout)
    except Exception:
        pf = {}
    check("E3a preflight 通过", ar_pf.returncode == 0 and pf.get('ok') is True,
          (ar_pf.stdout + ar_pf.stderr)[-400:])
    ar = subprocess.run([sys.executable, d['applyScript']], capture_output=True,
                        text=True, encoding='utf-8', errors='replace',
                        cwd=str(Path(d['applyScript']).parent), timeout=600,
                        env={**os.environ, 'PYTHONUTF8': '1'})
    check("E3b 生效脚本 exit 0", ar.returncode == 0, (ar.stdout + ar.stderr)[-800:])

    print("== E4. 目标落点断言")
    # E4a skills-metadata：随包 skill 约定重指到用户级；ghost 保持源形态（如实断链）
    sm_t = json.loads((acc_data_t / 'skills-metadata.json').read_text(encoding='utf-8'))
    exp_loc = lambda k: str(acc_cfg_t / 'skills' / k / 'SKILL.md')
    ok_repoint = all(sm_t.get(k, {}).get('location') == exp_loc(k)
                     for k in ('test-skill', 'user-extra', 'builtin-demo'))
    check("E4a 随包 skill location 重指到目标用户级（38 处真实问题同治）",
          ok_repoint, {k: sm_t.get(k, {}).get('location') for k in
                       ('test-skill', 'user-extra', 'builtin-demo')})
    check("E4b ghost 死条目已对齐剔除（不再改写指向空目录）",
          'ghost-skill' not in sm_t, sm_t.get('ghost-skill'))
    check("E4b2 未随包但目标机现场已有的条目保留+锚点重写（不误杀）",
          sm_t.get('hosted-file', {}).get('location')
          == str(acc_data_t / 'pre-existing' / 'demo.txt'),
          sm_t.get('hosted-file'))
    # E4c 嵌套专家包 metadata：.tmp-new 归一
    nested_t = json.loads((acc_cfg_t / 'experts' / E / 'skills-metadata.json')
                          .read_text(encoding='utf-8'))
    exp_exp = lambda sk: str(acc_cfg_t / 'experts' / E / 'skills' / sk / 'SKILL.md')
    ok_nested = all(nested_t.get(sk, {}).get('location') == exp_exp(sk)
                    for sk in ('sector-overview', 'competitive-analysis'))
    check("E4c 专家包 .tmp-new 归一（8 处真实问题同治）", ok_nested,
          {sk: nested_t.get(sk, {}).get('location') for sk in
           ('sector-overview', 'competitive-analysis')})
    check("E4d ghost 专家 skill 死条目对齐剔除（不落即剔，不进红字）",
          'ghost-e-skill' not in nested_t, nested_t.get('ghost-e-skill'))
    # E4e 账号级 experts-metadata：多字段 .tmp-new 全部归一
    em_t = json.loads((acc_data_t / 'experts-metadata.json').read_text(encoding='utf-8'))
    ent_t = em_t.get(E, {})
    exp_root = str(acc_cfg_t / 'experts' / E)
    # 只断言路径字段（name/avatar 等非路径字符串不参与路径形态判定）
    path_fields = ('location', 'manifestPath', 'agentPath', 'avatarPath')
    ok_fields = all(
        isinstance(ent_t.get(f), str) and ent_t[f].find(exp_root) == 0
        and '.tmp-new' not in ent_t[f] and 'envSrc' not in ent_t[f]
        for f in path_fields)
    ok_arr = (isinstance(ent_t.get('skills'), list)
              and all(s.find(exp_root) == 0 and '.tmp-new' not in s for s in ent_t['skills']))
    check("E4e 账号级专家 metadata 字符串字段全部归一（11 处真实问题同治）",
          ok_fields and ok_arr, ent_t)
    # E4f jsonc：转义路径换新；${PATH} 保留；不可锚定残留如实保留
    jtext = (acc_cfg_t / 'TeleAgent.jsonc').read_text(encoding='utf-8')
    tgt_data_esc = str(Path(tgt_info['dataRoot'])).replace('\\', '\\\\')
    src_data_plain = str(src_data)
    check("E4f1 MCP 设备路径换新（转义形态命中——2 处真实问题同治）",
          src_data_plain not in jtext
          and (tgt_data_esc.replace('\\', '\\\\') is not None)
          and (str(Path(tgt_info['dataRoot'])) in jtext.replace('\\\\', '\\')),
          jtext[:300])
    check("E4f2 ${PATH} 保留", ';${PATH}' in jtext)
    check("E4f3 注释保留", jtext.find('设备路径注释保留') >= 0)
    check("E4f4 不可锚定家目录式路径不乱改（历史/自由文本语义；带空格）",
          (str(src_root / '带 空格目录') in jtext.replace(chr(92) * 2, chr(92)))
          or (str(src_root / '带 空格目录') in jtext),
          jtext[:300])
    # E4g DB：dataRoot 文本改写、家目录文本不改
    conn = sqlite3.connect(tgt_info['db'])
    rows = dict(conn.execute("SELECT id, data FROM part WHERE id LIKE 'part-%'").fetchall())
    conn.close()
    tgt_data_plain = str(Path(tgt_info['dataRoot']))
    check("E4g1 part.data 设备根文本改写",
          rows.get('part-dr', '').find(tgt_data_plain) >= 0
          and 'envSrc' not in rows.get('part-dr', ''), rows.get('part-dr'))
    check("E4g2 part.data 家目录历史不改",
          rows.get('part-home', '') == '历史提到过：' + str(src_root / '私有笔记' / '说明.txt'),
          rows.get('part-home'))

    print("== E5. import-report.json 落地核验")
    rep_path = Path(d['backupDir']) / 'import-report.json'
    rep = json.loads(rep_path.read_text(encoding='utf-8'))
    check("E5a result=success 且校验通过（改写问题不阻塞导入）",
          rep.get('result') == 'success' and rep.get('dataVerification') == 'passed')
    pa = rep.get('pathAudit') or {}
    missing = pa.get('missing', [])
    labels = " ".join(str(m.get('label', '')) + str(m.get('path', '')) for m in missing)
    check("E5b pathAudit.checked > 0 且真缺失如实报（MCP/不可锚定；死条目不进 missing）",
          pa.get('checked', 0) > 0 and len(missing) >= 2
          and 'mcp-server.js' in labels and 'demo-mcp' in labels
          and 'ghost' not in labels,
          {'checked': pa.get('checked'), 'missing': missing})
    check("E5b2 missing 带 category：主配置类=config（预期）、重指类=landing（真异常）",
          all(m.get('category') in ('config', 'landing') for m in missing)
          and all(m.get('category') == 'config' for m in missing
                  if 'mcp-server' in str(m) or 'demo-mcp' in str(m)),
          [(m.get('category'), m.get('label')) for m in missing])
    check("E5b3 removed/skipped 留痕进报告（死条目/非本地路径不静默）",
          any('ghost-skill' in str(r) for r in pa.get('removed', []))
          and any('ghost-e-skill' in str(r) for r in pa.get('removed', []))
          and any('${TMPDIR}' in str(s) for s in pa.get('skipped', [])),
          {'removed': pa.get('removed'), 'skipped': pa.get('skipped')})
    check("E5c 已落位 skill 不在 missing（postCheck 不误报）",
          not any(('test-skill' in str(m.get('label', ''))) for m in missing), missing)
    check("E5d 不可锚定 demo-mcp（带空格）也进 missing（cloud189 类：路径正确但服务不存在）",
          'demo-mcp' in labels, labels)


def main():
    try:
        unit_maps()
        unit_text_escape()
        unit_shapes()
        unit_db_isolation()
        unit_url_path_audit()
        unit_jsonc_value_extract()
        e2e()
    finally:
        print(f"\n结果：通过 {len(PASS)} / 失败 {len(FAIL)}")
        if FAIL:
            print("失败清单：")
            for f in FAIL:
                print(f"  - {f}")
    return 1 if FAIL else 0


if __name__ == '__main__':
    sys.exit(main())
