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
from service.common.profile_match import ProfileMatchService
from util.const.match import (
    DEFAULT_ADDRESS_URL,
    GUANGUAN_LIST_NEARBY_ADDRESS_LIMIT,
    GUANGUAN_LIST_OCCUPIED_FETCH_LIMIT,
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


def empty_page_sql_offset(page_index, limit):
    """前端空场页码（从 1 起）转成 SQL offset。"""
    return max(int(page_index) - 1, 0) * limit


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
        - offset==0：第一页。全量线索心形（匹配单心 + 自己的双心/实心/心碎/半实心/单心等），
          按现有优先级排序，不受 pagesize 限制。匹配单心只取 100km 内有人场次再内存过滤。
        - offset>0：第二页起。只查空场，固定 pagesize；offset 为 empty 页码（从 1 起）。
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
            items, has_more = self._clue_page(longitude, latitude, nearby_ids, now)
        else:
            items, has_more = self._empty_page(
                longitude, latitude, nearby_ids, now, limit,
                empty_page_sql_offset(offset, limit),
            )
        return items, has_more

    def _clue_page(self, longitude, latitude, nearby_ids, now):
        user_activities = ActivityModel.getUserAllActivities(self.passportId)
        user_pairs = [(a, self._calcActivityProgress(a)) for a in user_activities]
        participated_ids = {a.id for a, _ in user_pairs}

        occupied = ActivityModel.list_inviting_occupied_by_addresses(
            nearby_ids, now, GUANGUAN_LIST_OCCUPIED_FETCH_LIMIT,
        )
        occupied = [a for a in occupied if a.id not in participated_ids]
        matched_ids = ProfileMatchService.matched_activity_ids(self.passportId, occupied)
        matched_occupied = [
            (a, PROGRESS_NOT_SELECTED) for a in occupied if a.id in matched_ids
        ]

        ranked = self._rank_items(
            user_pairs + matched_occupied, longitude, latitude, now, matched_ids,
        )
        logger.info(
            "列表第一页线索 passport=%s clues=%s nearby_addr=%s",
            self.passportId, len(ranked), len(nearby_ids),
        )
        has_more = self._has_empty_candidates(nearby_ids, now)
        return self._to_payload(ranked, matched_ids), has_more

    def _empty_page(self, longitude, latitude, nearby_ids, now, limit, empty_offset):
        rows = ActivityModel.list_empty_by_addresses(
            nearby_ids, now, limit=limit + 1, offset=empty_offset,
        )
        has_more = len(rows) > limit
        rows = rows[:limit]
        pairs = [(a, PROGRESS_NOT_SELECTED) for a in rows]
        ranked = self._rank_items(pairs, longitude, latitude, now, matched_ids=set())
        logger.info(
            "列表空场页 passport=%s offset=%s got=%s",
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
