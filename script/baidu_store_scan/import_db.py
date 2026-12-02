#! /usr/bin/env python
# -*- coding: utf-8 -*-
"""把 pois.jsonl 写入 MySQL address（含品牌图、region）。"""
import json
import logging
import os

from script.baidu_store_scan.constants import DEFAULT_POIS_PATH
from script.brand_place_exclude import is_excluded_brand_place
from script.brand_store_name import brand_display_name
from script.osm_store_import import (
    BRANDS,
    DESCRIPTION_LIMIT,
    NAME_LIMIT,
    AddressWriter,
    Store,
    clip,
)

logger = logging.getLogger("baidu_store_scan.import_db")

BRAND_BY_KEYWORD = {brand.keyword: brand for brand in BRANDS}


def brand_for_query(query):
    text = (query or "").strip()
    if text in BRAND_BY_KEYWORD:
        return BRAND_BY_KEYWORD[text]
    for brand in BRANDS:
        if brand.keyword in text:
            return brand
    return None


def poi_to_store(poi):
    if not poi:
        return None
    query = (poi.get("query") or "").strip()
    brand = brand_for_query(query)
    if brand is None:
        logger.warning("跳过未知品牌 query=%s name=%s", query, poi.get("name"))
        return None
    name = (poi.get("name") or "").strip()
    address = (poi.get("address") or "").strip()
    if is_excluded_brand_place(name, address):
        logger.info("入库跳过非堂食 name=%s address=%s", name, address)
        return None
    longitude = poi.get("longitude")
    latitude = poi.get("latitude")
    if longitude is None or latitude is None:
        logger.warning("入库跳过无坐标 name=%s", name)
        return None
    province = (poi.get("province") or "").strip()
    city = (poi.get("city") or "").strip()
    area = (poi.get("area") or "").strip()
    display = brand_display_name(
        brand.keyword,
        name,
        street=address,
        area=area,
        city=city,
    )
    description = clip(address or " ".join(part for part in (province, city, area) if part), DESCRIPTION_LIMIT)
    return Store(
        name=clip(display, NAME_LIMIT),
        description=description,
        province=province,
        city=city or province,
        area=area,
        longitude=float(longitude),
        latitude=float(latitude),
        image=brand.image,
    )


def iter_pois(path):
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            yield json.loads(line)


def import_poi_rows(pois, writer):
    """把一批 POI 增量写入 address；有 region_id 则直挂，否则按省市区匹配。返回 (inserted, candidates, skipped)。"""
    if not pois:
        return 0, 0, 0
    bound = []
    unbound = []
    skipped = 0
    for poi in pois:
        store = poi_to_store(poi)
        if store is None:
            skipped += 1
            continue
        region_id = poi.get("region_id")
        if region_id is not None:
            bound.append((store, int(region_id)))
        else:
            unbound.append(store)
    inserted = 0
    if bound:
        inserted += writer.insert_bound_stores(bound)
    if unbound:
        inserted += writer.insert_stores(unbound)
    logger.info(
        "增量入库 candidates=%s inserted=%s skipped=%s bound=%s",
        len(bound) + len(unbound), inserted, skipped, len(bound),
    )
    return inserted, len(bound) + len(unbound), skipped


def import_pois_to_db(pois_path=DEFAULT_POIS_PATH, writer=None):
    """从 jsonl 补录入库。返回 (inserted, candidates, skipped)。"""
    owns_writer = writer is None
    if owns_writer:
        writer = AddressWriter.connect()
    try:
        return import_poi_rows(list(iter_pois(pois_path)), writer)
    finally:
        if owns_writer:
            writer.close()


def count_poi_lines(pois_path):
    if not os.path.exists(pois_path):
        return 0
    with open(pois_path, encoding="utf-8") as handle:
        return sum(1 for line in handle if line.strip())
