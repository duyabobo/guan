#! /usr/bin/env python
# -*- coding: utf-8 -*-
"""品牌点位过滤：只要堂食门店，排除取餐点/外卖/得来速车道等。"""

EXCLUDE_NAME_PARTS = (
    "宅急送",
    "外卖",
    "配送",
    "配送站",
    "快速取餐",
    "车速取餐",
    "取餐点",
    "取餐柜",
    "外卖柜",
    "专用车道",
    "自动车道",
    "得来速",
)


def is_excluded_brand_place(name, description=""):
    """名称或地址命中非堂食关键词则排除。"""
    blob = "%s %s" % (name or "", description or "")
    return any(part in blob for part in EXCLUDE_NAME_PARTS)
