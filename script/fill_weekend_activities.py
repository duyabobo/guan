#! /usr/bin/env python
# -*- coding: utf-8 -*-
"""每天补一次肯德基门店的周末上午活动。

每次只补「下一周六」9:00 到 12:00（含 12:00），每半小时一场。
本周六上午已全部过点则补再下一个周六。已有同地点同时段则跳过。
门店来自已导入的 OSM 肯德基地址（img_obj_name=address/brand/kfc.png）。
仅用名称含「肯德基/KFC」的地址；裸名会规范成「肯德基(xx店)」。
"""
import datetime
import os
import sys

current_dir = os.path.dirname(os.path.realpath(__file__))
sys.path.append(os.path.dirname(current_dir))

from sqlalchemy import bindparam, text

from script.brand_store_name import brand_display_name
from service.weekend_activity_supply import (
    activities_to_add,
    weekend_slot_times,
)
from util.const.match import MODEL_ACTIVITY_STATE_EMPTY, MODEL_STATUS_NO, MODEL_STATUS_YES
from util.database import SessionFactory
from util.log import offline_script_logger


KFC_IMAGE = "address/brand/kfc.png"
KFC_NAME_ZH = "%肯德基%"
KFC_NAME_EN = "%KFC%"
MEETUP_POINT_NAME_SUFFIX = "%活动点"
KFC_BRAND = "肯德基"

_BRAND_ADDRESS_ROWS = text(
    """
    SELECT a.id, a.name, a.description, r.city, r.area
    FROM address a
    LEFT JOIN region r ON r.id = a.region_id
    WHERE a.status = :status
      AND a.img_obj_name = :img
      AND (a.name LIKE :kfc_zh OR UPPER(a.name) LIKE :kfc_en)
    ORDER BY a.id
    """
)
_RENAME_ADDRESS = text("UPDATE address SET name = :name WHERE id = :id AND status = :status")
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
_RETIRE_NON_KFC_SLOTS = text(
    """
    UPDATE activity act
    INNER JOIN address a ON a.id = act.address_id
    SET act.status = :status_no
    WHERE act.status = :status_yes
      AND act.state = :empty_state
      AND a.img_obj_name = :img
      AND a.name NOT LIKE :kfc_zh
      AND UPPER(a.name) NOT LIKE :kfc_en
    """
)

logger = offline_script_logger("fill_weekend_activities")


def fill_weekend_activities(session, now=None):
    now = now or datetime.datetime.now().replace(second=0, microsecond=0)
    slots = weekend_slot_times(now)
    retired_meetup = _retire_empty(session, _RETIRE_MEETUP_SLOTS, {
        "status_no": MODEL_STATUS_NO,
        "status_yes": MODEL_STATUS_YES,
        "empty_state": MODEL_ACTIVITY_STATE_EMPTY,
        "meetup_name": MEETUP_POINT_NAME_SUFFIX,
    })
    retired_other = _retire_empty(session, _RETIRE_NON_KFC_SLOTS, {
        "status_no": MODEL_STATUS_NO,
        "status_yes": MODEL_STATUS_YES,
        "empty_state": MODEL_ACTIVITY_STATE_EMPTY,
        "img": KFC_IMAGE,
        "kfc_zh": KFC_NAME_ZH,
        "kfc_en": KFC_NAME_EN,
    })
    logger.info(
        "已下线空场次 meetup=%s non_kfc=%s",
        retired_meetup, retired_other,
    )
    address_ids = _prepare_kfc_addresses(session)
    if not address_ids:
        logger.error("没有可用的肯德基门店，请先导入 OSM 门店")
        return 0
    existing = _existing_keys(session, address_ids, slots)
    missing = activities_to_add(address_ids, slots, existing)
    _insert_activities(session, missing)
    saturday = slots[0].date() if slots else None
    logger.info(
        "周末活动供给完成 肯德基门店=%s 下一周六=%s 时段=%s 新场次=%s",
        len(address_ids), saturday, len(slots), len(missing),
    )
    return len(missing)


def store_display_name(name, description="", city="", area=""):
    """把裸「肯德基」或劣质派生名规范成「肯德基(xx店)」。"""
    return brand_display_name(
        KFC_BRAND,
        name,
        street=description,
        area=area,
        city=city,
    )


def _prepare_kfc_addresses(session):
    rows = session.execute(_BRAND_ADDRESS_ROWS, {
        "status": MODEL_STATUS_YES,
        "img": KFC_IMAGE,
        "kfc_zh": KFC_NAME_ZH,
        "kfc_en": KFC_NAME_EN,
    }).fetchall()
    address_ids = []
    renames = []
    for row in rows:
        display = store_display_name(row.name, row.description, row.city, row.area)
        if display != row.name:
            renames.append({
                "id": row.id,
                "name": display,
                "status": MODEL_STATUS_YES,
            })
        address_ids.append(row.id)
    if renames:
        session.execute(_RENAME_ADDRESS, renames)
    return address_ids


def _retire_empty(session, statement, params):
    result = session.execute(statement, params)
    return _rowcount(result)


def _existing_keys(session, address_ids, slots):
    if not address_ids or not slots:
        return set()
    rows = session.execute(_ACTIVITY_ROWS, {
        "status": MODEL_STATUS_YES,
        "address_ids": list(address_ids),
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
