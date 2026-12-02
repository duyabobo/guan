#! /usr/bin/env python
# -*- coding: utf-8 -*-
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from util.const.identity import AES_KEY_BYTES, AES_NONCE_BYTES, UNION_FP_PREFIX
from util.sensitive_cipher import (
    decrypt,
    derive_key,
    encrypt,
    is_union_fingerprint,
    open_blob,
    open_json,
    open_json_or_none,
    open_phone,
    pack_legacy_nonce_cipher,
    seal_blob,
    seal_json,
    seal_json_or_none,
    seal_phone,
    union_fingerprint,
    union_lookup,
)


def test_same_material_same_key():
    assert derive_key('union-1') == derive_key('union-1')
    assert derive_key('union-1') != derive_key('union-2')
    assert len(derive_key('union-1')) == AES_KEY_BYTES


def test_blob_roundtrip():
    plain = b'\x00\x01voice-bytes'
    blob = seal_blob('union-id-example', plain)
    assert open_blob('union-id-example', blob) == plain


def test_encrypt_is_not_deterministic():
    assert seal_blob('union', b'same') != seal_blob('union', b'same')


def test_other_material_cannot_decrypt():
    blob = seal_blob('union-a', b'voice')
    failed = False
    try:
        open_blob('union-b', blob)
    except ValueError:
        failed = True
    assert failed


def test_empty_material_rejected():
    failed = False
    try:
        seal_blob('', b'voice')
    except ValueError:
        failed = True
    assert failed


def test_union_fingerprint_is_deterministic_aes():
    unionid = 'oUnionIdExampleValue'
    first = union_fingerprint(unionid)
    second = union_fingerprint(unionid)
    assert first == second
    assert is_union_fingerprint(first)
    assert first.startswith(UNION_FP_PREFIX)
    assert unionid not in first
    assert union_fingerprint('other-union') != first
    assert union_lookup(unionid) == union_lookup(unionid)
    assert union_lookup(unionid) != first


def test_phone_seal_hides_plaintext_and_roundtrips():
    number = '13800000001'
    sealed = seal_phone('union-id', number)
    assert number not in sealed
    assert open_phone('union-id', sealed) == number
    failed = False
    try:
        open_phone('other-union', sealed)
    except ValueError:
        failed = True
    assert failed


def test_json_seal_roundtrip():
    blob = seal_json('union-id', {'value_min': 1996, 'value_text': '北京'})
    assert open_json('union-id', blob)['value_text'] == '北京'
    assert seal_json_or_none('', {'value_text': '北京'}) is None
    assert open_json_or_none('other', blob) is None


def test_empty_plain_rejected():
    failed = False
    try:
        seal_blob('union', b'')
    except ValueError:
        failed = True
    assert failed


def test_legacy_encrypt_decrypt_helpers():
    nonce, cipher = encrypt('union', b'data')
    assert decrypt('union', nonce, cipher) == b'data'


def test_pack_legacy_nonce_cipher_roundtrips_via_open_blob():
    nonce, cipher = encrypt('union', b'legacy')
    blob = pack_legacy_nonce_cipher(nonce, cipher)
    assert len(blob) > AES_NONCE_BYTES
    assert open_blob('union', blob) == b'legacy'
