#! /usr/bin/env python
# -*- coding: utf-8 -*-
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from service.identity.assertion import IdentityAssertion
from service.identity.registry import get_provider
from service.identity.wechat_session import (
    WX_FAIL_BLOCKED,
    WX_FAIL_CODE_INVALID,
    WX_FAIL_CODE_USED,
    WX_FAIL_ERRCODE,
    WX_FAIL_NETWORK,
    WX_FAIL_NO_OPENID,
    WX_FAIL_RATE_LIMIT,
    interpret_wechat_session,
    parse_wechat_session,
    wx_errcode_kind,
)
from service.sensitive.purpose import purpose_accepted
from util.const.identity import PROVIDER_NATIONAL_NETWORK, PROVIDER_WECHAT
from util.session_payload import session_payload
from util.wx_mini import summarize_session_payload


def test_session_has_no_identity_secret():
    payload = session_payload(7, 'sign-secret')
    assert set(payload) == {'secret', 'id'}
    assert payload['id'] == 7


def test_parse_wechat_session_uses_openid_as_secret():
    item = parse_wechat_session({
        'openid': 'openid-1',
        'unionid': 'union-ignored',
        'session_key': 'session-key',
    })
    assert item.provider == PROVIDER_WECHAT
    assert item.account_key == 'openid-1'
    assert item.secret_material == 'openid-1'
    assert 'openid-1' not in repr(item)
    assert 'session-key' not in repr(item)


def test_summarize_session_payload_hides_secrets():
    summary = summarize_session_payload({
        'openid': 'openid-1',
        'unionid': 'union-secret',
        'session_key': 'session-key',
        'errcode': 0,
    })
    assert 'openid-1' not in summary
    assert 'union-secret' not in summary
    assert 'session-key' not in summary
    assert 'openidLen=8' in summary
    assert 'unionidLen=12' in summary
    assert 'hasSessionKey=True' in summary
    assert summarize_session_payload(None) == 'type=NoneType'
    assert 'openidLen=0' in summarize_session_payload({})


def test_parse_accepts_openid_without_unionid():
    item = parse_wechat_session({'openid': 'openid-1'})
    assert item.account_key == 'openid-1'
    assert item.secret_material == 'openid-1'
    assertion, fail_kind, errcode = interpret_wechat_session({'openid': 'openid-1'})
    assert assertion.secret_material == 'openid-1'
    assert fail_kind is None
    assert errcode is None


def test_parse_rejects_incomplete_session():
    assert parse_wechat_session({'errcode': 40029, 'errmsg': 'invalid code'}) is None
    assert parse_wechat_session({}) is None
    assert parse_wechat_session(None) is None
    assertion, fail_kind, errcode = interpret_wechat_session(
        {'errcode': 40163, 'errmsg': 'code been used'},
    )
    assert assertion is None
    assert fail_kind == WX_FAIL_CODE_USED
    assert errcode == 40163
    assert wx_errcode_kind(40163) == WX_FAIL_CODE_USED
    assert wx_errcode_kind(40029) == WX_FAIL_CODE_INVALID
    assert wx_errcode_kind(45011) == WX_FAIL_RATE_LIMIT
    assert wx_errcode_kind(40226) == WX_FAIL_BLOCKED
    assert wx_errcode_kind(99999) == WX_FAIL_ERRCODE
    assert wx_errcode_kind(None) == WX_FAIL_ERRCODE


def test_parse_accepts_errcode_zero_as_success():
    payload = {'errcode': 0, 'openid': 'openid-1'}
    item = parse_wechat_session(payload)
    assert item.account_key == 'openid-1'
    assert item.secret_material == 'openid-1'
    as_text = parse_wechat_session({'errcode': '0', 'openid': 'openid-2'})
    assert as_text.account_key == 'openid-2'
    assertion, fail_kind, errcode = interpret_wechat_session(payload)
    assert assertion.account_key == 'openid-1'
    assert fail_kind is None
    assert errcode is None


def test_parse_rejects_missing_openid():
    assertion, fail_kind, errcode = interpret_wechat_session({'session_key': 'x'})
    assert assertion is None
    assert fail_kind == WX_FAIL_NO_OPENID
    assert errcode is None


def test_login_maps_wechat_fail_to_specific_response():
    from handler.user.login import response_for_wx_fail
    from util.const.response import (
        RESP_WX_AUTH_FAILED,
        RESP_WX_BLOCKED,
        RESP_WX_CODE_INVALID,
        RESP_WX_CODE_USED,
        RESP_WX_NETWORK,
        RESP_WX_RATE_LIMIT,
    )

    assert response_for_wx_fail(WX_FAIL_NO_OPENID) == RESP_WX_AUTH_FAILED
    assert response_for_wx_fail(WX_FAIL_NETWORK) == RESP_WX_NETWORK
    assert response_for_wx_fail(WX_FAIL_CODE_USED) == RESP_WX_CODE_USED
    assert response_for_wx_fail(WX_FAIL_CODE_INVALID) == RESP_WX_CODE_INVALID
    assert response_for_wx_fail(WX_FAIL_RATE_LIMIT) == RESP_WX_RATE_LIMIT
    assert response_for_wx_fail(WX_FAIL_BLOCKED) == RESP_WX_BLOCKED
    assert response_for_wx_fail(WX_FAIL_ERRCODE) == RESP_WX_AUTH_FAILED
    assert response_for_wx_fail('unknown') == RESP_WX_AUTH_FAILED


def test_assertion_repr_hides_secret():
    item = IdentityAssertion(PROVIDER_WECHAT, 'openid-1', 'openid-1')
    assert repr(item) == 'IdentityAssertion(provider=%s)' % PROVIDER_WECHAT


def test_unknown_provider_rejected():
    assert PROVIDER_NATIONAL_NETWORK != PROVIDER_WECHAT
    assert get_provider('unknown') is None


def test_reveal_requires_purpose():
    assert purpose_accepted('') is False
    assert purpose_accepted('查') is False
    assert purpose_accepted('协助核查原始语音') is True
