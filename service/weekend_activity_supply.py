#! /usr/bin/env python
# -*- coding: utf-8 -*-
"""算出各大城市要补的周末上午场次。不访问数据库。

补 SUPPLY_HORIZON_DAYS 窗口内所有尚未开始的周六上午场次。
周五、周六上午就能带上下一个周六，避免本周六下午过后列表空窗。
"""
import datetime

from util.const.progress import MINUTES_PER_HOUR


SLOT_START_HOUR = 9
SLOT_END_HOUR = 12
SLOT_STEP_MINUTES = 30
SATURDAY = 5
DAYS_PER_WEEK = 7
# today + N；取 8 时周五起能装下「本周六 + 下周六」。
SUPPLY_HORIZON_DAYS = 8


def slot_clocks():
    """9:00 到 12:00，含两端，每半小时一个开始时间。"""
    minute = SLOT_START_HOUR * MINUTES_PER_HOUR
    last_minute = SLOT_END_HOUR * MINUTES_PER_HOUR
    clocks = []
    while minute <= last_minute:
        clocks.append((minute // MINUTES_PER_HOUR, minute % MINUTES_PER_HOUR))
        minute += SLOT_STEP_MINUTES
    return tuple(clocks)


SLOT_CLOCKS = slot_clocks()


def next_saturday_date(day):
    """day 当天或之后最近的周六（含当天若已是周六）。"""
    return day + datetime.timedelta(days=(SATURDAY - day.weekday()) % DAYS_PER_WEEK)


def weekend_slot_times(now):
    """SUPPLY_HORIZON_DAYS 天内、尚未开始的周六上午场次。"""
    last_day = now.date() + datetime.timedelta(days=SUPPLY_HORIZON_DAYS)
    saturday = next_saturday_date(now.date())
    slots = []
    while saturday <= last_day:
        slots.extend(_future_clocks_on_day(saturday, now))
        saturday = saturday + datetime.timedelta(days=DAYS_PER_WEEK)
    return slots


def activities_to_add(address_ids, slots, existing_keys):
    """已有的 (地点, 开始时间) 不再插入。"""
    existing = set(existing_keys)
    missing = []
    for address_id in address_ids:
        for slot in slots:
            key = (address_id, slot)
            if key in existing:
                continue
            missing.append(key)
    return missing


def _future_clocks_on_day(day, now):
    slots = []
    for hour, minute in SLOT_CLOCKS:
        slot = datetime.datetime(day.year, day.month, day.day, hour, minute)
        if slot > now:
            slots.append(slot)
    return slots
