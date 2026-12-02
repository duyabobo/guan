#! /usr/bin/env python
# -*- coding: utf-8 -*-
"""百度 Web 服务 HTTP 客户端；AK 必填，SK 可选（SN 校验时用）。"""
import hashlib
import json
import logging
import time
import urllib.parse
import urllib.request
from collections import OrderedDict

from script.baidu_store_scan.constants import (
    AROUND_PATH,
    BAIDU_HOST,
    COORD_TYPE_WGS84,
    DISTRICT_PATH,
    PAGE_SIZE,
    QUOTA_EXCEEDED_STATUSES,
    REGION_PATH,
    REQUEST_INTERVAL_SEC,
    REQUEST_TIMEOUT_SEC,
    STATUS_OK,
)

logger = logging.getLogger("baidu_store_scan.client")


class QuotaExceeded(Exception):
    """当日地点检索配额用尽。"""


class LocalQuotaExceeded(QuotaExceeded):
    """本地日配额用尽（非接口返回）。"""


LOCAL_QUOTA_EXCEEDED_MSG = "local daily quota"


class BaiduApiError(Exception):
    def __init__(self, status, message):
        super().__init__("baidu status=%s message=%s" % (status, message))
        self.status = status
        self.message = message


def is_quota_exceeded_response(status, message=""):
    """识别接口超额：固定状态码，或正文明确提到配额。"""
    if status in QUOTA_EXCEEDED_STATUSES:
        return True
    return status != STATUS_OK and "配额" in (message or "")


def calculate_sn(path, params, sk):
    """官方 SN：quote(path?k=v&..., safe=...) + sk → md5。"""
    query = urllib.parse.urlencode(list(params.items()))
    raw = urllib.parse.quote("%s?%s" % (path, query), safe="/:=&?#+!$,;'@()*[]")
    return hashlib.md5((raw + sk).encode("utf-8")).hexdigest()


class BaiduPlaceClient:
    def __init__(self, ak, sk="", interval_sec=REQUEST_INTERVAL_SEC):
        self.ak = ak
        self.sk = sk or ""
        self.interval_sec = interval_sec
        self._last_request_at = 0.0
        self.place_request_count = 0

    def _throttle(self):
        elapsed = time.time() - self._last_request_at
        if elapsed < self.interval_sec:
            time.sleep(self.interval_sec - elapsed)

    def _get(self, path, params, count_as_place=True):
        ordered = OrderedDict(params)
        ordered["ak"] = self.ak
        if self.sk:
            ordered["sn"] = calculate_sn(path, ordered, self.sk)
        query = urllib.parse.urlencode(list(ordered.items()))
        url = "%s%s?%s" % (BAIDU_HOST, path, query)
        self._throttle()
        request = urllib.request.Request(url, headers={"User-Agent": "guan-baidu-store-scan/1.0"})
        with urllib.request.urlopen(request, timeout=REQUEST_TIMEOUT_SEC) as response:
            payload = json.loads(response.read().decode("utf-8"))
        self._last_request_at = time.time()
        if count_as_place:
            self.place_request_count += 1
        status = int(payload.get("status", -1))
        message = payload.get("message") or payload.get("msg") or ""
        if is_quota_exceeded_response(status, message):
            raise QuotaExceeded(message or "quota exceeded status=%s" % status)
        if status != STATUS_OK:
            raise BaiduApiError(status, message)
        return payload

    def search_region(self, query, region, page_num):
        params = OrderedDict([
            ("query", query),
            ("region", region),
            ("region_limit", "true"),
            ("output", "json"),
            ("scope", "2"),
            ("page_size", str(PAGE_SIZE)),
            ("page_num", str(page_num)),
            ("ret_coordtype", "gcj02ll"),
            ("address_result", "false"),
        ])
        return self._get(REGION_PATH, params, count_as_place=True)

    def search_around(
        self, query, latitude, longitude, radius_m, page_num, coord_type=COORD_TYPE_WGS84,
    ):
        params = OrderedDict([
            ("query", query),
            ("location", "%.6f,%.6f" % (latitude, longitude)),
            ("radius", str(int(radius_m))),
            ("radius_limit", "true"),
            ("coord_type", str(coord_type)),
            ("output", "json"),
            ("scope", "2"),
            ("page_size", str(PAGE_SIZE)),
            ("page_num", str(page_num)),
            ("ret_coordtype", "gcj02ll"),
        ])
        return self._get(AROUND_PATH, params, count_as_place=True)

    def list_districts(self, city_name):
        params = OrderedDict([
            ("keyword", city_name),
            ("sub_admin", "1"),
            ("extensions_code", "1"),
        ])
        payload = self._get(DISTRICT_PATH, params, count_as_place=False)
        return _district_names_from_payload(payload, city_name)


def _district_names_from_payload(payload, city_name):
    roots = payload.get("districts") or []
    if isinstance(roots, dict):
        roots = [roots]
    names = []
    for root in roots:
        if not isinstance(root, dict):
            continue
        children = root.get("districts") or []
        if not children and int(root.get("level") or -1) == 3:
            names.append(root.get("name") or "")
            continue
        for child in children:
            if not isinstance(child, dict):
                continue
            level = int(child.get("level") or -1)
            name = (child.get("name") or "").strip()
            if level == 3 and name:
                names.append(name)
            for grand in child.get("districts") or []:
                if not isinstance(grand, dict):
                    continue
                if int(grand.get("level") or -1) == 3:
                    gname = (grand.get("name") or "").strip()
                    if gname:
                        names.append(gname)
    # 去重保序；排除与市同名的节点
    seen = set()
    ordered = []
    for name in names:
        if name == city_name or name in seen:
            continue
        seen.add(name)
        ordered.append(name)
    logger.info("区县解析 city=%s count=%s", city_name, len(ordered))
    return ordered
