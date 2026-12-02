#! /usr/bin/env python
# -*- coding: utf-8 -*-
"""从 OSM PBF 生成品牌门店改名 UPDATE SQL（按 GCJ 经纬度匹配已有 address）。

街道优先级：addr:street / addr:full > Nominatim road > 区县 > 城市。
公开 Nominatim 限约 1 次/秒；可用 --skip-nominatim 只靠标签街道快速出 SQL。

用法（在 guan 目录）:
  python -m script.export_brand_store_rename_sql
  python -m script.export_brand_store_rename_sql --skip-nominatim
  python -m script.export_brand_store_rename_sql --limit 20 --out /tmp/t.sql
"""
import argparse
import json
import logging
import os
import re
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(SCRIPT_DIR)
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from script.brand_place_exclude import EXCLUDE_NAME_PARTS, is_excluded_brand_place
from script.brand_store_name import usable_street_hint
from script.osm_store_import import (
    BRANDS,
    CITY_BBOXES,
    COORD_DECIMALS,
    DEFAULT_PBF_PATH,
    USER_AGENT,
    brand_of_tags,
    collect_brand_points,
    plain_text,
    store_from_wgs,
    unpack_point,
)

logger = logging.getLogger("export_brand_store_rename_sql")

NOMINATIM_LOOKUP_URL = "https://nominatim.openstreetmap.org/lookup"
NOMINATIM_REVERSE_URL = "https://nominatim.openstreetmap.org/reverse"
NOMINATIM_BATCH = 40
NOMINATIM_INTERVAL_SEC = 1.1
NOMINATIM_TIMEOUT_SEC = 30
NOMINATIM_REVERSE_ZOOM = 18
REVERSE_LOG_EVERY = 20
DEFAULT_SQL_PATH = os.path.join(
    PROJECT_ROOT, "sql", f"{date.today().strftime('%Y%m%d')}_brand_store_rename.sql"
)
CHECKPOINT_PATH = os.path.join(SCRIPT_DIR, "data", "nominatim_road_cache.json")


def sql_quote(value):
    cleaned = re.sub(r"\s+", " ", value or "").strip()
    return "'" + cleaned.replace("\\", "\\\\").replace("'", "''") + "'"


def needs_road_fallback(tags):
    street = plain_text(tags.get("addr:street"))
    full = plain_text(tags.get("addr:full"))
    return not usable_street_hint(street) and not usable_street_hint(full)


def load_road_cache(path):
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as handle:
        raw = json.load(handle)
    return {int(key): value for key, value in raw.items()}


def save_road_cache(path, cache):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        json.dump({str(key): value for key, value in sorted(cache.items())}, handle, ensure_ascii=False)


def nominatim_request(url):
    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.5",
        },
    )
    with urllib.request.urlopen(
        request, timeout=NOMINATIM_TIMEOUT_SEC, context=ssl.create_default_context(),
    ) as response:
        return json.loads(response.read().decode("utf-8"))


def lookup_roads_by_osm_ids(osm_ids, cache):
    pending = [osm_id for osm_id in osm_ids if osm_id and osm_id not in cache]
    for index in range(0, len(pending), NOMINATIM_BATCH):
        batch = pending[index:index + NOMINATIM_BATCH]
        query = urllib.parse.urlencode({
            "osm_ids": ",".join(f"N{osm_id}" for osm_id in batch),
            "format": "json",
            "addressdetails": 1,
        })
        time.sleep(NOMINATIM_INTERVAL_SEC)
        try:
            rows = nominatim_request(f"{NOMINATIM_LOOKUP_URL}?{query}")
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, ValueError) as exc:
            logger.warning("Nominatim lookup 失败 batch=%s err=%s", len(batch), exc)
            continue
        found = set()
        for row in rows or []:
            osm_id = int(row.get("osm_id") or 0)
            road = plain_text((row.get("address") or {}).get("road"))
            if osm_id:
                cache[osm_id] = road
                found.add(osm_id)
        for osm_id in batch:
            if osm_id not in found:
                cache.setdefault(osm_id, "")
        logger.info(
            "Nominatim lookup 进度 %s/%s cache=%s",
            min(index + NOMINATIM_BATCH, len(pending)),
            len(pending),
            len(cache),
        )
        save_road_cache(CHECKPOINT_PATH, cache)
    return cache


def reverse_road(wgs_lng, wgs_lat):
    query = urllib.parse.urlencode({
        "lat": f"{wgs_lat:.7f}",
        "lon": f"{wgs_lng:.7f}",
        "format": "json",
        "addressdetails": 1,
        "zoom": NOMINATIM_REVERSE_ZOOM,
    })
    time.sleep(NOMINATIM_INTERVAL_SEC)
    row = nominatim_request(f"{NOMINATIM_REVERSE_URL}?{query}")
    return plain_text((row.get("address") or {}).get("road"))


