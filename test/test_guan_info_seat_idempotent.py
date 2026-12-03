#! /usr/bin/env python
# -*- coding: utf-8 -*-
from types import SimpleNamespace

from service.guan_info import is_activity_participant, seat_op_already_applied
from util.const.base import (
    GUAN_INFO_OP_TYPE_INVITE, GUAN_INFO_OP_TYPE_JOIN, GUAN_INFO_OP_TYPE_QUIT,
)


def _activity(boy=0, girl=0):
    return SimpleNamespace(boy_passport_id=boy, girl_passport_id=girl)


def test_is_activity_participant_for_either_seat():
    assert is_activity_participant(7, _activity(boy=7)) is True
    assert is_activity_participant(8, _activity(girl=8)) is True
    assert is_activity_participant(9, _activity(boy=7, girl=8)) is False
    assert is_activity_participant(0, _activity(boy=7)) is False
    assert is_activity_participant(7, None) is False


def test_seat_op_noop_when_already_on_this_activity():
    assert seat_op_already_applied(GUAN_INFO_OP_TYPE_INVITE, 7, _activity(boy=7)) is True
    assert seat_op_already_applied(GUAN_INFO_OP_TYPE_JOIN, 8, _activity(girl=8)) is True


def test_seat_op_not_noop_for_other_user_or_quit():
    activity = _activity(boy=7, girl=8)
    assert seat_op_already_applied(GUAN_INFO_OP_TYPE_INVITE, 9, activity) is False
    assert seat_op_already_applied(GUAN_INFO_OP_TYPE_JOIN, 9, activity) is False
    assert seat_op_already_applied(GUAN_INFO_OP_TYPE_QUIT, 7, activity) is False


def test_seat_op_not_noop_without_activity_or_passport():
    assert seat_op_already_applied(GUAN_INFO_OP_TYPE_INVITE, 7, None) is False
    assert seat_op_already_applied(GUAN_INFO_OP_TYPE_INVITE, 0, _activity(boy=7)) is False
