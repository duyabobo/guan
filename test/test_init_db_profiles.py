#! /usr/bin/env python
# -*- coding: utf-8 -*-
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'scripts'))

from init_db import (  # noqa: E402
    MOCK_PROFILE_BY_PHONE,
    PHONE_GIRL_BEIJING,
    _dims_not_in,
)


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
    for key in ("school", "major", "job", "hobby"):
        assert key in profile["info"]
        assert key not in profile["requirement"]