def fill_missing_roads(points, cache, use_nominatim):
    if not use_nominatim:
        return cache
    need_ids = []
    for point in points:
        osm_id, tags, _wgs_lng, _wgs_lat = unpack_point(point)
        if not needs_road_fallback(tags):
            continue
        if osm_id in cache and cache[osm_id]:
            continue
        if osm_id:
            need_ids.append(osm_id)
    lookup_roads_by_osm_ids(need_ids, cache)
    still_missing = [
        (osm_id, wgs_lng, wgs_lat)
        for osm_id, tags, wgs_lng, wgs_lat in (unpack_point(p) for p in points)
        if needs_road_fallback(tags) and not cache.get(osm_id)
    ]
    for index, (osm_id, wgs_lng, wgs_lat) in enumerate(still_missing, start=1):
        try:
            road = reverse_road(wgs_lng, wgs_lat)
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, ValueError) as exc:
            logger.warning("Nominatim reverse 失败 osm_id=%s err=%s", osm_id, exc)
            road = ""
        if osm_id:
            cache[osm_id] = road
        if index % REVERSE_LOG_EVERY == 0 or index == len(still_missing):
            logger.info("Nominatim reverse 进度 %s/%s", index, len(still_missing))
            save_road_cache(CHECKPOINT_PATH, cache)
    save_road_cache(CHECKPOINT_PATH, cache)
    return cache


def build_rename_rows(points, road_cache, cities=CITY_BBOXES, limit=0):
    rows = []
    seen = set()
    for point in points:
        osm_id, tags, wgs_lng, wgs_lat = unpack_point(point)
        brand = brand_of_tags(tags)
        if brand is None:
            continue
        road = road_cache.get(osm_id, "") if needs_road_fallback(tags) else ""
        store = store_from_wgs(tags, wgs_lng, wgs_lat, cities, road_fallback=road)
        if store is None:
            continue
        key = (
            round(store.longitude, COORD_DECIMALS),
            round(store.latitude, COORD_DECIMALS),
            store.image,
        )
        if key in seen:
            continue
        seen.add(key)
        raw_name = plain_text(tags.get("name") or tags.get("name:zh") or brand.keyword)
        rows.append({
            "raw_name": raw_name,
            "name": store.name,
            "description": store.description,
            "longitude": store.longitude,
            "latitude": store.latitude,
            "image": store.image,
        })
        if limit and len(rows) >= limit:
            break
    return rows


def render_retire_excluded_sql():
    images = ", ".join(sql_quote(brand.image) for brand in BRANDS)
    conditions = []
    for part in EXCLUDE_NAME_PARTS:
        conditions.append(f"name LIKE '%{part}%'")
        conditions.append(f"description LIKE '%{part}%'")
    joined = "\n    OR ".join(conditions)
    return [
        "-- 下线快速取餐点 / 外卖点 / 得来速车道等非堂食点",
        "UPDATE address SET status = 0",
        "WHERE status = 1",
        f"  AND img_obj_name IN ({images})",
        "  AND (",
        f"    {joined}",
        "  );",
        "",
    ]


def render_sql(rows):
    lines = [
        "-- 品牌门店展示名覆盖（OSM 街道 / Nominatim 路名拼接）",
        f"-- 生成日期: {date.today().isoformat()}",
        f"-- 改名条数: {len(rows)}",
        "-- 按 GCJ 经纬度 + 品牌图匹配已有 address，保留 id，活动关联不受影响",
        "SET NAMES utf8mb4;",
        "SET CHARACTER SET utf8mb4;",
        "",
    ]
    lines.extend(render_retire_excluded_sql())
    changed = 0
    for row in rows:
        if is_excluded_brand_place(row["raw_name"], row["description"]):
            continue
        if is_excluded_brand_place(row["name"], row["description"]):
            continue
        if row["name"] == row["raw_name"]:
            continue
        changed += 1
        lng = round(row["longitude"], COORD_DECIMALS)
        lat = round(row["latitude"], COORD_DECIMALS)
        lines.append(
            "UPDATE address SET "
            f"name = {sql_quote(row['name'])}, "
            f"description = {sql_quote(row['description'])} "
            "WHERE status = 1 "
            f"AND img_obj_name = {sql_quote(row['image'])} "
            f"AND ROUND(longitude, {COORD_DECIMALS}) = {lng} "
            f"AND ROUND(latitude, {COORD_DECIMALS}) = {lat};"
        )
    lines.append("")
    lines.append(f"-- 实际 UPDATE 条数: {changed}")
    return "\n".join(lines), changed


def parse_args(argv):
    parser = argparse.ArgumentParser(description="导出品牌门店改名 SQL")
    parser.add_argument("--pbf", default=DEFAULT_PBF_PATH)
    parser.add_argument("--out", default=DEFAULT_SQL_PATH)
    parser.add_argument("--skip-nominatim", action="store_true")
    parser.add_argument("--limit", type=int, default=0, help="仅处理前 N 家，便于试跑")
    return parser.parse_args(argv)


def main(argv=None):
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    args = parse_args(sys.argv[1:] if argv is None else argv)
    if not os.path.exists(args.pbf):
        logger.error("找不到 PBF: %s", args.pbf)
        return 2
    points = collect_brand_points(args.pbf)
    if args.limit:
        points = points[:args.limit]
    cache = load_road_cache(CHECKPOINT_PATH)
    cache = fill_missing_roads(points, cache, use_nominatim=not args.skip_nominatim)
    rows = build_rename_rows(points, cache)
    sql_text, changed = render_sql(rows)
    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as handle:
        handle.write(sql_text)
    with_street = sum(1 for row in rows if usable_street_hint(row["description"]))
    logger.info(
        "SQL 已写出 path=%s stores=%s updates=%s description含街道=%s nominatim=%s",
        args.out,
        len(rows),
        changed,
        with_street,
        not args.skip_nominatim,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
