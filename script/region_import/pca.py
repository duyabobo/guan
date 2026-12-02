#! /usr/bin/env python
# -*- coding: utf-8 -*-
"""加载国家统计局口径的省→市→区县树，展开为 region 三元组。"""
import json
import logging
import os
import ssl
import urllib.request

from script.region_import.constants import (
    DIRECT_MUNICIPALITIES,
    DOWNLOAD_TIMEOUT_SEC,
    MUNICIPALITY_CITY_ALIASES,
    PCA_DOWNLOAD_URL,
    USER_AGENT,
)

logger = logging.getLogger("region_import.pca")


def normalize_city_name(province, city):
    province_name = (province or "").strip()
    city_name = (city or "").strip()
    if province_name in DIRECT_MUNICIPALITIES and city_name in MUNICIPALITY_CITY_ALIASES:
        return province_name
    return city_name


def triples_from_pca(payload):
    """pca.json → [(province, city, area), ...]，按省市区名排序去重。"""
    if not isinstance(payload, dict):
        raise ValueError("pca 根节点必须是对象")
    seen = set()
    triples = []
    for province, cities in payload.items():
        province_name = (province or "").strip()
        if not province_name or not isinstance(cities, dict):
            continue
        for city, areas in cities.items():
            city_name = normalize_city_name(province_name, city)
            if not city_name:
                continue
            if not isinstance(areas, list):
                continue
            for area in areas:
                area_name = (area or "").strip()
                if not area_name:
                    continue
                key = (province_name, city_name, area_name)
                if key in seen:
                    continue
                seen.add(key)
                triples.append(key)
    triples.sort()
    logger.info("解析行政区划 triples=%s provinces=%s", len(triples), len(payload))
    return triples


def load_pca_file(path):
    with open(path, encoding="utf-8") as handle:
        return triples_from_pca(json.load(handle))


def download_pca(url, path):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    temporary = path + ".part"
    logger.info("下载行政区划 url=%s -> %s", url, path)
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(
        request, timeout=DOWNLOAD_TIMEOUT_SEC, context=ssl.create_default_context(),
    ) as response:
        payload = response.read()
    with open(temporary, "wb") as handle:
        handle.write(payload)
    os.replace(temporary, path)
    logger.info("下载完成 path=%s bytes=%s", path, len(payload))
    return path


def resolve_pca_path(path, download, url=PCA_DOWNLOAD_URL):
    if path and os.path.exists(path):
        if download:
            logger.info("本地已有 pca，跳过下载 path=%s", path)
        return path
    if not download:
        raise FileNotFoundError("找不到行政区划文件：%s 。请加 --download，或用 --pca 指定" % path)
    download_pca(url, path)
    return path
