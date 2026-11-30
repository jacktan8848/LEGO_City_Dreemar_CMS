"""CMS-063：密项的本地认证加密与旧明文升级。

独立密钥默认只存于 Windows 用户配置目录，而不是数据库/备份目录。生产环境
应通过 CMS_CONFIG_KEY_FILE 指向受限权限密钥文件，或 CMS_CONFIG_KEY 提供
Base64 编码的 32 字节密钥。部署程序不得创建、打印或提交真实生产密钥。

AES-GCM 通过 Python 的本地 ctypes 调用 Windows CNG，无需下载任何依赖。
非 Windows 部署必须显式提供 CMS_CONFIG_CRYPTO 模块，实现 encrypt/decrypt；
本期不引入静默回退到可逆异或等不安全算法。
"""
import base64
import ctypes
import ctypes.wintypes as wt
import hashlib
import importlib
import json
import os
import secrets
import sys
from pathlib import Path

PREFIX = "cmsgcm1:"
_KEY_BYTES = 32
_NONCE_BYTES = 12
_TAG_BYTES = 16
_BCRYPT_AES = "AES"
_CHAINING_MODE_PROPERTY = "ChainingMode"
_CHAINING_MODE_GCM = "ChainingModeGCM"
_OBJECT_LENGTH = "ObjectLength"
_AUTH_TAG = "AuthTag"
_NONCE = "Nonce"

# 非 Windows 部署必须显式提供的加密后端模块名（见模块 docstring）。
# 该模块需实现 encrypt(key: bytes, plaintext: bytes) -> (ciphertext, tag)
# 与 decrypt(key: bytes, ciphertext: bytes, tag: bytes) -> plaintext。
_CRYPTO_BACKEND_ENV = "CMS_CONFIG_CRYPTO"


def _decode_key(encoded):
    raw = base64.b64decode(encoded.strip(), validate=True)
    if len(raw) != _KEY_BYTES:
        raise ValueError("CMS config key must decode to exactly 32 bytes")
    return raw


def _key_path():
    configured = os.environ.get("CMS_CONFIG_KEY_FILE")
    if configured:
        return Path(configured).expanduser().resolve()
    root = os.environ.get("LOCALAPPDATA") or str(Path.home() / ".config")
    return Path(root) / "DreemarCMS" / "config_encryption.key"


def _development_key():
    """在系统密钥库不可用时，为开发测试生成受限目录中的随机密钥。

    生产设 CMS_STRICT_CONFIG_KEY=1 禁止此回退。生产密钥交接和 ACL 由部署
    人员负责；密钥不因测试或打印而输出。
    """
    if sys.platform != "win32" and not os.environ.get("CMS_CONFIG_KEY"):
        raise RuntimeError(
            "CMS_CONFIG_KEY or CMS_CONFIG_KEY_FILE required for encrypted config on non-Windows"
        )
    if os.environ.get("CMS_STRICT_CONFIG_KEY") == "1":
        raise RuntimeError("CMS_CONFIG_KEY or CMS_CONFIG_KEY_FILE required in strict production mode")
    path = _key_path()
    if path.exists():
        return _decode_key(path.read_text(encoding="ascii").strip())
    key = secrets.token_bytes(_KEY_BYTES)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    path.write_text(base64.b64encode(key).decode("ascii"), encoding="ascii")
    try:
        path.chmod(0o600)
    except OSError:
        pass
    return key


def load_key():
    configured = os.environ.get("CMS_CONFIG_KEY")
    if configured:
        return _decode_key(configured)
    path = _key_path()
    if path.exists():
        return _decode_key(path.read_text(encoding="ascii").strip())
    if os.environ.get("CMS_CONFIG_KEY_FILE") or os.environ.get("CMS_STRICT_CONFIG_KEY") == "1":
        raise RuntimeError(f"CMS config encryption key is missing: {path.name}")
    return _development_key()


def fingerprint():
    """不可逆、不可用于解密的短标识，供管理员核对配置环境。"""
    return hashlib.sha256(load_key()).hexdigest()[:12]


def _u32(value):
    return ctypes.c_uint32(value)


def _blob(size, data=b""):
    return ctypes.create_string_buffer(data, size) if data else ctypes.create_string_buffer(size)


def _bcrypt_buffer(data):
    return ctypes.cast(data, ctypes.POINTER(ctypes.c_ubyte))


