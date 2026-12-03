#! /usr/bin/env python
# -*- coding: utf-8 -*-
import datetime
import logging

from model.activity import ActivityModel
from model.address import AddressModel
from ral.cache import checkCache
from service import BaseService
from service.common.guan_helper import GuanHelper
from service.common.meet_outcome import settle_due_meets
from service.common.profile_board import ProfileBoardService
from service.common.profile_match import ProfileMatchService
from util.const.match import (
    DEFAULT_ADDRESS_URL,
    GUANGUAN_LIST_NEARBY_ADDRESS_LIMIT,
    GUANGUAN_LIST_OCCUPIED_FETCH_LIMIT,
    MODEL_SEX_FEMALE_INDEX,
    MODEL_SEX_MALE_INDEX,
)
from util.const.progress import (
    PROGRESS_NOT_SELECTED,
    PROGRESS_DESC,
    calc_activity_progress,
    calc_distance_km,
    calc_list_has_match,
    calc_list_heart_kind,
    guanguan_list_sort_key,
    limit_solid_heart_items,
    should_show_guanguan_item,
)
from util.time_cost import timecost

logger = logging.getLogger(__name__)

UNKNOWN_NEGATIVE_ONE = -1


def empty_stream_offset(received_count, clue_count):
    """前端 offset=已返回条数；空场流起点 = 已返回 − 第一页线索条数。"""
    return max(int(received_count) - int(clue_count), 0)


