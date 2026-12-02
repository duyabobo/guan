#! /usr/bin/env python
# -*- coding: utf-8 -*-
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from script.baidu_store_scan.__main__ import resolve_baidu_keys
import pytest

from script.baidu_store_scan.client import (
    BaiduApiError,
    BaiduPlaceClient,
    QuotaExceeded,
    _district_names_from_payload,
    calculate_sn,
    is_quota_exceeded_response,
)
from script.baidu_store_scan.constants import (
    COORD_TYPE_GCJ02,
    DEFAULT_AK,
    ENV_AK,
    ENV_SK,
    MIN_AROUND_RADIUS_M,
    PAGE_SIZE,
    PLACE_TOTAL_CAP,
    STATUS_QUOTA_CHECK_FAILED,
    STATUS_QUOTA_EXCEEDED,
)
from script.baidu_store_scan.scanner import Scanner
from script.baidu_store_scan import state as state_mod
from script.baidu_store_scan.tasks import (
    around_task,
    baidu_region_name,
    city_to_district_region,
    is_truncated,
    normalize_poi,
    region_task,
    scan_task_for_region_row,
    split_around_tasks,
    stamp_pois_with_task_region,
    task_id,
)

HZ_XIHU = {
    "id": 101,
    "province": "浙江省",
    "city": "杭州市",
    "area": "西湖区",
}


def _regions(*rows):
    return list(rows)


def test_resolve_baidu_keys_priority():
    assert resolve_baidu_keys(environ={}) == (DEFAULT_AK, "")
    assert resolve_baidu_keys(environ={ENV_AK: "env-ak", ENV_SK: "env-sk"}) == ("env-ak", "env-sk")
    assert resolve_baidu_keys("cli-ak", "cli-sk", {ENV_AK: "env-ak", ENV_SK: "env-sk"}) == (
        "cli-ak", "cli-sk",
    )