class _AuthInfo(ctypes.Structure):
    _fields_ = [
        ("cbSize", wt.DWORD),
        ("dwInfoVersion", wt.DWORD),
        ("pbNonce", ctypes.POINTER(ctypes.c_ubyte)),
        ("cbNonce", wt.DWORD),
        ("pbAuthData", ctypes.POINTER(ctypes.c_ubyte)),
        ("cbAuthData", wt.DWORD),
        ("pbTag", ctypes.POINTER(ctypes.c_ubyte)),
        ("cbTag", wt.DWORD),
        ("pbMacContext", ctypes.POINTER(ctypes.c_ubyte)),
        ("cbMacContext", wt.DWORD),
        ("cbAAD", wt.DWORD),
        ("cbData", ctypes.c_ulonglong),
        ("dwFlags", wt.DWORD),
    ]


def _check(status, operation):
    if status != 0:
        raise RuntimeError(f"Windows CNG {operation} failed with status {status}")


def _algorithm():
    if sys.platform != "win32":
        raise RuntimeError("The built-in CMS config cipher requires Windows CNG")
    bcrypt = ctypes.windll.bcrypt
    bcrypt.BCryptOpenAlgorithmProvider.argtypes = [
        ctypes.POINTER(wt.HANDLE), wt.LPCWSTR, wt.LPCWSTR, wt.DWORD]
    bcrypt.BCryptSetProperty.argtypes = [
        wt.HANDLE, wt.LPCWSTR, ctypes.c_void_p, wt.ULONG, wt.ULONG]
    bcrypt.BCryptGetProperty.argtypes = [
        wt.HANDLE, wt.LPCWSTR, ctypes.c_void_p, wt.ULONG,
        ctypes.POINTER(wt.ULONG), wt.ULONG]
    bcrypt.BCryptGenerateSymmetricKey.argtypes = [
        wt.HANDLE, ctypes.POINTER(wt.HANDLE), ctypes.c_void_p, wt.ULONG,
        ctypes.c_void_p, wt.ULONG, wt.ULONG]
    for name in ("BCryptEncrypt", "BCryptDecrypt"):
        fn = getattr(bcrypt, name)
        fn.argtypes = [wt.HANDLE, ctypes.c_void_p, wt.ULONG, ctypes.c_void_p,
                       ctypes.c_void_p, wt.ULONG, ctypes.c_void_p, wt.ULONG,
                       ctypes.POINTER(wt.ULONG), wt.ULONG]
    bcrypt.BCryptDestroyKey.argtypes = [wt.HANDLE]
    bcrypt.BCryptCloseAlgorithmProvider.argtypes = [wt.HANDLE, wt.ULONG]
    algorithm = wt.HANDLE()
    _check(bcrypt.BCryptOpenAlgorithmProvider(
        ctypes.byref(algorithm), _BCRYPT_AES, None, 0), "open AES")
    _check(bcrypt.BCryptSetProperty(
        algorithm, _CHAINING_MODE_PROPERTY, _blob(len(_CHAINING_MODE_GCM.encode("utf-16-le")) + 2,
                                                _CHAINING_MODE_GCM.encode("utf-16-le") + b"\0\0"),
        _u32(len(_CHAINING_MODE_GCM.encode("utf-16-le")) + 2), 0), "set AES-GCM")
    size = wt.DWORD()
    returned = wt.DWORD()
    _check(bcrypt.BCryptGetProperty(
        algorithm, _OBJECT_LENGTH, None, 0, ctypes.byref(returned), 0), "read key length")
    _check(bcrypt.BCryptGetProperty(
        algorithm, _OBJECT_LENGTH, ctypes.byref(size), 4, ctypes.byref(returned), 0),
        "read key length")
    return bcrypt, algorithm, size.value


def _load_crypto_backend():
    """加载 CMS_CONFIG_CRYPTO 指定的后端模块（非 Windows 必需）。

    后端需提供两个函数，签名如下：
        encrypt(key: bytes, plaintext: bytes, nonce: bytes) -> (ciphertext, tag)
        decrypt(key: bytes, ciphertext: bytes, tag: bytes, nonce: bytes) -> plaintext

    nonce 由本模块统一生成并写入密文格式（cmsgcm1:nonce|tag|ciphertext），
    因此后端必须使用给定的 nonce，不能自行另生成，否则密文无法跨平台解密。
    """
    name = os.environ.get(_CRYPTO_BACKEND_ENV)
    if not name:
        raise RuntimeError(
            f"{_CRYPTO_BACKEND_ENV} is required for encrypted config on non-Windows. "
            "Set it to a module exposing encrypt(key, plaintext, nonce) and "
            "decrypt(key, ciphertext, tag, nonce)."
        )
    try:
        backend = importlib.import_module(name)
    except ImportError as exc:
        raise RuntimeError(
            f"{_CRYPTO_BACKEND_ENV}={name!r} could not be imported: {exc}"
        ) from exc
    for attr in ("encrypt", "decrypt"):
        if not callable(getattr(backend, attr, None)):
            raise RuntimeError(
                f"{_CRYPTO_BACKEND_ENV}={name!r} must expose a callable {attr}()"
            )
    return backend


