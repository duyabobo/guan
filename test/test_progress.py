#! /usr/bin/env python
# -*- coding: utf-8 -*-
"""
单元测试：进展状态计算逻辑（progress status）

测试对象：
  - util/const/progress.py ：常量 + calc_activity_progress + get_bottom_buttons
  - 两个函数均为纯函数，无 DB 依赖，可直接单元测试。
"""
import datetime
import math
import os
import sys

# 确保 guan 目录在 Python 路径中
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

import pytest
from unittest.mock import MagicMock

from util.const.progress import (
    PROGRESS_NO_CONFIG, PROGRESS_NOT_SELECTED, PROGRESS_SELECTED,
    PROGRESS_WAIT_MEET, PROGRESS_MET, PROGRESS_AGREE, PROGRESS_DISAGREE,
    PROGRESS_DESC, PROGRESS_SORT_WEIGHT,
    HEART_KIND_BROKEN, HEART_KIND_DOUBLE, HEART_KIND_EMPTY, HEART_KIND_HALF, HEART_KIND_MATCH,
    HEART_KIND_SINGLE, HEART_KIND_SOLID, HEART_SORT_ORDER,
    HOLD_APPOINTMENT, HOLD_FIT, OP_CHOOSE_FIT, OP_TOWARD_MEET,
    HALF_FIT_HINT, QUIT_LOCK_BEFORE_START, UNFIT_SYNC_HINT,
    arrival_lead_ok, build_meet_share_guide, calc_activity_progress, calc_list_has_match,
    calc_list_heart_kind, clue_list_sort_key, empty_list_sort_key, fit_marks_only_self,
    get_bottom_buttons, hold_block_reason, meet_choice_ready, min_lead_minutes_for_distance,
    next_results_after_my_fit, quit_is_allowed, relationship_hold, result_change_allowed,
    should_include_activity_for_match,
)
from util.const.match import MODEL_ACTIVITY_STATE_EMPTY, MODEL_ACTIVITY_STATE_INVITING
from util.const.base import (
    GUAN_INFO_OP_TYPE_INVITE, GUAN_INFO_OP_TYPE_JOIN, GUAN_INFO_OP_TYPE_QUIT,
    MODEL_MEET_RESULT_FIT_CHOICE, MODEL_MEET_RESULT_UNFIT_CHOICE, MODEL_MEET_RESULT_UNKNOWN
)
from util.const.match import (
    MODEL_ACTIVITY_STATE_EMPTY, MODEL_ACTIVITY_STATE_INVITING,
    MODEL_ACTIVITY_STATE_INVITE_SUCCESS
)


# ────────────────────────────────────────────
# 辅助构造 mock activity 对象
# ────────────────────────────────────────────

def make_activity(
    state=MODEL_ACTIVITY_STATE_EMPTY,
    boy_pid=0, girl_pid=0,
    start_time=None,
    boy_result=0, girl_result=0,
):
    a = MagicMock()
    a.state = state
    a.boy_passport_id = boy_pid
    a.girl_passport_id = girl_pid
    a.start_time = start_time or datetime.datetime.now() + datetime.timedelta(days=7)
    a.boy_meet_result = boy_result
    a.girl_meet_result = girl_result
    return a


MY_PID = 100
OTHER_PID = 200


# ────────────────────────────────────────────
# 1. 常量正确性
# ────────────────────────────────────────────

