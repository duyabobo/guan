#! /usr/bin/env python
# -*- coding: utf-8 -*-
"""断点：按 region 表×品牌建队、已完成任务、按日配额、POI 落盘。"""
import json
import logging
import os
from datetime import date

from script.baidu_store_scan.constants import DEFAULT_DAILY_PLACE_QUOTA
from script.baidu_store_scan.tasks import scan_task_for_region_row, task_id

logger = logging.getLogger("baidu_store_scan.state")

# v2：队列以 MySQL region 行为准，不再按城市列表+百度下钻区县
STATE_VERSION = 2
DONE_LOOKUP_KEY = "_done_lookup"


def today_key():
    return date.today().isoformat()


def empty_state(queries, regions, daily_quota=DEFAULT_DAILY_PLACE_QUOTA):
    queue = [
        scan_task_for_region_row(query, region_row)
        for region_row in regions
        for query in queries
    ]
    return {
        "version": STATE_VERSION,
        "queries": list(queries),
        "region_ids": [int(row["id"]) for row in regions],
        "daily_place_quota": int(daily_quota),
        "place_requests_by_day": {},
        "done_task_ids": [],
        "incomplete_task_ids": [],
        "queue": queue,
    }


def load_state(path, queries, regions, daily_quota):
    if not os.path.exists(path):
        state = empty_state(queries, regions, daily_quota)
        logger.info(
            "新建扫描状态 regions=%s queries=%s queue=%s",
            len(regions), queries, len(state["queue"]),
        )
        return state
    with open(path, encoding="utf-8") as handle:
        state = json.load(handle)
    usage = state.get("place_requests_by_day") or {}
    if int(state.get("version") or 1) < STATE_VERSION:
        logger.info("扫描改为 region 表驱动，重建任务队列（保留当日配额计数）")
        state = empty_state(queries, regions, daily_quota)
        state["place_requests_by_day"] = usage
        return state
    state.setdefault("place_requests_by_day", {})
    state.setdefault("done_task_ids", [])
    state.setdefault("incomplete_task_ids", [])
    state.setdefault("queue", [])
    state.setdefault("region_ids", [])
    state["daily_place_quota"] = int(daily_quota)
    state["version"] = STATE_VERSION
    _ensure_region_tasks(state, queries, regions)
    logger.info(
        "加载扫描状态 done=%s queue=%s regions=%s",
        len(state["done_task_ids"]),
        len(state["queue"]),
        len(regions),
    )
    return state


def _ensure_region_tasks(state, queries, regions):
    """补齐新增品牌或新增 region 行对应的扫描任务。"""
    done = _done_lookup(state)
    queued_ids = {task_id(task) for task in state.get("queue") or []}
    for region_row in regions:
        for query in queries:
            task = scan_task_for_region_row(query, region_row)
            tid = task_id(task)
            if tid in done or tid in queued_ids:
                continue
            state["queue"].append(task)
            queued_ids.add(tid)
    state["queries"] = list(queries)
    state["region_ids"] = [int(row["id"]) for row in regions]


def save_state(path, state):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    temporary = path + ".tmp"
    serializable = {key: value for key, value in state.items() if key != DONE_LOOKUP_KEY}
    with open(temporary, "w", encoding="utf-8") as handle:
        json.dump(serializable, handle, ensure_ascii=False, indent=2)
    os.replace(temporary, path)


def place_requests_today(state):
    return int(state.get("place_requests_by_day", {}).get(today_key(), 0))


def add_place_requests(state, count):
    day = today_key()
    bucket = state.setdefault("place_requests_by_day", {})
    bucket[day] = int(bucket.get(day, 0)) + int(count)


def remaining_quota(state):
    limit = int(state.get("daily_place_quota") or 0)
    if limit <= 0:
        return None
    return max(limit - place_requests_today(state), 0)


def _done_lookup(state):
    lookup = state.get(DONE_LOOKUP_KEY)
    if lookup is None:
        lookup = set(state.get("done_task_ids") or [])
        state[DONE_LOOKUP_KEY] = lookup
    return lookup


def mark_done(state, task, incomplete=False):
    tid = task_id(task)
    done = state.setdefault("done_task_ids", [])
    if tid not in _done_lookup(state):
        done.append(tid)
        _done_lookup(state).add(tid)
    if incomplete:
        incomplete_ids = state.setdefault("incomplete_task_ids", [])
        if tid not in incomplete_ids:
            incomplete_ids.append(tid)


def is_done(state, task):
    return task_id(task) in _done_lookup(state)


def enqueue_unique(state, tasks):
    done = _done_lookup(state)
    queued = {task_id(item) for item in state.get("queue") or []}
    added = 0
    for task in tasks:
        tid = task_id(task)
        if tid in done or tid in queued:
            continue
        state["queue"].append(task)
        queued.add(tid)
        added += 1
    return added


def load_poi_uids(path):
    if not os.path.exists(path):
        return set()
    uids = set()
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            uid = row.get("uid")
            if uid:
                uids.add(uid)
    return uids


def append_pois(path, pois, known_uids):
    """写入去重后的新 POI，返回本次新增列表。"""
    if not pois:
        return []
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    written = []
    with open(path, "a", encoding="utf-8") as handle:
        for poi in pois:
            uid = poi.get("uid")
            if not uid or uid in known_uids:
                continue
            handle.write(json.dumps(poi, ensure_ascii=False) + "\n")
            known_uids.add(uid)
            written.append(poi)
    return written


def log_new_pois(pois, prefix="新增门店"):
    for poi in pois:
        region = " ".join(
            part for part in (poi.get("city") or "", poi.get("area") or "") if part
        )
        logger.info(
            "%s | %s | lng=%.6f lat=%.6f | %s | %s | query=%s region_id=%s",
            prefix,
            poi.get("name") or "",
            float(poi["longitude"]),
            float(poi["latitude"]),
            poi.get("address") or "",
            region,
            poi.get("query") or "",
            poi.get("region_id") or "",
        )


def load_brands(path):
    with open(path, encoding="utf-8") as handle:
        data = json.load(handle)
    queries = [item.strip() for item in data.get("queries") or [] if str(item).strip()]
    if not queries:
        raise ValueError("brands 配置里 queries 不能为空: %s" % path)
    return queries
