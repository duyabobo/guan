#! /usr/bin/env python
# -*- coding: utf-8 -*-
import logging

from tornado import gen

from service.identity.wechat_session import WX_FAIL_INVALID, interpret_wechat_session
from util.const.identity import PROVIDER_WECHAT
from util.wx_mini import WxHelper

logger = logging.getLogger(__name__)


class WechatIdentityProvider(object):
    code = PROVIDER_WECHAT

    @gen.coroutine
    def authenticate(self, credential):
        """返回 (assertion, fail_kind)。fail_kind 供登录接口展示具体原因。"""
        if not credential:
            logger.warning("微信登录缺少 code")
            raise gen.Return((None, WX_FAIL_INVALID))
        payload = yield WxHelper().codeToSession(credential)
        assertion, fail_kind, _errcode = interpret_wechat_session(payload)
        raise gen.Return((assertion, fail_kind))