class TestProgressConstants:
    def test_all_statuses_have_desc(self):
        for status in [PROGRESS_NO_CONFIG, PROGRESS_NOT_SELECTED, PROGRESS_SELECTED,
                       PROGRESS_WAIT_MEET, PROGRESS_MET, PROGRESS_AGREE, PROGRESS_DISAGREE]:
            assert status in PROGRESS_DESC, f"缺少 PROGRESS_DESC 中状态 {status} 的文案"

    def test_all_statuses_have_sort_weight(self):
        for status in [PROGRESS_NO_CONFIG, PROGRESS_NOT_SELECTED, PROGRESS_SELECTED,
                       PROGRESS_WAIT_MEET, PROGRESS_MET, PROGRESS_AGREE, PROGRESS_DISAGREE]:
            assert status in PROGRESS_SORT_WEIGHT

    def test_sort_weight_order(self):
        """优先级：AGREE/DISAGREE > MET > WAIT_MEET > SELECTED > NOT_SELECTED > NO_CONFIG"""
        assert PROGRESS_SORT_WEIGHT[PROGRESS_AGREE] > PROGRESS_SORT_WEIGHT[PROGRESS_MET]
        assert PROGRESS_SORT_WEIGHT[PROGRESS_DISAGREE] > PROGRESS_SORT_WEIGHT[PROGRESS_MET]
        assert PROGRESS_SORT_WEIGHT[PROGRESS_MET] > PROGRESS_SORT_WEIGHT[PROGRESS_WAIT_MEET]
        assert PROGRESS_SORT_WEIGHT[PROGRESS_WAIT_MEET] > PROGRESS_SORT_WEIGHT[PROGRESS_SELECTED]
        assert PROGRESS_SORT_WEIGHT[PROGRESS_SELECTED] > PROGRESS_SORT_WEIGHT[PROGRESS_NOT_SELECTED]
        assert PROGRESS_SORT_WEIGHT[PROGRESS_NOT_SELECTED] > PROGRESS_SORT_WEIGHT[PROGRESS_NO_CONFIG]


# ────────────────────────────────────────────
# 2. calc_activity_progress（纯函数测试）
# ────────────────────────────────────────────

