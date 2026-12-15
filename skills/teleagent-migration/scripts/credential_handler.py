# -*- coding: utf-8 -*-
"""
credential_handler.py —— 凭据处理（方案 6.6 / 4.4 / 5.3）
- collect：从账号目录收集可迁移凭据（auth.json Provider API Key、
  mcp-auth.json MCP OAuth——存在才处理、IM 渠道凭据——V1 随 IM 库整体迁移，
  渠道不可复用时由导入报告标记"需重新授权"）
- redact（默认脱敏导出）：【不再把脱敏伪凭据写进迁移包、不落位】——
  脱敏版落到新机会被服务端解析成非法值导致应用打不开；凭据文件不进包，
  新机正常启动后由用户重新填写模型密钥
- encrypted：包内仅放脱敏占位版（防直接读包见明文）+ secrets.enc（AES-256-GCM +
  每包独立盐 PBKDF2 派生），密码经 stdin 传入，永不写入包内/日志/报告/本地配置
- decrypt：导入第一段使用，解密失败不恢复任何凭据
"""
import sys
import json
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import emit, error_item, BLOCKING, read_json_file, write_json_file
import migration_crypto

REDACTED_PLACEHOLDER = "__MIGRATION_REDACTED__"
CREDENTIAL_FILE = "auth.json"
MCP_CREDENTIAL_FILE = "mcp-auth.json"


