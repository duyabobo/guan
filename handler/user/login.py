#!/usr/bin/env python
# coding=utf-8
# __author__ = ‘duyabo‘
# __created_at__ = '2020/1/1'
import logging

from tornado import gen

from handler.basehandler import BaseHandler
from ral.passport import delSession
from service.identity.registry import get_provider
from service.identity.wechat_session import (
    WX_FAIL_BLOCKED,
    WX_FAIL_CODE_INVALID,
    WX_FAIL_CODE_USED,
    WX_FAIL_ERRCODE,
    WX_FAIL_INVALID,
    WX_FAIL_NO_OPENID,
    WX_FAIL_NO_UNIONID,
    WX_FAIL_RATE_LIMIT,
)
from service.login import LoginService
from util.const.identity import PROVIDER_WECHAT
from util.const.response import (
    RESP_IDENTITY_INCOMPLETE,
    RESP_LOGIN_SAVE_FAILED,
    RESP_NEED_LOGIN,
    RESP_WX_AUTH_FAILED,
    RESP_WX_BLOCKED,
    RESP_WX_CODE_INVALID,
    RESP_WX_CODE_USED,
    RESP_WX_NO_UNIONID,
    RESP_WX_RATE_LIMIT,
)
from util.monitor import superMonitor, Response, superGenMonitor

logger = logging.getLogger(__name__)

_WX_FAIL_RESP = {
    WX_FAIL_CODE_USED: RESP_WX_CODE_USED,
    WX_FAIL_CODE_INVALID: RESP_WX_CODE_INVALID,
    WX_FAIL_RATE_LIMIT: RESP_WX_RATE_LIMIT,
    WX_FAIL_BLOCKED: RESP_WX_BLOCKED,
    WX_FAIL_NO_UNIONID: RESP_WX_NO_UNIONID,
    WX_FAIL_NO_OPENID: RESP_WX_AUTH_FAILED,
    WX_FAIL_INVALID: RESP_WX_AUTH_FAILED,
    WX_FAIL_ERRCODE: RESP_WX_AUTH_FAILED,
}


def response_for_wx_fail(fail_kind):
    return _WX_FAIL_RESP.get(fail_kind, RESP_WX_AUTH_FAILED)


class LoginHandler(BaseHandler):
    __model__ = ''

    @superGenMonitor
    @gen.coroutine
    def get(self, *args, **kwargs):
        """只接受微信登录。身份以微信 jscode2session 的返回为准，不采信调用方自称的身份。"""
        asked = self.getRequestParameter('provider', PROVIDER_WECHAT)
        if asked != PROVIDER_WECHAT:
            logger.warning("拒绝非微信登录 provider=%s", asked)
        provider = get_provider(PROVIDER_WECHAT)
        if not provider:
            raise gen.Return(Response(msg=RESP_NEED_LOGIN))

        code = self.getRequestParameter('code')
        if not code:
            logger.warning(
                "登录请求没有微信 code method=%s queryLen=%s bodyLen=%s",
                self.request.method,
                len(self.request.query or ''),
                len(self.request.body or b''),
            )
            raise gen.Return(Response(msg=RESP_IDENTITY_INCOMPLETE))
        code_len = len(code)
        logger.info(
            "收到微信登录 method=%s codeLen=%s remoteIp=%s",
            self.request.method, code_len, self.request.remote_ip,
        )
        assertion, fail_kind = yield provider.authenticate(code)
        if not assertion:
            msg = response_for_wx_fail(fail_kind)
            logger.warning(
                "登录拒绝 codeLen=%s fail=%s respCode=%s respMsg=%s",
                code_len, fail_kind or '', msg.get('code'), msg.get('errMsg'),
            )
            raise gen.Return(Response(msg=msg))

        logged = LoginService().login(assertion)
        if not logged:
            logger.warning("登录落库或写入运行时身份失败")
            raise gen.Return(Response(msg=RESP_LOGIN_SAVE_FAILED))
        access_token, sign_secret, openid, phone_bound, passport_id = logged
        logger.info(
            "登录成功 passport=%s phoneBound=%s accessTokenLen=%s",
            passport_id, phone_bound, len(access_token or ''),
        )
        data = {
            'accessToken': access_token,
            'secret': sign_secret,
            'phoneBound': phone_bound,
            'passportId': passport_id,
        }
        if openid:
            data['openid'] = openid
        raise gen.Return(Response(data=data))

    # 小程序把 code 放在 JSON 请求体里提交，和 GET 走同一段登录。
    post = get

    @superMonitor
    def put(self, *args, **kwargs):
        """用户退出登录"""
        delSession(self.accessToken)
        return Response()
