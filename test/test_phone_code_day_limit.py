#! /usr/bin/env python
# -*- coding: utf-8 -*-
import datetime

from service import phone_code
from service.common.phone_number import PHONE_CODE_DAY_LIMIT, PHONE_DAY_KEY
from service.phone_code import PhoneCodeService
from util.redis_conn import redisConn

PASSPORT_ID = 7
OTHER_PASSPORT_ID = 8
PHONE = '13800138000'
MOCK_CODE = '1234'


def _ready_to_send(monkeypatch, sent=True, stored=True):
    monkeypatch.setattr(phone_code, 'verify_configured', lambda: True)
    monkeypatch.setattr(phone_code, 'send_verify_code', lambda number, code: sent)
    monkeypatch.setattr(phone_code, '_store_token', lambda passport_id, number, code: stored)
    monkeypatch.setattr(phone_code, 'new_bind_code', lambda: MOCK_CODE)


def _clear_gap(passport_id, number=PHONE):
    phone_code._release_gap(passport_id, number)


def test_send_logs_code_not_phone(monkeypatch, caplog):
    _ready_to_send(monkeypatch)
    with caplog.at_level('INFO', logger='service.phone_code'):
        assert PhoneCodeService().send(PASSPORT_ID, PHONE) == ''
    assert ('code=%s' % MOCK_CODE) in caplog.text
    assert PHONE not in caplog.text


def test_failed_send_does_not_log_code(monkeypatch, caplog):
    _ready_to_send(monkeypatch, sent=False)
    with caplog.at_level('INFO', logger='service.phone_code'):
        assert PhoneCodeService().send(PASSPORT_ID, PHONE) == 'unconfigured'
    assert 'code=' not in caplog.text


def test_day_limit_blocks_after_ten_sends(monkeypatch):
    _ready_to_send(monkeypatch)
    service = PhoneCodeService()
    for _ in range(PHONE_CODE_DAY_LIMIT):
        _clear_gap(PASSPORT_ID)
        assert service.send(PASSPORT_ID, PHONE) == ''
    _clear_gap(PASSPORT_ID)
    assert service.send(PASSPORT_ID, PHONE) == 'day_limit'


def test_failed_send_does_not_consume_day_quota(monkeypatch):
    _ready_to_send(monkeypatch, sent=False)
    service = PhoneCodeService()
    for _ in range(PHONE_CODE_DAY_LIMIT):
        _clear_gap(PASSPORT_ID)
        assert service.send(PASSPORT_ID, PHONE) == 'unconfigured'
    _ready_to_send(monkeypatch, sent=True)
    _clear_gap(PASSPORT_ID)
    assert service.send(PASSPORT_ID, PHONE) == ''


def test_store_failure_does_not_consume_day_quota(monkeypatch):
    _ready_to_send(monkeypatch, stored=False)
    service = PhoneCodeService()
    for _ in range(PHONE_CODE_DAY_LIMIT):
        _clear_gap(PASSPORT_ID)
        assert service.send(PASSPORT_ID, PHONE) == 'invalid'
    _ready_to_send(monkeypatch, stored=True)
    _clear_gap(PASSPORT_ID)
    assert service.send(PASSPORT_ID, PHONE) == ''


def test_day_limit_is_per_passport(monkeypatch):
    _ready_to_send(monkeypatch)
    service = PhoneCodeService()
    for _ in range(PHONE_CODE_DAY_LIMIT):
        _clear_gap(PASSPORT_ID)
        assert service.send(PASSPORT_ID, PHONE) == ''
    _clear_gap(OTHER_PASSPORT_ID)
    assert service.send(OTHER_PASSPORT_ID, PHONE) == ''


def test_day_key_includes_passport_and_date():
    key = phone_code._day_key(PASSPORT_ID)
    assert key == PHONE_DAY_KEY % (PASSPORT_ID, datetime.date.today().isoformat())
    assert redisConn.get(key) is None
