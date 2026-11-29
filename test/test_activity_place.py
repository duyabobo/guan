#! /usr/bin/env python
# -*- coding: utf-8 -*-
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from service.common.activity_place import build_activity_place


class _Address(object):
    def __init__(self, name='', latitude=0, longitude=0):
        self.name = name
        self.latitude = latitude
        self.longitude = longitude


def test_build_activity_place_with_coords():
    place = build_activity_place(
        _Address(name='五道口东来顺', latitude=39.992, longitude=116.338),
        time_str='2026-11-29 19:00',
        img='https://cdn.example/a.jpg',
    )
    assert place['address'] == '五道口东来顺'
    assert place['time'] == '2026-11-29 19:00'
    assert place['img'] == 'https://cdn.example/a.jpg'
    assert place['latitude'] == 39.992
    assert place['longitude'] == 116.338


def test_build_activity_place_without_address():
    place = build_activity_place(None, time_str='2026-11-29 10:00', img='')
    assert place['address'] == ''
    assert place['latitude'] == 0
    assert place['longitude'] == 0
    assert place['time'] == '2026-11-29 10:00'


def test_build_activity_place_missing_coords_defaults_zero():
    place = build_activity_place(_Address(name='未标注地点'), time_str='', img='')
    assert place['address'] == '未标注地点'
    assert place['latitude'] == 0
    assert place['longitude'] == 0
