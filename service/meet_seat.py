#! /usr/bin/env python
# -*- coding: utf-8 -*-
"""按 activity.boy/girl_passport_id 查某人参与的场次。"""
from model.activity import ActivityModel
from util.ctx import getDbSession
from sqlalchemy.sql import or_


def activity_ids_by_passport(passport_ids):
    ids = [int(passport_id) for passport_id in passport_ids or [] if passport_id]
    if not ids:
        return {}
    rows = getDbSession().query(
        ActivityModel.id, ActivityModel.boy_passport_id, ActivityModel.girl_passport_id,
    ).filter(
        or_(
            ActivityModel.boy_passport_id.in_(ids),
            ActivityModel.girl_passport_id.in_(ids),
        )
    ).all()
    found = {passport_id: [] for passport_id in ids}
    for activity_id, boy_id, girl_id in rows:
        if boy_id in found and activity_id not in found[boy_id]:
            found[boy_id].append(activity_id)
        if girl_id in found and activity_id not in found[girl_id]:
            found[girl_id].append(activity_id)
    return found


def activity_ids_of(passport_id):
    if not passport_id:
        return []
    return activity_ids_by_passport([passport_id]).get(int(passport_id), [])
