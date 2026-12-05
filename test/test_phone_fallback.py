#! /usr/bin/env python
# -*- coding: utf-8 -*-
import datetime
from types import SimpleNamespace

from service import phone_fallback
from service.common.notice_due import NoticeJob
from util.const.notice import SCENE_MEET_SOON


def test_place_names_batch_maps_activity_to_store(monkeypatch):
    activities = [
        SimpleNamespace(id=1, address_id=10),
        SimpleNamespace(id=2, address_id=20),
    ]
    addresses = [
        SimpleNamespace(id=10, name='星巴克中关村店'),
        SimpleNamespace(id=20, name=' 瑞幸五道口店 '),
    ]
    monkeypatch.setattr(phone_fallback.ActivityModel, 'list_by_ids', lambda ids: activities)
    monkeypatch.setattr(phone_fallback.AddressModel, 'listByIds', lambda ids: addresses)
    assert phone_fallback._place_names([1, 2]) == {
        1: '星巴克中关村店',
        2: '瑞幸五道口店',
    }


def test_outbound_uses_place_and_note():
    start = datetime.datetime(2026, 12, 5, 10, 0)
    job = NoticeJob(7, SCENE_MEET_SOON, 99, start)
    outbound, missing = phone_fallback._outbound(
        [job],
        {7: '13800138000'},
        {99: '星巴克中关村店'},
    )
    assert missing == 0
    assert len(outbound) == 1
    item = outbound[0]
    assert item['when'] == '12月05日 10:00'
    assert item['place'] == '星巴克中关村店'
    assert item['note'] == '你好老板，我十点约了人'
    assert 'title' not in item


def test_outbound_falls_back_when_place_missing():
    start = datetime.datetime(2026, 12, 5, 10, 0)
    job = NoticeJob(7, SCENE_MEET_SOON, 99, start)
    outbound, missing = phone_fallback._outbound([job], {7: '13800138000'}, {})
    assert missing == 0
    assert outbound[0]['place'] == phone_fallback.PLACE_FALLBACK


def test_place_names_empty_activities(monkeypatch):
    monkeypatch.setattr(phone_fallback.ActivityModel, 'list_by_ids', lambda ids: [])
    assert phone_fallback._place_names([1, 2]) == {}


def test_outbound_missing_phone_is_counted():
    start = datetime.datetime(2026, 12, 5, 10, 0)
    job = NoticeJob(7, SCENE_MEET_SOON, 99, start)
    outbound, missing = phone_fallback._outbound([job], {}, {99: '星巴克'})
    assert outbound == []
    assert missing == 1
