#! /usr/bin/env python
# -*- coding: utf-8 -*-
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from script.brand_store_name import brand_display_name, branch_hint, with_brand_store_suffix


def test_keeps_parenthesized_branch_name():
    assert brand_display_name("肯德基", "肯德基(沙湾大道店)") == "肯德基(沙湾大道店)"
    assert brand_display_name("麦当劳", "麦当劳（坚基店）") == "麦当劳（坚基店）"


def test_joins_street_into_parentheses():
    assert brand_display_name("肯德基", "肯德基", street="蒲芳路") == "肯德基(蒲芳路店)"
    assert brand_display_name("麦当劳", "麦当劳", street="科技路") == "麦当劳(科技路店)"
    assert brand_display_name("肯德基", "肯德基", street="文三路") == "肯德基(文三路店)"


def test_nominatim_road_before_admin():
    assert brand_display_name(
        "肯德基", "肯德基", street="", area="昌平区", city="北京市",
        road_fallback="金榜园西侧路",
    ) == "肯德基(金榜园西侧路店)"


def test_admin_fallback_and_default():
    assert brand_display_name(
        "肯德基", "肯德基", street="浙江省 杭州市", city="杭州市",
    ) == "肯德基(杭州店)"
    assert brand_display_name("肯德基", "KFC", area="雁塔区") == "肯德基(雁塔区店)"
    assert brand_display_name("麦当劳", "麦当劳") == "麦当劳门店"
    assert brand_display_name(
        "肯德基", "肯德基未标注未标注店", street="未标注未标注",
    ) == "肯德基门店"


def test_rewrites_bad_derived_city_name():
    assert brand_display_name(
        "肯德基", "肯德基上海市上海市店", city="上海市",
    ) == "肯德基(上海店)"


def test_helpers():
    assert branch_hint(street="成府路", area="海淀区") == "成府路"
    assert with_brand_store_suffix("肯德基", "沙湾大道店") == "肯德基(沙湾大道店)"
    assert with_brand_store_suffix("麦当劳", "中关村") == "麦当劳(中关村店)"
