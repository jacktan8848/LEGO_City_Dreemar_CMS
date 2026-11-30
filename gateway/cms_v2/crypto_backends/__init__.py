# -*- coding: utf-8 -*-
"""CMS-063 加密后端包。

secret_store 在非 Windows 平台上通过环境变量 CMS_CONFIG_CRYPTO 指向这里
的某个后端模块（形如 "crypto_backends.aes_gcm_cryptography"）。

各后端必须提供：
    encrypt(key, plaintext, nonce) -> (ciphertext, tag)
    decrypt(key, ciphertext, tag, nonce) -> plaintext
"""