class TestCalcActivityProgress:

    def test_not_participant_returns_not_selected(self):
        activity = make_activity(state=MODEL_ACTIVITY_STATE_EMPTY, boy_pid=0, girl_pid=0)
        assert calc_activity_progress(MY_PID, activity) == PROGRESS_NOT_SELECTED

    def test_other_participant_returns_not_selected(self):
        """活动已有邀请人，但不是自己"""
        activity = make_activity(state=MODEL_ACTIVITY_STATE_INVITING, boy_pid=OTHER_PID, girl_pid=0)
        assert calc_activity_progress(MY_PID, activity) == PROGRESS_NOT_SELECTED

    def test_single_participant_returns_selected(self):
        activity = make_activity(state=MODEL_ACTIVITY_STATE_INVITING, boy_pid=MY_PID, girl_pid=0)
        assert calc_activity_progress(MY_PID, activity) == PROGRESS_SELECTED

    def test_single_participant_girl_returns_selected(self):
        activity = make_activity(state=MODEL_ACTIVITY_STATE_INVITING, boy_pid=0, girl_pid=MY_PID)
        assert calc_activity_progress(MY_PID, activity) == PROGRESS_SELECTED

    def test_both_joined_future_time_returns_wait_meet(self):
        future = datetime.datetime.now() + datetime.timedelta(days=3)
        activity = make_activity(
            state=MODEL_ACTIVITY_STATE_INVITE_SUCCESS,
            boy_pid=MY_PID, girl_pid=OTHER_PID,
            start_time=future
        )
        assert calc_activity_progress(MY_PID, activity) == PROGRESS_WAIT_MEET

    def test_unset_after_meet_stays_wait_meet(self):
        """没选合适或不合适时，过了活动时间仍是约活动。"""
        past = datetime.datetime.now() - datetime.timedelta(days=1)
        activity = make_activity(
            state=MODEL_ACTIVITY_STATE_INVITE_SUCCESS,
            boy_pid=MY_PID, girl_pid=OTHER_PID,
            start_time=past, boy_result=0, girl_result=0
        )
        assert calc_activity_progress(MY_PID, activity) == PROGRESS_WAIT_MEET
        assert calc_list_heart_kind(PROGRESS_WAIT_MEET) == HEART_KIND_DOUBLE

    def test_unset_after_seven_days_counts_as_fit(self):
        past = datetime.datetime.now() - datetime.timedelta(days=8)
        activity = make_activity(
            state=MODEL_ACTIVITY_STATE_INVITE_SUCCESS,
            boy_pid=MY_PID, girl_pid=OTHER_PID,
            start_time=past, boy_result=0, girl_result=0
        )
        assert calc_activity_progress(MY_PID, activity) == PROGRESS_AGREE

    def test_agree_both_fit(self):
        past = datetime.datetime.now() - datetime.timedelta(days=1)
        activity = make_activity(
            state=MODEL_ACTIVITY_STATE_INVITE_SUCCESS,
            boy_pid=MY_PID, girl_pid=OTHER_PID,
            start_time=past,
            boy_result=MODEL_MEET_RESULT_FIT_CHOICE,
            girl_result=MODEL_MEET_RESULT_FIT_CHOICE,
        )
        assert calc_activity_progress(MY_PID, activity) == PROGRESS_AGREE

    def test_disagree_my_unfit(self):
        """自己选了不合适"""
        past = datetime.datetime.now() - datetime.timedelta(days=1)
        activity = make_activity(
            state=MODEL_ACTIVITY_STATE_INVITE_SUCCESS,
            boy_pid=MY_PID, girl_pid=OTHER_PID,
            start_time=past,
            boy_result=MODEL_MEET_RESULT_UNFIT_CHOICE,
            girl_result=MODEL_MEET_RESULT_FIT_CHOICE,
        )
        assert calc_activity_progress(MY_PID, activity) == PROGRESS_DISAGREE
        assert calc_activity_progress(OTHER_PID, activity) == PROGRESS_DISAGREE
        assert calc_list_heart_kind(PROGRESS_DISAGREE) == HEART_KIND_BROKEN

    def test_disagree_opposite_unfit(self):
        """对方选了不合适"""
        past = datetime.datetime.now() - datetime.timedelta(days=1)
        activity = make_activity(
            state=MODEL_ACTIVITY_STATE_INVITE_SUCCESS,
            boy_pid=MY_PID, girl_pid=OTHER_PID,
            start_time=past,
            boy_result=MODEL_MEET_RESULT_FIT_CHOICE,
            girl_result=MODEL_MEET_RESULT_UNFIT_CHOICE,
        )
        assert calc_activity_progress(MY_PID, activity) == PROGRESS_DISAGREE
        assert calc_activity_progress(OTHER_PID, activity) == PROGRESS_DISAGREE
        assert calc_list_heart_kind(PROGRESS_DISAGREE) == HEART_KIND_BROKEN

    def test_disagree_both_unfit(self):
        past = datetime.datetime.now() - datetime.timedelta(days=1)
        activity = make_activity(
            state=MODEL_ACTIVITY_STATE_INVITE_SUCCESS,
            boy_pid=MY_PID, girl_pid=OTHER_PID,
            start_time=past,
            boy_result=MODEL_MEET_RESULT_UNFIT_CHOICE,
            girl_result=MODEL_MEET_RESULT_UNFIT_CHOICE,
        )
        assert calc_activity_progress(MY_PID, activity) == PROGRESS_DISAGREE

    def test_met_partial_result_only_me(self):
        """自己已选择合适，对方尚未选择 → 半实心"""
        past = datetime.datetime.now() - datetime.timedelta(days=1)
        activity = make_activity(
            state=MODEL_ACTIVITY_STATE_INVITE_SUCCESS,
            boy_pid=MY_PID, girl_pid=OTHER_PID,
            start_time=past,
            boy_result=MODEL_MEET_RESULT_FIT_CHOICE,
            girl_result=0,
        )
        assert calc_activity_progress(MY_PID, activity) == PROGRESS_MET
        assert calc_activity_progress(OTHER_PID, activity) == PROGRESS_MET
        assert calc_list_heart_kind(PROGRESS_MET) == HEART_KIND_HALF

    def test_met_partial_result_only_opposite(self):
        """对方已选择合适，自己尚未选择 → 半实心"""
        past = datetime.datetime.now() - datetime.timedelta(days=1)
        activity = make_activity(
            state=MODEL_ACTIVITY_STATE_INVITE_SUCCESS,
            boy_pid=MY_PID, girl_pid=OTHER_PID,
            start_time=past,
            boy_result=0,
            girl_result=MODEL_MEET_RESULT_FIT_CHOICE,
        )
        assert calc_activity_progress(MY_PID, activity) == PROGRESS_MET

    def test_as_girl_perspective(self):
        """以女方视角判断，双方合适 → AGREE"""
        past = datetime.datetime.now() - datetime.timedelta(days=1)
        activity = make_activity(
            state=MODEL_ACTIVITY_STATE_INVITE_SUCCESS,
            boy_pid=OTHER_PID, girl_pid=MY_PID,
            start_time=past,
            boy_result=MODEL_MEET_RESULT_FIT_CHOICE,
            girl_result=MODEL_MEET_RESULT_FIT_CHOICE,
        )
        assert calc_activity_progress(MY_PID, activity) == PROGRESS_AGREE


