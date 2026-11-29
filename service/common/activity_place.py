#! /usr/bin/env python
# -*- coding: utf-8 -*-


def build_activity_place(address_record, time_str, img):
    """详情页活动地点卡片字段：名称、时间、图、坐标。"""
    return {
        "img": img or "",
        "time": time_str or "",
        "address": (address_record.name if address_record else "") or "",
        "latitude": (address_record.latitude if address_record else 0) or 0,
        "longitude": (address_record.longitude if address_record else 0) or 0,
    }
