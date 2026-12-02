#! /usr/bin/env python
# -*- coding: utf-8 -*-
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from script.region_import.pca import normalize_city_name, triples_from_pca
from script.region_import.sync import build_sync_plan
from util.const.match import MODEL_STATUS_NO, MODEL_STATUS_YES


def test_normalize_municipality_city():
    assert normalize_city_name("北京市", "市辖区") == "北京市"
    assert normalize_city_name("重庆市", "县") == "重庆市"
    assert normalize_city_name("浙江省", "杭州市") == "杭州市"


def test_triples_from_pca_fixture():
    payload = {
        "北京市": {"市辖区": ["东城区", "海淀区"]},
        "浙江省": {"杭州市": ["西湖区", "滨江区"]},
    }
    triples = triples_from_pca(payload)
    assert ("北京市", "北京市", "海淀区") in triples
    assert ("浙江省", "杭州市", "西湖区") in triples
    assert ("北京市", "市辖区", "海淀区") not in triples
    assert len(triples) == 4


def test_build_sync_plan_insert_reactivate_deactivate():
    existing = [
        (1, "北京市", "北京市", "海淀区", MODEL_STATUS_YES),
        (2, "北京市", "北京市", "朝阳区", MODEL_STATUS_NO),
        (3, "山东省", "济南市", "", MODEL_STATUS_YES),
    ]
    official = [
        ("北京市", "北京市", "海淀区"),
        ("北京市", "北京市", "朝阳区"),
        ("浙江省", "杭州市", "西湖区"),
    ]
    plan = build_sync_plan(existing, official, deactivate_extra=True)
    assert plan.to_insert == [("浙江省", "杭州市", "西湖区")]
    assert plan.to_reactivate == [2]
    assert plan.to_deactivate == [3]
    assert plan.to_purge == []
    assert plan.unchanged == 1


def test_build_sync_plan_purge_extra_hard_deletes():
    existing = [
        (1, "北京市", "北京市", "海淀区", MODEL_STATUS_YES),
        (3, "山东省", "济南市", "", MODEL_STATUS_YES),
        (4, "OSM脏数据", "某市", "", MODEL_STATUS_NO),
    ]
    official = [("北京市", "北京市", "海淀区")]
    plan = build_sync_plan(existing, official, purge_extra=True)
    assert plan.to_purge == [3, 4]
    assert plan.to_deactivate == []
    assert plan.unchanged == 1


def test_build_sync_plan_purge_wins_over_deactivate():
    existing = [
        (3, "山东省", "济南市", "", MODEL_STATUS_YES),
        (4, "旧数据", "某市", "", MODEL_STATUS_NO),
    ]
    official = [("北京市", "北京市", "海淀区")]
    plan = build_sync_plan(
        existing, official, deactivate_extra=True, purge_extra=True,
    )
    assert plan.to_purge == [3, 4]
    assert plan.to_deactivate == []


def test_build_sync_plan_without_deactivate_keeps_extra():
    existing = [(3, "山东省", "济南市", "", MODEL_STATUS_YES)]
    official = [("浙江省", "杭州市", "西湖区")]
    plan = build_sync_plan(existing, official, deactivate_extra=False)
    assert plan.to_deactivate == []
    assert plan.to_purge == []
    assert plan.to_insert == [("浙江省", "杭州市", "西湖区")]


def test_build_sync_plan_strips_existing_names():
    existing = [(9, " 北京市 ", " 北京市 ", " 海淀区 ", MODEL_STATUS_YES)]
    official = [("北京市", "北京市", "海淀区")]
    plan = build_sync_plan(existing, official, deactivate_extra=False)
    assert plan.to_insert == []
    assert plan.unchanged == 1


def test_load_pca_file(tmp_path):
    from script.region_import.pca import load_pca_file

    path = tmp_path / "pca.json"
    path.write_text(
        json.dumps({"天津市": {"市辖区": ["和平区"]}}, ensure_ascii=False),
        encoding="utf-8",
    )
    assert load_pca_file(str(path)) == [("天津市", "天津市", "和平区")]


def test_reset_and_import_dry_run_counts_without_write():
    from script.region_import import db as region_db

    class _Cursor(object):
        def execute(self, sql, args=None):
            return None

        def fetchone(self):
            return (12,)

        def __enter__(self):
            return self

        def __exit__(self, exc_type, exc, tb):
            return False

    class _Conn(object):
        def cursor(self):
            return _Cursor()

        def commit(self):
            raise AssertionError("dry-run must not commit")

    result = region_db.reset_and_import(
        _Conn(),
        [("北京市", "北京市", "海淀区"), ("浙江省", "杭州市", "西湖区")],
        dry_run=True,
    )
    assert result["inserted"] == 2
    assert result["purged"] == 12
    assert result["unchanged"] == 0