# ────────────────────────────────────────────
# 3. get_bottom_buttons（纯函数测试）
# ────────────────────────────────────────────

class TestGetBottomButtons:

    def test_not_selected_invite_shows_initiate(self):
        buttons = get_bottom_buttons(PROGRESS_NOT_SELECTED, GUAN_INFO_OP_TYPE_INVITE)
        assert len(buttons) == 1
        assert buttons[0]['label'] == '发起见面'
        assert buttons[0]['action'] == 'operate'
        assert buttons[0]['needConfirm'] is False
        assert buttons[0]['askSubscribe'] is True

    def test_not_selected_join_shows_meet(self):
        buttons = get_bottom_buttons(PROGRESS_NOT_SELECTED, GUAN_INFO_OP_TYPE_JOIN)
        assert buttons[0]['label'] == '见面'
        assert buttons[0]['needConfirm'] is False
        assert buttons[0]['askSubscribe'] is True

    def test_selected_shows_cancel_with_confirm(self):
        buttons = get_bottom_buttons(PROGRESS_SELECTED, GUAN_INFO_OP_TYPE_QUIT)
        assert len(buttons) == 1
        assert buttons[0]['label'] == '取消'
        assert buttons[0]['opType'] == GUAN_INFO_OP_TYPE_QUIT
        assert buttons[0]['needConfirm'] is True
        assert buttons[0]['askSubscribe'] is True

    def test_wait_meet_shows_cancel_with_confirm(self):
        start = datetime.datetime(2026, 10, 24, 18, 0, 0)
        now = start - QUIT_LOCK_BEFORE_START - datetime.timedelta(hours=1)
        buttons = get_bottom_buttons(
            PROGRESS_WAIT_MEET, GUAN_INFO_OP_TYPE_QUIT, start_time=start, now=now,
        )
        assert buttons[0]['label'] == '取消'
        assert buttons[0]['needConfirm'] is True
        assert buttons[0]['askSubscribe'] is True

    def test_quit_locked_from_two_hours_before_start_until_choice(self):
        start = datetime.datetime(2026, 10, 24, 18, 0, 0)
        before_lock = start - QUIT_LOCK_BEFORE_START - datetime.timedelta(seconds=1)
        at_lock = start - QUIT_LOCK_BEFORE_START
        assert quit_is_allowed(PROGRESS_SELECTED) is True
        assert quit_is_allowed(PROGRESS_WAIT_MEET, start_time=start, now=before_lock) is True
        assert quit_is_allowed(PROGRESS_WAIT_MEET, start_time=start, now=at_lock) is False
        assert quit_is_allowed(
            PROGRESS_WAIT_MEET, start_time=start,
            now=start + datetime.timedelta(minutes=30),
        ) is False
        assert quit_is_allowed(PROGRESS_WAIT_MEET, True, start_time=start) is False
        assert quit_is_allowed(PROGRESS_MET) is False
        assert quit_is_allowed(PROGRESS_AGREE) is False
        assert quit_is_allowed(PROGRESS_NOT_SELECTED) is False

    def test_choice_buttons_one_hour_after_meet(self):
        start = datetime.datetime(2026, 10, 24, 18, 0, 0)
        activity = make_activity(
            state=MODEL_ACTIVITY_STATE_INVITE_SUCCESS,
            boy_pid=MY_PID, girl_pid=OTHER_PID, start_time=start,
        )
        before = start + datetime.timedelta(minutes=59)
        after = start + datetime.timedelta(hours=1, minutes=1)
        assert meet_choice_ready(activity, before) is False
        assert meet_choice_ready(activity, after) is True
        mid = get_bottom_buttons(
            PROGRESS_WAIT_MEET, GUAN_INFO_OP_TYPE_QUIT, False,
            start_time=start, now=before,
        )
        late = get_bottom_buttons(PROGRESS_WAIT_MEET, GUAN_INFO_OP_TYPE_QUIT, True)
        assert mid == []
        assert [btn['label'] for btn in late] == ['合适', '不合适']
        assert late[0]['hint'] == HALF_FIT_HINT
        assert late[0]['askSubscribe'] is True
        assert late[1]['hint'] == UNFIT_SYNC_HINT
        assert late[1]['askSubscribe'] is True

    def test_fit_and_unfit_actions_are_allowed_only_in_window(self):
        assert result_change_allowed(PROGRESS_WAIT_MEET, MODEL_MEET_RESULT_FIT_CHOICE, False) is False
        assert result_change_allowed(PROGRESS_WAIT_MEET, MODEL_MEET_RESULT_FIT_CHOICE, True) is True
        assert result_change_allowed(PROGRESS_AGREE, MODEL_MEET_RESULT_UNFIT_CHOICE, False) is True
        assert result_change_allowed(PROGRESS_DISAGREE, MODEL_MEET_RESULT_FIT_CHOICE, False) is True

    def test_met_shows_fit_and_unfit(self):
        buttons = get_bottom_buttons(PROGRESS_MET, GUAN_INFO_OP_TYPE_QUIT)
        labels = {b['label'] for b in buttons}
        assert '合适' in labels
        assert '不合适' in labels
        assert len(buttons) == 2
        assert all(b['needConfirm'] for b in buttons)
        assert all(b['askSubscribe'] for b in buttons)

    def test_met_buttons_correct_values(self):
        buttons = get_bottom_buttons(PROGRESS_MET, GUAN_INFO_OP_TYPE_QUIT)
        fit_btn = next(b for b in buttons if b['label'] == '合适')
        unfit_btn = next(b for b in buttons if b['label'] == '不合适')
        assert fit_btn['value'] == MODEL_MEET_RESULT_FIT_CHOICE
        assert fit_btn['hint'] == HALF_FIT_HINT
        assert unfit_btn['value'] == MODEL_MEET_RESULT_UNFIT_CHOICE

    def test_half_hides_fit_after_i_chose(self):
        buttons = get_bottom_buttons(
            PROGRESS_MET, GUAN_INFO_OP_TYPE_QUIT, my_result=MODEL_MEET_RESULT_FIT_CHOICE,
        )
        assert [btn['label'] for btn in buttons] == ['不合适']
        assert buttons[0]['askSubscribe'] is True

    def test_fit_click_marks_only_self_until_both_choose(self):
        assert fit_marks_only_self(PROGRESS_WAIT_MEET, MODEL_MEET_RESULT_FIT_CHOICE) is True
        assert fit_marks_only_self(PROGRESS_MET, MODEL_MEET_RESULT_FIT_CHOICE) is True
        assert fit_marks_only_self(PROGRESS_DISAGREE, MODEL_MEET_RESULT_FIT_CHOICE) is True
        assert fit_marks_only_self(PROGRESS_WAIT_MEET, MODEL_MEET_RESULT_UNFIT_CHOICE) is False

    def test_restore_clears_partner_unfit(self):
        boy_result, girl_result = next_results_after_my_fit(
            MODEL_MEET_RESULT_UNFIT_CHOICE, MODEL_MEET_RESULT_UNFIT_CHOICE, True,
        )
        assert boy_result == MODEL_MEET_RESULT_FIT_CHOICE
        assert girl_result == MODEL_MEET_RESULT_UNKNOWN
        both_fit = next_results_after_my_fit(0, MODEL_MEET_RESULT_FIT_CHOICE, True)
        assert both_fit == (MODEL_MEET_RESULT_FIT_CHOICE, MODEL_MEET_RESULT_FIT_CHOICE)

    def test_agree_shows_end_relationship(self):
        buttons = get_bottom_buttons(PROGRESS_AGREE, GUAN_INFO_OP_TYPE_QUIT)
        assert len(buttons) == 1
        assert buttons[0]['label'] == '结束关系'
        assert buttons[0]['value'] == MODEL_MEET_RESULT_UNFIT_CHOICE
        assert buttons[0]['hint'] == UNFIT_SYNC_HINT
        assert buttons[0]['needConfirm'] is True
        assert buttons[0]['askSubscribe'] is True

    def test_disagree_shows_restore_relationship(self):
        buttons = get_bottom_buttons(PROGRESS_DISAGREE, GUAN_INFO_OP_TYPE_QUIT)
        assert len(buttons) == 1
        assert buttons[0]['label'] == '恢复关系'
        assert buttons[0]['value'] == MODEL_MEET_RESULT_FIT_CHOICE
        assert buttons[0]['hint'] == HALF_FIT_HINT
        assert buttons[0]['needConfirm'] is True
        assert buttons[0]['askSubscribe'] is True


