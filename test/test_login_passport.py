#! /usr/bin/env python
# -*- coding: utf-8 -*-
"""登录找回和手机号密文。不连真实数据库。"""
from service.identity.assertion import IdentityAssertion
from service.identity.runtime_key import unique_passport_ids
from service.login import LoginService
from service.phone_bind import PhoneBindService
from service import phone_bind
from util.const.identity import PROVIDER_NATIONAL_NETWORK, PROVIDER_WECHAT, RUNTIME_OPENID_KEY
from util.redis_conn import decode_redis_value, redisConn
from util.sensitive_cipher import (
    open_phone,
    open_phone_or_none,
    open_text_or_none,
    openid_fingerprint,
    seal_bytes_or_none,
)


class _Passport(object):

    def __init__(self, passport_id, openid_encry=''):
        self.id = passport_id
        self.openid_encry = openid_encry


def _assertion(material='openid-secret', openid='openid-secret', provider=PROVIDER_WECHAT):
    return IdentityAssertion(provider, openid, material)


def _patch_login(monkeypatch, by_key, created, bound=False):
    import service.login as login_mod

    def get_by_openid_key(openid_key):
        return by_key.get(openid_key)

    def add_with_openid_key(openid_key):
        passport = _Passport(8 + len(created), openid_key)
        created.append((openid_key, passport.id))
        by_key[openid_key] = passport
        return passport

    monkeypatch.setattr(login_mod.PassportModel, 'get_by_openid_key', staticmethod(get_by_openid_key))
    monkeypatch.setattr(login_mod.PassportModel, 'add_with_openid_key', staticmethod(add_with_openid_key))
    monkeypatch.setattr(login_mod.PhoneBindService, 'bound', lambda self, passport_id: bound)


def test_existing_fingerprint_reuses_passport_and_keeps_plain_openid_in_redis(monkeypatch):
    fingerprint = openid_fingerprint('openid-secret')
    existing = _Passport(7, fingerprint)
    by_key = {fingerprint: existing}
    created = []
    _patch_login(monkeypatch, by_key, created, bound=True)
    logged = LoginService().login(_assertion())
    assert logged[2] == 'openid-secret'
    assert logged[3] is True
    assert logged[4] == 7
    assert created == []
    stored = decode_redis_value(redisConn.get(RUNTIME_OPENID_KEY % 7))
    assert stored == 'openid-secret'
    assert fingerprint not in stored


def test_new_login_stores_fingerprint(monkeypatch):
    by_key = {}
    created = []
    _patch_login(monkeypatch, by_key, created)
    logged = LoginService().login(_assertion())
    openid_key, passport_id = created[0]
    assert openid_key == openid_fingerprint('openid-secret')
    assert 'openid-secret' not in openid_key
    assert logged[4] == passport_id


def test_new_login_national_network_has_empty_openid(monkeypatch):
    by_key = {}
    created = []
    _patch_login(monkeypatch, by_key, created)
    other = LoginService().login(
        _assertion(material='openid-c', openid='openid-c', provider=PROVIDER_NATIONAL_NETWORK),
    )
    assert other[2] == ''


def test_login_without_secret_material_does_not_create_passport(monkeypatch):
    created = []
    _patch_login(monkeypatch, {}, created)
    assert LoginService().login(_assertion(material='')) is None
    assert created == []


def test_phone_bind_writes_cipher_and_bound_reads_it(monkeypatch):
    saved = {}

    from service.phone_code import PhoneCodeService
    monkeypatch.setattr(
        PhoneCodeService, 'take',
        lambda self, passport_id, phone, code: '13800138000' if code == '123456' else '',
    )
    monkeypatch.setattr(phone_bind, 'material_for', lambda passport_id, purpose: 'openid-secret')
    monkeypatch.setattr(phone_bind.PassportModel, 'save_phone', staticmethod(lambda passport_id, sealed: saved.update({passport_id: sealed}) or True))
    monkeypatch.setattr(phone_bind.PassportModel, 'phone_cipher', staticmethod(lambda passport_id: saved.get(passport_id, '')))

    service = PhoneBindService()
    assert service.bind(7, '13800138000', '000000') is False
    assert service.bind(7, '13800138000', '123456') is True
    sealed = saved[7]
    assert '13800138000' not in sealed
    assert open_phone('openid-secret', sealed) == '13800138000'
    assert service.bound(7) is True
    assert service.bound(0) is False

    monkeypatch.setattr(phone_bind, 'material_for', lambda passport_id, purpose: '')
    assert service.bind(7, '13800138000', '123456') is False


def test_unique_passport_ids_drop_empty_and_duplicates():
    assert unique_passport_ids([0, 1, '1', None, 2, 2]) == [1, 2]
    assert unique_passport_ids([]) == []


def test_runtime_seal_helpers_reject_missing_material_and_wrong_key():
    blob = seal_bytes_or_none('openid-a', b'plain')
    assert blob is not None
    assert open_text_or_none('openid-a', blob) == 'plain'
    assert open_text_or_none('openid-b', blob) is None
    assert seal_bytes_or_none('', b'plain') is None
    assert open_phone_or_none('', 'not-a-seal') is None
