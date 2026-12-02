#! /usr/bin/env python
# -*- coding: utf-8 -*-
"""扫描用城市列表：复用 OSM bbox 覆盖的地级市。"""
from collections import namedtuple

from script.osm_city_bbox import CITY_BBOX_ROWS

CityBBox = namedtuple("CityBBox", "name province south west north east")


def all_city_bboxes():
    seen = set()
    cities = []
    for row in CITY_BBOX_ROWS:
        name = row[0]
        if name in seen:
            continue
        seen.add(name)
        cities.append(CityBBox(*row))
    return tuple(cities)


def city_names():
    return tuple(city.name for city in all_city_bboxes())


def bbox_by_name():
    return {city.name: city for city in all_city_bboxes()}