class TestRelationshipHold:

    def test_future_success_holds_appointment(self):
        future = datetime.datetime.now() + datetime.timedelta(days=2)
        activity = make_activity(
            state=MODEL_ACTIVITY_STATE_INVITE_SUCCESS,
            boy_pid=MY_PID, girl_pid=OTHER_PID, start_time=future,
        )
        assert relationship_hold(MY_PID, activity) == HOLD_APPOINTMENT

    def test_both_fit_holds_fit(self):
        past = datetime.datetime.now() - datetime.timedelta(days=1)
        activity = make_activity(
            state=MODEL_ACTIVITY_STATE_INVITE_SUCCESS,
            boy_pid=MY_PID, girl_pid=OTHER_PID, start_time=past,
            boy_result=MODEL_MEET_RESULT_FIT_CHOICE,
            girl_result=MODEL_MEET_RESULT_FIT_CHOICE,
        )
        assert relationship_hold(MY_PID, activity) == HOLD_FIT

    def test_half_holds_fit_for_both_sides(self):
        past = datetime.datetime.now() - datetime.timedelta(days=1)
        met = make_activity(
            state=MODEL_ACTIVITY_STATE_INVITE_SUCCESS,
            boy_pid=MY_PID, girl_pid=OTHER_PID, start_time=past,
            boy_result=MODEL_MEET_RESULT_FIT_CHOICE,
        )
        assert relationship_hold(MY_PID, met) == HOLD_FIT
        assert relationship_hold(OTHER_PID, met) == HOLD_FIT

    def test_disagree_holds_nothing(self):
        past = datetime.datetime.now() - datetime.timedelta(days=1)
        disagree = make_activity(
            state=MODEL_ACTIVITY_STATE_INVITE_SUCCESS,
            boy_pid=MY_PID, girl_pid=OTHER_PID, start_time=past,
            boy_result=MODEL_MEET_RESULT_UNFIT_CHOICE,
        )
        assert relationship_hold(MY_PID, disagree) == ""

    def test_appointment_blocks_new_meeting_only(self):
        assert hold_block_reason(OP_TOWARD_MEET, True, False) == HOLD_APPOINTMENT
        assert hold_block_reason(OP_CHOOSE_FIT, True, False) == ""

    def test_fit_blocks_meeting_and_another_fit(self):
        assert hold_block_reason(OP_TOWARD_MEET, False, True) == HOLD_FIT
        assert hold_block_reason(OP_CHOOSE_FIT, False, True) == HOLD_FIT
        assert hold_block_reason(OP_CHOOSE_FIT, True, True) == HOLD_FIT

    def test_no_config_returns_empty(self):
        buttons = get_bottom_buttons(PROGRESS_NO_CONFIG, GUAN_INFO_OP_TYPE_INVITE)
        assert buttons == []


