# -*- coding: utf-8 -*-
"""CMS-063 macOS/Linux 密项加密后端（AES-GCM 256）。

CMS 的 secret_store 在 Windows 上用系统 CNG 做 AES-GCM。在 macOS/Linux 上
系统 CNG 不存在，secret_store 按设计要求从 CMS_CONFIG_CRYPTO 指向的后端取
加密实现——本模块就是那个后端。

设计约束（与 Windows CNG 路径必须完全一致，否则密文不能跨平台互换）：
  * 同一把 AES-256-GCM 密钥（32 字节）；
  * 同一个 12 字节 nonce，由 secret_store 统一生成并写入密文；
  * 同样的密文布局 cmsgcm1: base64url(nonce | tag | ciphertext)；
  * 密文不含 AAD，认证标签 16 字节。

后端接口（由 secret_store 调用）：
    encrypt(key, plaintext, nonce) -> (ciphertext, tag)
    decrypt(key, ciphertext, tag, nonce) -> plaintext

依赖 cryptography（pip install cryptography）。解密失败一律抛异常，
不回退到任何可逆/不安全算法——与 Windows 路径的失败语义保持一致。
"""
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM


def _aesgcm(key):
    if not isinstance(key, (bytes, bytearray)):
        raise TypeError("CMS config key must be raw bytes")
    if len(key) != 32:
        raise ValueError("CMS config key must decode to exactly 32 bytes")
    return AESGCM(bytes(key))


def encrypt(key, plaintext, nonce):
    """AES-GCM 加密。返回 (ciphertext, 16 字节 tag)。"""
    if len(nonce) != 12:
        raise ValueError("AES-GCM nonce must be 12 bytes")
    sealed = _aesgcm(key).encrypt(bytes(nonce), bytes(plaintext), None)
    # cryptography 把 tag 附在密文尾部，这里拆开以匹配 secret_store 的调用约定。
    ciphertext, tag = sealed[:-16], sealed[-16:]
    return ciphertext, tag


def decrypt(key, ciphertext, tag, nonce):
    """AES-GCM 解密并校验认证标签。"""
    if len(nonce) != 12:
        raise ValueError("AES-GCM nonce must be 12 bytes")
    if len(tag) != 16:
        raise ValueError("AES-GCM tag must be 16 bytes")
    try:
        return _aesgcm(key).decrypt(bytes(nonce), bytes(ciphertext) + bytes(tag), None)
    except InvalidTag as exc:
        raise ValueError("secret decryption failed: wrong key or corrupt ciphertext") from exc
