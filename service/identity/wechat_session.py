#! /usr/bin/env python
# -*- coding: utf-8 -*-
import logging

from service.identity.assertion import IdentityAssertion
from util.const.identity import PROVIDER_WECHAT

logger = logging.getLogger(__name__)

WX_FAIL_INVALID = 'invalid'
WX_FAIL_NO_OPENID = 'no_openid'
WX_FAIL_NETWORK = 'network'
WX_FAIL_CODE_USED = 'code_used'
WX_FAIL_CODE_INVALID = 'code_invalid'
WX_FAIL_RATE_LIMIT = 'rate_limit'
WX_FAIL_BLOCKED = 'blocked'
WX_FAIL_ERRCODE = 'errcode'

_WX_CODE_USED = 40163
_WX_CODE_INVALID = 40029
_WX_RATE_LIMIT = 45011
_WX_CODE_BLOCKED = 40226

_ERRCODE_FAIL_KIND = {
    _WX_CODE_USED: WX_FAIL_CODE_USED,
    _WX_CODE_INVALID: WX_FAIL_CODE_INVALID,
    _WX_RATE_LIMIT: WX_FAIL_RATE_LIMIT,
    _WX_CODE_BLOCKED: WX_FAIL_BLOCKED,
}


def parse_wechat_session(payload):
    """从 jscode2session 取出 openid。openid 既是账号键，也是身份密钥材料。"""
    assertion, _fail_kind, _errcode = interpret_wechat_session(payload)
    return assertion


def interpret_wechat_session(payload):
    """解析微信登录态。成功返回 (assertion, None, None)；失败返回 (None, fail_kind, errcode)。"""
    if not isinstance(payload, dict):
        logger.warning("微信登录响应无效 type=%s", type(payload).__name__)
        return None, WX_FAIL_INVALID, None
    errcode = payload.get('errcode')
    if errcode not in (None, 0, '0'):
        code = _as_int(errcode)
        fail_kind = wx_errcode_kind(code)
        logger.warning(
            "微信登录失败 fail=%s errcode=%s errmsg=%s keys=%s",
            fail_kind, errcode, payload.get('errmsg') or '', sorted(payload.keys()),
        )
        return None, fail_kind, code
    openid = (payload.get('openid') or '').strip()
    if not openid:
        logger.warning(
            "微信登录未返回 openid keys=%s errcode=%s",
            sorted(payload.keys()), errcode,
        )
        return None, WX_FAIL_NO_OPENID, None
    logger.info("微信登录态解析成功 openidLen=%s", len(openid))
    return IdentityAssertion(PROVIDER_WECHAT, openid, openid), None, None


def wx_errcode_kind(errcode):
    """把微信 errcode 归成可对用户展示的失败类别。"""
    return _ERRCODE_FAIL_KIND.get(errcode, WX_FAIL_ERRCODE)


def _as_int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None
