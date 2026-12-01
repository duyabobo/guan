#! /usr/bin/env python
# -*- coding: utf-8 -*-
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'scripts'))

from init_db import (  # noqa: E402
    DEMO_ADDRESS_IMG,
    DEMO_LONG_JOB,
    DEMO_LONG_MAJOR,
    DEMO_LONG_REQ_JOB,
    MOCK_PROFILE_BY_PHONE,
    OVERWRITE_MOCK_PROFILE_PHONES,
    PHONE_GIRL_BEIJING,
    _address_seed_rows,
    _dims_not_in,
    _login_user_profile,
    _needs_address_img_fill,
    _tianjin_address_seed_rows,
)
from util.const.match import MODEL_EDUCATION_985_INDEX


def test_dims_not_in_keeps_missing_only():
    dims = [
        ("info", "sex", 1, 0, ""),
        ("info", "height", 170, 0, ""),
        ("requirement", "sex", 2, 0, ""),
    ]
    existing = {("info", "sex"), ("requirement", "sex")}
    assert _dims_not_in(dims, existing) == [("info", "height", 170, 0, "")]


def test_dims_not_in_empty_existing_keeps_all():
    dims = [("info", "job", 0, 0, "产品经理")]
    assert _dims_not_in(dims, None) == dims
    assert _dims_not_in(dims, set()) == dims


def test_dims_not_in_all_present_returns_empty():
    dims = [("info", "sex", 1, 0, "")]
    assert _dims_not_in(dims, {("info", "sex")}) == []


def test_beijing_girl_preview_dims_are_info_only():
    """详情展示用维度只写 info，避免期望文案把可加入场次滤掉。"""
    profile = MOCK_PROFILE_BY_PHONE[PHONE_GIRL_BEIJING]
    assert PHONE_GIRL_BEIJING in OVERWRITE_MOCK_PROFILE_PHONES
    for key in ("education", "major", "job"):
        assert key in profile["info"]
        assert key not in profile["requirement"]
    assert profile["info"]["education"] == MODEL_EDUCATION_985_INDEX
    assert profile["info"]["major"] == DEMO_LONG_MAJOR
    assert profile["info"]["job"] == DEMO_LONG_JOB
    assert "hobby" not in profile["info"]
    assert "hobby" not in profile["requirement"]


def test_login_user_profile_has_long_text_on_both_sides():
    profile = _login_user_profile()
    assert profile["info"]["job"] == DEMO_LONG_JOB
    assert profile["requirement"]["job"] == DEMO_LONG_REQ_JOB
    assert "hobby" not in profile["info"]
    assert "hobby" not in profile["requirement"]
    assert profile["requirement"]["education"][0] == MODEL_EDUCATION_985_INDEX


def test_needs_address_img_fill_only_when_empty():
    assert _needs_address_img_fill('', DEMO_ADDRESS_IMG) is True
    assert _needs_address_img_fill('   ', DEMO_ADDRESS_IMG) is True
    assert _needs_address_img_fill(None, DEMO_ADDRESS_IMG) is True
    assert _needs_address_img_fill('address/brand/kfc.png', DEMO_ADDRESS_IMG) is False
    assert _needs_address_img_fill('', '') is False


def test_demo_address_seeds_carry_cdn_img():
    rows = _address_seed_rows([1, 2]) + _tianjin_address_seed_rows(_FakeConn(), [1, 2])
    assert rows
    assert all(row['img_obj_name'] == DEMO_ADDRESS_IMG for row in rows)


class _FakeConn(object):
    """天津种子只查市区 id，这里返回固定值。"""

    def cursor(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def execute(self, sql, params=None):
        return None

    def fetchone(self):
        return (1,)