class TestMeetShareGuide:

    def test_wait_meet_can_share(self):
        guide = build_meet_share_guide(PROGRESS_WAIT_MEET, "分享", viewer=False)
        assert guide == {"enabled": True, "label": "分享"}

    def test_other_progress_cannot_share(self):
        for status in (
            PROGRESS_NOT_SELECTED, PROGRESS_SELECTED, PROGRESS_MET,
            PROGRESS_AGREE, PROGRESS_DISAGREE, PROGRESS_NO_CONFIG,
        ):
            guide = build_meet_share_guide(status, "分享", viewer=False)
            assert guide == {"enabled": False, "label": ""}

    def test_viewer_cannot_share(self):
        guide = build_meet_share_guide(PROGRESS_WAIT_MEET, "分享", viewer=True)
        assert guide == {"enabled": False, "label": ""}


# ────────────────────────────────────────────
# 4. 列表排序逻辑
# ────────────────────────────────────────────

class TestGuanguanListSorting:

    def test_sort_order_full(self):
        """全状态排序：AGREE/DISAGREE 最高，NOT_SELECTED 最低"""
        pairs = [
            (None, PROGRESS_NOT_SELECTED),
            (None, PROGRESS_AGREE),
            (None, PROGRESS_MET),
            (None, PROGRESS_SELECTED),
            (None, PROGRESS_WAIT_MEET),
            (None, PROGRESS_DISAGREE),
        ]
        pairs.sort(key=lambda x: PROGRESS_SORT_WEIGHT.get(x[1], 0), reverse=True)
        sorted_statuses = [p for _, p in pairs]

        assert sorted_statuses[0] in (PROGRESS_AGREE, PROGRESS_DISAGREE)
        assert sorted_statuses[1] in (PROGRESS_AGREE, PROGRESS_DISAGREE)
        assert sorted_statuses[-1] == PROGRESS_NOT_SELECTED

    def test_agree_and_disagree_both_before_met(self):
        pairs = [
            (None, PROGRESS_MET),
            (None, PROGRESS_AGREE),
            (None, PROGRESS_DISAGREE),
        ]
        pairs.sort(key=lambda x: PROGRESS_SORT_WEIGHT[x[1]], reverse=True)
        top_two_statuses = {p for _, p in pairs[:2]}
        assert top_two_statuses == {PROGRESS_AGREE, PROGRESS_DISAGREE}

    def test_wait_meet_before_selected(self):
        assert PROGRESS_SORT_WEIGHT[PROGRESS_WAIT_MEET] > PROGRESS_SORT_WEIGHT[PROGRESS_SELECTED]

    def test_selected_before_not_selected(self):
        assert PROGRESS_SORT_WEIGHT[PROGRESS_SELECTED] > PROGRESS_SORT_WEIGHT[PROGRESS_NOT_SELECTED]


