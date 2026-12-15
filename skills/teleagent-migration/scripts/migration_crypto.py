# -*- coding: utf-8 -*-
"""
migration_crypto.py —— 加密原语（方案 6.6.2 / 5.3）
- AES-256-GCM 加密、PBKDF2-HMAC-SHA256 密钥派生（600000 迭代，≥ 要求）
- cryptography 库缺失时自动 pip install（安装到当前解释器环境）
- SHA-256 文件校验和
- 密码永不落盘：本模块不把密码/密钥写任何持久化
"""
import sys
import hashlib
import subprocess
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import emit, error_item, BLOCKING

PBKDF2_ITERATIONS = 600000
SALT_LEN = 16
NONCE_LEN = 12


def ensure_cryptography():
    """确保 cryptography 可导入；缺失时自动 pip 安装（方案 2.2）。"""
    try:
        import cryptography  # noqa: F401
        return True
    except ImportError:
        pass
    try:
        r = subprocess.run(
            [sys.executable, '-m', 'pip', 'install', 'cryptography', '--quiet'],
            capture_output=True, timeout=60,
        )
        if r.returncode == 0:
            try:
                import cryptography  # noqa: F401
                return True
            except ImportError:
                pass
    except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
        pass
    return False


def _get_aesgcm():
    if not ensure_cryptography():
        raise RuntimeError(
            "加密组件不可用：cryptography 库安装失败（可能无网络或当前 Python 无 pip）。"
            "解决办法：① 换用【脱敏导出】（默认模式，无需该库，凭据导入后重新填写）；"
            "② 或在有网络的机器执行 python -m pip install cryptography 后重试")
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    return PBKDF2HMAC, hashes, AESGCM


def derive_key(user_password: str, salt: bytes) -> bytes:
    """PBKDF2 派生 32 字节密钥。密码仅存在于函数栈内。"""
    PBKDF2HMAC, hashes, _ = _get_aesgcm()
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32,
                     salt=salt, iterations=PBKDF2_ITERATIONS)
    return kdf.derive(user_password.encode('utf-8'))


def encrypt_bytes(plaintext: bytes, user_password: str) -> bytes:
    """组装格式：salt(16) + nonce(12) + ciphertext（AES-256-GCM 带完整性认证）。"""
    import os
    PBKDF2HMAC, hashes, AESGCM = _get_aesgcm()
    salt = os.urandom(SALT_LEN)
    nonce = os.urandom(NONCE_LEN)
    key = derive_key(user_password, salt)
    return salt + nonce + AESGCM(key).encrypt(nonce, plaintext, None)


def decrypt_bytes(blob: bytes, user_password: str) -> bytes:
    """解密 salt+nonce+ciphertext。任何密文/元数据被篡改都会抛异常（解密失败）。"""
    PBKDF2HMAC, hashes, AESGCM = _get_aesgcm()
    if len(blob) < SALT_LEN + NONCE_LEN + 16:
        raise ValueError("加密数据格式不完整")
    salt = blob[:SALT_LEN]
    nonce = blob[SALT_LEN:SALT_LEN + NONCE_LEN]
    ciphertext = blob[SALT_LEN + NONCE_LEN:]
    key = derive_key(user_password, salt)
    return AESGCM(key).decrypt(nonce, ciphertext, None)


# ---------------------------------------------------------------------------
# 文件校验和（方案 5.3：全文件 SHA-256）
# ---------------------------------------------------------------------------
def sha256_file(path, chunk=1024 * 1024) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        while True:
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


if __name__ == '__main__':
    # 简单自检：加密→解密回环 + 篡改检测
    import os
    try:
        blob = encrypt_bytes(b'{"key": "test-value"}', 'demo-password-123')
        back = decrypt_bytes(blob, 'demo-password-123')
        assert back == b'{"key": "test-value"}', "回环失败"
        tampered = bytearray(blob)
        tampered[-1] ^= 0xFF
        try:
            decrypt_bytes(bytes(tampered), 'demo-password-123')
            ok = False
            msg = "篡改检测失败：密文被修改后仍能解密"
        except Exception:
            ok = True
            msg = "加密回环 + 篡改检测通过"
        emit({"pbkdf2Iterations": PBKDF2_ITERATIONS, "message": msg}, ok=ok)
    except Exception as e:
        emit({}, errors=[error_item('CRYPTO_SELFTEST_FAILED', f'加密自检失败：{e}', BLOCKING)])
