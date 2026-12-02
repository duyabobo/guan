#! /usr/bin/env python
# -*- coding: utf-8 -*-
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from script.export_brand_store_rename_sql import build_rename_rows, render_sql, sql_quote
from script.osm_store_import import City


def _beijing():
    return City("北京市", "北京市", 39.40, 115.70, 41.10, 117.50)


def test_sql_quote_escapes():
    assert sql_quote("肯德基(蒲芳路店)") == "'肯德基(蒲芳路店)'"
    assert sql_quote("a'b") == "'a''b'"
    assert sql_quote("Barkhor Mall-restaurant\nLinkuo East") == "'Barkhor Mall-restaurant Linkuo East'"


def test_build_and_render_rename_sql():
    points = [
        (
            4365573590,
            {
                "name": "肯德基",
                "brand:wikidata": "Q524757",
                "addr:district": "丰台区",
                "addr:street": "蒲芳路",
            },
            116.4220305,
            39.8640910,
        ),
        (
            1739043504,
            {
                "name": "肯德基",
                "brand:wikidata": "Q524757",
                "addr:district": "昌平区",
            },
            116.3236946,
            40.0555466,
        ),
    ]
    rows = build_rename_rows(
        points,
        road_cache={1739043504: "金榜园西侧路"},
        cities=[_beijing()],
    )
    assert rows[0]["name"] == "肯德基(蒲芳路店)"
    assert rows[1]["name"] == "肯德基(金榜园西侧路店)"
    sql_text, changed = render_sql(rows)
    assert changed == 2
    assert "肯德基(蒲芳路店)" in sql_text
    assert "取餐点" in sql_text
    assert "宅急送" in sql_text
    assert "status = 0" in sql_text
    assert "UPDATE address SET" in sql_text
    assert "ROUND(longitude, 5)" in sql_text