def _crypt(plaintext, nonce, tag=None):
    """AES-GCM 加解密。Windows 走系统 CNG，其他平台走 CMS_CONFIG_CRYPTO 后端。

    两条路径产出完全相同的密文格式，可跨平台互换数据库。
    """
    if sys.platform != "win32":
        backend = _load_crypto_backend()
        key = load_key()
        if tag is None:
            ciphertext, out_tag = backend.encrypt(key, plaintext, nonce)
            return ciphertext, out_tag
        return backend.decrypt(key, plaintext, tag, nonce), tag

    bcrypt, algorithm, key_size = _algorithm()
    key = wt.HANDLE()
    nonce_buffer = _blob(len(nonce), nonce)
    tag_buffer = _blob(_TAG_BYTES, tag or b"")
    encryption_key = load_key()
    key_buffer = _blob(len(encryption_key), encryption_key)
    data_buffer = _blob(len(plaintext), plaintext) if plaintext else None
    try:
        _check(bcrypt.BCryptGenerateSymmetricKey(
            algorithm, ctypes.byref(key), None, 0, key_buffer, len(encryption_key), 0), "create key")
        info = _AuthInfo(
            cbSize=ctypes.sizeof(_AuthInfo), dwInfoVersion=1,
            pbNonce=_bcrypt_buffer(nonce_buffer), cbNonce=len(nonce),
            pbAuthData=None, cbAuthData=0,
            pbTag=_bcrypt_buffer(tag_buffer), cbTag=_TAG_BYTES,
            pbMacContext=None, cbMacContext=0, cbAAD=0, cbData=0, dwFlags=0,
        )
        length = wt.DWORD()
        if tag is None:
            _check(bcrypt.BCryptEncrypt(
                key, _bcrypt_buffer(data_buffer) if data_buffer else None, len(plaintext),
                ctypes.byref(info), None, 0, data_buffer, len(plaintext),
                ctypes.byref(length), 0), "encrypt")
        else:
            _check(bcrypt.BCryptDecrypt(
                key, _bcrypt_buffer(data_buffer) if data_buffer else None, len(plaintext),
                ctypes.byref(info), None, 0, data_buffer, len(plaintext),
                ctypes.byref(length), 0), "decrypt / authenticate")
        return data_buffer.raw[:length.value] if data_buffer else b"", tag_buffer.raw
    finally:
        if key:
            bcrypt.BCryptDestroyKey(key)
        bcrypt.BCryptCloseAlgorithmProvider(algorithm, 0)


def encrypt(value):
    if value is None:
        return None
    if isinstance(value, str) and value.startswith(PREFIX):
        return value
    raw = str(value).encode("utf-8")
    nonce = secrets.token_bytes(_NONCE_BYTES)
    ciphertext, tag = _crypt(raw, nonce)
    return PREFIX + base64.urlsafe_b64encode(nonce + tag + ciphertext).decode("ascii")


def decrypt(value):
    if not isinstance(value, str) or not value.startswith(PREFIX):
        raise ValueError("stored secret is not in the encrypted CMS format")
    try:
        raw = base64.urlsafe_b64decode(value[len(PREFIX):].encode("ascii"))
        if len(raw) < _NONCE_BYTES + _TAG_BYTES:
            raise ValueError("truncated encrypted secret")
        nonce, tag, ciphertext = raw[:_NONCE_BYTES], raw[_NONCE_BYTES:_NONCE_BYTES + _TAG_BYTES], raw[_NONCE_BYTES + _TAG_BYTES:]
        plaintext, _ = _crypt(ciphertext, nonce, tag)
        return plaintext.decode("utf-8")
    except (ValueError, UnicodeDecodeError) as exc:
        raise ValueError("secret decryption failed: wrong key or corrupt ciphertext") from exc


def is_encrypted(value):
    return isinstance(value, str) and value.startswith(PREFIX)