class CredentialError(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code
        self.message = message


def collect_credentials(account_data_root: Path):
    """
    收集允许迁移的凭据。返回 dict：
    {
      "auth.json": <原始 dict（含明文 Key）>,
      "mcp-auth.json": <原始 dict 或 None>,
      "imChannelCredentialKeys": [渠道字段名提示],   # 提示性，不在包内
    }
    """
    acc = Path(account_data_root)
    out = {}
    auth_path = acc / CREDENTIAL_FILE
    if auth_path.is_file():
        data = read_json_file(auth_path)
        if isinstance(data, dict) and data:
            out[CREDENTIAL_FILE] = data
    mcp_path = acc / MCP_CREDENTIAL_FILE
    if mcp_path.is_file():  # 存在才处理（当前版本未观测到）
        data = read_json_file(mcp_path)
        if isinstance(data, dict) and data:
            out[MCP_CREDENTIAL_FILE] = data
    return out


def _walk_redact(obj):
    """递归把可疑的秘密值字段替换为占位符，保持结构。"""
    SECRET_KEYS = {'apikey', 'api_key', 'api-key', 'secret', 'secretkey',
                   'secret_key', 'password', 'token', 'accesstoken',
                   'access_token', 'refreshtoken', 'refresh_token', 'credential', 'key'}
    if isinstance(obj, dict):
        redacted = {}
        for k, v in obj.items():
            if isinstance(v, str) and k.lower().replace('-', '') in SECRET_KEYS and v:
                redacted[k] = REDACTED_PLACEHOLDER
            else:
                redacted[k] = _walk_redact(v)
        return redacted
    if isinstance(obj, list):
        return [_walk_redact(i) for i in obj]
    return obj


def build_redacted_files(creds: dict):
    """生成脱敏版凭据文件内容。
    仅【加密模式】在包内放脱敏占位（防直接读包见明文）；redacted 模式不调用本函数——
    脱敏伪凭据绝不进包、绝不落位（见模块 docstring）。返回 {文件名: 脱敏dict}。"""
    redacted = {}
    for name, data in creds.items():
        r = _walk_redact(json.loads(json.dumps(data)))  # 深拷贝
        if isinstance(r, dict):
            r["_migrationCredentialMode"] = "redacted"
            r["_migrationHint"] = "凭据未随包迁移，请在导入后重新填写或授权"
        redacted[name] = r
    return redacted


def encrypt_credentials(creds: dict, password: str) -> bytes:
    """
    加密凭据区 secrets.enc：salt(16)+nonce(12)+ciphertext。
    密码仅进入派生函数栈，不持久化。
    """
    if not password:
        raise CredentialError('EMPTY_PASSWORD', '加密迁移需要设置迁移密码')
    plaintext = json.dumps(creds, ensure_ascii=False).encode('utf-8')
    return migration_crypto.encrypt_bytes(plaintext, password)


def decrypt_credentials(blob: bytes, password: str) -> dict:
    """
    解密 secrets.enc。密码错误或密文被篡改 → 解密失败，
    不恢复任何凭据（非敏感数据仍可继续预检，由用户选择继续或取消）。
    """
    try:
        plaintext = migration_crypto.decrypt_bytes(blob, password)
        data = json.loads(plaintext.decode('utf-8'))
        if not isinstance(data, dict):
            raise ValueError("not a dict")
        return data
    except Exception as e:
        raise CredentialError('DECRYPT_FAILED',
                              f'凭据解密失败（密码错误或数据被改动）：{type(e).__name__}')


def write_secrets_enc(pkg_staging: Path, creds: dict, password: str):
    """写入包内 secrets.enc（仅选择加密迁移时调用）。"""
    blob = encrypt_credentials(creds, password)
    (Path(pkg_staging) / 'secrets.enc').write_bytes(blob)
    return Path(pkg_staging) / 'secrets.enc'


def restore_credentials(account_data_root: Path, secrets_enc: Path, password: str):
    """导入侧：解密并恢复凭据文件到目标账号目录。失败抛 CredentialError。"""
    creds = decrypt_credentials(secrets_enc.read_bytes(), password)
    acc = Path(account_data_root)
    acc.mkdir(parents=True, exist_ok=True)
    for name, data in creds.items():
        if name not in (CREDENTIAL_FILE, MCP_CREDENTIAL_FILE):
            continue  # 白名单外文件拒绝落盘（防包内文件名注入）
        write_json_file(acc / name, data)
    return sorted(creds.keys())


def needs_reauth_hint(redacted_mode: bool):
    """导入后提示文案 key（供报告/向导渲染）。"""
    return "redacted" if redacted_mode else "encrypted"


if __name__ == '__main__':
    import argparse, tempfile
    ap = argparse.ArgumentParser()
    ap.add_argument('--self-test', action='store_true')
    args = ap.parse_args()
    if args.self_test:
        tmp = Path(tempfile.mkdtemp(prefix='cred-selftest-'))
        try:
            # 收集
            auth = {"providers": {"deepseek": {"apiKey": "SK-REAL-123"},
                                  "baidu": {"apiKey": "SK-REAL-456"}}}
            write_json_file(tmp / CREDENTIAL_FILE, auth)
            creds = collect_credentials(tmp)
            check_collect = creds.get(CREDENTIAL_FILE) == auth
            # 脱敏
            red = build_redacted_files(creds)
            red_json = json.dumps(red, ensure_ascii=False)
            check_redact = ('SK-REAL-123' not in red_json
                            and REDACTED_PLACEHOLDER in red_json)
            # 加密/解密回环
            blob = encrypt_credentials(creds, 'pw-测试-123')
            back = decrypt_credentials(blob, 'pw-测试-123')
            check_roundtrip = back == creds
            # 错误密码
            try:
                decrypt_credentials(blob, 'wrong')
                check_wrongpw = False
            except CredentialError:
                check_wrongpw = True
            # 恢复落盘
            out_dir = tmp / 'out'
            (out_dir).mkdir()
            (out_dir / 'secrets.enc').write_bytes(blob)
            restored = restore_credentials(out_dir, out_dir / 'secrets.enc', 'pw-测试-123')
            check_restore = (out_dir / CREDENTIAL_FILE).is_file() and restored == [CREDENTIAL_FILE]
            emit({
                "collect": check_collect, "redactNoLeak": check_redact,
                "roundtrip": check_roundtrip, "wrongPasswordRejected": check_wrongpw,
                "restore": check_restore,
            }, ok=all([check_collect, check_redact, check_roundtrip,
                       check_wrongpw, check_restore]))
        except CredentialError as e:
            emit({}, errors=[error_item(e.code, e.message, BLOCKING)])
        finally:
            import shutil
            shutil.rmtree(tmp, ignore_errors=True)
