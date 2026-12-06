#! /usr/bin/env python
# -*- coding: utf-8 -*-
"""注册短信验证码。Redis 只短时保存；成功发出时记验证码，不记号码。"""
import base64
import binascii
import datetime
import logging

from service.identity.runtime_key import material_for
from service.common.phone_number import (
    PHONE_CODE_DAY_LIMIT,
    PHONE_CODE_DAY_TTL_SEC,
    PHONE_CODE_KEY,
    PHONE_CODE_MAX_TRIES,
    PHONE_CODE_RESEND_SEC,
    PHONE_CODE_TTL_SEC,
    PHONE_DAY_KEY,
    PHONE_GAP_NUMBER_KEY,
    PHONE_GAP_PASSPORT_KEY,
    PHONE_TRY_KEY,
    bind_code,
    mainland_mobile,
    new_bind_code,
    same_bind_code,
    saved_token,
)
from util.const.identity import PURPOSE_PHONE_CODE
from util.encode import md5_hex
from util.redis_conn import decode_redis_value, redisConn
from util.sensitive_cipher import open_text_or_none, pack_legacy_nonce_cipher, seal_bytes_or_none, unpack_token
from util.aliyun_sms import send_verify_code, verify_configured

logger = logging.getLogger(__name__)


class PhoneCodeService(object):

    def send(self, passport_id, raw_phone):
        number = mainland_mobile(raw_phone)
        if not passport_id or not number:
            logger.info("验证码未发出 passport=%s", passport_id)
            return 'invalid'
        if not verify_configured():
            logger.info("验证码未发出 passport=%s 未配置短信", passport_id)
            return 'unconfigured'
        if not _reserve_gap(passport_id, number):
            logger.info("验证码发送过快 passport=%s", passport_id)
            return 'soon'
        if not _reserve_day(passport_id):
            _release_gap(passport_id, number)
            logger.info("验证码日限额已满 passport=%s", passport_id)
            return 'day_limit'
        code = new_bind_code()
        sent = send_verify_code(number, code)
        if not sent:
            _release_send_holds(passport_id, number)
            logger.info("验证码发送失败 passport=%s", passport_id)
            return 'unconfigured'
        if not _store_token(passport_id, number, code):
            _release_send_holds(passport_id, number)
            return 'invalid'
        redisConn.delete(PHONE_TRY_KEY % passport_id)  # 新验证码重新计试错次数
        logger.info("验证码已发出 passport=%s code=%s", passport_id, code)
        return ''

    def take(self, passport_id, raw_phone, raw_code):
        number = mainland_mobile(raw_phone)
        code = bind_code(raw_code)
        if not passport_id or not number or not code:
            logger.info("验证码不正确 passport=%s", passport_id)
            return ''
        if _tries_exhausted(passport_id):
            return ''
        saved = _load_token(passport_id)
        if not same_bind_code(saved, number, code):
            logger.info("验证码不正确 passport=%s", passport_id)
            return ''
        redisConn.delete(PHONE_CODE_KEY % passport_id, PHONE_TRY_KEY % passport_id)
        return number


def _tries_exhausted(passport_id):
    """验证码只有 4 位，必须限制试错次数，否则可以在有效期内枚举。超限后作废验证码。"""
    try_key = PHONE_TRY_KEY % passport_id
    pipe = redisConn.pipeline()
    pipe.incr(try_key)
    pipe.expire(try_key, PHONE_CODE_TTL_SEC)
    tries, _ = pipe.execute()
    if tries <= PHONE_CODE_MAX_TRIES:
        return False
    redisConn.delete(PHONE_CODE_KEY % passport_id)
    logger.warning("验证码试错次数超限，已作废 passport=%s tries=%s", passport_id, tries)
    return True


def _store_token(passport_id, number, code):
    material = material_for(passport_id, PURPOSE_PHONE_CODE)
    if not material:
        logger.info("验证码未保存，运行时没有身份密钥 passport=%s", passport_id)
        return False
    blob = seal_bytes_or_none(material, saved_token(number, code).encode('utf-8'))
    if blob is None:
        logger.info("验证码未保存，加密失败 passport=%s", passport_id)
        return False
    redisConn.set(
        PHONE_CODE_KEY % passport_id,
        base64.b64encode(blob).decode('ascii'),
        ex=PHONE_CODE_TTL_SEC,
    )
    return True


def _load_token(passport_id):
    material = material_for(passport_id, PURPOSE_PHONE_CODE)
    saved = decode_redis_value(redisConn.get(PHONE_CODE_KEY % passport_id))
    if not material or not saved:
        return ''
    blob = _token_blob(saved)
    if not blob:
        return ''
    text = open_text_or_none(material, blob)
    if text is None:
        logger.info("验证码解不开 passport=%s", passport_id)
        return ''
    return text


def _token_blob(saved):
    try:
        return base64.b64decode(saved, validate=True)
    except (ValueError, TypeError, binascii.Error):
        nonce, cipher = unpack_token(saved)
        if not nonce or not cipher:
            return b''
        return pack_legacy_nonce_cipher(nonce, cipher)


def _reserve_gap(passport_id, number):
    passport_key = PHONE_GAP_PASSPORT_KEY % passport_id
    number_key = PHONE_GAP_NUMBER_KEY % md5_hex(number)
    if not redisConn.set(passport_key, 1, nx=True, ex=PHONE_CODE_RESEND_SEC):
        return False
    if not redisConn.set(number_key, 1, nx=True, ex=PHONE_CODE_RESEND_SEC):
        redisConn.delete(passport_key)
        return False
    return True


def _release_gap(passport_id, number):
    redisConn.delete(PHONE_GAP_PASSPORT_KEY % passport_id)
    redisConn.delete(PHONE_GAP_NUMBER_KEY % md5_hex(number))


def _day_key(passport_id):
    return PHONE_DAY_KEY % (passport_id, datetime.date.today().isoformat())


def _reserve_day(passport_id):
    """按自然日占用一条发送名额；超限立即退回，避免空占。"""
    key = _day_key(passport_id)
    count = redisConn.incr(key)
    if count == 1:
        redisConn.expire(key, PHONE_CODE_DAY_TTL_SEC)
    if count <= PHONE_CODE_DAY_LIMIT:
        return True
    redisConn.decr(key)
    return False


def _release_day(passport_id):
    key = _day_key(passport_id)
    count = int(decode_redis_value(redisConn.get(key)) or 0)
    if count > 0:
        redisConn.decr(key)


def _release_send_holds(passport_id, number):
    _release_day(passport_id)
    _release_gap(passport_id, number)
