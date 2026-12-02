#! /usr/bin/env python
# -*- coding: utf-8 -*-
"""用身份密钥材料做 AES-256-GCM。材料本身不写日志。

业务密文：随机 nonce，与密文打成一列 blob（nonce||cipher+tag）。
登录查找：确定性 nonce 加密 unionid 自身，得到可等值查找的 fingerprint。
"""
import base64
import hashlib
import hmac
import json
import secrets

from util.const.identity import (
    AES_KEY_BYTES,
    AES_NONCE_BYTES,
    AES_TAG_BYTES,
    HKDF_INFO,
    HKDF_SALT,
    UNION_FP_PREFIX,
    UNION_LOOKUP_LEGACY_INFO,
)

_JSON_SEPARATORS = (',', ':')
_HKDF_COUNTER_LIMIT = hashlib.sha256().digest_size
_FINGERPRINT_NONCE = hashlib.sha256(b'guan-union-fingerprint-nonce-v1').digest()[:AES_NONCE_BYTES]


def derive_key(secret_material):
    """HKDF-SHA256。同一材料每次得到同一把 AES 密钥。"""
    if not secret_material:
        raise ValueError('empty key material')
    ikm = secret_material.encode('utf-8') if isinstance(secret_material, str) else secret_material
    prk = hmac.new(HKDF_SALT, ikm, hashlib.sha256).digest()
    okm = b''
    previous = b''
    counter = 1
    while len(okm) < AES_KEY_BYTES:
        previous = hmac.new(prk, previous + HKDF_INFO + bytes([counter]), hashlib.sha256).digest()
        okm += previous
        counter += 1
        if counter > _HKDF_COUNTER_LIMIT:
            raise ValueError('hkdf counter exhausted')
    return okm[:AES_KEY_BYTES]


def seal_blob(secret_material, plain):
    """随机 nonce，返回 nonce||ciphertext+tag，整段落库一列。"""
    if not plain:
        raise ValueError('empty plain')
    nonce = secrets.token_bytes(AES_NONCE_BYTES)
    cipher = _aes(secret_material, nonce)
    ciphertext, tag = cipher.encrypt_and_digest(_as_bytes(plain))
    return nonce + ciphertext + tag


def open_blob(secret_material, blob):
    blob = _as_bytes(blob)
    if len(blob) <= AES_NONCE_BYTES + AES_TAG_BYTES:
        raise ValueError('cipher too short')
    nonce = blob[:AES_NONCE_BYTES]
    packed = blob[AES_NONCE_BYTES:]
    ciphertext = packed[:-AES_TAG_BYTES]
    tag = packed[-AES_TAG_BYTES:]
    cipher = _aes(secret_material, nonce)
    return cipher.decrypt_and_verify(ciphertext, tag)


def encrypt(secret_material, plain):
    """底层：返回 (base64_nonce, ciphertext+tag)。新代码优先用 seal_blob。"""
    blob = seal_blob(secret_material, plain)
    nonce = blob[:AES_NONCE_BYTES]
    return base64.b64encode(nonce).decode('ascii'), blob[AES_NONCE_BYTES:]


def decrypt(secret_material, nonce_text, packed):
    nonce = base64.b64decode(nonce_text)
    if len(nonce) != AES_NONCE_BYTES:
        raise ValueError('bad nonce')
    packed = _as_bytes(packed)
    if len(packed) <= AES_TAG_BYTES:
        raise ValueError('cipher too short')
    return open_blob(secret_material, nonce + packed)


def _aes(secret_material, nonce):
    from Crypto.Cipher import AES
    return AES.new(derive_key(secret_material), AES.MODE_GCM, nonce=nonce)


def union_fingerprint(unionid):
    """用原始 unionid 对自身做确定性 AES-GCM，得到登录查找值。"""
    if not unionid:
        raise ValueError('empty key material')
    plain = unionid.encode('utf-8') if isinstance(unionid, str) else unionid
    cipher = _aes(unionid, _FINGERPRINT_NONCE)
    ciphertext, tag = cipher.encrypt_and_digest(plain)
    return UNION_FP_PREFIX + base64.b64encode(ciphertext + tag).decode('ascii')


def is_union_fingerprint(stored):
    return bool(stored) and str(stored).startswith(UNION_FP_PREFIX)


def union_lookup(unionid):
    """旧版 HMAC 查找值。仅登录双读迁移用。"""
    if not unionid:
        raise ValueError('empty key material')
    text = unionid.encode('utf-8') if isinstance(unionid, str) else unionid
    return hmac.new(text, UNION_LOOKUP_LEGACY_INFO, hashlib.sha256).hexdigest()


def seal_phone(secret_material, number):
    """手机号：pack_token 字符串落在 passport.phone。"""
    text = (number or '').strip()
    if not text:
        raise ValueError('empty phone')
    nonce, cipher = encrypt(secret_material, text.encode('utf-8'))
    return pack_token(nonce, cipher)


def open_phone(secret_material, stored):
    nonce, packed = unpack_token(stored)
    if not nonce or not packed:
        raise ValueError('bad phone seal')
    return decrypt(secret_material, nonce, packed).decode('utf-8')


def seal_json(secret_material, payload):
    plain = json.dumps(payload, ensure_ascii=False, separators=_JSON_SEPARATORS).encode('utf-8')
    return seal_blob(secret_material, plain)


def open_json(secret_material, blob):
    plain = open_blob(secret_material, blob)
    return json.loads(plain.decode('utf-8'))


def seal_json_or_none(secret_material, payload):
    if not secret_material:
        return None
    try:
        return seal_json(secret_material, payload)
    except ValueError:
        return None


def open_json_or_none(secret_material, blob):
    if not secret_material or not blob:
        return None
    try:
        return open_json(secret_material, blob)
    except (ValueError, UnicodeDecodeError):
        return None


def seal_bytes_or_none(secret_material, plain):
    if not secret_material or not plain:
        return None
    try:
        return seal_blob(secret_material, plain)
    except ValueError:
        return None


def open_bytes_or_none(secret_material, blob):
    if not secret_material or not blob:
        return None
    try:
        return open_blob(secret_material, blob)
    except (ValueError, UnicodeDecodeError):
        return None


def open_text_or_none(secret_material, blob):
    plain = open_bytes_or_none(secret_material, blob)
    if plain is None:
        return None
    if isinstance(plain, str):
        return plain
    try:
        return plain.decode('utf-8')
    except UnicodeDecodeError:
        return None


def open_phone_or_none(secret_material, stored):
    if not secret_material or not stored:
        return None
    try:
        text = open_phone(secret_material, stored)
    except (ValueError, UnicodeDecodeError):
        return None
    return text or None


def pack_token(nonce_text, packed):
    return nonce_text + '.' + base64.b64encode(_as_bytes(packed)).decode('ascii')


def unpack_token(stored):
    nonce, dot, cipher_b64 = str(stored or '').partition('.')
    if not dot or not nonce or not cipher_b64:
        return '', b''
    try:
        return nonce, base64.b64decode(cipher_b64)
    except ValueError:
        return '', b''


def pack_legacy_nonce_cipher(nonce_text, cipher_bytes):
    """把旧的分离 nonce 列合并成 blob。"""
    if not nonce_text or not cipher_bytes:
        return b''
    nonce = base64.b64decode(nonce_text)
    if len(nonce) != AES_NONCE_BYTES:
        raise ValueError('bad legacy nonce')
    return nonce + _as_bytes(cipher_bytes)


def _as_bytes(value):
    if isinstance(value, bytes):
        return value
    return bytes(value)
