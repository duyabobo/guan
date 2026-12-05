#! /usr/bin/env python
# -*- coding: utf-8 -*-
"""用通行证上的手机号密文发阿里云通知短信。没配齐就只记日志。"""
import logging

from model.activity import ActivityModel
from model.address import AddressModel
from model.passport import PassportModel
from service.identity.runtime_key import materials_for
from util.aliyun_sms import notice_configured, send_notices
from util.const.identity import PURPOSE_PHONE_NOTIFY
from util.const.notice import notice_sms_parts
from util.sensitive_cipher import open_phone_or_none

logger = logging.getLogger(__name__)

PLACE_FALLBACK = '约定地点'


def deliver_missed(jobs):
    if not jobs:
        return []
    if not notice_configured():
        logger.info("手机兜底未发出 count=%s 未配置短信", len(jobs))
        return []
    numbers = _bound_numbers([job.passport_id for job in jobs])
    places = _place_names([job.activity_id for job in jobs])
    outbound, missing = _outbound(jobs, numbers, places)
    sent = _deliver(outbound)
    failed = len(outbound) - len(sent)
    logger.info(
        "手机兜底 sent=%s missing=%s failed=%s",
        len(sent), missing, failed,
    )
    return sent


def _bound_numbers(passport_ids):
    sealed = PassportModel.phone_ciphers(passport_ids)
    if not sealed:
        return {}
    materials = materials_for(list(sealed.keys()), PURPOSE_PHONE_NOTIFY)
    found = {}
    for passport_id, stored in sealed.items():
        number = _open_number(passport_id, stored, materials.get(passport_id, ''))
        if number:
            found[passport_id] = number
    return found


def _open_number(passport_id, stored, material):
    number = open_phone_or_none(material, stored)
    if number is None:
        if material:
            logger.info("手机兜底解密失败 passport=%s", passport_id)
        else:
            logger.info("手机兜底缺少密钥 passport=%s", passport_id)
        return ''
    return number


def _place_names(activity_ids):
    """一次查出活动门店名，避免循环里打库。"""
    activities = ActivityModel.list_by_ids(activity_ids)
    if not activities:
        return {}
    address_ids = [activity.address_id for activity in activities if activity.address_id]
    addresses = {
        address.id: (address.name or '').strip()
        for address in AddressModel.listByIds(address_ids)
    }
    return {
        activity.id: addresses.get(activity.address_id, '')
        for activity in activities
    }


def _outbound(jobs, numbers, places):
    outbound = []
    missing = 0
    for job in jobs:
        number = numbers.get(job.passport_id, '')
        if not number:
            missing += 1
            continue
        when, place, note = notice_sms_parts(
            job.scene,
            job.start_time,
            job.note,
            places.get(job.activity_id, '') or PLACE_FALLBACK,
        )
        outbound.append({
            'job': job,
            'phone': number,
            'when': when,
            'place': place,
            'note': note,
        })
    return outbound, missing


def _deliver(outbound):
    if not outbound:
        return []
    return [item['job'] for item in send_notices(outbound)]
