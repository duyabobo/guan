#! /usr/bin/env python
# -*- coding: utf-8 -*-
"""根据官方三元组计算 region 表增删改计划（纯函数，便于单测）。"""
from collections import namedtuple

SyncPlan = namedtuple(
    "SyncPlan",
    "to_insert to_reactivate to_deactivate unchanged",
)


def _region_key(province, city, area):
    return ((province or "").strip(), (city or "").strip(), (area or "").strip())


def build_sync_plan(existing_rows, official_triples, deactivate_extra=False):
    """
    existing_rows: iterable of (id, province, city, area, status)
    official_triples: iterable of (province, city, area)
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
    if deactivate_extra:
        for key, rows in by_key.items():
            if key in official:
                continue
            for region_id, status in rows:
                if status:
                    to_deactivate.append(region_id)

    return SyncPlan(
        to_insert=to_insert,
        to_reactivate=to_reactivate,
        to_deactivate=sorted(to_deactivate),
        unchanged=unchanged,
    )
