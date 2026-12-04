#! /usr/bin/env python
# -*- coding: utf-8 -*-
"""运行时明文 openid 放 Redis；库里只有 fingerprint，解不开明文。"""
import logging

from service.sensitive.purpose import purpose_accepted
from util.const.identity import RUNTIME_OPENID_KEY, RUNTIME_OPENID_TTL_SEC
from util.redis_conn import decode_redis_value, redisConn

logger = logging.getLogger(__name__)


def put_openid(passport_id, openid):
    if not passport_id or not openid:
        logger.error("拒绝写入空的运行时身份密钥 passport=%s", passport_id)
        return False
    redisConn.set(_key(passport_id), openid, ex=RUNTIME_OPENID_TTL_SEC)
    logger.info("运行时身份密钥已写入 passport=%s", passport_id)
    return True


def has_openid(passport_id):
    if not passport_id:
        return False
    return bool(redisConn.exists(_key(passport_id)))


def touch_openid(passport_id):
    if passport_id:
        redisConn.expire(_key(passport_id), RUNTIME_OPENID_TTL_SEC)


def unique_passport_ids(passport_ids):
    ids = []
    seen = set()
    for passport_id in passport_ids or []:
        if not passport_id:
            continue
        number = int(passport_id)
        if number in seen:
            continue
        seen.add(number)
        ids.append(number)
    return ids


def material_for(passport_id, purpose):
    found = materials_for([passport_id], purpose)
    return found.get(int(passport_id or 0), '')


def materials_for(passport_ids, purpose):
    """一次取回。调用方必须带用途。值不写日志。"""
    if not purpose_accepted(purpose):
        logger.error("拒绝无用途读取运行时身份密钥")
        return {}
    ids = unique_passport_ids(passport_ids)
    if not ids:
        return {}
    logger.info("读取运行时身份密钥 purpose=%s count=%s", purpose.strip(), len(ids))
    values = redisConn.mget([_key(passport_id) for passport_id in ids])
    found = {}
    for passport_id, value in zip(ids, values):
        text = decode_redis_value(value)
        if text:
            found[passport_id] = text
    return found


def _key(passport_id):
    return RUNTIME_OPENID_KEY % int(passport_id)
