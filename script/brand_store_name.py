#! /usr/bin/env python
# -*- coding: utf-8 -*-
"""品牌门店展示名：裸品牌名按街道/区县拼成「品牌(xx店)」。"""
import re

NAME_LIMIT = 256
HINT_LIMIT = 32

BARE_NAMES_BY_BRAND = {
    "肯德基": frozenset({"肯德基", "KFC", "肯德基 KFC", "kfc", "肯德基门店"}),
    "麦当劳": frozenset({"麦当劳", "McDonald's", "McDonalds", "mcdonalds", "麦当劳门店", "麦当劳餐厅"}),
}
DEFAULT_NAME_BY_BRAND = {
    "肯德基": "肯德基门店",
    "麦当劳": "麦当劳门店",
}

_STREET_HINT = re.compile(r"[路街道巷大道里园广场]")
_ADMIN_ONLY = re.compile(r"^[\u4e00-\u9fff]+省\s*[\u4e00-\u9fff]+市$")
_CITY_ONLY = re.compile(r"^[\u4e00-\u9fff]+市(\s*[\u4e00-\u9fff]+市)?$")
_BAD_DERIVED_NAME = re.compile(r"未标注|市.+市店$")
_CJK = re.compile(r"[\u4e00-\u9fff]")


def brand_display_name(brand, raw_name, street="", area="", city="", road_fallback=""):
    """优先级：已有分店名 > 街道 > Nominatim 路名 > 区县 > 城市 > 默认门店。"""
    brand = (brand or "").strip()
    raw = (raw_name or "").strip()
    if not brand:
        return (raw or "")[:NAME_LIMIT]
    if _keep_existing_store_name(brand, raw):
        return raw[:NAME_LIMIT]
    hint = branch_hint(street, area, city, road_fallback=road_fallback)
    if not hint:
        return DEFAULT_NAME_BY_BRAND.get(brand, f"{brand}门店")[:NAME_LIMIT]
    return with_brand_store_suffix(brand, hint)[:NAME_LIMIT]


def branch_hint(street="", area="", city="", road_fallback=""):
    for candidate in (street, road_fallback):
        text = (candidate or "").strip()
        if text and usable_street_hint(text):
            return clip_hint(text)
    area_text = clean_admin(area)
    if area_text:
        return clip_hint(area_text)
    city_text = clean_admin(city)
    if city_text:
        if city_text.endswith("市") and len(city_text) > 1:
            city_text = city_text[:-1]
        return clip_hint(city_text)
    return ""


def with_brand_store_suffix(brand, hint):
    cleaned = clip_hint(hint)
    if not cleaned:
        return DEFAULT_NAME_BY_BRAND.get(brand, f"{brand}门店")
    if cleaned.startswith(brand):
        body = cleaned[len(brand):].strip("()（）")
    else:
        body = cleaned.strip("()（）")
    if not body:
        return DEFAULT_NAME_BY_BRAND.get(brand, f"{brand}门店")
    if not body.endswith(("店", "餐厅")):
        body = f"{body}店"
    return f"{brand}({body})"


def usable_street_hint(description):
    if not description or "未标注" in description:
        return False
    if _ADMIN_ONLY.match(description) or _CITY_ONLY.match(description):
        return False
    if _STREET_HINT.search(description):
        return True
    if _CJK.search(description):
        return "省" not in description and "市" not in description
    # Nominatim 英文路名等：只要不是纯行政区拼串就可用
    return True


def clean_admin(value):
    text = (value or "").strip()
    if not text or "未标注" in text:
        return ""
    return text


def clip_hint(text):
    cleaned = re.sub(r"\s+", "", (text or "").strip())
    return cleaned[:HINT_LIMIT]


def _keep_existing_store_name(brand, name):
    bare = BARE_NAMES_BY_BRAND.get(brand, frozenset({brand}))
    if name in bare:
        return False
    if _BAD_DERIVED_NAME.search(name):
        return False
    return name.startswith(brand) and name != brand
