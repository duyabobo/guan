#! /usr/bin/env python
# -*- coding: utf-8 -*-
"""根据官方三元组计算 region 表增删改计划（纯函数，便于单测）。"""
from collections import namedtuple

SyncPlan = namedtuple(
    "SyncPlan",
    "to_insert to_reactivate to_deactivate to_purge unchanged",
)


def _region_key(province, city, area):
    return ((province or "").strip(), (city or "").strip(), (area or "").strip())


def _ids_outside_official(by_key, official, active_only=False):
    ids = []
    for key, rows in by_key.items():
        if key in official:
            continue
        for region_id, status in rows:
            if active_only and not status:
                continue
            ids.append(region_id)
    return sorted(ids)


def build_sync_plan(
    existing_rows,
    official_triples,
    deactivate_extra=False,
    purge_extra=False,
):
    """
    existing_rows: iterable of (id, province, city, area, status)
    official_triples: iterable of (province, city, area)
    purge_extra: 硬删除不在官方名单中的行（含已 status=0 的旧脏数据）
    """
    official = set(official_triples)
    by_key = {}
    for region_id, province, city, area, status in existing_rows:
        key = _region_key(province, city, area)
        by_key.setdefault(key, []).append((int(region_id), int(status)))

    to_insert = []
    to_reactivate = []
    unchanged = 0
    for key in sorted(official):
        rows = by_key.get(key) or []
        if not rows:
            to_insert.append(key)
            continue
        active = [region_id for region_id, status in rows if status]
        inactive = [region_id for region_id, status in rows if not status]
        if active:
            unchanged += len(active)
            continue
        to_reactivate.append(inactive[0])
        unchanged += len(inactive) - 1

    to_deactivate = []
    to_purge = []
    if purge_extra:
        to_purge = _ids_outside_official(by_key, official, active_only=False)
    elif deactivate_extra:
        to_deactivate = _ids_outside_official(by_key, official, active_only=True)

    return SyncPlan(
        to_insert=to_insert,
        to_reactivate=to_reactivate,
        to_deactivate=to_deactivate,
        to_purge=to_purge,
        unchanged=unchanged,
    )
