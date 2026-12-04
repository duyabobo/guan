#! /usr/bin/env python
# -*- coding: utf-8 -*-
import logging

from model.passport import PassportModel
from ral.passport import putSession
from service import BaseService
from service.identity.runtime_key import put_unionid
from service.phone_bind import PhoneBindService
from util.const.identity import PROVIDER_WECHAT
from util.encode import generate_access_token
from util.sensitive_cipher import union_fingerprint, union_lookup

logger = logging.getLogger(__name__)


class LoginService(BaseService):

    def login(self, assertion):
        """登录只把通行证放进会话。真实 unionid 只进 Redis，库里只留 AES fingerprint。"""
        passport = self._passport_for(assertion)
        if not passport:
            logger.warning("登录未创建或找到通行证 provider=%s", assertion.provider)
            return None
        if not put_unionid(passport.id, assertion.secret_material):
            logger.warning("登录写入运行时身份失败 passport=%s", passport.id)
            return None
        logger.info(
            "登录完成，身份查找值已落在通行证上 passport=%s provider=%s",
            passport.id,
            assertion.provider,
        )
        access_token = generate_access_token(passport.id)
        sign_secret = putSession(access_token, passport.id)
        openid = assertion.account_key if assertion.provider == PROVIDER_WECHAT else ''
        phone_bound = PhoneBindService().bound(passport.id)
        return access_token, sign_secret, openid, phone_bound, passport.id

    def _passport_for(self, assertion):
        material = assertion.secret_material
        if not material:
            logger.info("身份提供方没有密钥材料 provider=%s", assertion.provider)
            return None
        fingerprint = union_fingerprint(material)
        passport = PassportModel.get_by_union_key(fingerprint)
        if passport:
            return passport
        passport = PassportModel.get_by_union_key(union_lookup(material))
        if passport:
            PassportModel.rewrite_union_key(passport.id, fingerprint)
            passport.unionid = fingerprint
            logger.info("已把旧 HMAC 查找值改成 AES fingerprint passport=%s", passport.id)
            return passport
        return PassportModel.add_with_union_key(fingerprint)
