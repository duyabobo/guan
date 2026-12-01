#! /usr/bin/env python
# -*- coding: utf-8 -*-
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from service.common.profile_catalog import (
    ACTIVE_DIMS,
    FILL_REQUIRED_INFO_KEYS,
    SCOPE_INFO,
    SCOPE_REQUIREMENT,
    extraction_hint,
    values_from_payload,
)
from util.const.match import (
    MODEL_EDUCATION_211_INDEX,
    MODEL_EDUCATION_985_INDEX,
    MODEL_EDUCATION_FIRST_TIER_INDEX,
)

_LIVE_DIMS = (
    "sex", "birth_year", "height", "weight", "home_region",
    "education", "major", "job",
)


def test_catalog_keeps_personal_dims_only():
    assert tuple(dim.key for dim in ACTIVE_DIMS) == _LIVE_DIMS
    assert FILL_REQUIRED_INFO_KEYS == ("sex", "birth_year", "height", "weight")
    labels = {dim.key: dim.label for dim in ACTIVE_DIMS}
    assert labels["birth_year"] == "出生年份"
    assert labels["education"] == "最高学历"
    assert labels["job"] == "职业"
    assert "hobby" not in labels


def test_extraction_hint_follows_catalog():
    hint = extraction_hint()
    assert "home_region" in hint
    assert "min_weight" in hint
    assert "education" in hint
    assert "min_education" in hint
    assert "985" in hint
    assert "major" in hint
    assert "job" in hint
    assert "hobby" not in hint
    assert "报名信息" in hint
    assert "参与偏好" in hint
    assert "个人信息" not in hint
    assert "个人期望" not in hint
    assert "live_region" not in hint
    assert "school" not in hint
    assert "first_degree" not in hint
    assert "marriage" not in hint
    assert "education_level" not in hint
    assert "study_from_year" not in hint


def test_payload_packs_education_and_ignores_unknown_fields():
    info = values_from_payload(SCOPE_INFO, {
        "sex": 1,
        "home_region": "天津",
        "education": "985",
        "school": "某大学",
        "education_level": 4,
        "study_from_year": 2014,
        "marriage": "未婚",
        "hobby": "徒步",
    })
    requirement = values_from_payload(SCOPE_REQUIREMENT, {
        "home_region": "北京",
        "min_education": "211",
        "max_education": "一本",
        "job": "工程师",
        "work": "旧职业字段",
        "hobby": "户外",
    })
    assert info["education"]["value_min"] == MODEL_EDUCATION_985_INDEX
    assert info["home_region"]["value_text"] == "天津"
    assert "school" not in info
    assert "education_level" not in info
    assert "study_from_year" not in info
    assert "marriage" not in info
    assert "hobby" not in info
    assert requirement["education"]["value_min"] == MODEL_EDUCATION_211_INDEX
    assert requirement["education"]["value_max"] == MODEL_EDUCATION_FIRST_TIER_INDEX
    assert requirement["job"]["value_text"] == "工程师"
    assert "work" not in requirement
    assert "hobby" not in requirement


def test_education_numeric_label_is_not_raw_int():
    assert values_from_payload(SCOPE_INFO, {"education": 985}) == {}
    assert values_from_payload(SCOPE_INFO, {"education": MODEL_EDUCATION_985_INDEX}) == {
        "education": {"value_min": MODEL_EDUCATION_985_INDEX, "value_max": 0, "value_text": ""},
    }


def test_choice_label_packs_to_catalog_index():
    info = values_from_payload(SCOPE_INFO, {"sex": "男"})
    assert info["sex"]["value_min"] == 1
    assert values_from_payload(SCOPE_INFO, {"sex": "没听清"}) == {}


def test_empty_payload_packs_nothing():
    assert values_from_payload(SCOPE_INFO, None) == {}
    assert values_from_payload(SCOPE_REQUIREMENT, {}) == {}
