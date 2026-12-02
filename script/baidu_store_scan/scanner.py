#! /usr/bin/env python
# -*- coding: utf-8 -*-
"""按 region 表扫描：区县检索触顶则圆形四分，配额耗尽写断点退出。"""
import logging

from script.baidu_store_scan.client import (
    BaiduApiError,
    LOCAL_QUOTA_EXCEEDED_MSG,
    LocalQuotaExceeded,
    QuotaExceeded,
)
from script.baidu_store_scan.constants import (
    COORD_TYPE_GCJ02,
    COORD_TYPE_WGS84,
    DEFAULT_DISTRICT_AROUND_RADIUS_M,
    PAGE_SIZE,
    PLACE_TOTAL_CAP,
    TASK_KIND_AROUND,
    TASK_KIND_REGION,
)
from script.baidu_store_scan import state as state_mod
from script.baidu_store_scan.import_db import import_poi_rows
from script.baidu_store_scan.tasks import (
    around_task,
    is_truncated,
    normalize_poi,
    split_around_tasks,
    stamp_pois_with_task_region,
    task_id,
)

logger = logging.getLogger("baidu_store_scan.scanner")


class Scanner:
    def __init__(
        self, client, state, state_path, pois_path, known_uids,
        address_writer=None,
    ):
        self.client = client
        self.state = state
        self.state_path = state_path
        self.pois_path = pois_path
        self.known_uids = known_uids
        self.address_writer = address_writer
        self.stop_reason = ""
        self._place_baseline = 0

    def run(self):
        self._place_baseline = self.client.place_request_count
        while self.state["queue"]:
            if self._local_quota_exhausted():
                self.stop_reason = "daily_quota"
                logger.info("本地日配额已用完，下次继续")
                break
            task = self.state["queue"].pop(0)
            if state_mod.is_done(self.state, task):
                continue
            started = self.client.place_request_count
            try:
                self._process_task(task)
            except LocalQuotaExceeded as exc:
                self._pause_task(task, started, "daily_quota")
                logger.info("本地日配额已用完，写断点退出 task=%s err=%s", task_id(task), exc)
                break
            except QuotaExceeded as exc:
                self._pause_task(task, started, "api_quota")
                logger.warning(
                    "接口返回超额，自动停跑写断点 task=%s err=%s", task_id(task), exc,
                )
                break
            except BaiduApiError as exc:
                self._commit_place_usage(started)
                logger.error("任务失败 task=%s err=%s", task_id(task), exc)
                state_mod.mark_done(self.state, task, incomplete=True)
            else:
                self._commit_place_usage(started)
            state_mod.save_state(self.state_path, self.state)
        else:
            self.stop_reason = "queue_empty"
            logger.info("队列已空，扫描范围内任务已完成")
        state_mod.save_state(self.state_path, self.state)
        return self.stop_reason

    def _pause_task(self, task, started, reason):
        self._commit_place_usage(started)
        self.state["queue"].insert(0, task)
        self.stop_reason = reason

    def _local_quota_exhausted(self):
        """daily_place_quota<=0 表示不设本地上限，只靠接口超额停。"""
        limit = int(self.state.get("daily_place_quota") or 0)
        if limit <= 0:
            return False
        used = state_mod.place_requests_today(self.state) + (
            self.client.place_request_count - self._place_baseline
        )
        return used >= limit

    def _commit_place_usage(self, started):
        delta = self.client.place_request_count - started
        if delta:
            state_mod.add_place_requests(self.state, delta)
            self._place_baseline = self.client.place_request_count

    def _process_task(self, task):
        if task["kind"] == TASK_KIND_REGION:
            self._process_region(task)
            return
        if task["kind"] == TASK_KIND_AROUND:
            self._process_around(task)
            return
        raise ValueError("unknown task kind=%s" % task["kind"])

    def _persist_pois(self, pois):
        written = state_mod.append_pois(self.pois_path, pois, self.known_uids)
        state_mod.log_new_pois(written)
        if written and self.address_writer is not None:
            import_poi_rows(written, self.address_writer)
        return written

    def _process_region(self, task):
        pois, total, pages, last_size, written = self._paginate_region(task)
        truncated = is_truncated(total, pages, last_size)
        logger.info(
            "region 完成 id=%s region_id=%s total=%s pages=%s fetched=%s written=%s truncated=%s",
            task_id(task), task.get("region_id"), total, pages, len(pois), written, truncated,
        )
        if truncated:
            self._drill_to_around(task, pois)
        state_mod.mark_done(self.state, task)

    def _process_around(self, task):
        pois, total, pages, last_size, written = self._paginate_around(task)
        truncated = is_truncated(total, pages, last_size)
        logger.info(
            "around 完成 id=%s region_id=%s total=%s pages=%s fetched=%s written=%s truncated=%s",
            task_id(task), task.get("region_id"), total, pages, len(pois), written, truncated,
        )
        if not truncated:
            state_mod.mark_done(self.state, task)
            return
        children = split_around_tasks(task)
        if not children:
            logger.warning(
                "around 已到最小半径仍触顶 id=%s radius=%s",
                task_id(task), task.get("radius_m"),
            )
            state_mod.mark_done(self.state, task, incomplete=True)
            return
        added = state_mod.enqueue_unique(self.state, children)
        logger.info("around 四分入队 parent=%s added=%s", task_id(task), added)
        state_mod.mark_done(self.state, task)

    def _paginate_region(self, task):
        return self._paginate(
            lambda page: self.client.search_region(task["query"], task["region"], page),
            task,
        )

    def _paginate_around(self, task):
        coord_type = int(task.get("coord_type") or COORD_TYPE_WGS84)
        return self._paginate(
            lambda page: self.client.search_around(
                task["query"],
                task["latitude"],
                task["longitude"],
                task["radius_m"],
                page,
                coord_type=coord_type,
            ),
            task,
        )

    def _paginate(self, fetch_page, task):
        """每翻一页立刻落盘并按 region_id 增量入库。"""
        pois = []
        total = None
        pages = 0
        last_size = 0
        written = 0
        max_pages = PLACE_TOTAL_CAP // PAGE_SIZE + 1
        for page_num in range(max_pages):
            if self._local_quota_exhausted():
                raise LocalQuotaExceeded(LOCAL_QUOTA_EXCEEDED_MSG)
            payload = fetch_page(page_num)
            pages += 1
            rows = payload.get("results") or []
            if not isinstance(rows, list):
                rows = []
            last_size = len(rows)
            if "total" in payload:
                total = int(payload.get("total") or 0)
            page_pois = []
            for raw in rows:
                poi = normalize_poi(raw, task["query"], task_id(task))
                if poi:
                    page_pois.append(poi)
                    pois.append(poi)
            if page_pois:
                stamp_pois_with_task_region(page_pois, task)
                written += len(self._persist_pois(page_pois))
            if last_size < PAGE_SIZE:
                break
            if total is not None and (page_num + 1) * PAGE_SIZE >= total:
                break
        return pois, total, pages, last_size, written

    def _drill_to_around(self, task, pois):
        query = task["query"]
        city = task.get("city") or ""
        if not pois:
            logger.warning(
                "检索触顶但无 POI，无法圆扫 region=%s region_id=%s",
                task.get("region"), task.get("region_id"),
            )
            return
        center_lat = sum(p["latitude"] for p in pois) / len(pois)
        center_lng = sum(p["longitude"] for p in pois) / len(pois)
        seed = around_task(
            query,
            center_lat,
            center_lng,
            DEFAULT_DISTRICT_AROUND_RADIUS_M,
            city,
            coord_type=COORD_TYPE_GCJ02,
            region_id=task.get("region_id"),
            province=task.get("province") or "",
            area=task.get("area") or "",
        )
        added = state_mod.enqueue_unique(self.state, [seed])
        logger.info(
            "触顶按质心圆扫 region=%s region_id=%s added=%s",
            task.get("region"), task.get("region_id"), added,
        )