class GuanguanService(BaseService):

    def __init__(self, passportId):
        self.passportId = passportId
        super(GuanguanService, self).__init__()

    def _calcActivityProgress(self, activity):
        return calc_activity_progress(self.passportId, activity)

    @timecost
    @checkCache("GuanguanService:{longitude}:{latitude}:{limit}")
    def getAddressIds(self, longitude, latitude, limit):
        addressList = AddressModel.listByLongitudeLatitude(longitude, latitude)
        addressIdMapDistance = {
            a.id: (a.longitude - longitude) ** 2 + (a.latitude - latitude) ** 2
            for a in addressList
        }
        return [k for k, v in sorted(addressIdMapDistance.items(), key=lambda x: x[1])][:limit]

    @timecost
    def getAddressMapByIds(self, addressIds):
        if not addressIds:
            return {}
        addressList = AddressModel.listByIds(addressIds)
        return {a.id: a for a in addressList}

    @timecost
    def getGuanguanList(self, longitude, latitude, limit, offset=0):
        """
        分页（对齐前端 _serverCount）：
        - offset==0：第一页。实心→双心→心碎→单心，不足 pagesize 用无心兜底。
        - offset>0：已返回 offset 条后的空场；SQL 起点 = offset − 第一页线索数。
        """
        if longitude == UNKNOWN_NEGATIVE_ONE or latitude == UNKNOWN_NEGATIVE_ONE:
            return [{
                "id": UNKNOWN_NEGATIVE_ONE,
                "time": "YYYY-MM-DD HH:mm",
                "state": "",
                "progressStatus": PROGRESS_NOT_SELECTED,
                "progressDesc": "",
                "heartKind": "empty",
                "img": DEFAULT_ADDRESS_URL,
                "address": "线下见面地址",
            }], False

        now = datetime.datetime.now()
        settle_due_meets(self.passportId)
        nearby_ids = self.getAddressIds(
            longitude=round(longitude, 2),
            latitude=round(latitude, 2),
            limit=GUANGUAN_LIST_NEARBY_ADDRESS_LIMIT,
        )

        if offset <= 0:
            return self._clue_page(longitude, latitude, nearby_ids, now, limit)

        ranked_clues, _ = self._ranked_clues(longitude, latitude, nearby_ids, now)
        return self._empty_page(
            longitude, latitude, nearby_ids, now, limit,
            empty_stream_offset(offset, len(ranked_clues)),
        )

    def _clue_page(self, longitude, latitude, nearby_ids, now, limit):
        ranked, matched_ids = self._ranked_clues(longitude, latitude, nearby_ids, now)
        empty_used = 0
        if len(ranked) < limit:
            need = limit - len(ranked)
            empty_ranked, empty_has_more = self._empty_fill(
                longitude, latitude, nearby_ids, now, need,
            )
            ranked = ranked + empty_ranked
            empty_used = len(empty_ranked)
            has_more = empty_has_more
        else:
            has_more = self._has_empty_candidates(nearby_ids, now)

        logger.info(
            "列表第一页 passport=%s clues=%s empty_fill=%s has_more=%s nearby=%s",
            self.passportId, len(ranked) - empty_used, empty_used, has_more, len(nearby_ids),
        )
        return self._to_payload(ranked, matched_ids), has_more

    def _ranked_clues(self, longitude, latitude, nearby_ids, now):
        """可展示线索（不含无心兜底），排序沿用心形优先级。"""
        user_pairs, participated_ids = self._user_clue_pairs()
        match_pairs, matched_ids = self._matched_opposite_pairs(
            nearby_ids, now, participated_ids,
        )
        ranked = self._rank_items(
            user_pairs + match_pairs, longitude, latitude, now, matched_ids,
        )
        return ranked, matched_ids

    def _user_clue_pairs(self):
        pairs = []
        participated_ids = set()
        for activity in ActivityModel.getUserAllActivities(self.passportId):
            participated_ids.add(activity.id)
            pairs.append((activity, self._calcActivityProgress(activity)))
        return pairs, participated_ids

    def _matched_opposite_pairs(self, nearby_ids, now, participated_ids):
        """单心：附近仅异性发起的邀请，批量对期望后内存过滤。"""
        sex = ProfileBoardService.sex_of(self.passportId)
        if sex == MODEL_SEX_MALE_INDEX:
            sole_is_boy = False
        elif sex == MODEL_SEX_FEMALE_INDEX:
            sole_is_boy = True
        else:
            logger.info("列表匹配跳过：未填性别 passport=%s", self.passportId)
            return [], set()

        candidates = ActivityModel.list_inviting_sole_seat_by_addresses(
            nearby_ids, now, sole_is_boy, GUANGUAN_LIST_OCCUPIED_FETCH_LIMIT,
        )
        candidates = [a for a in candidates if a.id not in participated_ids]
        matched_ids = ProfileMatchService.matched_activity_ids(self.passportId, candidates)
        pairs = [
            (activity, PROGRESS_NOT_SELECTED)
            for activity in candidates if activity.id in matched_ids
        ]
        return pairs, matched_ids

    def _empty_fill(self, longitude, latitude, nearby_ids, now, need):
        """第一页兜底：取 need 条可展示空场；多取 1 条判断是否还有更多。"""
        if need <= 0:
            return [], False
        rows = ActivityModel.list_empty_by_addresses(
            nearby_ids, now, limit=need + 1, offset=0,
        )
        has_more_raw = len(rows) > need
        pairs = [(a, PROGRESS_NOT_SELECTED) for a in rows]
        ranked = self._rank_items(pairs, longitude, latitude, now, matched_ids=set())
        return ranked[:need], has_more_raw or len(ranked) > need

    def _empty_page(self, longitude, latitude, nearby_ids, now, limit, empty_offset):
        rows = ActivityModel.list_empty_by_addresses(
            nearby_ids, now, limit=limit + 1, offset=empty_offset,
        )
        has_more = len(rows) > limit
        rows = rows[:limit]
        pairs = [(a, PROGRESS_NOT_SELECTED) for a in rows]
        ranked = self._rank_items(pairs, longitude, latitude, now, matched_ids=set())
        logger.info(
            "列表空场页 passport=%s empty_offset=%s got=%s",
            self.passportId, empty_offset, len(ranked),
        )
        return self._to_payload(ranked, set()), has_more

    def _has_empty_candidates(self, nearby_ids, now):
        rows = ActivityModel.list_empty_by_addresses(nearby_ids, now, limit=1, offset=0)
        return bool(rows)

    def _rank_items(self, activity_pairs, longitude, latitude, now, matched_ids):
        address_map = self.getAddressMapByIds(list({a.address_id for a, _ in activity_pairs}))
        ranked = []
        for activity, progress in activity_pairs:
            address = address_map.get(activity.address_id)
            has_match = calc_list_has_match(progress, activity.state, activity.id in matched_ids)
            heart_kind = calc_list_heart_kind(progress, has_match=has_match)
            distance_km = calc_distance_km(
                latitude, longitude,
                address.latitude if address else 0,
                address.longitude if address else 0,
            )
            minutes_until = None
            if activity.start_time:
                minutes_until = (activity.start_time - now).total_seconds() / 60.0
            if not should_show_guanguan_item(heart_kind, distance_km, minutes_until):
                continue
            ranked.append((
                guanguan_list_sort_key(heart_kind, distance_km, activity.start_time, now),
                activity,
                progress,
                heart_kind,
                address,
            ))
        ranked.sort(key=lambda item: item[0])
        return limit_solid_heart_items(ranked, lambda item: item[3])

    def _to_payload(self, ranked_items, matched_ids):
        guanguan_list = []
        for _, activity, progress, heart_kind, address in ranked_items:
            guanguan_list.append({
                "id": activity.id,
                "time": activity.startTimeStr,
                "startTime": activity.start_time.strftime("%Y-%m-%d %H:%M") if activity.start_time else "",
                "progressStatus": progress,
                "progressDesc": PROGRESS_DESC.get(progress, ""),
                "heartKind": heart_kind,
                "hasMatch": calc_list_has_match(progress, activity.state, activity.id in matched_ids),
                "img": GuanHelper.getActivityImg(address, True),
                "address": address.name if address else "",
                "longitude": address.longitude if address else 0,
                "latitude": address.latitude if address else 0,
            })
        return guanguan_list
