#! /usr/bin/env python
# -*- coding: utf-8 -*-
"""以 MySQL region 表为扫描基准。"""
import logging

from util.const.match import MODEL_STATUS_YES

logger = logging.getLogger("baidu_store_scan.regions")

_SELECT_REGIONS = (
    "SELECT id, province, city, area FROM region WHERE status = %s ORDER BY id"
)


def load_regions(conn, city_filter=None):
    """读取有效省市区。city_filter 非空时只保留这些市名。"""
    allowed = set(city_filter or [])
    rows = []
    with conn.cursor() as cur:
        cur.execute(_SELECT_REGIONS, (MODEL_STATUS_YES,))
        for region_id, province, city, area in cur.fetchall():
            city_name = (city or "").strip()
            if not city_name:
                logger.warning("跳过无市名的 region id=%s", region_id)
                continue
            if allowed and city_name not in allowed:
                continue
            rows.append({
                "id": int(region_id),
                "province": (province or "").strip(),
                "city": city_name,
                "area": (area or "").strip(),
            })
    logger.info("加载 region 扫描范围 count=%s city_filter=%s", len(rows), sorted(allowed) or "all")
    return rows