class TestGuanguanHeartKind:

    def test_heart_kind_mapping(self):
        assert calc_list_heart_kind(PROGRESS_DISAGREE) == HEART_KIND_BROKEN
        assert calc_list_heart_kind(PROGRESS_AGREE) == HEART_KIND_SOLID
        assert calc_list_heart_kind(PROGRESS_MET) == HEART_KIND_HALF
        assert calc_list_heart_kind(PROGRESS_WAIT_MEET) == HEART_KIND_DOUBLE
        assert calc_list_heart_kind(PROGRESS_SELECTED) == HEART_KIND_SINGLE
        assert calc_list_heart_kind(PROGRESS_NOT_SELECTED, has_match=True) == HEART_KIND_MATCH
        assert calc_list_heart_kind(PROGRESS_NOT_SELECTED, has_match=False) == HEART_KIND_EMPTY

    def test_list_has_match_by_activity_state(self):
        assert calc_list_has_match(PROGRESS_NOT_SELECTED, MODEL_ACTIVITY_STATE_EMPTY, {1}) is False
        assert calc_list_has_match(PROGRESS_NOT_SELECTED, MODEL_ACTIVITY_STATE_INVITING, set()) is True
        assert calc_list_has_match(PROGRESS_WAIT_MEET, MODEL_ACTIVITY_STATE_INVITE_SUCCESS, set()) is False

    def test_arrival_lead_by_distance_bucket(self):
        from util.const.progress import LEAD_MINUTES_PER_DISTANCE_BUCKET

        near_lead = min_lead_minutes_for_distance(5)
        mid_lead = min_lead_minutes_for_distance(15)
        assert near_lead == LEAD_MINUTES_PER_DISTANCE_BUCKET
        assert mid_lead == 2 * LEAD_MINUTES_PER_DISTANCE_BUCKET
        assert arrival_lead_ok(5, near_lead - 1) is False
        assert arrival_lead_ok(5, near_lead) is True
        assert arrival_lead_ok(10, near_lead) is True
        assert arrival_lead_ok(15, mid_lead - 1) is False
        assert arrival_lead_ok(15, mid_lead) is True
        assert arrival_lead_ok(None, 999) is False
        assert arrival_lead_ok(5, None) is False

    def test_list_max_distance_follows_env(self, monkeypatch):
        from util.const.progress import MAX_LIST_DISTANCE_KM, list_max_distance_km

        monkeypatch.setenv("LIST_MAX_DISTANCE_KM", "50")
        assert list_max_distance_km() == 50
        monkeypatch.setenv("LIST_MAX_DISTANCE_KM", "0")
        assert list_max_distance_km() == MAX_LIST_DISTANCE_KM
        monkeypatch.setenv("LIST_MAX_DISTANCE_KM", "abc")
        assert list_max_distance_km() == MAX_LIST_DISTANCE_KM

    def test_match_filter_for_candidates(self):
        assert should_include_activity_for_match(
            PROGRESS_NOT_SELECTED, 1, MODEL_ACTIVITY_STATE_EMPTY, set(), MODEL_ACTIVITY_STATE_EMPTY
        ) is False
        assert should_include_activity_for_match(
            PROGRESS_NOT_SELECTED, 1, MODEL_ACTIVITY_STATE_EMPTY, {1}, MODEL_ACTIVITY_STATE_EMPTY
        ) is True
        assert should_include_activity_for_match(
            PROGRESS_NOT_SELECTED, 2, MODEL_ACTIVITY_STATE_INVITING, {2}, MODEL_ACTIVITY_STATE_EMPTY
        ) is True
        assert should_include_activity_for_match(
            PROGRESS_NOT_SELECTED, 3, MODEL_ACTIVITY_STATE_INVITING, set(), MODEL_ACTIVITY_STATE_EMPTY
        ) is False
        assert should_include_activity_for_match(
            PROGRESS_WAIT_MEET, 4, MODEL_ACTIVITY_STATE_INVITING, set(), MODEL_ACTIVITY_STATE_EMPTY
        ) is True

    def test_heart_sort_order(self):
        ordered = [
            HEART_KIND_SOLID, HEART_KIND_HALF, HEART_KIND_DOUBLE, HEART_KIND_BROKEN,
            HEART_KIND_SINGLE, HEART_KIND_MATCH,
        ]
        weights = [HEART_SORT_ORDER[kind] for kind in ordered]
        assert weights == sorted(weights)
        assert HEART_KIND_EMPTY not in HEART_SORT_ORDER

    def test_clue_sort_heart_then_time(self):
        now = datetime.datetime(2026, 1, 10, 12, 0, 0)
        sooner = now + datetime.timedelta(hours=1)
        later = now + datetime.timedelta(hours=3)
        ranked = sorted([
            (clue_list_sort_key(HEART_KIND_MATCH, sooner, now), 'match_soon'),
            (clue_list_sort_key(HEART_KIND_SINGLE, later, now), 'single_later'),
            (clue_list_sort_key(HEART_KIND_BROKEN, sooner, now), 'broken'),
            (clue_list_sort_key(HEART_KIND_DOUBLE, sooner, now), 'double'),
            (clue_list_sort_key(HEART_KIND_SOLID, later, now), 'solid_later'),
            (clue_list_sort_key(HEART_KIND_SOLID, sooner, now), 'solid_soon'),
        ], key=lambda item: item[0])
        labels = [label for _, label in ranked]
        assert labels == [
            'solid_soon', 'solid_later', 'double', 'broken', 'single_later', 'match_soon',
        ]

    def test_empty_sort_distance_then_time(self):
        now = datetime.datetime(2026, 1, 10, 12, 0, 0)
        sooner = now + datetime.timedelta(hours=1)
        later = now + datetime.timedelta(hours=3)
        ranked = sorted([
            (empty_list_sort_key(15, sooner, now), 'far_soon'),
            (empty_list_sort_key(5, later, now), 'near_later'),
            (empty_list_sort_key(5, sooner, now), 'near_soon'),
            (empty_list_sort_key(None, sooner, now), 'missing'),
        ], key=lambda item: item[0])
        labels = [label for _, label in ranked]
        assert labels == ['near_soon', 'near_later', 'far_soon', 'missing']
