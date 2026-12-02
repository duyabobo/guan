#! /usr/bin/env python
# -*- coding: utf-8 -*-
"""扫描任务、触顶判定、圆形分块。"""
import logging
import math

from script.baidu_store_scan.constants import (
    AROUND_CHILD_OFFSET_RATIO,
    LEVEL_AROUND,
    LEVEL_CITY,
    LEVEL_DISTRICT,
    METERS_PER_DEGREE_LAT,
    MIN_AROUND_RADIUS_M,
    MIN_COS_LATITUDE,
    PAGE_SIZE,
    PLACE_TOTAL_CAP,
    TASK_KIND_AROUND,
    TASK_KIND_REGION,
)
from script.brand_place_exclude import is_excluded_brand_place

logger = logging.getLogger("baidu_store_scan.tasks")


def task_id(task):
    kind = task["kind"]
    query = task["query"]
    if kind == TASK_KIND_REGION:
        return "region|%s|%s|%s|%s" % (
            query,
            task["region"],
            task.get("level", ""),
            task.get("region_id") or "",
        )
    return "around|%s|%.5f|%.5f|%s|%s" % (
        query,
        float(task["latitude"]),
        float(task["longitude"]),
        int(task["radius_m"]),
        task.get("region_id") or "",
    )


def baidu_region_name(city, area=""):
    """拼百度 region 参数：有区用「市+区」，否则用市名。"""
    city_name = (city or "").strip()
    area_name = (area or "").strip()
    if area_name:
        return city_to_district_region(city_name, area_name)
    return city_name


def region_task(query, region, level, city, region_id=None, province="", area=""):
    task = {
        "kind": TASK_KIND_REGION,
        "query": query,
        "region": region,
        "level": level,
        "city": city,
        "province": province or "",
        "area": area or "",
    }
    if region_id is not None:
        task["region_id"] = int(region_id)
    return task


def scan_task_for_region_row(query, region_row):
    city = region_row["city"]
    area = region_row.get("area") or ""
    level = LEVEL_DISTRICT if area else LEVEL_CITY
    return region_task(
        query,
        baidu_region_name(city, area),
        level,
        city,
        region_id=region_row["id"],
        province=region_row.get("province") or "",
        area=area,
    )


def around_task(
    query, latitude, longitude, radius_m, city,
    coord_type=None, region_id=None, province="", area="",
):
    task = {
        "kind": TASK_KIND_AROUND,
        "query": query,
        "latitude": float(latitude),
        "longitude": float(longitude),
        "radius_m": int(radius_m),
        "level": LEVEL_AROUND,
        "city": city,
        "province": province or "",
        "area": area or "",
    }
    if region_id is not None:
        task["region_id"] = int(region_id)
    if coord_type is not None:
        task["coord_type"] = int(coord_type)
    return task


def stamp_pois_with_task_region(pois, task):
    """用我们的 region 行覆盖 POI 省市区，避免和百度文案对不齐。"""
    for poi in pois:
        if "province" in task:
            poi["province"] = task.get("province") or ""
        if task.get("city"):
            poi["city"] = task["city"]
        if "area" in task:
            poi["area"] = task.get("area") or ""
        if task.get("region_id") is not None:
            poi["region_id"] = int(task["region_id"])
    return pois


def is_truncated(total, page_count, last_page_size):
    """单次检索条件最多 150 条；满额即视为未扫完。"""
    if total is None:
        return last_page_size >= PAGE_SIZE and page_count * PAGE_SIZE >= PLACE_TOTAL_CAP
    return int(total) >= PLACE_TOTAL_CAP


def city_to_district_region(city_name, district_name):
    if district_name.startswith(city_name):
        return district_name
    return "%s%s" % (city_name, district_name)


def split_around_tasks(parent):
    """触顶后四分：半径减半，中心沿对角偏移；继承父任务坐标类型与 region 绑定。"""
    radius = int(parent["radius_m"])
    half = max(radius // 2, MIN_AROUND_RADIUS_M)
    if half >= radius and radius <= MIN_AROUND_RADIUS_M:
        return []
    lat = float(parent["latitude"])
    lng = float(parent["longitude"])
    offset_m = half * AROUND_CHILD_OFFSET_RATIO
    d_lat = offset_m / METERS_PER_DEGREE_LAT
    cos_lat = max(math.cos(math.radians(lat)), MIN_COS_LATITUDE)
    d_lng = offset_m / (METERS_PER_DEGREE_LAT * cos_lat)
    coord_type = parent.get("coord_type")
    children = []
    for sign_lat, sign_lng in ((-1, -1), (-1, 1), (1, -1), (1, 1)):
        children.append(around_task(
            parent["query"],
            lat + sign_lat * d_lat,
            lng + sign_lng * d_lng,
            half,
            parent.get("city") or "",
            coord_type=coord_type,
            region_id=parent.get("region_id"),
            province=parent.get("province") or "",
            area=parent.get("area") or "",
        ))
    return children


def normalize_poi(raw, query, source_task_id):
    location = raw.get("location") or {}
    lng = location.get("lng")
    lat = location.get("lat")
    if lng is None or lat is None:
        return None
    detail = raw.get("detail_info") or {}
    name = (raw.get("name") or "").strip()
    address = (raw.get("address") or "").strip()
    if is_excluded_brand_place(name, address):
        logger.info("跳过非堂食 name=%s address=%s", name, address)
        return None
    uid = (raw.get("uid") or "").strip()
    return {
        "uid": uid or "%s_%.5f_%.5f" % (name, float(lng), float(lat)),
        "name": name,
        "address": address,
        "longitude": float(lng),
        "latitude": float(lat),
        "province": (raw.get("province") or detail.get("province") or "").strip(),
        "city": (raw.get("city") or detail.get("city") or "").strip(),
        "area": (raw.get("area") or detail.get("area") or "").strip(),
        "adcode": str(detail.get("adcode") or raw.get("adcode") or ""),
        "query": query,
        "source_task": source_task_id,
        "telephone": (raw.get("telephone") or detail.get("telephone") or "").strip(),
    }