def test_is_truncated_on_cap():
    assert is_truncated(PLACE_TOTAL_CAP, 8, PAGE_SIZE) is True
    assert is_truncated(PLACE_TOTAL_CAP - 1, 7, 10) is False
    assert is_truncated(20, 1, 20) is False
    assert is_truncated(None, PLACE_TOTAL_CAP // PAGE_SIZE + 1, PAGE_SIZE) is True
    assert is_truncated(None, 1, PAGE_SIZE) is False


def test_city_to_district_region():
    assert city_to_district_region("北京市", "朝阳区") == "北京市朝阳区"
    assert city_to_district_region("杭州市", "西湖区") == "杭州市西湖区"
    assert city_to_district_region("北京市", "北京市朝阳区") == "北京市朝阳区"


def test_split_around_makes_four_smaller_cells():
    parent = around_task("肯德基", 39.9, 116.4, 8000, "北京市")
    children = split_around_tasks(parent)
    assert len(children) == 4
    assert all(child["radius_m"] == 4000 for child in children)
    assert len({task_id(child) for child in children}) == 4


def test_split_around_stops_at_min_radius():
    parent = around_task("肯德基", 39.9, 116.4, MIN_AROUND_RADIUS_M, "北京市")
    assert split_around_tasks(parent) == []


def test_split_around_keeps_coord_type():
    parent = around_task(
        "肯德基", 39.9, 116.4, 8000, "北京市", coord_type=COORD_TYPE_GCJ02,
    )
    children = split_around_tasks(parent)
    assert all(child.get("coord_type") == COORD_TYPE_GCJ02 for child in children)


def test_district_names_from_payload():
    payload = {
        "districts": [{
            "name": "杭州市",
            "level": 2,
            "districts": [
                {"name": "西湖区", "level": 3, "districts": []},
                {"name": "滨江区", "level": 3, "districts": []},
                {"name": "杭州市", "level": 3, "districts": []},
            ],
        }],
    }
    assert _district_names_from_payload(payload, "杭州市") == ["西湖区", "滨江区"]


def test_normalize_poi_reads_location():
    poi = normalize_poi(
        {
            "uid": "u1",
            "name": "肯德基(测试店)",
            "address": "测试路1号",
            "location": {"lng": 120.1, "lat": 30.2},
            "province": "浙江省",
            "city": "杭州市",
            "area": "西湖区",
        },
        "肯德基",
        "task-1",
    )
    assert poi["uid"] == "u1"
    assert poi["longitude"] == 120.1
    assert poi["latitude"] == 30.2
    assert poi["query"] == "肯德基"


def test_poi_to_store_sets_brand_image():
    from script.baidu_store_scan.import_db import poi_to_store

    store = poi_to_store({
        "query": "肯德基",
        "name": "肯德基(西什库店)",
        "address": "西什库大街31号",
        "longitude": 116.38,
        "latitude": 39.92,
        "province": "北京市",
        "city": "北京市",
        "area": "西城区",
    })
    assert store is not None
    assert store.image == "address/brand/kfc.png"
    assert store.name == "肯德基(西什库店)"
    assert store.province == "北京市"
    assert store.area == "西城区"
    mcd = poi_to_store({
        "query": "麦当劳",
        "name": "麦当劳(测试店)",
        "address": "测试路",
        "longitude": 120.1,
        "latitude": 30.2,
        "province": "浙江省",
        "city": "杭州市",
        "area": "西湖区",
    })
    assert mcd.image == "address/brand/mcdonalds.jpg"
    assert poi_to_store({
        "query": "肯德基",
        "name": "肯德基(XX取餐点)",
        "address": "路边",
        "longitude": 116.38,
        "latitude": 39.92,
    }) is None
    assert poi_to_store({
        "query": "星巴克",
        "name": "星巴克",
        "longitude": 116.38,
        "latitude": 39.92,
    }) is None
    assert poi_to_store({
        "query": "肯德基",
        "name": "肯德基(无坐标)",
        "address": "路1号",
    }) is None


class _FakeAddressWriter(object):
    def __init__(self):
        self.rows = []
        self.bound_ids = []

    def insert_stores(self, stores):
        self.rows.extend(stores)
        return len(stores)

    def insert_bound_stores(self, bound_stores):
        for store, region_id in bound_stores:
            self.rows.append(store)
            self.bound_ids.append(region_id)
        return len(bound_stores)

    def close(self):
        return None


def test_import_pois_to_db_uses_writer(tmp_path):
    from script.baidu_store_scan.import_db import import_pois_to_db

    path = tmp_path / "pois.jsonl"
    path.write_text(
        '{"query":"肯德基","name":"肯德基(测试店)","address":"测试路",'
        '"longitude":120.1,"latitude":30.2,"province":"浙江省","city":"杭州市","area":"西湖区"}\n'
        '{"query":"肯德基","name":"肯德基(XX取餐点)","address":"路边",'
        '"longitude":120.2,"latitude":30.3}\n',
        encoding="utf-8",
    )
    writer = _FakeAddressWriter()
    inserted, candidates, skipped = import_pois_to_db(str(path), writer=writer)
    assert inserted == 1
    assert candidates == 1
    assert skipped == 1
    assert writer.rows[0].image == "address/brand/kfc.png"
    assert writer.rows[0].city == "杭州市"


def test_baidu_region_name_and_stamp():
    assert baidu_region_name("杭州市", "西湖区") == "杭州市西湖区"
    assert baidu_region_name("杭州市", "") == "杭州市"
    task = scan_task_for_region_row("肯德基", HZ_XIHU)
    assert task["region"] == "杭州市西湖区"
    assert task["region_id"] == 101
    pois = [{"name": "x", "province": "百度省", "city": "百度市", "area": "百度区"}]
    stamp_pois_with_task_region(pois, task)
    assert pois[0]["province"] == "浙江省"
    assert pois[0]["city"] == "杭州市"
    assert pois[0]["area"] == "西湖区"
    assert pois[0]["region_id"] == 101


def test_persist_pois_imports_with_region_id(tmp_path):
    writer = _FakeAddressWriter()
    state = state_mod.empty_state(["肯德基"], _regions(HZ_XIHU), daily_quota=0)
    scanner = Scanner(
        client=_FakeClient([]),
        state=state,
        state_path=str(tmp_path / "state.json"),
        pois_path=str(tmp_path / "pois.jsonl"),
        known_uids=set(),
        address_writer=writer,
    )
    written = scanner._persist_pois([{
        "uid": "u-1",
        "query": "肯德基",
        "name": "肯德基(测试店)",
        "address": "测试路",
        "longitude": 120.1,
        "latitude": 30.2,
        "province": "浙江省",
        "city": "杭州市",
        "area": "西湖区",
        "region_id": 101,
    }])
    assert len(written) == 1
    assert len(writer.rows) == 1
    assert writer.bound_ids == [101]
    assert writer.rows[0].image == "address/brand/kfc.png"


def _region_page(uids, total, name_prefix="肯德基"):
    return {
        "status": 0,
        "total": total,
        "results": [
            {
                "uid": uid,
                "name": "%s(%s)" % (name_prefix, uid),
                "address": "测试路",
                "location": {"lng": 120.1, "lat": 30.2},
                "province": "浙江省",
                "city": "杭州市",
                "area": "西湖区",
            }
            for uid in uids
        ],
    }


def test_paginate_imports_each_page(tmp_path):
    """每一页检索结果立刻入库，不等任务翻完。"""
    page_a = _region_page(["a%s" % index for index in range(PAGE_SIZE)], total=25)
    page_b = _region_page(["b%s" % index for index in range(5)], total=25)
    writer = _FakeAddressWriter()
    insert_sizes = []
    original_insert = writer.insert_bound_stores

    def _track(bound_stores):
        insert_sizes.append(len(bound_stores))
        return original_insert(bound_stores)

    writer.insert_bound_stores = _track
    state = state_mod.empty_state(["肯德基"], _regions(HZ_XIHU), daily_quota=0)
    scanner = Scanner(
        client=_FakeClient([page_a, page_b]),
        state=state,
        state_path=str(tmp_path / "state.json"),
        pois_path=str(tmp_path / "pois.jsonl"),
        known_uids=set(),
        address_writer=writer,
    )
    task = scan_task_for_region_row("肯德基", HZ_XIHU)
    pois, total, pages, last_size, written = scanner._paginate_region(task)
    assert pages == 2
    assert total == 25
    assert last_size == 5
    assert written == PAGE_SIZE + 5
    assert len(pois) == PAGE_SIZE + 5
    assert insert_sizes == [PAGE_SIZE, 5]
    assert writer.bound_ids == [101] * (PAGE_SIZE + 5)


def test_paginate_without_writer_still_writes_file(tmp_path):
    """无 address_writer 时只落盘不入库；空结果页不触发 persist。"""
    pois_path = str(tmp_path / "pois.jsonl")
    page = _region_page(["only-1"], total=1)
    empty = {"status": 0, "total": 0, "results": []}
    state = state_mod.empty_state(["肯德基"], _regions(HZ_XIHU), daily_quota=0)
    scanner = Scanner(
        client=_FakeClient([page]),
        state=state,
        state_path=str(tmp_path / "state.json"),
        pois_path=pois_path,
        known_uids=set(),
        address_writer=None,
    )
    task = scan_task_for_region_row("肯德基", HZ_XIHU)
    pois, total, pages, last_size, written = scanner._paginate_region(task)
    assert written == 1
    assert len(pois) == 1
    assert os.path.exists(pois_path)
    assert pois[0]["region_id"] == 101

    scanner_empty = Scanner(
        client=_FakeClient([empty]),
        state=state_mod.empty_state(["肯德基"], _regions(HZ_XIHU), daily_quota=0),
        state_path=str(tmp_path / "state2.json"),
        pois_path=str(tmp_path / "pois2.jsonl"),
        known_uids=set(),
        address_writer=_FakeAddressWriter(),
    )
    pois2, total2, pages2, last_size2, written2 = scanner_empty._paginate_region(task)
    assert pages2 == 1
    assert written2 == 0
    assert pois2 == []
    assert scanner_empty.address_writer.rows == []


def test_normalize_poi_skips_pickup_and_delivery(caplog):
    from script.brand_place_exclude import is_excluded_brand_place

    assert is_excluded_brand_place("肯德基取餐点") is True
    assert is_excluded_brand_place("肯德基(西什库店)", "西什库大街") is False
    assert is_excluded_brand_place("", "") is False

    base = {"location": {"lng": 120.1, "lat": 30.2}}
    with caplog.at_level("INFO", logger="baidu_store_scan.tasks"):
        assert normalize_poi(dict(base, name="肯德基(XX取餐点)"), "肯德基", "t") is None
        assert normalize_poi(dict(base, name="肯德基", address="某某外卖柜旁"), "肯德基", "t") is None
        assert normalize_poi(dict(base, name="麦当劳(得来速)"), "麦当劳", "t") is None
        kept = normalize_poi(
            dict(base, name="肯德基(西什库店)", address="西什库大街"), "肯德基", "t",
        )
    assert kept["name"] == "肯德基(西什库店)"
    assert "跳过非堂食" in "\n".join(caplog.messages)


def test_calculate_sn_stable():
    from collections import OrderedDict
    params = OrderedDict([("query", "肯德基"), ("region", "杭州"), ("ak", "akdemo")])
    first = calculate_sn("/place/v3/region", params, "skdemo")
    second = calculate_sn("/place/v3/region", params, "skdemo")
    assert first == second
    assert len(first) == 32


def test_is_quota_exceeded_response():
    assert is_quota_exceeded_response(STATUS_QUOTA_EXCEEDED, "ok") is True
    assert is_quota_exceeded_response(STATUS_QUOTA_CHECK_FAILED, "") is True
    assert is_quota_exceeded_response(2, "参数错误且提到配额") is True
    assert is_quota_exceeded_response(2, "参数错误") is False
    assert is_quota_exceeded_response(0, "配额充足") is False


def test_client_raises_quota_exceeded(monkeypatch):
    import script.baidu_store_scan.client as client_mod

    class _JsonResp:
        def __init__(self, body):
            self._body = body

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return self._body

    client = BaiduPlaceClient(ak="ak")
    monkeypatch.setattr(client, "_throttle", lambda: None)
    monkeypatch.setattr(
        client_mod.urllib.request,
        "urlopen",
        lambda request, timeout=30: _JsonResp(b'{"status":302,"message":"Quota exceeded"}'),
    )
    with pytest.raises(QuotaExceeded):
        client.search_region("肯德基", "杭州市", 0)

    body = ('{"status":%s,"message":"配额校验失败"}' % STATUS_QUOTA_CHECK_FAILED).encode()
    monkeypatch.setattr(
        client_mod.urllib.request,
        "urlopen",
        lambda request, timeout=30: _JsonResp(body),
    )
    with pytest.raises(QuotaExceeded):
        client.search_region("肯德基", "杭州市", 0)


def test_remaining_quota_unlimited_when_zero():
    state = state_mod.empty_state(["肯德基"], _regions(HZ_XIHU), daily_quota=0)
    assert state_mod.remaining_quota(state) is None
    state["daily_place_quota"] = 10
    state_mod.add_place_requests(state, 3)
    assert state_mod.remaining_quota(state) == 7


def test_load_state_overrides_old_daily_quota(tmp_path):
    path = str(tmp_path / "state.json")
    old = state_mod.empty_state(["肯德基"], _regions(HZ_XIHU), daily_quota=100)
    state_mod.save_state(path, old)
    loaded = state_mod.load_state(path, ["肯德基"], _regions(HZ_XIHU), daily_quota=0)
    assert loaded["daily_place_quota"] == 0


def test_load_state_rebuilds_queue_from_v1(tmp_path):
    path = str(tmp_path / "state.json")
    state_mod.save_state(path, {
        "version": 1,
        "queries": ["肯德基"],
        "daily_place_quota": 100,
        "place_requests_by_day": {"2099-01-01": 7},
        "done_task_ids": ["old"],
        "incomplete_task_ids": [],
        "queue": [{"kind": "region", "query": "肯德基", "region": "杭州市", "level": "city", "city": "杭州市"}],
    })
    loaded = state_mod.load_state(path, ["肯德基"], _regions(HZ_XIHU), daily_quota=0)
    assert loaded["version"] == 2
    assert loaded["place_requests_by_day"]["2099-01-01"] == 7
    assert loaded["done_task_ids"] == []
    assert loaded["queue"][0]["region_id"] == 101
    assert loaded["queue"][0]["region"] == "杭州市西湖区"


def test_state_enqueue_skips_done(tmp_path):
    state = state_mod.empty_state(["肯德基"], _regions(HZ_XIHU), daily_quota=100)
    task = state["queue"][0]
    state_mod.mark_done(state, task)
    state["queue"] = []
    other = scan_task_for_region_row("肯德基", {
        "id": 102, "province": "浙江省", "city": "杭州市", "area": "滨江区",
    })
    added = state_mod.enqueue_unique(state, [task, other])
    assert added == 1
    assert len(state["queue"]) == 1


def test_append_pois_dedupes(tmp_path):
    path = str(tmp_path / "pois.jsonl")
    known = set()
    rows = [
        {"uid": "a", "name": "1"},
        {"uid": "a", "name": "1-dup"},
        {"uid": "b", "name": "2"},
    ]
    assert len(state_mod.append_pois(path, rows, known)) == 2
    assert state_mod.append_pois(path, rows, known) == []
    assert state_mod.load_poi_uids(path) == {"a", "b"}


def test_log_new_pois_shows_name_and_coords(caplog):
    with caplog.at_level("INFO", logger="baidu_store_scan.state"):
        state_mod.log_new_pois([{
            "name": "肯德基(测试店)",
            "longitude": 120.123456,
            "latitude": 30.654321,
            "address": "测试路1号",
            "city": "杭州市",
            "area": "西湖区",
            "query": "肯德基",
        }])
        state_mod.log_new_pois([])
    text = "\n".join(caplog.messages)
    assert "肯德基(测试店)" in text
    assert "lng=120.123456" in text
    assert "lat=30.654321" in text
    assert "测试路1号" in text



class _FakeClient:
    def __init__(self, pages, fail_regions=None, quota_on_regions=None):
        self.pages = pages
        self.place_request_count = 0
        self.calls = []
        self.fail_regions = set(fail_regions or [])
        self.quota_on_regions = set(quota_on_regions or [])

    def search_region(self, query, region, page_num):
        self.place_request_count += 1
        self.calls.append(("region", region, page_num))
        if region in self.quota_on_regions:
            raise QuotaExceeded("Quota exceeded")
        if region in self.fail_regions:
            raise BaiduApiError(2, "param error")
        return self.pages[page_num]

    def search_around(self, query, latitude, longitude, radius_m, page_num, coord_type=1):
        self.place_request_count += 1
        self.calls.append(("around", latitude, longitude, radius_m, page_num))
        return self.pages[page_num]


def test_scanner_marks_api_error_incomplete(tmp_path):
    client = _FakeClient(pages=[], fail_regions={"杭州市西湖区"})
    state = state_mod.empty_state(["肯德基"], _regions(HZ_XIHU), daily_quota=0)
    scanner = Scanner(
        client, state, str(tmp_path / "state.json"), str(tmp_path / "pois.jsonl"), set(),
    )
    reason = scanner.run()
    assert reason == "queue_empty"
    task = scan_task_for_region_row("肯德基", HZ_XIHU)
    assert task_id(task) in state["done_task_ids"]
    assert task_id(task) in state["incomplete_task_ids"]


def test_scanner_stops_on_api_quota_and_requeues(tmp_path):
    client = _FakeClient(pages=[], quota_on_regions={"杭州市西湖区"})
    state = state_mod.empty_state(["肯德基"], _regions(HZ_XIHU), daily_quota=0)
    task = scan_task_for_region_row("肯德基", HZ_XIHU)
    scanner = Scanner(
        client, state, str(tmp_path / "state.json"), str(tmp_path / "pois.jsonl"), set(),
    )
    reason = scanner.run()
    assert reason == "api_quota"
    assert state["queue"][0]["region"] == "杭州市西湖区"
    assert task_id(task) not in state["done_task_ids"]


def test_scanner_stops_on_local_quota_mid_task(tmp_path):
    page = {
        "status": 0,
        "total": 40,
        "results": [
            {
                "uid": "p%s" % index,
                "name": "肯德基",
                "location": {"lng": 120.1, "lat": 30.2},
            }
            for index in range(PAGE_SIZE)
        ],
    }
    client = _FakeClient([page, page])
    state = state_mod.empty_state(["肯德基"], _regions(HZ_XIHU), daily_quota=1)
    task = scan_task_for_region_row("肯德基", HZ_XIHU)
    scanner = Scanner(
        client, state, str(tmp_path / "state.json"), str(tmp_path / "pois.jsonl"), set(),
    )
    reason = scanner.run()
    assert reason == "daily_quota"
    assert state["queue"][0]["region"] == "杭州市西湖区"
    assert task_id(task) not in state["done_task_ids"]


def test_scanner_truncation_enqueues_around(tmp_path):
    full_page = {
        "status": 0,
        "total": PLACE_TOTAL_CAP,
        "results": [
            {
                "uid": "p%s" % index,
                "name": "肯德基",
                "location": {"lng": 120.1 + index * 0.001, "lat": 30.2},
            }
            for index in range(PAGE_SIZE)
        ],
    }
    page_count = PLACE_TOTAL_CAP // PAGE_SIZE + 1
    pages = [full_page for _ in range(page_count)]
    client = _FakeClient(pages)
    state_path = str(tmp_path / "state.json")
    pois_path = str(tmp_path / "pois.jsonl")
    state = state_mod.empty_state(["肯德基"], _regions(HZ_XIHU), daily_quota=page_count)
    scanner = Scanner(client, state, state_path, pois_path, set())
    reason = scanner.run()
    assert reason == "daily_quota"
    around_tasks = [task for task in state["queue"] if task.get("kind") == "around"]
    assert around_tasks
    assert around_tasks[0]["region_id"] == 101
    assert task_id(scan_task_for_region_row("肯德基", HZ_XIHU)) in state["done_task_ids"]
    assert os.path.exists(pois_path)
