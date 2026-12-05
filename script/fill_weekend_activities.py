#! /usr/bin/env python
# -*- coding: utf-8 -*-
"""每天按 address 表补周末上午活动。

时段由 weekend_slot_times（SUPPLY_HORIZON_DAYS 窗口内周六上午）算出；
已有同地点同时段则跳过。
供给对象：status 有效且 img_obj_name 落在品牌门店前缀下的地址（导入脚本写入）；
不在此脚本配置品牌名单。顺带下线「活动点」上残留的空场次。
"""
import datetime
import os
import sys

current_dir = os.path.dirname(os.path.realpath(__file__))
sys.path.append(os.path.dirname(current_dir))

from sqlalchemy import bindparam, text

from service.weekend_activity_supply import (
    activities_to_add,
    weekend_slot_times,
)
from util.const.match import MODEL_ACTIVITY_STATE_EMPTY, MODEL_STATUS_NO, MODEL_STATUS_YES
from util.database import SessionFactory
from util.log import offline_script_logger


BRAND_IMAGE_PREFIX = "address/brand/%"
MEETUP_POINT_NAME_SUFFIX = "%活动点"

_BRAND_ADDRESS_IDS = text(
    """
    SELECT a.id
    FROM address a
    WHERE a.status = :status
      AND a.img_obj_name LIKE :brand_image
    ORDER BY a.id
    """
)
_ACTIVITY_ROWS = text(
    """
    SELECT address_id, start_time FROM activity
    WHERE status = :status
      AND address_id IN :address_ids
      AND start_time >= :start_time
      AND start_time <= :end_time
    """
).bindparams(bindparam("address_ids", expanding=True))
_RETIRE_MEETUP_SLOTS = text(
    """
    UPDATE activity act
    INNER JOIN address a ON a.id = act.address_id
    SET act.status = :status_no
    WHERE act.status = :status_yes
      AND act.state = :empty_state
      AND a.name LIKE :meetup_name
    """
)

logger = offline_script_logger("fill_weekend_activities")


def fill_weekend_activities(session, now=None):
    now = now or datetime.datetime.now().replace(second=0, microsecond=0)
    slots = weekend_slot_times(now)
    retired_meetup = _rowcount(session.execute(_RETIRE_MEETUP_SLOTS, {
        "status_no": MODEL_STATUS_NO,
        "status_yes": MODEL_STATUS_YES,
        "empty_state": MODEL_ACTIVITY_STATE_EMPTY,
        "meetup_name": MEETUP_POINT_NAME_SUFFIX,
    }))
    logger.info("已下线空场次 meetup=%s", retired_meetup)
    address_ids = _brand_address_ids(session)
    if not address_ids:
        logger.error("没有可用的品牌门店地址，请先导入门店到 address")
        return 0
    existing = _existing_keys(session, address_ids, slots)
    missing = activities_to_add(address_ids, slots, existing)
    _insert_activities(session, missing)
    saturdays = sorted({slot.date() for slot in slots})
    logger.info(
        "周末活动供给完成 门店=%s 覆盖周六=%s 时段=%s 新场次=%s",
        len(address_ids), saturdays, len(slots), len(missing),
    )
    return len(missing)


def _brand_address_ids(session):
    rows = session.execute(_BRAND_ADDRESS_IDS, {
        "status": MODEL_STATUS_YES,
        "brand_image": BRAND_IMAGE_PREFIX,
    }).fetchall()
    return [row.id for row in rows]


def _existing_keys(session, address_ids, slots):
    if not address_ids or not slots:
        return set()
    rows = session.execute(_ACTIVITY_ROWS, {
        "status": MODEL_STATUS_YES,
        "address_ids": address_ids,
        "start_time": min(slots),
        "end_time": max(slots),
    }).fetchall()
    wanted = set(slots)
    return {
        (row.address_id, _drop_seconds(row.start_time))
        for row in rows
        if _drop_seconds(row.start_time) in wanted
    }


def _insert_activities(session, missing):
    if not missing:
        return
    session.execute(text(
        """
        INSERT INTO activity (address_id, start_time, state, status)
        VALUES (:address_id, :start_time, :state, :status)
        """
    ), [
        {
            "address_id": address_id,
            "start_time": start_time,
            "state": MODEL_ACTIVITY_STATE_EMPTY,
            "status": MODEL_STATUS_YES,
        }
        for address_id, start_time in missing
    ])


def _drop_seconds(moment):
    return moment.replace(second=0, microsecond=0)


def _rowcount(result):
    if result is None or not hasattr(result, "rowcount"):
        return 0
    return result.rowcount or 0


def main():
    with SessionFactory() as session:
        fill_weekend_activities(session)
        session.commit()


if __name__ == "__main__":
    main()
