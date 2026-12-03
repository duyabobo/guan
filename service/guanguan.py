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
    HEART_KIND_EMPTY,
    PROGRESS_NOT_SELECTED,
    PROGRESS_DESC,
    calc_activity_progress,
    calc_list_has_match,
    calc_list_heart_kind,
    clue_list_sort_key,
)
from util.time_cost import timecost

logger = logging.getLogger(__name__)

UNKNOWN_NEGATIVE_ONE = -1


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
        分页：
        - offset==0：线索（心力优先，同类型按时间）+ 一页无心。
        - offset>0：无心续页，offset=已返回无心条数；库内按经纬度差排序分页。
        返回第三项 next_empty_offset：下一页无心起点。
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
            }], False, 0

        now = datetime.datetime.now()
        settle_due_meets(self.passportId)
        nearby_ids = self.getAddressIds(
            longitude=round(longitude, 2),
            latitude=round(latitude, 2),
            limit=GUANGUAN_LIST_NEARBY_ADDRESS_LIMIT,
        )

        if offset <= 0:
            return self._clue_page(longitude, latitude, nearby_ids, now, limit)

        return self._empty_page(longitude, latitude, nearby_ids, now, limit, offset)

    def _clue_page(self, longitude, latitude, nearby_ids, now, limit):
        ranked_clues, matched_ids = self._ranked_clues(nearby_ids, now)
        empty_ranked, has_more = self._load_empty_ranked(
            longitude, latitude, nearby_ids, now, limit, 0,
        )
        ranked = ranked_clues + empty_ranked
        logger.info(
            "列表第一页 passport=%s clues=%s next_empty=%s has_more=%s nearby=%s",
            self.passportId, len(ranked_clues), len(empty_ranked), has_more, len(nearby_ids),
        )
        return self._to_payload(ranked, matched_ids), has_more, len(empty_ranked)

    def _ranked_clues(self, nearby_ids, now):
        """有心线索：心力优先，同类型按开场时间近→远。"""
        user_pairs, participated_ids = self._user_clue_pairs()
        match_pairs, matched_ids = self._matched_opposite_pairs(
            nearby_ids, now, participated_ids,
        )
        activity_pairs = user_pairs + match_pairs
        address_map = self.getAddressMapByIds(
            list({activity.address_id for activity, _ in activity_pairs}),
        )
        ranked = []
        for activity, progress in activity_pairs:
            address = address_map.get(activity.address_id)
            has_match = calc_list_has_match(progress, activity.state, activity.id in matched_ids)
            heart_kind = calc_list_heart_kind(progress, has_match=has_match)
            sort_key = clue_list_sort_key(heart_kind, activity.start_time, now)
            ranked.append((sort_key, activity, progress, heart_kind, address))
        ranked.sort(key=lambda item: item[0])
        return ranked, matched_ids

    def _user_clue_pairs(self):
        pairs = []
        participated_ids = set()
        for activity in ActivityModel.getUserAllActivities(self.passportId):
            participated_ids.add(activity.id)
            pairs.append((activity, self._calcActivityProgress(activity)))
        return pairs, participated_ids

    def _matched_opposite_pairs(self, nearby_ids, now, participated_ids):
        """匹配邀请：附近仅异性发起的邀请，批量对期望后内存过滤。"""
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

    def _empty_page(self, longitude, latitude, nearby_ids, now, limit, empty_offset):
        ranked, has_more = self._load_empty_ranked(
            longitude, latitude, nearby_ids, now, limit, empty_offset,
        )
        next_empty_offset = empty_offset + len(ranked)
        logger.info(
            "列表空场页 passport=%s empty_offset=%s got=%s next_empty=%s has_more=%s",
            self.passportId, empty_offset, len(ranked), next_empty_offset, has_more,
        )
        return self._to_payload(ranked, set()), has_more, next_empty_offset

    def _load_empty_ranked(self, longitude, latitude, nearby_ids, now, limit, empty_offset):
        # 多取 1 条只为判断 hasMore，不进入返回列表
        rows = ActivityModel.list_empty_by_addresses(
            nearby_ids, now, longitude, latitude,
            limit=limit + 1, offset=empty_offset,
        )
        has_more = len(rows) > limit
        page_rows = rows[:limit]
        address_map = self.getAddressMapByIds(
            [activity.address_id for activity in page_rows],
        )
        ranked = []
        for activity in page_rows:
            address = address_map.get(activity.address_id)
            ranked.append(
                (None, activity, PROGRESS_NOT_SELECTED, HEART_KIND_EMPTY, address),
            )
        return ranked, has_more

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
